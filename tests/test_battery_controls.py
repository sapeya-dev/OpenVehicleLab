"""Independent AR07 controls with exact synthetic time/value oracles.

These fixtures are authored directly as recording contracts. They do not use
the battery engine, its private helpers, or its simulator scenarios to compute
expected values. All mutations affect newly created synthetic test recordings.
"""
from __future__ import annotations

import hashlib
import math
from pathlib import Path

import pytest
from pydantic import ValidationError

from toyotascan.contracts import (
    BatterySweep, Evidence, IdentityReport, Measurement, MeasurementKind,
    Quality, SessionEvent, SourceMode, TimestampQuality, load_profile,
)
from toyotascan.contracts.measurement import Provenance, Timestamps
from toyotascan.evidence.battery import compare_battery, investigate_battery
from toyotascan.evidence.battery_records import (
    BatteryCaseEvidence, BatteryCoverage, BatteryInvestigation, BatteryScope,
    BatteryStratum, battery_digest,
)
from toyotascan.evidence.battery_store import BatteryStore, make_battery_case, validate_battery_case
from toyotascan.evidence.cases import CaseStore, WindowSpec, make_case
from toyotascan.evidence.records import ConfigurationEpoch, RawRef
from toyotascan.evidence.trip import derive_trip
from toyotascan.recording.session_file import (
    AdapterInfo, PrivacyInfo, SessionHeader, SessionWriter, SimulatorInfo, VehicleInfo,
)

from .conftest import SIM_PROFILE

NS = 1_000_000_000
PROFILE = load_profile(SIM_PROFILE)
CURRENT = "hv_battery.current"
SOC = "hv_battery.soc"
INTAKE = "hv_battery.intake_temperature"
TB = tuple(f"hv_battery.temperature.TB{i}" for i in range(1, 5))
BLOCKS = tuple(f"hv_battery.block_voltage.{i:02d}" for i in range(1, 18))
WALL = "2026-11-01T00:00:00Z"


class Recording:
    """Build raw evidence with explicit values, deadlines and epoch boundaries."""

    def __init__(self, sid="control"):
        self.sid = sid
        self.header = SessionHeader(
            session_id=sid, source_mode=SourceMode.SIMULATION, created_utc=WALL,
            wall_clock_origin_utc=WALL, profile_id=PROFILE.profile_id,
            profile_version=PROFILE.profile_version, profile_hash=PROFILE.profile_hash,
            decoder_version="independent-control-1", adapter=AdapterInfo(kind="synthetic-control"),
            simulator=SimulatorInfo(scenario="analytic-control", seed=0, version="1"),
            vehicle=VehicleInfo(pseudonym="synthetic-control", synthetic=True),
            privacy=PrivacyInfo(contains_vin=False),
        )
        self.records = []
        self.next_seq = 0
        self.event("connected", 0)

    def provenance(self, epoch=1):
        return Provenance(
            session_id=self.sid, source_mode=SourceMode.SIMULATION, origin_mode=SourceMode.SIMULATION,
            epoch=epoch, profile_id=self.header.profile_id, profile_hash=self.header.profile_hash,
            decoder_version=self.header.decoder_version,
        )

    @staticmethod
    def timestamps(t_ns, start_ns=None):
        return Timestamps(
            request_started_monotonic_ns=t_ns if start_ns is None else start_ns,
            response_completed_monotonic_ns=t_ns, received_utc=WALL,
            quality=TimestampQuality.SYNTHETIC_VIRTUAL_CLOCK,
        )

    def event(self, kind, t_ns, epoch=1):
        self.records.append(SessionEvent(kind=kind, epoch=epoch, monotonic_ns=t_ns, wall_utc=WALL))

    def sample(self, signal, value, t_ns=0, *, deadline_ms=100_000, epoch=1,
               unit=None, quality=Quality.VALID, sweep_id=None, exchange_seq=None,
               timestamps=None):
        unit = unit or ("V" if signal in BLOCKS else "A" if signal == CURRENT else "%" if signal == SOC else "degC")
        record = Measurement(
            signal_id=signal, value=value, unit=unit, kind=MeasurementKind.SYNTHETIC,
            quality=quality, quality_reasons=() if quality is Quality.VALID else ("control absence",),
            evidence=Evidence.SYNTHETIC, ecu_id="SIM-HV",
            query_id="hv_battery.blocks" if sweep_id else "control-context",
            exchange_seq=exchange_seq, sweep_id=sweep_id, freshness_deadline_ms=deadline_ms,
            timestamps=timestamps or self.timestamps(t_ns), provenance=self.provenance(epoch),
        )
        self.records.append(record)
        return record

    def sweep(self, t_ns, residual_mv=0.0, *, block=9, deadline_ms=100_000, epoch=1,
              start_ns=None):
        seq = self.next_seq
        self.next_seq += 1
        sweep_id = f"sweep-{epoch}-{seq}"
        times = self.timestamps(t_ns, start_ns)
        for position, signal in enumerate(BLOCKS, 1):
            self.sample(signal, 14.0 + (residual_mv / 1000 if position == block else 0), t_ns,
                        deadline_ms=deadline_ms, epoch=epoch, sweep_id=sweep_id,
                        exchange_seq=seq, timestamps=times)
        descriptor = BatterySweep(
            sweep_id=sweep_id, exchange_seq=seq, expected_blocks=17, declared_blocks=17,
            received_blocks=17, complete=True, span_ms=(t_ns - times.request_started_monotonic_ns) / 1e6,
            source_atomicity="synthetic_scenario", quality=Quality.VALID,
            timestamps=times, provenance=self.provenance(epoch),
        )
        self.records.append(descriptor)
        return descriptor

    def context(self, *, t_ns=0, current=5.0, soc=65.0, temperatures=(30.0, 32.0, 34.0, 36.0),
                intake=25.0, deadline_ms=100_000, epoch=1):
        for signal, value in ((CURRENT, current), (SOC, soc), *zip(TB, temperatures), (INTAKE, intake)):
            if value is not None:
                self.sample(signal, value, t_ns, deadline_ms=deadline_ms, epoch=epoch)

    def write(self, directory, end_ns, *, epoch=1, filename=None):
        self.event("session_stopped", end_ns, epoch)
        path = directory / (filename or f"{self.sid}.jsonl")
        with SessionWriter(path, self.header) as writer:
            for record in self.records:
                writer.write(record)
        return path


