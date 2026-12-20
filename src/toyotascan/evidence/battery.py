"""Duration-weighted, synthetic-only battery investigation (AR07).

All calculations use original half-open observations. Display limits only trim
the returned interval arrays. Method parameters below are software eligibility
controls, not vehicle diagnostic limits or statistical confidence guarantees.
"""
from __future__ import annotations

from bisect import bisect_right
from collections import Counter, defaultdict
from dataclasses import dataclass
import math
from pathlib import Path
import statistics

from toyotascan.contracts import BatterySweep, Measurement, Quality, SessionEvent, SourceMode

from . import timeline as tl
from .battery_records import (
    BatteryBlockDifference, BatteryComparison, BatteryCoverage, BatteryInterval,
    BatteryInvestigation, BatteryResidual, BatteryScope, BatterySlope, BatteryStratum,
    BatteryThermal, BatteryTrace, BatteryTraceInterval,
)
from .records import RawRef
from .trip import configuration_of, read_evidence

BLOCK_IDS = tuple(range(1, 18))
BLOCK_SIGNALS = tuple(f"hv_battery.block_voltage.{b:02d}" for b in BLOCK_IDS)
CURRENT = "hv_battery.current"
SOC = "hv_battery.soc"
TB = tuple(f"hv_battery.temperature.TB{i}" for i in range(1, 5))
INTAKE = "hv_battery.intake_temperature"
UNITS = {CURRENT: "A", SOC: "%", INTAKE: "degC", **dict.fromkeys(TB, "degC")}
COHERENT_SPAN_MS = 250.0
REST_A = 2.0
SOC_BAND_PERCENT = 10.0
TEMPERATURE_BAND_C = 5.0
MIN_RESIDUAL_S = 1.0
MIN_SLOPE_S = 10.0
MIN_SLOPE_RANGE_A = 15.0
MIN_SLOPE_VARIANCE_A2 = 25.0
MIN_STRATUM_S = 1.0
MIN_COMPARISON_S = 5.0
MIN_COMPARISON_FRACTION = 0.1
MAX_DISPLAY_INTERVALS = 20_000

LIMITATIONS = (
    "Synthetic 17-block observations only; block positions are reported positions, not verified physical identity.",
    "No capacity, state of health, remaining life, cooling diagnosis or internal resistance is computed.",
    "Residuals subtract the simultaneous pack median; they do not remove every load, SOC or temperature effect.",
    "Values are held only to the next observation, shortest input freshness, scope or epoch boundary; gaps remain missing.",
    "Residual summaries require 1 s. Slopes require 10 s, 15 A range and 25 A² duration-weighted current variance.",
    "Slopes separate charge/discharge, 10 percentage-point SOC and 5 °C mean battery-temperature bands; fit error is not confidence.",
    "Comparison uses shared direction/current/SOC/temperature bands with at least 1 s each; support requires 5 s and 10% of each full window.",
    "Capture plans and scheduler attempts do not establish observation coverage; only valid recorded inputs do.",
)


@dataclass(frozen=True)
class _SweepValue:
    sweep_id: str
    voltages: tuple[float, ...]
    residuals: tuple[float, ...]


def direction_of(current_a: float) -> str:
    if current_a > REST_A:
        return "discharge"
    if current_a < -REST_A:
        return "charge"
    return "rest"


def band_of(current_a: float) -> str:
    a = abs(current_a)
    if a <= REST_A:
        return "|I| <=2 A"
    if a < 10:
        return "|I| 2–10 A"
    if a < 30:
        return "|I| 10–30 A"
    return "|I| >=30 A"


def _bin(value: float, width: float, unit: str) -> str:
    low = math.floor(value / width) * width
    # SOC=100 belongs to the final physical SOC bin.
    if unit == "%" and value == 100:
        low = 100 - width
    return f"{low:g}–{low + width:g} {unit}"


def _coverage(scope: BatteryScope, pieces) -> BatteryCoverage:
    eligible = sum(p.t1 - p.t0 for p in pieces) / 1e9
    return BatteryCoverage(scope_s=scope.duration_s, eligible_s=eligible,
                           fraction=eligible / scope.duration_s)


def _mean(pieces, value=lambda p: p.value) -> float | None:
    duration = sum(p.t1 - p.t0 for p in pieces)
    if not duration:
        return None
    return math.fsum(value(p) * ((p.t1 - p.t0) / duration) for p in pieces)


