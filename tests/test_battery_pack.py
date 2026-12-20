"""AR07 controls using explicit synthetic recordings and hand-calculated results."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from toyotascan.contracts import BatterySweep, Measurement, Quality, SessionEvent, SourceMode
from toyotascan.contracts.measurement import Provenance, Timestamps
from toyotascan.evidence.battery import compare_battery, investigate_battery
from toyotascan.evidence.battery_records import BatteryScope
from toyotascan.recording.session_file import SessionWriter, read_session
from toyotascan.session.simulation import SimulationSession
from toyotascan.simulator import get_scenario

from .test_evidence import PROFILE, record

NS = 1_000_000_000


def header(sid="battery-control"):
    return SimulationSession(PROFILE, get_scenario("normal"), session_id=sid).header()


def provenance(h, epoch=1):
    return Provenance(session_id=h.session_id, source_mode="simulation", origin_mode="simulation", epoch=epoch,
                      profile_id=h.profile_id, profile_hash=h.profile_hash, decoder_version=h.decoder_version)


def stamps(t):
    return Timestamps(request_started_monotonic_ns=round(t * NS), response_completed_monotonic_ns=round(t * NS),
                      received_utc="2026-11-30T00:00:00Z", quality="synthetic_virtual_clock")


def sample(h, t, signal, value, *, deadline=1000, epoch=1, quality=Quality.VALID, sweep=None, seq=None):
    unit = "V" if signal.startswith("hv_battery.block_voltage.") else (
        "A" if signal == "hv_battery.current" else "%" if signal == "hv_battery.soc" else "degC")
    return Measurement(signal_id=signal, value=value, unit=unit, kind="synthetic", quality=quality,
                       quality_reasons=() if quality is Quality.VALID else ("control missing",),
                       evidence="synthetic", ecu_id="battery", query_id="control", exchange_seq=seq,
                       sweep_id=sweep, freshness_deadline_ms=deadline, timestamps=stamps(t), provenance=provenance(h, epoch))


def sweep(h, t, residual_mv=0, *, deadline=1000, epoch=1):
    sid = f"sweep-{epoch}-{t}"
    seq = round(t * 1000)
    sw = BatterySweep(sweep_id=sid, exchange_seq=seq, expected_blocks=17, declared_blocks=17,
                      received_blocks=17, complete=True, span_ms=0, source_atomicity="synthetic_scenario",
                      quality="valid", timestamps=stamps(t), provenance=provenance(h, epoch))
    return [sw, *(sample(h, t, f"hv_battery.block_voltage.{b:02d}", 16 + (residual_mv / 1000 if b == 9 else 0),
                        deadline=deadline, epoch=epoch, sweep=sid, seq=seq) for b in range(1, 18))]


def context(h, t, *, current=5, soc=55, temperature=32, intake=20, deadline=1000, epoch=1):
    values = {"hv_battery.current": current, "hv_battery.soc": soc, "hv_battery.intake_temperature": intake,
              **{f"hv_battery.temperature.TB{i}": temperature for i in range(1, 5)}}
    return [sample(h, t, s, v, deadline=deadline, epoch=epoch) for s, v in values.items() if v is not None]


def event(kind, t, epoch=1):
    return SessionEvent(kind=kind, epoch=epoch, monotonic_ns=round(t * NS), wall_utc="2026-11-30T00:00:00Z")


def write_control(path, h, records, end, *, start=0, stop=True):
    with SessionWriter(path, h) as writer:
        writer.write(event("connected", start))
        for r in records:
            writer.write(r)
        if stop:
            writer.write(event("session_stopped", end))
    return path


def analyze(path, end, start=0, *, epoch=1, **kwargs):
    h = read_session(path).header
    return investigate_battery(path, BatteryScope(session_id=h.session_id, connection_epoch=epoch,
                                                 start_ns=round(start * NS), end_ns=round(end * NS)), **kwargs)


def residual(result, block=9, direction="discharge"):
    return [r for r in result.residuals if r.block == block and r.direction == direction]


def test_adaptive_burst_does_not_reweight_time_and_display_limit_does_not_reweight_data(tmp_path):
    h = header()
    reports = []
    for name, times in (("sparse", [0, 9]), ("dense", [0, *[9 + i / 100 for i in range(100)]])):
        rows = context(h, 0, deadline=10_000)
        for t in times:
            rows += sweep(h, t, 0 if t < 9 else 100, deadline=10_000)
        path = write_control(tmp_path / f"{name}.jsonl", h, rows, 10)
        reports.append(analyze(path, 10, max_intervals=1))
    for result in reports:
        assert residual(result)[0].mean_mv == pytest.approx(10)
        assert result.voltage_coverage.eligible_s == 10
        assert result.display_truncated and len(result.intervals) == 1
        assert result.strata[0].residual_mean_mv[8] == pytest.approx(10)
        assert result.health_claim_allowed is False


def test_duration_weighted_signed_slope_and_fit_error(tmp_path):
    h = header()
    rows = []
    for t, current in ((0, 10), (20, 30), (40, -10), (60, -30)):
        rows += sweep(h, t, 3 - 2 * current, deadline=20_000)
        rows += context(h, t, current=current, deadline=20_000)
    result = analyze(write_control(tmp_path / "slope.jsonl", h, rows, 80), 80)
    slopes = [s for s in result.slopes if s.block == 9]
    assert {s.direction for s in slopes} == {"charge", "discharge"}
    for s in slopes:
        assert s.coverage.eligible_s == 40
        assert s.coverage.fraction == .5
        assert s.slope_mv_per_a == pytest.approx(-2)
        assert s.fit_rmse_mv == pytest.approx(0, abs=1e-10)
        assert "not internal resistance" in s.interpretation


@pytest.mark.parametrize("currents,durations,reason", [
    ([5, 30], [4, 4], "Fewer than 10"),
    ([10, 20], [10, 10], "range"),
    ([10, 30], [20, .001], "variance"),
])
def test_slope_abstains_for_short_constant_or_negligible_variation(tmp_path, currents, durations, reason):
    h = header()
    rows, time = [], 0
    for current, duration in zip(currents, durations):
        rows += sweep(h, time, current, deadline=100_000)
        rows += context(h, time, current=current, deadline=100_000)
        time += duration
    result = analyze(write_control(tmp_path / "short.jsonl", h, rows, time), time)
    r = next(s for s in result.slopes if s.block == 9 and s.direction == "discharge")
    assert r.slope_mv_per_a is None and r.fit_rmse_mv is None
    assert reason in r.absence_reason


def test_thermal_spread_and_intake_delta_have_separate_fresh_coverage(tmp_path):
    h = header()
    rows = [sample(h, 0, f"hv_battery.temperature.TB{i}", 28 + 2 * i, deadline=10_000) for i in range(1, 5)]
    rows += [sample(h, 0, "hv_battery.intake_temperature", 20, deadline=2000)]
    result = analyze(write_control(tmp_path / "thermal.jsonl", h, rows, 10), 10)
    spread, delta = result.thermal
    assert (spread.mean, spread.coverage.eligible_s, spread.coverage.fraction) == (6, 10, 1)
    assert (delta.mean, delta.coverage.eligible_s, delta.coverage.fraction) == (13, 2, .2)
    assert result.voltage_coverage.eligible_s == 0
    assert all(s.slope_mv_per_a is None and s.absence_reason for s in result.slopes)


def test_stale_context_is_not_backfilled_and_context_changes_split_a_held_sweep(tmp_path):
    h = header()
    rows = sweep(h, 0, 40, deadline=10_000)
    rows += context(h, 2, current=5, deadline=1000)
    rows += context(h, 5, current=-5, deadline=1000)
    result = analyze(write_control(tmp_path / "context.jsonl", h, rows, 10), 10)
    assert result.voltage_coverage.fraction == 1
    assert residual(result)[0].coverage.eligible_s == 1
    assert residual(result, direction="charge")[0].coverage.eligible_s == 1
    assert sum(s.eligible_s for s in result.strata) == 2
    assert {s.direction for s in result.strata} == {"charge", "discharge"}


def test_scope_freshness_invalid_sweep_and_orphan_observation_keep_gaps(tmp_path):
    h = header()
    rows = sweep(h, 0, 10, deadline=2000) + sweep(h, 3, 20, deadline=2000)
    bad = sweep(h, 4, 30)
    rows += bad[:2]  # claims complete, but only one recorded position
    rows += [sample(h, 1, "hv_battery.block_voltage.09", None, quality=Quality.MISSING)]
    result = analyze(write_control(tmp_path / "gaps.jsonl", h, rows, 7), 7, start=.5)
    assert [(i.start_ns / NS, i.end_ns / NS) for i in result.intervals] == [(.5, 1), (3, 4)]
    assert result.voltage_coverage.eligible_s == 1.5
    assert result.voltage_coverage.scope_s == 6.5
    assert result.excluded_sweeps == {"missing_or_duplicate_positions": 1}


@pytest.mark.parametrize("change,reason", [
    ("duplicate_position", "missing_or_duplicate_positions"),
    ("wrong_position", "missing_or_duplicate_positions"),
    ("missing_position", "missing_or_duplicate_positions"),
    ("atomicity", "unqualified_atomicity"),
    ("timestamp", "inconsistent_atomic_sweep"),
    ("exchange", "inconsistent_atomic_sweep"),
    ("span", "inconsistent_span"),
    ("long_span", "incoherent_span"),
    ("duplicate_sweep", "duplicate_sweep_identity"),
])
def test_malformed_sweeps_abstain(tmp_path, change, reason):
    h = header()
    rows = sweep(h, 1, 10)
    if change == "duplicate_position":
        rows[-1] = rows[-2]
    elif change == "wrong_position":
        rows[-1] = rows[-1].model_copy(update={"signal_id": "hv_battery.block_voltage.18"})
    elif change == "missing_position":
        rows.pop()
    elif change == "atomicity":
        rows[0] = rows[0].model_copy(update={"source_atomicity": "single_response"})
    elif change == "timestamp":
        rows[-1] = rows[-1].model_copy(update={"timestamps": stamps(.9)})
    elif change == "exchange":
        rows[-1] = rows[-1].model_copy(update={"exchange_seq": 999})
    elif change == "span":
        rows[0] = rows[0].model_copy(update={"span_ms": 1})
    elif change == "long_span":
        rows[0] = rows[0].model_copy(update={"span_ms": 300})
    elif change == "duplicate_sweep":
        rows.append(rows[0])
    result = analyze(write_control(tmp_path / "bad.jsonl", h, rows, 3), 3)
    assert result.voltage_coverage.eligible_s == 0 and result.sweeps_used == 0
    assert result.excluded_sweeps[reason] >= 1


@pytest.mark.parametrize("change,reason", [("session", "provenance"), ("profile", "provenance"),
                                         ("unit", "unit"), ("source", "synthetic"), ("soc", "percent")])
def test_incompatible_source_rejected(tmp_path, change, reason):
    h = header()
    rows = sweep(h, 0) + context(h, 0)
    if change in {"session", "profile"}:
        field = "session_id" if change == "session" else "profile_id"
        rows[1] = rows[1].model_copy(update={"provenance": rows[1].provenance.model_copy(update={field: "foreign"})})
    elif change == "unit":
        rows[1] = rows[1].model_copy(update={"unit": "mV"})
    elif change == "source":
        h = h.model_copy(update={"source_mode": SourceMode.HOST_POLLING})
    elif change == "soc":
        rows = [r.model_copy(update={"value": 101}) if isinstance(r, Measurement) and r.signal_id == "hv_battery.soc" else r for r in rows]
    path = write_control(tmp_path / "incompatible.jsonl", h, rows, 2)
    with pytest.raises(ValueError, match=reason):
        analyze(path, 2)


def test_epoch_boundaries_and_late_sweeps_cannot_join(tmp_path):
    h = header()
    rows = sweep(h, 0, 10, deadline=10_000) + [event("disconnected", 1), event("connected", 3, epoch=2)]
    rows += sweep(h, 3, 20, deadline=10_000, epoch=2) + [event("session_stopped", 5, epoch=2)]
    path = write_control(tmp_path / "epochs.jsonl", h, rows, 5, stop=False)
    with pytest.raises(ValueError, match="one recorded connection epoch"):
        analyze(path, 4)
    result = analyze(path, 5, start=3, epoch=2)
    assert [(i.start_ns / NS, i.end_ns / NS) for i in result.intervals] == [(3, 5)]
    rows.append(sweep(h, 2)[0])
    late = write_control(tmp_path / "late.jsonl", h, rows, 5, stop=False)
    with pytest.raises(ValueError, match="observation recorded after"):
        analyze(late, 1)


def test_break_inside_deadline_and_closing_prefix_never_revive_a_hold(tmp_path):
    h = header()
    rows = sweep(h, 0, 10, deadline=10_000) + [event("disconnected", 1), event("bookmark", 4)]
    path = write_control(tmp_path / "break.jsonl", h, rows, 4, stop=False)
    result = analyze(path, 1)
    assert result.voltage_coverage.eligible_s == 1 and result.intervals[-1].end_ns == NS
    with pytest.raises(ValueError, match="one recorded connection epoch"):
        analyze(path, 4, start=2)
    prefix = tmp_path / "closing-prefix.jsonl"
    with SessionWriter(prefix, h) as writer:
        for r in [event("disconnected", 1), event("connected", 3), *sweep(h, 3), event("session_stopped", 5)]:
            writer.write(r)
    with pytest.raises(ValueError, match="observation recorded after"):
        analyze(prefix, 5, start=3)


def test_same_time_orphan_block_makes_atomic_sweep_ambiguous(tmp_path):
    h = header()
    rows = sweep(h, 0) + [sample(h, 0, "hv_battery.block_voltage.09", 17)]
    result = analyze(write_control(tmp_path / "orphan.jsonl", h, rows, 1), 1)
    assert result.excluded_sweeps == {"ambiguous_same_time_block": 1}
    assert result.voltage_coverage.eligible_s == 0


def test_request_cannot_start_before_its_epoch(tmp_path):
    h = header()
    rows = sweep(h, 1.1)
    stamps_crossing = rows[0].timestamps.model_copy(update={"request_started_monotonic_ns": 900_000_000})
    rows = [r.model_copy(update={"timestamps": stamps_crossing, **({"span_ms": 200} if isinstance(r, BatterySweep) else {})}) for r in rows]
    path = write_control(tmp_path / "crossing.jsonl", h, rows, 2, start=1)
    with pytest.raises(ValueError, match="request crosses"):
        analyze(path, 2, start=1)


@pytest.mark.parametrize("invalid", [float("nan"), float("inf"), float("-inf")])
def test_nonfinite_inputs_rejected_even_with_a_valid_recording_hash(tmp_path, invalid):
    h = header()
    path = write_control(tmp_path / "nonfinite.jsonl", h, sweep(h, 0), 1)
    objects = [json.loads(line) for line in path.read_bytes().splitlines()]
    next(o for o in objects if o.get("record") == "measurement")["value"] = invalid
    prefix = b"".join((json.dumps(o) + "\n").encode() for o in objects[:-1])
    objects[-1]["sha256"] = hashlib.sha256(prefix).hexdigest()
    path.write_bytes(prefix + (json.dumps(objects[-1]) + "\n").encode())
    assert read_session(path).integrity == "verified"
    with pytest.raises(ValueError, match="nonfinite"):
        analyze(path, 1)


def test_comparison_abstains_when_shared_support_is_too_short(tmp_path):
    reports = []
    for i in range(2):
        h = header(f"short-comparison-{i}")
        rows = sweep(h, 0, 10 + 20 * i, deadline=3000) + context(h, 0, deadline=3000)
        reports.append(analyze(write_control(tmp_path / f"short-{i}.jsonl", h, rows, 40), 40))
    result = compare_battery(*reports)
    assert result.common_support_s == 3 and result.comparison_fraction == .075
    assert result.status == "insufficient_support" and result.differences == () and len(result.reasons) == 2


def test_exact_snapshot_hash_and_corruption_and_expected_hash(tmp_path, monkeypatch):
    h = header()
    path = write_control(tmp_path / "hash.jsonl", h, sweep(h, 0) + context(h, 0), 1)
    data = path.read_bytes()
    original = Path.read_bytes
    calls = []

    def changing_read(p):
        calls.append(p)
        value = original(p)
        if p == path:
            p.write_bytes(b"changed after read\n")
        return value

    scope = BatteryScope(session_id=h.session_id, connection_epoch=1, start_ns=0, end_ns=NS)
    monkeypatch.setattr(Path, "read_bytes", changing_read)
    result = investigate_battery(path, scope)
    assert calls == [path] and result.source.sha256 == hashlib.sha256(data).hexdigest()
    monkeypatch.setattr(Path, "read_bytes", original)
    path.write_bytes(data)
    with pytest.raises(ValueError, match="raw recording changed"):
        investigate_battery(path, scope, "0" * 64)
    path.write_bytes(data.replace(b'"value":16.0', b'"value":17.0', 1))
    with pytest.raises(ValueError, match="hash_mismatch"):
        investigate_battery(path, scope)


def test_comparison_conditions_coverage_and_incompatible_sources(tmp_path):
    reports = []
    for i, (soc, temperature, residual_mv) in enumerate(((55, 32, 10), (55, 32, 40), (75, 32, 40), (55, 42, 40))):
        h = header(f"compare-{i}")
        rows = sweep(h, 0, residual_mv, deadline=10_000) + context(h, 0, soc=soc, temperature=temperature, deadline=10_000)
        reports.append(analyze(write_control(tmp_path / f"comparison-{i}.jsonl", h, rows, 10), 10))
    result = compare_battery(reports[0], reports[1])
    assert result.status == "comparable" and result.common_support_s == 10
    assert result.comparison_fraction == result.symptom_fraction == 1
    assert next(d for d in result.differences if d.block == 9).difference_mv == pytest.approx(30)
    for other in reports[2:]:
        result = compare_battery(reports[0], other)
        assert result.status == "insufficient_support" and result.differences == () and result.reasons
    with pytest.raises(ValueError, match="overlap"):
        compare_battery(reports[0], reports[0])


def test_simulator_recordings_work_and_preserve_raw(tmp_path):
    path = record(tmp_path, "normal", duration=60)
    before = path.read_bytes()
    result = analyze(path, 60)
    assert result.sweeps_used > 20 and result.voltage_coverage.fraction > .8
    assert all(t.coverage.fraction > .8 for t in result.thermal)
    assert result.source.sha256 == hashlib.sha256(before).hexdigest() and path.read_bytes() == before


@pytest.mark.parametrize("limit", [True, 0, -1, 1.5, 20_001, float("inf")])
def test_display_bound_is_validated_before_read(tmp_path, limit):
    scope = BatteryScope(session_id="none", connection_epoch=1, start_ns=0, end_ns=NS)
    with pytest.raises(ValueError, match="max_intervals"):
        investigate_battery(tmp_path / "absent.jsonl", scope, max_intervals=limit)