def scope(sid="control", end_ns=10 * NS, *, start_ns=0, epoch=1):
    return BatteryScope(session_id=sid, connection_epoch=epoch, start_ns=start_ns, end_ns=end_ns)


def residual(report, *, block=9, direction="discharge"):
    return [r for r in report.residuals if r.block == block and r.direction == direction and r.coverage.eligible_s]


def thermal(report, metric):
    return next(row for row in report.thermal if row.metric == metric)


def mutate_first(recording, cls, change, *, predicate=lambda r: True):
    index = next(i for i, row in enumerate(recording.records) if isinstance(row, cls) and predicate(row))
    recording.records[index] = change(recording.records[index])


def test_residual_duration_oracle_is_invariant_to_dense_incident_sampling(tmp_path):
    reports = []
    for name, incident_times in (("sparse", [0]), ("dense", [i * NS // 100 for i in range(100)])):
        raw = Recording(name)
        raw.context()
        for t_ns in incident_times:
            raw.sweep(t_ns, 100)
        raw.sweep(NS, 0)
        path = raw.write(tmp_path, 10 * NS)
        before = path.read_bytes()
        report = investigate_battery(path, scope(name))
        row, = residual(report)
        # 100 mV for 1 s, 0 mV for 9 s: 10 mV, regardless of row count.
        assert (row.mean_mv, row.min_mv, row.max_mv) == pytest.approx((10, 0, 100))
        assert row.coverage == BatteryCoverage(scope_s=10, eligible_s=10, fraction=1)
        assert report.source.sha256 == hashlib.sha256(before).hexdigest()
        assert path.read_bytes() == before
        reports.append(report)
    assert reports[0].residuals == reports[1].residuals


@pytest.mark.parametrize("current_sign", [1, -1])
def test_duration_weighted_regression_and_fit_error_have_analytic_oracle(tmp_path, current_sign):
    for name, middle_times in (("sparse-fit", [10 * NS]), ("dense-fit", [i * NS for i in range(10, 90)])):
        raw = Recording(name)
        raw.context(current=10 * current_sign)
        raw.sweep(0, 0)
        raw.sample(CURRENT, 20 * current_sign, 10 * NS)
        for t_ns in middle_times:
            raw.sweep(t_ns, 100)
        raw.sample(CURRENT, 40 * current_sign, 90 * NS)
        raw.sweep(90 * NS, 0)
        report = investigate_battery(raw.write(tmp_path, 100 * NS), scope(name, 100 * NS))
        fitted, = [row for row in report.slopes if row.block == 9 and row.slope_mv_per_a is not None]
        # Weights 1:8:1 at (10,0),(20,100),(40,0): xbar=21, ybar=80,
        # covariance=-80, variance=49. Population residual variance=72000/49.
        assert fitted.slope_mv_per_a == pytest.approx(current_sign * -80 / 49)
        assert fitted.fit_rmse_mv == pytest.approx(math.sqrt(72000) / 7)
        assert fitted.current_range_a == 30
        assert fitted.coverage.eligible_s == 100
        assert fitted.direction == ("discharge" if current_sign == 1 else "charge")


def test_current_changes_split_held_voltage_into_charge_discharge_and_rest(tmp_path):
    raw = Recording()
    raw.sweep(0, 100)
    raw.sample(CURRENT, -10, 0)
    raw.sample(CURRENT, 10, 5 * NS)
    raw.sample(CURRENT, 2, 8 * NS)
    report = investigate_battery(raw.write(tmp_path, 10 * NS), scope())
    for direction, seconds in (("charge", 5), ("discharge", 3), ("rest", 2)):
        row, = residual(report, direction=direction)
        assert row.coverage.eligible_s == seconds
        assert row.mean_mv == pytest.approx(100)


@pytest.mark.parametrize("changed", [SOC, "temperature"])
def test_condition_changes_cannot_manufacture_within_condition_load_variation(tmp_path, changed):
    raw = Recording()
    raw.context(current=5, soc=55, temperatures=(31, 31, 31, 31))
    raw.sweep(0, 0)
    raw.sample(CURRENT, 25, 10 * NS)
    raw.sweep(10 * NS, 100)
    if changed == SOC:
        raw.sample(SOC, 65, 10 * NS)
    else:
        for signal in TB:
            raw.sample(signal, 36, 10 * NS)
    report = investigate_battery(raw.write(tmp_path, 20 * NS), scope(end_ns=20 * NS))
    assert report.slopes
    assert all(row.slope_mv_per_a is None and row.absence_reason for row in report.slopes)


def test_many_rows_cannot_replace_minimum_supported_duration(tmp_path):
    raw = Recording()
    raw.context()
    for i in range(100):
        raw.sweep(i * 5_000_000, 100)
    report = investigate_battery(raw.write(tmp_path, NS // 2), scope(end_ns=NS // 2))
    assert report.voltage_coverage.eligible_s == 0.5
    assert report.sweeps_used == 100
    assert all(row.mean_mv is None and row.absence_reason for row in residual(report))


def test_shortest_block_deadline_and_half_open_window_clipping(tmp_path):
    raw = Recording()
    raw.context()
    raw.sweep(0, 100)
    mutate_first(raw, Measurement, lambda m: m.model_copy(update={"freshness_deadline_ms": 750}),
                 predicate=lambda m: m.signal_id == BLOCKS[0])
    path = raw.write(tmp_path, 2 * NS)
    report = investigate_battery(path, scope(end_ns=2 * NS, start_ns=NS // 2))
    assert report.voltage_coverage.eligible_s == 0.25
    assert report.voltage_coverage.scope_s == 1.5
    assert [(i.start_ns, i.end_ns) for i in report.intervals] == [(NS // 2, 750_000_000)]
    empty = investigate_battery(path, scope(end_ns=NS, start_ns=750_000_000))
    assert empty.intervals == () and empty.voltage_coverage.eligible_s == 0


def test_invalid_orphan_block_stops_previous_pack_hold(tmp_path):
    raw = Recording()
    raw.context()
    raw.sweep(0, 100)
    raw.sample(BLOCKS[0], None, 2 * NS, unit="V", quality=Quality.INVALID)
    report = investigate_battery(raw.write(tmp_path, 10 * NS), scope())
    assert report.voltage_coverage.eligible_s == 2
    assert report.intervals[-1].end_ns == 2 * NS


def test_same_timestamp_orphan_block_invalidates_the_ambiguous_sweep(tmp_path):
    raw = Recording()
    raw.context()
    raw.sweep(0, 100)
    raw.sample(BLOCKS[0], 1, 0, unit="V")
    report = investigate_battery(raw.write(tmp_path, 10 * NS), scope())
    assert not report.sweeps_used and not report.intervals
    assert report.voltage_coverage.eligible_s == 0 and report.excluded_sweeps


def test_shuffled_file_order_cannot_change_canonical_block_identity(tmp_path):
    raw = Recording()
    raw.context()
    raw.sweep(0, 120, block=12)
    positions = [i for i, row in enumerate(raw.records) if isinstance(row, Measurement) and row.sweep_id]
    shuffled = [raw.records[i] for i in reversed(positions)]
    for index, row in zip(positions, shuffled):
        raw.records[index] = row
    report = investigate_battery(raw.write(tmp_path, 10 * NS), scope())
    assert report.block_ids == tuple(range(1, 18))
    values = report.intervals[0].residuals_mv
    assert values[11] == pytest.approx(120)
    assert all(value == 0 for i, value in enumerate(values) if i != 11)
    row, = residual(report, block=12)
    assert row.mean_mv == pytest.approx(120)


def test_context_is_neither_backfilled_from_future_nor_held_across_invalid_sample(tmp_path):
    raw = Recording()
    raw.sweep(0, 100)
    raw.sample(CURRENT, 5, 2 * NS)
    raw.sample(CURRENT, None, 4 * NS, quality=Quality.MISSING)
    raw.sample(CURRENT, 5, 8 * NS)
    report = investigate_battery(raw.write(tmp_path, 10 * NS), scope())
    row, = residual(report)
    assert row.coverage.eligible_s == 4
    trace = next(t for t in report.traces if t.signal_id == CURRENT)
    assert [(i.start_ns, i.end_ns) for i in trace.intervals] == [(2 * NS, 4 * NS), (8 * NS, 10 * NS)]


def test_reconnect_keeps_context_and_scope_isolated_by_epoch(tmp_path):
    raw = Recording()
    raw.context()
    raw.sweep(0, 100)
    raw.event("disconnected", 5 * NS)
    raw.event("connected", 10 * NS, 2)
    raw.sweep(10 * NS, 200, epoch=2)
    path = raw.write(tmp_path, 20 * NS, epoch=2)
    second = investigate_battery(path, scope(end_ns=20 * NS, start_ns=10 * NS, epoch=2))
    assert second.voltage_coverage.eligible_s == 10
    assert all(row.mean_mv is None for row in second.residuals)
    assert all(row.coverage.eligible_s == 0 for row in second.thermal)
    with pytest.raises(ValueError):
        investigate_battery(path, scope(end_ns=15 * NS))
    with pytest.raises(ValueError):
        investigate_battery(path, scope(end_ns=20 * NS, start_ns=5 * NS, epoch=2))


def test_sweep_request_cannot_cross_into_a_new_connection_epoch(tmp_path):
    raw = Recording()
    raw.event("disconnected", 5 * NS)
    raw.event("connected", 10 * NS, 2)
    raw.context(t_ns=10 * NS, epoch=2)
    raw.sweep(10 * NS + 50_000_000, 100, epoch=2, start_ns=10 * NS - 50_000_000)
    path = raw.write(tmp_path, 20 * NS, epoch=2)
    with pytest.raises(ValueError):
        investigate_battery(path, scope(end_ns=20 * NS, start_ns=10 * NS, epoch=2))


def test_display_limit_preserves_full_numerical_evidence_and_visible_gaps(tmp_path):
    raw = Recording()
    raw.context()
    raw.sweep(0, 100, deadline_ms=1000)
    raw.sweep(3 * NS, 200, deadline_ms=1000)
    raw.sweep(6 * NS, 300, deadline_ms=1000)
    path = raw.write(tmp_path, 10 * NS)
    full = investigate_battery(path, scope())
    limited = investigate_battery(path, scope(), max_intervals=2)
    assert limited.display_truncated and len(limited.intervals) == 2
    assert [(i.start_ns, i.end_ns) for i in limited.intervals] == [(0, NS), (3 * NS, 4 * NS)]
    assert limited.residuals == full.residuals and limited.slopes == full.slopes
    assert limited.strata == full.strata and limited.thermal == full.thermal
    assert limited.voltage_coverage.eligible_s == 3
    row, = residual(limited)
    assert row.mean_mv == pytest.approx(200)


@pytest.mark.parametrize("fault", [
    "missing_position", "duplicate_position", "alias_position", "outside_position", "invalid_duplicate",
    "single_response", "different_timestamp", "different_exchange", "different_query", "span_mismatch",
    "duplicate_descriptor", "too_many_blocks",
])
def test_malformed_sweep_cannot_become_complete_pack_evidence(tmp_path, fault):
    raw = Recording()
    raw.context()
    sw = raw.sweep(0, 100)
    first = next(m for m in raw.records if isinstance(m, Measurement) and m.signal_id == BLOCKS[0])
    if fault == "missing_position":
        raw.records.remove(first)
    elif fault == "duplicate_position":
        raw.records.append(first)
    elif fault == "invalid_duplicate":
        raw.records.append(first.model_copy(update={"value": None, "quality": Quality.INVALID,
                                                    "quality_reasons": ("invalid duplicate",)}))
    elif fault in ("alias_position", "outside_position"):
        replacement = "hv_battery.block_voltage.1" if fault == "alias_position" else "hv_battery.block_voltage.18"
        mutate_first(raw, Measurement, lambda m: m.model_copy(update={"signal_id": replacement}),
                     predicate=lambda m: m is first)
    elif fault == "different_timestamp":
        mutate_first(raw, Measurement, lambda m: m.model_copy(update={"timestamps": raw.timestamps(1)}),
                     predicate=lambda m: m is first)
    elif fault == "different_exchange":
        mutate_first(raw, Measurement, lambda m: m.model_copy(update={"exchange_seq": 999}),
                     predicate=lambda m: m is first)
    elif fault == "different_query":
        mutate_first(raw, Measurement, lambda m: m.model_copy(update={"query_id": "other-query"}),
                     predicate=lambda m: m is first)
    elif fault == "duplicate_descriptor":
        raw.records.append(sw)
    else:
        update = {"source_atomicity": "single_response"} if fault == "single_response" else (
            {"span_ms": 5.0} if fault == "span_mismatch" else
            {"expected_blocks": 18, "received_blocks": 18, "declared_blocks": 18})
        mutate_first(raw, BatterySweep, lambda row: row.model_copy(update=update))
    report = investigate_battery(raw.write(tmp_path, 10 * NS), scope())
    assert report.voltage_coverage.eligible_s == 0
    assert not report.intervals and not report.sweeps_used
    assert sum(report.excluded_sweeps.values()) >= 1


@pytest.mark.parametrize("signal,unit", [(CURRENT, "mA"), (SOC, "fraction"), (TB[0], "F"), (INTAKE, "K"), (BLOCKS[0], "mV")])
def test_unit_errors_are_rejected_instead_of_silently_converted(tmp_path, signal, unit):
    raw = Recording()
    raw.context()
    raw.sweep(0)
    mutate_first(raw, Measurement, lambda m: m.model_copy(update={"unit": unit}), predicate=lambda m: m.signal_id == signal)
    with pytest.raises(ValueError):
        investigate_battery(raw.write(tmp_path, 10 * NS), scope())


@pytest.mark.parametrize("field,value", [
    ("session_id", "other"), ("profile_id", "other-profile"), ("profile_hash", "f" * 64),
    ("decoder_version", "other-decoder"), ("source_mode", SourceMode.REPLAY),
])
def test_record_provenance_cannot_disagree_with_header(tmp_path, field, value):
    raw = Recording()
    raw.context()
    raw.sweep(0)
    mutate_first(raw, Measurement, lambda m: m.model_copy(update={
        "provenance": m.provenance.model_copy(update={field: value})}))
    with pytest.raises(ValueError):
        investigate_battery(raw.write(tmp_path, 10 * NS), scope())


def test_configuration_change_inside_source_is_rejected(tmp_path):
    raw = Recording()
    raw.context()
    raw.sweep(0)
    for t_ns, value in ((0, "calibration-a"), (5 * NS, "calibration-b")):
        raw.records.append(IdentityReport(
            query_id="calibration", kind="calibration_id", ecu_id="SIM-HV", values=(value,),
            quality=Quality.VALID, timestamps=raw.timestamps(t_ns), provenance=raw.provenance(),
        ))
    with pytest.raises(ValueError):
        investigate_battery(raw.write(tmp_path, 10 * NS), scope())


@pytest.mark.parametrize("value", [-0.1, 100.1, float("inf"), float("nan")])
def test_out_of_domain_or_nonfinite_inputs_cannot_produce_battery_results(tmp_path, value):
    raw = Recording()
    raw.context()
    raw.sweep(0)
    mutate_first(raw, Measurement, lambda m: m.model_copy(update={"value": value}),
                 predicate=lambda m: m.signal_id == SOC)
    with pytest.raises(ValueError):
        investigate_battery(raw.write(tmp_path, 10 * NS), scope())


def test_real_acquisition_label_cannot_reuse_synthetic_calculations(tmp_path):
    raw = Recording()
    raw.context()
    raw.sweep(0)
    raw.header = raw.header.model_copy(update={
        "source_mode": SourceMode.HOST_POLLING,
        "vehicle": raw.header.vehicle.model_copy(update={"synthetic": False}),
        "simulator": None,
    })
    for index, record in enumerate(raw.records):
        if hasattr(record, "provenance"):
            raw.records[index] = record.model_copy(update={"provenance": record.provenance.model_copy(update={
                "source_mode": SourceMode.HOST_POLLING, "origin_mode": SourceMode.HOST_POLLING})})
    with pytest.raises(ValueError):
        investigate_battery(raw.write(tmp_path, 10 * NS), scope())


def test_thermal_metrics_report_their_own_intersection_support(tmp_path):
    raw = Recording()
    raw.context(intake=None)
    raw.sweep(0)
    raw.sample(INTAKE, 25, 7 * NS, deadline_ms=2000)
    report = investigate_battery(raw.write(tmp_path, 10 * NS), scope())
    spread = thermal(report, "temperature_spread")
    delta = thermal(report, "battery_minus_intake")
    assert (spread.mean, spread.minimum, spread.maximum) == (6, 6, 6)
    assert spread.coverage.eligible_s == 10
    assert (delta.mean, delta.minimum, delta.maximum) == (8, 8, 8)
    assert delta.coverage == BatteryCoverage(scope_s=10, eligible_s=2, fraction=0.2)


def test_absent_intake_is_an_explicit_absence_despite_full_battery_temperature_coverage(tmp_path):
    raw = Recording()
    raw.context(intake=None)
    raw.sweep(0)
    report = investigate_battery(raw.write(tmp_path, 10 * NS), scope())
    assert thermal(report, "temperature_spread").coverage.eligible_s == 10
    delta = thermal(report, "battery_minus_intake")
    assert delta.coverage.eligible_s == 0 and delta.mean is None and delta.absence_reason


def test_submillisecond_scope_does_not_round_away_coverage(tmp_path):
    raw = Recording()
    raw.context()
    raw.sweep(0)
    report = investigate_battery(raw.write(tmp_path, 10 * NS), scope(end_ns=17, start_ns=10))
    assert report.voltage_coverage.scope_s == 7e-9
    assert report.voltage_coverage.eligible_s == 7e-9
    assert report.voltage_coverage.fraction == 1
    assert thermal(report, "battery_minus_intake").coverage.eligible_s == 7e-9


@pytest.mark.parametrize("corruption", ["changed_body", "after_footer", "expected_hash"])
def test_source_integrity_and_expected_hash_are_binding(tmp_path, corruption):
    raw = Recording()
    raw.context()
    raw.sweep(0)
    path = raw.write(tmp_path, 10 * NS)
    data = path.read_bytes()
    expected = hashlib.sha256(data).hexdigest()
    if corruption == "changed_body":
        path.write_bytes(data.replace(b'"value":14.0', b'"value":14.1', 1))
    elif corruption == "after_footer":
        path.write_bytes(data + b'{"unexpected":"record"}\n')
    else:
        expected = "0" * 64
    with pytest.raises(ValueError):
        investigate_battery(path, scope(), expected)


def test_hash_and_calculation_use_one_byte_snapshot(tmp_path, monkeypatch):
    first = Recording()
    first.context()
    first.sweep(0, 100)
    path = first.write(tmp_path, 10 * NS)
    replacement = Recording()
    replacement.context()
    replacement.sweep(0, 900)
    other = replacement.write(tmp_path, 10 * NS, filename="replacement.jsonl")
    original_bytes, changed_bytes = path.read_bytes(), other.read_bytes()
    original_read = Path.read_bytes
    reads = 0

    def racing_read(candidate):
        nonlocal reads
        if candidate == path:
            reads += 1
            return original_bytes if reads == 1 else changed_bytes
        return original_read(candidate)

    monkeypatch.setattr(Path, "read_bytes", racing_read)
    try:
        report = investigate_battery(path, scope(), hashlib.sha256(original_bytes).hexdigest())
    except ValueError:
        pass  # Detecting and refusing a concurrent replacement is also safe.
    else:
        assert report.source.sha256 == hashlib.sha256(original_bytes).hexdigest()
        row, = residual(report)
        assert row.mean_mv == pytest.approx(100)
    assert original_read(path) == original_bytes


def manual_report(sid, rows, *, duration_s=100, configuration=None):
    """Contract-level comparison oracle, independent of the numerical engine."""
    config = configuration or ConfigurationEpoch(
        epoch_id=ConfigurationEpoch.make_id("synthetic-control", PROFILE.profile_hash, "control-1", ()),
        vehicle_ref="synthetic-control", synthetic=True, profile_id=PROFILE.profile_id,
        profile_hash=PROFILE.profile_hash, decoder_version="control-1",
    )
    return BatteryInvestigation(
        source=RawRef(session_id=sid, sha256="0" * 64, integrity="verified", source_mode="simulation",
                      profile_hash=config.profile_hash, decoder_version=config.decoder_version),
        configuration=config, scope=scope(sid, duration_s * NS), block_ids=tuple(range(1, 18)),
        voltage_coverage=BatteryCoverage(scope_s=duration_s, eligible_s=duration_s, fraction=1),
        sweeps_total=1, sweeps_used=1, excluded_sweeps={}, intervals=(), traces=(),
        residuals=(), slopes=(), thermal=(), strata=tuple(rows), limitations=("Synthetic control; no health claim.",),
    )


def stratum(current_band, seconds, block9_mv, *, soc_band="60–70 %", temperature_band="30–35 degC", direction="discharge"):
    return BatteryStratum(
        direction=direction, current_band=current_band, soc_band=soc_band, temperature_band=temperature_band,
        eligible_s=seconds, residual_mean_mv=tuple(block9_mv if b == 9 else 0 for b in range(1, 18)),
    )


def test_comparison_weights_each_shared_cell_by_the_smaller_supported_duration():
    comparison = manual_report("comparison", [stratum("low", 80, 0), stratum("high", 20, 20)])
    symptom = manual_report("symptom", [stratum("low", 10, 100), stratum("high", 90, 50)])
    result = compare_battery(comparison, symptom)
    assert result.status == "comparable" and result.matched_strata == 2
    assert result.common_support_s == 30
    assert result.comparison_fraction == result.symptom_fraction == 0.3
    difference, = [row for row in result.differences if row.block == 9]
    assert difference.comparison_mean_mv == pytest.approx(40 / 3)
    assert difference.symptom_mean_mv == pytest.approx(200 / 3)
    assert difference.difference_mv == pytest.approx(160 / 3)
    assert not result.health_claim_allowed


@pytest.mark.parametrize("change", [
    {"direction": "charge"}, {"current_band": "different"},
    {"soc_band": "70–80 %"}, {"temperature_band": "40–45 degC"},
])
def test_comparison_abstains_when_any_condition_dimension_has_no_common_support(change):
    row = stratum("low", 100, 0)
    a = manual_report("comparison", [row])
    b = manual_report("symptom", [row.model_copy(update=change)])
    result = compare_battery(a, b)
    assert result.status == "insufficient_support" and result.reasons
    assert not result.differences and result.common_support_s == 0


@pytest.mark.parametrize("seconds,duration", [(0.9, 10), (4, 10), (20, 1000)])
def test_comparison_abstains_for_short_or_low_fraction_support(seconds, duration):
    a = manual_report("comparison", [stratum("low", seconds, 0)], duration_s=duration)
    b = manual_report("symptom", [stratum("low", seconds, 100)], duration_s=duration)
    result = compare_battery(a, b)
    assert result.status == "insufficient_support" and result.reasons and not result.differences


@pytest.mark.parametrize("dimension", ["vehicle", "profile", "decoder", "calibration"])
def test_comparison_rejects_incompatible_configuration(dimension):
    a = manual_report("comparison", [stratum("low", 100, 0)])
    values = a.configuration.model_dump()
    if dimension == "vehicle":
        values["vehicle_ref"] = "another-vehicle"
    elif dimension == "profile":
        values["profile_hash"] = "f" * 64
    elif dimension == "decoder":
        values["decoder_version"] = "another-decoder"
    else:
        values["calibrations"] = ("SIM-HV=another-calibration",)
    values["epoch_id"] = ConfigurationEpoch.make_id(
        values["vehicle_ref"], values["profile_hash"], values["decoder_version"], values["calibrations"])
    b = manual_report("symptom", [stratum("low", 100, 100)], configuration=ConfigurationEpoch.model_validate(values))
    with pytest.raises(ValueError):
        compare_battery(a, b)


def test_comparison_rejects_two_hashes_for_one_session_identity():
    a = manual_report("same-session", [stratum("low", 100, 0)])
    payload = a.model_dump()
    payload["source"]["sha256"] = "f" * 64
    payload["scope"]["start_ns"] = 100 * NS
    payload["scope"]["end_ns"] = 200 * NS
    b = BatteryInvestigation.model_validate(payload)
    with pytest.raises(ValueError):
        compare_battery(a, b)


def test_comparison_rejects_overlapping_windows_from_one_epoch():
    a = manual_report("same-session", [stratum("low", 100, 0)])
    payload = a.model_dump()
    payload["scope"]["start_ns"] = 50 * NS
    payload["scope"]["end_ns"] = 150 * NS
    with pytest.raises(ValueError):
        compare_battery(a, BatteryInvestigation.model_validate(payload))


@pytest.mark.parametrize("field,value", [("profile_hash", "f" * 64), ("decoder_version", "other"), ("source_mode", "host_polling")])
def test_report_contract_binds_source_configuration_and_synthetic_mode(field, value):
    report = manual_report("comparison", [stratum("low", 100, 0)])
    payload = report.model_dump()
    payload["source"][field] = value
    with pytest.raises(ValidationError):
        BatteryInvestigation.model_validate(payload)


@pytest.fixture
def case_evidence(tmp_path):
    raw = Recording()
    raw.context()
    raw.sweep(0, 100)
    path = raw.write(tmp_path, 20 * NS)
    case = make_case(
        derive_trip([path]), {raw.sid: path}, [
            WindowSpec(session_id=raw.sid, connection_epoch=1, start_ns=0, end_ns=10 * NS,
                       role="comparison", label="Before"),
            WindowSpec(session_id=raw.sid, connection_epoch=1, start_ns=10 * NS, end_ns=20 * NS,
                       role="symptom", label="After"),
        ], title="Independent control", complaint="Synthetic association test",
    )
    return case, make_battery_case(case, {raw.sid: path}), path


def test_case_attachment_rejects_paired_forged_configuration(case_evidence):
    case, evidence, _ = case_evidence
    reports = {}
    for role in ("comparison", "symptom"):
        report = getattr(evidence, role)
        values = report.configuration.model_dump()
        values["decoder_version"] = "different-configuration"
        values["epoch_id"] = ConfigurationEpoch.make_id(
            values["vehicle_ref"], values["profile_hash"], values["decoder_version"], values["calibrations"])
        config = ConfigurationEpoch.model_validate(values)
        reports[role] = BatteryInvestigation.model_validate({
            **report.model_dump(), "configuration": config.model_dump(),
            "source": report.source.model_copy(update={"decoder_version": config.decoder_version}).model_dump(),
        })
    forged = BatteryCaseEvidence.model_validate({
        **evidence.model_dump(), **{role: report.model_dump() for role, report in reports.items()},
        "assessment": compare_battery(reports["comparison"], reports["symptom"]).model_dump(),
    })
    with pytest.raises(ValueError):
        validate_battery_case(case, forged)


@pytest.mark.parametrize("fault", ["window_role", "raw_hash", "bounds", "assessment"])
def test_case_attachment_rejects_incorrect_associations(case_evidence, fault):
    case, evidence, _ = case_evidence
    payload = evidence.model_dump()
    if fault == "window_role":
        payload["comparison_window_id"] = evidence.symptom_window_id
    elif fault == "raw_hash":
        payload["comparison"]["source"]["sha256"] = "f" * 64
    elif fault == "bounds":
        # Move the complete interval while preserving its duration and every summary denominator.
        report = payload["comparison"]
        report["scope"]["start_ns"] += 1
        report["scope"]["end_ns"] += 1
        for intervals in [report["intervals"], *(trace["intervals"] for trace in report["traces"])]:
            for interval in intervals:
                interval["start_ns"] += 1
                interval["end_ns"] += 1
    else:
        payload["assessment"]["common_support_s"] += 1
    forged = BatteryCaseEvidence.model_validate(payload)
    with pytest.raises(ValueError):
        validate_battery_case(case, forged)


def test_case_storage_and_backup_restore_preserve_original_bytes_and_evidence(case_evidence, tmp_path):
    from toyotascan.recording.backup import create_backup, restore_backup

    case, evidence, raw = case_evidence
    raw_bytes = raw.read_bytes()
    case_path = CaseStore(tmp_path / "cases").save(case)
    case_bytes = case_path.read_bytes()
    store = BatteryStore(tmp_path)
    attachment = store.save(case, evidence)
    assert store.save(case, evidence) == attachment
    archive = tmp_path / "battery-control.tar.gz"
    manifest = create_backup(tmp_path, archive)
    assert f"case-battery/{attachment.name}" in manifest["files"]
    restored = tmp_path / "restored"
    restore_backup(archive, restored)
    restored_case = CaseStore(restored / "cases").read(case.case_id)
    assert BatteryStore(restored).read(restored_case) == [evidence]
    assert (restored / raw.name).read_bytes() == raw_bytes == raw.read_bytes()
    assert (restored / "cases" / case_path.name).read_bytes() == case_bytes == case_path.read_bytes()
    assert (restored / "case-battery" / attachment.name).read_bytes() == attachment.read_bytes()
    assert battery_digest(evidence) == battery_digest(make_battery_case(restored_case, {raw.stem: restored / raw.name}))


def test_api_uses_acquisition_identity_and_rejects_live_or_finished_replay_ids(tmp_path):
    from fastapi.testclient import TestClient

    from toyotascan.api.app import create_app

    raw = Recording()
    raw.context()
    raw.sweep(0, 100)
    path = raw.write(tmp_path, 10 * NS)
    original_bytes = path.read_bytes()
    app = create_app(SIM_PROFILE, tmp_path, token="independent-test-token", allowed_hosts=("testserver",))
    headers = {"x-toyotascan-token": "independent-test-token"}
    url = "/api/v1/sessions/control/battery-investigation"
    args = {"connection_epoch": 1, "expected_sha256": hashlib.sha256(original_bytes).hexdigest()}
    with TestClient(app) as client:
        assert client.get(url, params=args).status_code == 401
        original = client.get(url, params=args, headers=headers)
        assert original.status_code == 200, original.text
        row, = [row for row in original.json()["residuals"] if row["block"] == 9]
        assert row["mean_mv"] == pytest.approx(100)
        replay = client.post("/api/v1/sessions", json={"mode": "replay", "source_session": "control", "speed": 1}, headers=headers)
        assert replay.status_code == 201, replay.text
        replay_id = replay.json()["id"]
        replay_url = f"/api/v1/sessions/{replay_id}/battery-investigation"
        assert client.get(replay_url, params=args, headers=headers).status_code in (404, 409)
        assert client.get(url, params=args, headers=headers).json() == original.json()
        assert client.post(f"/api/v1/sessions/{replay_id}/stop", headers=headers).status_code == 200
        assert client.get(replay_url, params=args, headers=headers).status_code == 404
    assert path.read_bytes() == original_bytes