def _validate_source(rec, scope: BatteryScope) -> tl.SegmentData:
    h = rec.header
    if h.session_id != scope.session_id:
        raise ValueError("session identity differs from battery scope")
    if h.source_mode is not SourceMode.SIMULATION or not h.vehicle.synthetic:
        raise ValueError("battery investigation supports explicitly synthetic recordings only")
    for r in rec.records:
        pr = getattr(r, "provenance", None)
        if pr is not None and (
            (pr.session_id, pr.profile_id, pr.profile_hash, pr.decoder_version)
            != (h.session_id, h.profile_id, h.profile_hash, h.decoder_version)
            or pr.origin_mode is not h.source_mode or pr.source_mode is not h.source_mode
        ):
            raise ValueError("record provenance disagrees with the session header")
        if not isinstance(r, Measurement):
            continue
        expected = "V" if r.signal_id.startswith("hv_battery.block_voltage.") else UNITS.get(r.signal_id)
        if expected is not None:
            if r.unit != expected:
                raise ValueError(f"unsupported unit for {r.signal_id}: expected {expected}")
            if r.value is not None and not math.isfinite(r.value):
                raise ValueError(f"nonfinite battery input: {r.signal_id}")
            if r.signal_id == SOC and r.quality is Quality.VALID and not 0 <= r.value <= 100:
                raise ValueError("SOC is outside its percent domain")
    segments = tl.split_segments(h.session_id, rec.records)
    closures = defaultdict(list)
    for r in rec.records:
        if isinstance(r, SessionEvent) and r.kind in tl.BREAK_EVENTS and r.epoch >= 1:
            closures[r.epoch].append(r.monotonic_ns)
    for segment in segments:
        # The generic timeline ignores a closing marker before its first
        # segment-bearing record. Such an epoch must never revive here.
        if closures[segment.epoch]:
            close = min(closures[segment.epoch])
            if any(tl.t_of(r) > close for r in [*segment.sweeps, *(m for ms in segment.samples.values() for m in ms)]):
                raise ValueError("battery observation recorded after its connection epoch closed")
            segment.end_ns = min(segment.end_ns, close)
            segment.breaks = sorted(set(segment.breaks + closures[segment.epoch]))
        inputs = [*segment.sweeps, *(m for signal, ms in segment.samples.items()
                                   if signal in UNITS or signal.startswith("hv_battery.block_voltage.") for m in ms)]
        if any(r.timestamps.request_started_monotonic_ns < segment.start_ns for r in inputs):
            raise ValueError("battery request crosses its connection epoch boundary")
    ordered = sorted(segments, key=lambda s: (s.start_ns, s.epoch))
    for previous, current in zip(ordered, ordered[1:]):
        if previous.end_ns > current.start_ns or previous.epoch >= current.epoch:
            raise ValueError("connection epochs overlap or run backwards")
    for segment in segments:
        if any(not segment.start_ns <= tl.t_of(s) <= segment.end_ns for s in segment.sweeps):
            raise ValueError("sweep recorded after its connection epoch closed")
    seg = next((s for s in segments if s.epoch == scope.connection_epoch), None)
    if seg is None or not seg.start_ns <= scope.start_ns < scope.end_ns <= seg.end_ns:
        raise ValueError("battery scope must stay inside one recorded connection epoch")
    for signal in UNITS:
        times = [tl.t_of(m) for m in seg.samples.get(signal, [])]
        if len(set(times)) != len(times):
            raise ValueError(f"ambiguous duplicate context timestamp: {signal}")
    return seg


def _sweep_reason(sw: BatterySweep, blocks: list[Measurement]) -> str | None:
    if sw.expected_blocks != len(BLOCK_IDS) or sw.declared_blocks != len(BLOCK_IDS):
        return "unsupported_topology"
    if not sw.complete or sw.quality is not Quality.VALID:
        return "incomplete_or_invalid"
    if sw.source_atomicity != "synthetic_scenario":
        return "unqualified_atomicity"
    if not math.isfinite(sw.span_ms) or sw.span_ms > COHERENT_SPAN_MS:
        return "incoherent_span"
    duration_ms = (sw.timestamps.response_completed_monotonic_ns -
                   sw.timestamps.request_started_monotonic_ns) / 1e6
    if not math.isclose(sw.span_ms, duration_ms, rel_tol=0, abs_tol=1e-6):
        return "inconsistent_span"
    if len(blocks) != len(BLOCK_IDS) or {m.signal_id for m in blocks} != set(BLOCK_SIGNALS):
        return "missing_or_duplicate_positions"
    if any(m.quality is not Quality.VALID or m.value is None for m in blocks):
        return "invalid_block"
    if any(m.timestamps != sw.timestamps or m.exchange_seq != sw.exchange_seq or
           m.provenance != sw.provenance for m in blocks):
        return "inconsistent_atomic_sweep"
    if len({(m.ecu_id, m.query_id) for m in blocks}) != 1:
        return "inconsistent_atomic_sweep"
    return None


