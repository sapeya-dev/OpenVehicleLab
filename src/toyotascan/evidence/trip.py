"""Assemble a trip from raw session files and derive its evidence (AR01–AR04).

``derive_trip`` reads one or more session files, refuses to join files from
different vehicles or configuration epochs, orders them by wall clock, keeps
every gap as a missing interval, classifies context and computes time-aware
features. The result is a :class:`DerivationManifest` written as a separate
sidecar; the raw files are only read.
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timedelta
from pathlib import Path

from toyotascan import __version__
from toyotascan.contracts import BatterySweep, IdentityReport, Measurement, Quality, SessionEvent
from toyotascan.recording.session_file import SessionRecording, read_session_bytes

from . import context as ctx
from . import timeline as tl
from .records import (
    ConfigurationEpoch,
    ContextInterval,
    DerivationManifest,
    Exclusion,
    FeatureResult,
    InputRef,
    MissingInterval,
    RawRef,
    Segment,
    Trip,
    utc_stamp,
)

FEATURE_METHOD_VERSION = "features-2"
MEAN_SIGNALS = ("engine.coolant_temperature", "hv_battery.temperature.TB1", "hv_battery.temperature.TB2",
                "hv_battery.temperature.TB3", "hv_battery.temperature.TB4", "hv_battery.soc", "vehicle.speed_kph")
CURRENT = "hv_battery.current"


class TripMixError(ValueError):
    """The files belong to different vehicles or configuration epochs."""


def read_evidence(path: Path, expected_sha256: str | None = None) -> tuple[SessionRecording, str]:
    """Hash and parse the same bytes, even if another process changes the file."""
    data = path.read_bytes()
    sha = hashlib.sha256(data).hexdigest()
    if expected_sha256 is not None and sha != expected_sha256:
        raise ValueError("raw recording changed or is outside this derivation")
    rec = read_session_bytes(data, compressed=path.suffix == ".gz", source=str(path))
    if rec.integrity in ("hash_mismatch", "corrupt"):
        raise ValueError(f"{rec.header.session_id}: cannot derive evidence from {rec.integrity} recording")
    return rec, sha


def _wall(origin: str, t_ns: int) -> str:
    base = datetime.fromisoformat(origin.replace("Z", "+00:00"))
    return utc_stamp((base + timedelta(microseconds=t_ns // 1000)).isoformat())


def _seconds_between(a: str, b: str) -> float:
    pa = datetime.fromisoformat(a.replace("Z", "+00:00"))
    pb = datetime.fromisoformat(b.replace("Z", "+00:00"))
    return (pb - pa).total_seconds()


def configuration_of(rec: SessionRecording) -> ConfigurationEpoch:
    h = rec.header
    observed: dict[str, set[tuple[str, ...]]] = {}
    for r in rec.records:
        if isinstance(r, IdentityReport) and r.kind == "calibration_id" and r.quality is Quality.VALID:
            observed.setdefault(r.ecu_id, set()).add(tuple(sorted(r.values)))
    if any(len(values) > 1 for values in observed.values()):
        raise TripMixError("calibration changed inside a recording; split the configuration before analysis")
    cals = tuple(sorted({f"{r.ecu_id}={v}" for r in rec.records
                         if isinstance(r, IdentityReport) and r.kind == "calibration_id" and r.quality is Quality.VALID
                         for v in r.values}))
    ref = h.vehicle.pseudonym
    return ConfigurationEpoch(epoch_id=ConfigurationEpoch.make_id(ref, h.profile_hash, h.decoder_version, cals),
                              vehicle_ref=ref, synthetic=h.vehicle.synthetic, profile_id=h.profile_id,
                              profile_hash=h.profile_hash, decoder_version=h.decoder_version, calibrations=cals)


def derive_trip(paths: list[str | Path]) -> DerivationManifest:
    if not paths:
        raise ValueError("select at least one recorded session")
    loaded = []
    for p in paths:
        p = Path(p)
        rec, sha = read_evidence(p)
        units = {"engine.coolant_temperature": "degC", "engine.intake_air_temperature": "degC",
                 "engine.speed_rpm": "rpm", "vehicle.speed_kph": "km/h", "hybrid.ready": "flag",
                 "hv_battery.current": "A", "hv_battery.soc": "%"}
        for r in rec.records:
            if isinstance(r, (Measurement, BatterySweep)):
                pr = r.provenance
                if (pr.session_id, pr.profile_hash, pr.decoder_version) != (
                        rec.header.session_id, rec.header.profile_hash, rec.header.decoder_version):
                    raise ValueError("measurement provenance disagrees with session header")
                if pr.origin_mode != rec.header.source_mode:
                    raise ValueError("measurement origin disagrees with session header")
                if isinstance(r, BatterySweep):
                    continue
                expected_unit = units.get(r.signal_id)
                if r.signal_id.startswith("hv_battery.temperature."):
                    expected_unit = "degC"
                if r.signal_id.startswith("hv_battery.block_voltage."):
                    expected_unit = "V"
                if expected_unit is not None and r.unit != expected_unit:
                    raise ValueError(f"unsupported unit for {r.signal_id}: expected {expected_unit}")
        loaded.append((rec, sha))
    loaded.sort(key=lambda x: (utc_stamp(x[0].header.wall_clock_origin_utc), x[0].header.session_id))
    if len({r.header.session_id for r, _ in loaded}) != len(loaded):
        raise TripMixError("duplicate session identity; a recording cannot occur twice in a trip")
    if len({r.header.vehicle.synthetic for r, _ in loaded}) != 1:
        raise TripMixError("synthetic and vehicle evidence cannot share a trip")

    configs = [configuration_of(r) for r, _ in loaded]
    vehicles = {c.vehicle_ref for c in configs}
    if len(vehicles) > 1:
        raise TripMixError(f"files come from different vehicles: {sorted(vehicles)}")
    if len({c.epoch_id for c in configs}) > 1:
        raise TripMixError("files come from different configuration epochs (profile, decoder or calibration changed); "
                           "derive them as separate trips")
    config = configs[0]

    raw: list[RawRef] = []
    segments: list[Segment] = []
    seg_data: list[tl.SegmentData] = []
    missing: list[MissingInterval] = []
    contexts: list[ContextInterval] = []
    notes: list[str] = []
    prev_end_wall: str | None = None
    trip_start_wall: str | None = None
    completion = "complete"

    for rec, sha in loaded:
        h = rec.header
        raw.append(RawRef(session_id=h.session_id, sha256=sha, integrity=rec.integrity, source_mode=h.source_mode.value,
                          profile_hash=h.profile_hash, decoder_version=h.decoder_version))
        events = [r for r in rec.records if isinstance(r, SessionEvent)]
        segs = tl.split_segments(h.session_id, rec.records)
        if not segs:
            raise ValueError(f"{h.session_id}: no recorded connection epochs")
        # A stopped/disconnected recording can contain known unobserved time
        # after its last epoch. That time belongs in the coverage denominator.
        event_times = [e.monotonic_ns for e in events]
        record_start = _wall(h.wall_clock_origin_utc, min([s.start_ns for s in segs] + event_times))
        record_end = _wall(h.wall_clock_origin_utc, max([s.end_ns for s in segs] + event_times))
        trip_start_wall = trip_start_wall or record_start
        if prev_end_wall is not None:
            if record_start < prev_end_wall:
                raise TripMixError("recordings overlap in wall time; establish a clock mapping before joining them")
            if record_start > prev_end_wall:
                missing.append(MissingInterval(reason="between_sessions", wall_start_utc=prev_end_wall,
                                               wall_end_utc=record_start))
        prev_end_wall = record_start
        for i, sd in enumerate(segs):
            observed = tl.observed_windows(sd)
            seg = Segment(session_id=h.session_id, connection_epoch=sd.epoch, start_ns=sd.start_ns, end_ns=sd.end_ns,
                          wall_start_utc=_wall(h.wall_clock_origin_utc, sd.start_ns),
                          wall_end_utc=_wall(h.wall_clock_origin_utc, sd.end_ns),
                          observed_s=sum((b - a) / 1e9 for a, b in observed))
            if prev_end_wall is not None and seg.wall_start_utc < prev_end_wall:
                raise TripMixError("recordings overlap in wall time; establish a clock mapping before joining them")
            if prev_end_wall is not None and seg.wall_start_utc > prev_end_wall:
                if i == 0:
                    reason, detail = "no_fresh_inputs", "recording began before the first connection epoch"
                else:
                    # What closed the previous epoch decides the reason: a silent vehicle or a lost link.
                    closing = [e for e in events if e.epoch == segs[i - 1].epoch and e.kind in
                               ("vehicle_unresponsive", "disconnected")]
                    silent = bool(closing) and max(closing, key=lambda e: e.monotonic_ns).kind == "vehicle_unresponsive"
                    reason = "vehicle_unresponsive" if silent else "link_down"
                    detail = "link up, vehicle silent" if silent else None
                missing.append(MissingInterval(reason=reason, wall_start_utc=prev_end_wall,
                                               wall_end_utc=seg.wall_start_utc,
                                               session_id=h.session_id, detail=detail))
            prev_end_wall = seg.wall_end_utc
            segments.append(seg)
            seg_data.append(sd)
            cursor = sd.start_ns
            for a, b in [*observed, (sd.end_ns, sd.end_ns)]:
                if a > cursor:
                    missing.append(MissingInterval(reason="no_fresh_inputs", session_id=h.session_id,
                                                   wall_start_utc=_wall(h.wall_clock_origin_utc, cursor),
                                                   wall_end_utc=_wall(h.wall_clock_origin_utc, a)))
                cursor = max(cursor, b)
            seg_ctx = ctx.classify_segment(sd, events)
            contexts += seg_ctx
        if prev_end_wall < record_end:
            closing = [e for e in events if e.epoch == segs[-1].epoch and
                       e.kind in ("vehicle_unresponsive", "disconnected")]
            reason = ("vehicle_unresponsive" if max(closing, key=lambda e: e.monotonic_ns).kind == "vehicle_unresponsive"
                      else "link_down") if closing else "no_fresh_inputs"
            missing.append(MissingInterval(reason=reason, wall_start_utc=prev_end_wall, wall_end_utc=record_end,
                                           session_id=h.session_id, detail="recorded time after the final connection epoch"))
        prev_end_wall = record_end
        if rec.integrity == "unterminated":
            completion = "ended_unterminated"
            notes.append(f"{h.session_id}: file has no footer; the end of the recording is not known")

    if not segments:
        raise ValueError("no measurements in the given files")
    key = json.dumps(sorted((r.session_id, r.sha256) for r in raw))
    trip = Trip(trip_id="trip-" + hashlib.sha256(key.encode()).hexdigest()[:16], vehicle_ref=config.vehicle_ref,
                configuration_epoch_id=config.epoch_id, segments=tuple(segments),
                wall_start_utc=trip_start_wall, wall_end_utc=prev_end_wall,
                missing=tuple(sorted(missing, key=lambda m: m.wall_start_utc)), completion=completion,  # type: ignore[arg-type]
                notes=tuple(notes))
    features = _features(trip, seg_data, contexts, raw)
    synthetic = all(r.source_mode == "simulation" for r in raw) or config.synthetic
    return DerivationManifest(
        software_version=__version__,
        method_versions={"timeline": tl.METHOD_VERSION, "context": ctx.CLASSIFIER_VERSION,
                         "features": FEATURE_METHOD_VERSION},
        raw=tuple(raw), configuration=config, trip=trip, contexts=tuple(contexts), features=tuple(features),
        source_kind="synthetic" if synthetic else "vehicle",
    )


# -- features ---------------------------------------------------------------------------

def _span_s(trip: Trip) -> float:
    return max(0.0, _seconds_between(trip.wall_start_utc, trip.wall_end_utc))


def _gap_exclusions(trip: Trip) -> list[Exclusion]:
    by: dict[str, float] = {}
    for m in trip.missing:
        by[m.reason] = by.get(m.reason, 0.0) + _seconds_between(m.wall_start_utc, m.wall_end_utc)
    return [Exclusion(reason=k, seconds=round(v, 6)) for k, v in sorted(by.items())]


def _feature(fid: str, method: str, unit: str, value: float | None, why: str | None, scope_s: float, eligible_s: float,
             inputs: list[InputRef], samples: int, exclusions: list[Exclusion], uncertainty: str,
             alignment: str | None = None, scope: str = "trip", events: int | None = None) -> FeatureResult:
    if eligible_s > scope_s + 1e-6:
        raise ValueError("analysis double-counted eligible time")
    return FeatureResult(
        feature_id=fid, method=method, method_version=FEATURE_METHOD_VERSION, unit=unit,
        value=None if value is None else round(value, 6), absence_reason=why if value is None else None, scope=scope,
        inputs=tuple(inputs), scope_s=round(scope_s, 6), eligible_s=round(eligible_s, 6),
        coverage=0.0 if scope_s == 0 else min(1.0, round(eligible_s, 6) / round(scope_s, 6)),
        events=events, samples=samples, interpolation="hold_until_deadline", alignment=alignment,
        uncertainty=uncertainty, exclusions=tuple(exclusions))


def _features(trip: Trip, segs: list[tl.SegmentData], contexts: list[ContextInterval],
              raw: list[RawRef]) -> list[FeatureResult]:
    sha = {r.session_id: r.sha256 for r in raw}
    span = _span_s(trip)
    gaps = _gap_exclusions(trip)
    out: list[FeatureResult] = []

    def refs(*signals: str) -> list[InputRef]:
        resolved = set()
        for sig in signals:
            if sig in ("all", "all signals"):
                resolved.update(k for sd in segs for k in sd.samples)
            elif sig == "hv_battery.block_voltage":
                resolved.update(k for sd in segs for k in sd.samples if k.startswith(sig + "."))
            else:
                resolved.add(sig)
        return [InputRef(session_id=s, sha256=sha[s], signal_id=sig) for s in sha for sig in sorted(resolved or signals)]

    def unobserved(eligible: float) -> list[Exclusion]:
        gap_s = sum(e.seconds for e in gaps)
        rest = max(0.0, span - gap_s - eligible)
        return gaps + ([Exclusion(reason="input_invalid_or_not_fresh", seconds=round(rest, 6))] if rest > 1e-6 else [])

    out.append(_feature("trip.observed_time", "sum of segment durations", "s", trip.observed_s, None, span,
                        trip.observed_s, refs("all"), 0, gaps, "exact on each segment clock; gaps are not observed"))

    for sig in MEAN_SIGNALS:
        st, n = tl.Stats(), 0
        for sd in segs:
            st.add(tl.held(sd.samples.get(sig, []), sd))
            n += sum(1 for m in sd.samples.get(sig, []) if m.quality is Quality.VALID)
        unit = next((m.unit for sd in segs for m in sd.samples.get(sig, [])), "")
        out.append(_feature(f"mean:{sig}", "duration-weighted mean over eligible time", unit, st.mean,
                            None if st.mean is not None else "no valid fresh samples", span, st.eligible_s,
                            refs(sig), n, unobserved(st.eligible_s),
                            "sample-and-hold to the freshness deadline; quantization of the decoded value applies"))

    # Charge throughput: observed only, charge and discharge kept apart (M04).
    st, n = tl.Stats(), 0
    for sd in segs:
        st.add(tl.held(sd.samples.get(CURRENT, []), sd))
        n += sum(1 for m in sd.samples.get(CURRENT, []) if m.quality is Quality.VALID)
    why = None if st.eligible_s > 0 else "no valid fresh current samples"
    unc = "estimated throughput over eligible held intervals only; total-trip throughput and capacity are unknown"
    out.append(_feature("battery.discharge_throughput", "integral of positive current over observed time", "Ah",
                        st.positive_integral / 3600 if why is None else None, why, span, st.eligible_s, refs(CURRENT),
                        n, unobserved(st.eligible_s), unc))
    out.append(_feature("battery.charge_throughput", "integral of negative current over observed time", "Ah",
                        -st.negative_integral / 3600 if why is None else None, why, span, st.eligible_s, refs(CURRENT),
                        n, unobserved(st.eligible_s), unc))

    # Energy: current joined with pack voltage from complete sweeps, same epoch, no future samples.
    e_out = e_in = elig = 0.0
    for sd in segs:
        power = tl.intersect(tl.held(sd.samples.get(CURRENT, []), sd), tl.pack_voltage(sd), lambda i, v: i * v)
        for p in power:
            elig += p.seconds
            if p.value >= 0:
                e_out += p.value * p.seconds
            else:
                e_in -= p.value * p.seconds
    why = None if elig > 0 else "no time with both valid current and a complete fresh sweep"
    for fid, val in (("battery.energy_out", e_out), ("battery.energy_in", e_in)):
        out.append(_feature(fid, "integral of current × pack voltage over jointly observed time", "Wh",
                            val / 3600 if why is None else None, why, span, elig,
                            refs(CURRENT, "hv_battery.block_voltage"), 0, unobserved(elig),
                            "eligible held intervals only; requires atomic synthetic sweeps; actual-vehicle snapshot "
                            "semantics remain unqualified; not a capacity measurement", alignment=tl.ALIGNMENT_RULE))

    # Time in each context state (the timeline's summary), and one combined state.
    by: dict[tuple[str, str], float] = {}
    for c in contexts:
        by[(c.dimension, c.state)] = by.get((c.dimension, c.state), 0.0) + c.duration_s
    for (dim, state), secs in sorted(by.items()):
        classified = sum(v for (d, s), v in by.items() if d == dim and s != "unknown")
        eligible = trip.observed_s if state == "unknown" else classified
        out.append(_feature(f"context.time:{dim}:{state}", f"time classified {state} by {ctx.CLASSIFIER_VERSION}", "s",
                            secs, None, span, eligible, refs(next(c.inputs[0] for c in contexts if c.dimension == dim)),
                            0, unobserved(eligible), "state occurrence is the value; coverage is time with usable context"))
    ev_secs, episodes, ev_eligible = 0.0, 0, 0.0
    for sd in segs:
        w = ctx.overlap(contexts, sd.session_id, sd.epoch, motion="moving", engine_rotation="stopped",
                        ecu_response="ecus_answering")
        ev_secs += sum((b - a) / 1e9 for a, b in w)
        episodes += len(_merge(w))
        ev_eligible += sum(p.seconds for p in tl.intersect(
            tl.held(sd.samples.get("engine.speed_rpm", []), sd),
            tl.held(sd.samples.get("vehicle.speed_kph", []), sd), lambda rpm, speed: rpm))
    out.append(_feature("context.engine_stopped_while_moving", "overlap of motion=moving, engine_rotation=stopped and "
                        "ecu_response=ecus_answering", "s", ev_secs if ev_eligible else None,
                        "no simultaneous motion and rotation observation", span, ev_eligible,
                        refs("vehicle.speed_kph", "engine.speed_rpm"), 0, [],
                        "rotation and speed do not prove propulsion or combustion state", events=episodes,
                        alignment=tl.ALIGNMENT_RULE))
    stopped_ready = 0.0
    ready_eligible = 0.0
    for sd in segs:
        stopped_ready += sum((b - a) / 1e9 for a, b in ctx.overlap(
            contexts, sd.session_id, sd.epoch, engine_rotation="stopped", vehicle_power="ready"))
        ready_eligible += sum(p.seconds for p in tl.intersect(
            tl.held(sd.samples.get("engine.speed_rpm", []), sd),
            tl.held(sd.samples.get("hybrid.ready", []), sd), lambda rpm, ready: ready))
    out.append(_feature("context.engine_stopped_ready", "overlap of stopped rotation and explicit READY", "s",
                        stopped_ready if ready_eligible else None, "no simultaneous RPM and READY observation",
                        span, ready_eligible, refs("engine.speed_rpm", "hybrid.ready"), 0,
                        unobserved(ready_eligible), "READY observation required; no inference from ECU responsiveness",
                        alignment=tl.ALIGNMENT_RULE))
    out.append(_cold_start(trip, segs, refs, span))
    return out


def _merge(w: list[tuple[int, int]], gap_ns: int = 0) -> list[tuple[int, int]]:
    out: list[tuple[int, int]] = []
    for a, b in sorted(w):
        if out and a - out[-1][1] <= gap_ns:
            out[-1] = (out[-1][0], max(out[-1][1], b))
        else:
            out.append((a, b))
    return out


def _cold_start(trip: Trip, segs: list[tl.SegmentData], refs, span: float) -> FeatureResult:
    """A cold start needs more than one low reading: the first coolant value of the
    trip is low, close to intake air (soaked), observed near the start, and the
    coolant then rises. Otherwise the answer is 'not shown', or unknown."""
    sigs = ("engine.coolant_temperature", "engine.intake_air_temperature")
    first = segs[0]
    cool = tl.held(first.samples.get(sigs[0], []), first)
    air = tl.held(first.samples.get(sigs[1], []), first)
    basis = "first coolant < 40 °C within 30 s of trip start, within 10 °C of intake air, then rising by ≥ 10 °C " \
            "(illustrative thresholds)"
    if not cool or not air:
        return _feature("trip.cold_start", basis, "flag", None, "coolant or intake air not observed at the start",
                        span, 0.0, refs(*sigs), 0, [], "classification, not a measurement")
    c0 = cool[0]
    joint = tl.intersect(cool, air, lambda c, a: c - a)
    if not joint or (joint[0].t0 - first.start_ns) / 1e9 > 30:
        return _feature("trip.cold_start", basis, "flag", None, "no simultaneous coolant and intake air near start",
                        span, 0, refs(*sigs), 0, [], "classification, not a measurement")
    first_joint = joint[0]
    c0 = next(p for p in cool if p.t0 <= first_joint.t0 < p.t1)
    a0 = next(p.value for p in air if p.t0 <= first_joint.t0 < p.t1)
    near_start = (c0.t0 - first.start_ns) / 1e9 <= 30
    rising = max(p.value for p in cool) - c0.value >= 10
    if not near_start:
        return _feature("trip.cold_start", basis, "flag", None, "the first coolant value came too late to judge",
                        span, 0.0, refs(*sigs), len(cool), [], "classification, not a measurement")
    flag = 1.0 if (c0.value < 40 and abs(c0.value - a0) <= 10 and rising) else 0.0
    return _feature("trip.cold_start", basis, "flag", flag, None, span, sum(p.seconds for p in cool), refs(*sigs),
                    len(cool), [], "classification, not a measurement")


def write_sidecar(manifest: DerivationManifest, out_dir: str | Path) -> Path:
    """Write the derived sidecar next to (never into) the raw files."""
    out = Path(out_dir) / f"{manifest.trip.trip_id}.{manifest.digest()[:16]}.derived.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    data = manifest.model_dump_json(indent=1)
    try:
        with out.open("x", encoding="utf-8") as f:
            f.write(data)
    except FileExistsError:
        if out.read_text(encoding="utf-8") != data:
            raise ValueError("existing derivation differs; refusing to overwrite evidence") from None
    return out