def _voltage_intervals(seg: tl.SegmentData, scope: BatteryScope):
    by_sweep = defaultdict(list)
    blocks_at = defaultdict(list)
    for signal, samples in seg.samples.items():
        if signal.startswith("hv_battery.block_voltage."):
            for m in samples:
                blocks_at[tl.t_of(m)].append(m)
                if m.sweep_id:
                    by_sweep[m.sweep_id].append(m)
    times = sorted(blocks_at)
    sweeps = sorted(seg.sweeps, key=lambda sw: (tl.t_of(sw), sw.sweep_id))
    ids, timestamps = Counter(s.sweep_id for s in sweeps), Counter(tl.t_of(s) for s in sweeps)
    pieces, excluded = [], Counter()
    total = 0
    for i, sw in enumerate(sweeps):
        t0 = tl.t_of(sw)
        if t0 >= scope.end_ns:
            continue
        blocks = by_sweep[sw.sweep_id]
        deadline_ms = min((m.freshness_deadline_ms or tl.DEFAULT_DEADLINE_MS for m in blocks),
                          default=tl.DEFAULT_DEADLINE_MS)
        t1 = min(t0 + deadline_ms * 1_000_000, scope.end_ns, seg.end_ns)
        following_break = next((b for b in seg.breaks if b >= t0), None)
        if following_break is not None:
            t1 = min(t1, following_break)
        if i + 1 < len(sweeps):
            t1 = min(t1, tl.t_of(sweeps[i + 1]))
        j = bisect_right(times, t0)
        if j < len(times):
            # An orphan/invalid block observation also invalidates the older pack.
            t1 = min(t1, times[j])
        if t0 < scope.start_ns and t1 <= scope.start_ns:
            continue
        total += 1
        reason = ("duplicate_sweep_identity" if ids[sw.sweep_id] != 1 else
                  "ambiguous_sweep_timestamp" if timestamps[t0] != 1 else _sweep_reason(sw, blocks))
        if reason is None and any(m.sweep_id != sw.sweep_id for m in blocks_at[t0]):
            reason = "ambiguous_same_time_block"
        if reason:
            excluded[reason] += 1
            continue
        t0 = max(t0, scope.start_ns)
        if t1 <= t0:
            excluded["no_fresh_duration"] += 1
            continue
        by_signal = {m.signal_id: m.value for m in blocks}
        volts = tuple(by_signal[s] for s in BLOCK_SIGNALS)
        median = statistics.median(volts)
        residuals = tuple((v - median) * 1000 for v in volts)
        pieces.append(tl.Piece(t0, t1, _SweepValue(sw.sweep_id, volts, residuals)))
    return pieces, total, dict(sorted(excluded.items()))


def _thermal(scope, channels):
    joint = [tl.Piece(p.t0, p.t1, (p.value,)) for p in channels[TB[0]]]
    for signal in TB[1:]:
        joint = tl.intersect(joint, channels[signal], lambda values, v: (*values, v))
    mean_tb = [tl.Piece(p.t0, p.t1, statistics.fmean(p.value)) for p in joint]
    spread = [tl.Piece(p.t0, p.t1, max(p.value) - min(p.value)) for p in joint]
    delta = tl.intersect(mean_tb, channels[INTAKE], lambda a, b: a - b)
    summaries = []
    for metric, pieces in (("temperature_spread", spread), ("battery_minus_intake", delta)):
        summaries.append(BatteryThermal(
            metric=metric, coverage=_coverage(scope, pieces), mean=_mean(pieces),
            minimum=min((p.value for p in pieces), default=None),
            maximum=max((p.value for p in pieces), default=None),
            absence_reason=None if pieces else "Required thermal inputs were never fresh together in this scope",
        ))
    return tuple(summaries), mean_tb, spread, delta


def _residual_summaries(scope, rows):
    groups = defaultdict(list)
    for p in rows:
        groups[(direction_of(p.value[1]), band_of(p.value[1]))].append(p)
    if not groups:
        groups.update({(d, "unobserved"): [] for d in ("charge", "discharge", "rest")})
    result = []
    for (direction, band), pieces in sorted(groups.items()):
        coverage = _coverage(scope, pieces)
        enough = coverage.eligible_s >= MIN_RESIDUAL_S
        for index, block in enumerate(BLOCK_IDS):
            values = [p.value[0].residuals[index] for p in pieces]
            result.append(BatteryResidual(
                block=block, direction=direction, current_band=band, coverage=coverage,
                mean_mv=_mean(pieces, lambda p: p.value[0].residuals[index]) if enough else None,
                min_mv=min(values) if enough else None, max_mv=max(values) if enough else None,
                absence_reason=None if enough else "Fewer than 1 s of coherent blocks and fresh current in this band",
            ))
    return tuple(result)


def _context_summaries(scope, rows):
    strata, cohorts = defaultdict(list), defaultdict(list)
    for p in rows:
        _, current, soc, temp = p.value
        direction = direction_of(current)
        soc_band, temp_band = _bin(soc, SOC_BAND_PERCENT, "%"), _bin(temp, TEMPERATURE_BAND_C, "°C")
        strata[(direction, band_of(current), soc_band, temp_band)].append(p)
        if direction != "rest":
            cohorts[(direction, soc_band, temp_band)].append(p)
    for direction in ("charge", "discharge"):
        if not any(k[0] == direction for k in cohorts):
            cohorts[(direction, "unobserved", "unobserved")] = []
    slopes = []
    for (direction, soc_band, temp_band), pieces in sorted(cohorts.items()):
        coverage = _coverage(scope, pieces)
        currents = [p.value[1] for p in pieces]
        span = max(currents) - min(currents) if currents else 0.0
        mx = _mean(pieces, lambda p: p.value[1])
        variance = _mean(pieces, lambda p: (p.value[1] - mx) ** 2) if pieces else 0.0
        reason = ("Fewer than 10 s of jointly fresh coherent blocks/current/SOC/TB1–TB4" if coverage.eligible_s < MIN_SLOPE_S
                  else "Current range below 15 A" if span < MIN_SLOPE_RANGE_A
                  else "Duration-weighted current variance below 25 A²" if variance < MIN_SLOPE_VARIANCE_A2 else None)
        for index, block in enumerate(BLOCK_IDS):
            slope = error = None
            if reason is None:
                my = _mean(pieces, lambda p: p.value[0].residuals[index])
                covariance = _mean(pieces, lambda p: (p.value[1] - mx) * (p.value[0].residuals[index] - my))
                slope = covariance / variance
                error = math.sqrt(max(0, _mean(pieces, lambda p: (
                    p.value[0].residuals[index] - my - slope * (p.value[1] - mx)) ** 2)))
            slopes.append(BatterySlope(
                block=block, direction=direction, soc_band=soc_band, temperature_band=temp_band,
                coverage=coverage, current_range_a=span, slope_mv_per_a=slope, fit_rmse_mv=error,
                absence_reason=reason,
            ))
    summaries = tuple(BatteryStratum(
        direction=d, current_band=b, soc_band=s, temperature_band=t,
        eligible_s=sum(p.t1 - p.t0 for p in pieces) / 1e9,
        residual_mean_mv=tuple(_mean(pieces, lambda p: p.value[0].residuals[i]) for i in range(len(BLOCK_IDS))),
    ) for (d, b, s, t), pieces in sorted(strata.items()))
    return tuple(slopes), summaries


def investigate_battery(path: Path, scope: BatteryScope, expected_sha256: str | None = None,
                        *, max_intervals: int = 2000) -> BatteryInvestigation:
    """Analyze a half-open window from one exact raw snapshot, without writes."""
    if type(max_intervals) is not int or not 1 <= max_intervals <= MAX_DISPLAY_INTERVALS:
        raise ValueError(f"max_intervals must be an integer in 1..{MAX_DISPLAY_INTERVALS}")
    rec, sha = read_evidence(Path(path), expected_sha256)
    seg = _validate_source(rec, scope)
    configuration = configuration_of(rec)
    pieces, total, excluded = _voltage_intervals(seg, scope)
    channels = {signal: tl.restrict(tl.held(seg.samples.get(signal, []), seg), [(scope.start_ns, scope.end_ns)])
                for signal in UNITS}
    thermal, mean_tb, spread, delta = _thermal(scope, channels)
    current_rows = tl.intersect(pieces, channels[CURRENT], lambda sweep, cur: (sweep, cur))
    context_rows = tl.intersect(current_rows, channels[SOC], lambda row, soc: (*row, soc))
    context_rows = tl.intersect(context_rows, mean_tb, lambda row, temp: (*row, temp))
    slopes, strata = _context_summaries(scope, context_rows)
    traces = []
    for signal, unit, intervals in [*((s, UNITS[s], channels[s]) for s in UNITS),
                                    ("battery.temperature_spread", "degC", spread),
                                    ("battery.battery_minus_intake", "degC", delta)]:
        traces.append(BatteryTrace(
            signal_id=signal, unit=unit, display_truncated=len(intervals) > max_intervals,
            intervals=tuple(BatteryTraceInterval(start_ns=p.t0, end_ns=p.t1, value=p.value)
                            for p in intervals[:max_intervals]),
        ))
    limitations = LIMITATIONS
    if rec.integrity != "verified":
        limitations += ("Recording is unterminated; only complete recorded observations within this scope are used.",)
    return BatteryInvestigation(
        source=RawRef(session_id=rec.header.session_id, sha256=sha, integrity=rec.integrity,
                      source_mode=rec.header.source_mode.value, profile_hash=rec.header.profile_hash,
                      decoder_version=rec.header.decoder_version),
        configuration=configuration, scope=scope, block_ids=BLOCK_IDS, voltage_coverage=_coverage(scope, pieces),
        sweeps_total=total, sweeps_used=len(pieces), excluded_sweeps=excluded,
        intervals=tuple(BatteryInterval(start_ns=p.t0, end_ns=p.t1, sweep_id=p.value.sweep_id,
                                        voltages_v=p.value.voltages, residuals_mv=p.value.residuals)
                        for p in pieces[:max_intervals]),
        traces=tuple(traces), display_truncated=len(pieces) > max_intervals or any(t.display_truncated for t in traces),
        residuals=_residual_summaries(scope, current_rows), slopes=slopes, thermal=thermal, strata=strata,
        limitations=limitations,
    )


def compare_battery(comparison: BatteryInvestigation, symptom: BatteryInvestigation) -> BatteryComparison:
    """Compare conditioned residuals; never substitute unmatched observations."""
    if (comparison.configuration != symptom.configuration or comparison.block_ids != symptom.block_ids
            or comparison.source.source_mode != symptom.source.source_mode
            or comparison.method_version != symptom.method_version):
        raise ValueError("battery comparison requires the same configuration, source kind, topology and method")
    if comparison.scope.session_id == symptom.scope.session_id:
        if comparison.source.sha256 != symptom.source.sha256:
            raise ValueError("one session identity cannot refer to different raw snapshots")
        a, b = comparison.scope, symptom.scope
        if a.connection_epoch == b.connection_epoch and max(a.start_ns, b.start_ns) < min(a.end_ns, b.end_ns):
            raise ValueError("battery comparison windows must not overlap")

    def indexed(report):
        result = {}
        for row in report.strata:
            key = (row.direction, row.current_band, row.soc_band, row.temperature_band)
            if key in result:
                raise ValueError("duplicate battery comparison stratum")
            result[key] = row
        if sum(r.eligible_s for r in result.values()) > report.scope.duration_s + 1e-8:
            raise ValueError("comparison strata exceed their requested duration")
        return result

    a, b = indexed(comparison), indexed(symptom)
    common = sorted(k for k in a.keys() & b.keys() if min(a[k].eligible_s, b[k].eligible_s) >= MIN_STRATUM_S)
    weights = {k: min(a[k].eligible_s, b[k].eligible_s) for k in common}
    support = math.fsum(weights.values())
    fa, fb = min(1.0, support / comparison.scope.duration_s), min(1.0, support / symptom.scope.duration_s)
    reasons = []
    if support < MIN_COMPARISON_S:
        reasons.append("Fewer than 5 s in shared direction/current/SOC/temperature strata with at least 1 s each")
    if min(fa, fb) < MIN_COMPARISON_FRACTION:
        reasons.append("Matched duration is below 10% of at least one full window")
    differences = []
    if not reasons:
        for i, block in enumerate(comparison.block_ids):
            ma = math.fsum(a[k].residual_mean_mv[i] * (weights[k] / support) for k in common)
            mb = math.fsum(b[k].residual_mean_mv[i] * (weights[k] / support) for k in common)
            differences.append(BatteryBlockDifference(
                block=block, comparison_mean_mv=ma, symptom_mean_mv=mb, difference_mv=mb - ma))
    return BatteryComparison(
        status="insufficient_support" if reasons else "comparable", common_support_s=support,
        comparison_fraction=fa, symptom_fraction=fb, matched_strata=len(common),
        differences=tuple(differences), reasons=tuple(reasons),
    )
