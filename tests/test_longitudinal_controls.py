"""Independent AR10 arithmetic, confounding, identity and persistence controls.

The numerical fixtures contain directly authored AR07 cell means and durations;
expected values are analytic constants, not results from an implementation helper
or simulator. They are synthetic observations, never vehicle-health references.
"""
from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import subprocess
import sys
import threading
import time

import pytest
from pydantic import ValidationError

from toyotascan.evidence.battery_records import BatteryCoverage, BatteryInvestigation, BatteryScope, BatteryStratum
from toyotascan.evidence.longitudinal import accept_baseline, compare_history, revalidate_baseline
from toyotascan.evidence.longitudinal_records import (
    AcceptedBaseline, HistoryBaselineRequest, HistoryComparison, HistoryComparisonRequest,
    HistoryPartition, HistoryPartitionRequest, HistoryPolicy, HistorySelection, HistoryWindow,
)
from toyotascan.evidence.records import ConfigurationEpoch, RawRef
from toyotascan.evidence.longitudinal_store import (
    HistoryStore, acquisition_fingerprint, inspect_source, make_history_window, utc_ns,
)
from toyotascan.recording.session_file import SessionRecording, SessionWriter

# Reuse only the independently authored AR07 raw builder, never engine results
# or another worker's assertions as expected values.
from .test_battery_controls import CURRENT, Recording

NS = 1_000_000_000
ORIGIN_NS = 1_800_000_000_000_000_000
STAMP = "2030-01-01T00:00:00Z"
LOW = "|I| 2–10 A"
HIGH = "|I| 10–30 A"
EXTRA = "|I| >=30 A"
BLOCKS = tuple(range(1, 18))


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


def configuration(**changes):
    values = dict(vehicle_ref="synthetic-control", synthetic=True, profile_id="simulation.control",
                  profile_hash=digest("profile"), decoder_version="control-1", calibrations=())
    values.update(changes)
    return ConfigurationEpoch(epoch_id=ConfigurationEpoch.make_id(
        values["vehicle_ref"], values["profile_hash"], values["decoder_version"], values["calibrations"]), **values)


def partition(**changes):
    values = dict(configuration=configuration(), label="Unchanged synthetic fixture",
                  declared_by="Independent reviewer", rationale="Analytic software control only", created_utc=STAMP)
    values.update(changes)
    return HistoryPartition(**values)


PARTITION = partition()


def cell(band, seconds, block9_mv, *, direction="discharge", soc="60–70 %", temperature="30–35 °C"):
    return BatteryStratum(direction=direction, current_band=band, soc_band=soc, temperature_band=temperature,
                          eligible_s=seconds, residual_mean_mv=tuple(block9_mv if b == 9 else 0 for b in BLOCKS))


def window(sid, slot, cells, *, duration_s=100, group=PARTITION, start_utc_ns=None,
           before_ns=0, after_ns=0, fingerprint=None, raw_hash=None, truncated=False):
    """One original source with explicit integer UTC bounds and a selected scope."""
    duration_ns = round(duration_s * NS)
    start = ORIGIN_NS + slot * 10_000 * NS if start_utc_ns is None else start_utc_ns
    report = BatteryInvestigation(
        source=RawRef(session_id=sid, sha256=raw_hash or digest("raw:" + sid), integrity="verified",
                      source_mode="simulation", profile_hash=group.configuration.profile_hash,
                      decoder_version=group.configuration.decoder_version),
        configuration=group.configuration,
        scope=BatteryScope(session_id=sid, connection_epoch=1, start_ns=before_ns, end_ns=before_ns + duration_ns),
        block_ids=BLOCKS, voltage_coverage=BatteryCoverage(scope_s=duration_s, eligible_s=duration_s, fraction=1),
        sweeps_total=1, sweeps_used=1, excluded_sweeps={}, intervals=(), traces=(), display_truncated=truncated,
        residuals=(), slopes=(), thermal=(), strata=tuple(cells), limitations=("Synthetic analytic fixture",),
    )
    return HistoryWindow(
        partition_id=group.partition_id, acquisition_fingerprint=fingerprint or digest("acquisition:" + sid),
        recording_start_utc_ns=str(start), recording_end_utc_ns=str(start + before_ns + duration_ns + after_ns),
        scope_start_utc_ns=str(start + before_ns), scope_end_utc_ns=str(start + before_ns + duration_ns), report=report,
    )


def references(*, rows=None, duration_s=100, group=PARTITION):
    return tuple(window(f"reference-{i}", i, rows or [cell(LOW, 50, 0), cell(HIGH, 50, 0)],
                        duration_s=duration_s, group=group) for i in range(3))


def accepted(refs=None, *, group=PARTITION, **metadata):
    values = dict(title="Independent reference", accepted_by="Reviewer", rationale="Synthetic numerical oracle", accepted_utc=STAMP)
    values.update(metadata)
    return accept_baseline(group, references() if refs is None else refs, **values)


def comparison(baseline, targets, **metadata):
    values = dict(title="Independent comparison", created_by="Reviewer", created_utc=STAMP)
    values.update(metadata)
    return compare_history(baseline, targets, **values)


def block(record, number=9):
    return next(row for row in record.blocks if row.block == number)


def target_by_id(run, sid):
    return next(row for row in run.targets if row.window.report.source.session_id == sid)


def test_fixed_reference_weights_remove_target_drive_mix_from_the_matched_score():
    baseline = accepted()
    a = window("target-a", 10, [cell(LOW, 90, 10), cell(HIGH, 10, 30)])
    b = window("target-b", 11, [cell(LOW, 10, 10), cell(HIGH, 90, 30)])
    run = comparison(baseline, (a, b))
    assert [c.weight for c in baseline.cells] == [0.5, 0.5]
    assert [block(t).matched_mean_mv for t in run.targets] == [20, 20]
    assert [block(t).matched_delta_mv for t in run.targets] == [20, 20]
    # The explicitly unmatched means expose the changed 90/10 versus 10/90 mix.
    assert [block(t).unmatched_mean_mv for t in run.targets] == pytest.approx([12, 28])
    assert [block(t).unmatched_delta_mv for t in run.targets] == pytest.approx([12, 28])
    assert not baseline.health_claim_allowed and not run.health_claim_allowed


def test_adding_and_reordering_targets_never_changes_a_prior_target_or_reference():
    baseline = accepted()
    before = baseline.model_dump_json()
    a = window("target-a", 10, [cell(LOW, 90, 10), cell(HIGH, 10, 30)])
    b = window("target-b", 11, [cell(LOW, 10, 100), cell(HIGH, 90, 300)])
    unsupported = window("target-absent", 12, [cell(LOW, 100, 999)])
    alone = comparison(baseline, (a,))
    together = comparison(baseline, (b, unsupported, a))
    assert target_by_id(alone, "target-a") == target_by_id(together, "target-a")
    assert [t.window.report.source.session_id for t in together.targets] == ["target-a", "target-b", "target-absent"]
    assert baseline.model_dump_json() == before
    assert alone.baseline == together.baseline == baseline


def test_reference_recordings_have_equal_votes_despite_unequal_duration():
    refs = tuple(window(f"ref-{i}", i, [cell(LOW, seconds, value)], duration_s=seconds)
                 for i, (seconds, value) in enumerate(((10, 0), (100, 10), (1000, 20))))
    row = block(accepted(refs))
    assert row.recording_scores_mv == (0, 10, 20)
    assert row.center_mv == row.unmatched_center_mv == 10
    assert row.sample_sd_mv == 10


def test_reference_variability_is_across_whole_scores_not_independent_cell_errors():
    refs = tuple(window(f"ref-{i}", i, [cell(LOW, 50, low), cell(HIGH, 50, high)])
                 for i, (low, high) in enumerate(((0, 100), (50, 50), (100, 0))))
    row = block(accepted(refs))
    assert row.recording_scores_mv == (50, 50, 50)
    assert (row.minimum_mv, row.q25_mv, row.median_mv, row.q75_mv, row.maximum_mv) == (50, 50, 50, 50, 50)
    assert row.center_mv == 50 and row.sample_sd_mv == 0


def test_type7_quartiles_and_sample_sd_have_an_exact_four_recording_oracle():
    refs = tuple(window(f"ref-{i}", i, [cell(LOW, 100, value)]) for i, value in enumerate((0, 10, 30, 40)))
    result = accepted((refs[3], refs[0], refs[2], refs[1]))
    row = block(result)
    assert row.recording_scores_mv == (0, 10, 30, 40)
    assert row.center_mv == 20
    assert (row.minimum_mv, row.q25_mv, row.median_mv, row.q75_mv, row.maximum_mv) == (0, 7.5, 20, 32.5, 40)
    assert row.sample_sd_mv == pytest.approx(math.sqrt(1000 / 3))
    assert result == accepted(refs)


def test_cells_not_supported_by_every_reference_never_enter_the_frozen_weights():
    refs = tuple(window(f"ref-{i}", i,
                        [cell(LOW, 45, 0), cell(HIGH, 45, 0), cell(EXTRA, 0.5 if i == 2 else 10, 500)])
                 for i in range(3))
    baseline = accepted(refs)
    assert {c.current_band for c in baseline.cells} == {LOW, HIGH}
    target = window("target", 10, [cell(LOW, 45, 10), cell(HIGH, 5, 30), cell(EXTRA, 50, 1000)])
    result = comparison(baseline, (target,)).targets[0]
    assert block(result).matched_mean_mv == 20
    assert block(result).unmatched_mean_mv == 506
    assert result.support.matched_s == 50 and result.support.fraction == 0.5


@pytest.mark.parametrize("fault", ["one-source", "two-sources", "no-common-cells", "one-weak-reference", "reference-small-fraction"])
def test_insufficient_reference_evidence_cannot_be_accepted(fault):
    refs = references()
    if fault == "one-source":
        refs = refs[:1]
    elif fault == "two-sources":
        refs = refs[:2]
    elif fault == "no-common-cells":
        refs = tuple(window(f"ref-{i}", i, [cell(str(i), 100, 0)]) for i in range(3))
    elif fault == "one-weak-reference":
        refs = (*refs[:2], window("weak", 2, [cell(LOW, 2, 0), cell(HIGH, 2, 0)], duration_s=10))
    else:
        refs = (*refs[:2], window("weak", 2, [cell(LOW, 5, 0), cell(HIGH, 5, 0)], duration_s=1000))
    with pytest.raises(ValueError):
        accepted(refs)


@pytest.mark.parametrize("fault", ["missing-cell", "subsecond-cell", "under-five-seconds", "small-fraction", "no-context"])
def test_target_abstention_keeps_full_scope_and_never_renormalizes(fault):
    baseline = accepted()
    duration = 100
    rows = [cell(LOW, 100, 10)]
    if fault == "subsecond-cell":
        rows, duration = [cell(LOW, 0.999999999, 10), cell(HIGH, 9, 30)], 50
    elif fault == "under-five-seconds":
        rows, duration = [cell(LOW, 2, 10), cell(HIGH, 2, 30)], 10
    elif fault == "small-fraction":
        rows, duration = [cell(LOW, 5, 10), cell(HIGH, 5, 30)], 1000
    elif fault == "no-context":
        rows = []
    target = window("target", 10, rows, duration_s=duration)
    result = comparison(baseline, (target,)).targets[0]
    assert result.absence_reasons
    assert result.support.scope_s == duration
    assert all(r.matched_mean_mv is None and r.matched_delta_mv is None for r in result.blocks)
    assert result.window.report.strata == tuple(rows)
    if fault == "missing-cell":
        assert result.support.missing_cells
        assert block(result).unmatched_mean_mv == 10
    elif fault == "small-fraction":
        assert result.support.matched_s == 10 and result.support.fraction == 0.01
    elif fault == "no-context":
        assert result.support.fraction == 0 and block(result).unmatched_mean_mv is None


def test_exact_cell_and_fraction_thresholds_remain_eligible():
    refs = references(rows=[cell(LOW, 1, 0), cell(HIGH, 9, 0)])
    baseline = accepted(refs)
    target = window("target", 10, [cell(LOW, 1, 10), cell(HIGH, 9, 30)])
    result = comparison(baseline, (target,)).targets[0]
    assert not result.absence_reasons and result.support.fraction == 0.1
    assert block(result).matched_mean_mv == 20


@pytest.mark.parametrize("dimension", ["direction", "current", "soc", "temperature"])
def test_every_condition_dimension_is_required_even_when_values_are_identical(dimension):
    rows = [cell(LOW, 50, 10), cell(HIGH, 50, 30)]
    key, value = {"direction": ("direction", "charge"), "current": ("current_band", "unshared"),
                  "soc": ("soc_band", "70–80 %"), "temperature": ("temperature_band", "35–40 °C")}[dimension]
    target = window("target", 10, [r.model_copy(update={key: value + r.current_band if dimension == "current" else value})
                                 for r in rows])
    result = comparison(accepted(), (target,)).targets[0]
    assert result.absence_reasons and result.support.matched_s == 0
    assert all(r.matched_delta_mv is None for r in result.blocks)


@pytest.mark.parametrize("identity", ["session", "raw-hash", "acquisition"])
def test_distinct_window_labels_cannot_multiply_a_source_recording(identity):
    refs = references()
    duplicate = window(
        refs[0].report.source.session_id if identity == "session" else "relabelled", 3,
        [cell(LOW, 50, 0), cell(HIGH, 50, 0)],
        raw_hash=refs[0].report.source.sha256 if identity == "raw-hash" else digest("distinct-raw"),
        fingerprint=refs[0].acquisition_fingerprint if identity == "acquisition" else digest("distinct-acquisition"),
    )
    with pytest.raises(ValueError):
        accepted((refs[0], refs[1], duplicate))
    with pytest.raises(ValueError):
        comparison(accepted(refs), (duplicate,))


def test_disjoint_selected_windows_do_not_make_overlapping_recordings_independent():
    refs = references()
    end = int(refs[-1].recording_end_utc_ns)
    # Selected target data start after all references, but its recording began earlier.
    target = window("target", 10, [cell(LOW, 50, 10), cell(HIGH, 50, 30)],
                    start_utc_ns=end - NS, before_ns=2 * NS)
    assert int(target.scope_start_utc_ns) > end
    with pytest.raises(ValueError):
        comparison(accepted(refs), (target,))


def test_whole_recording_order_is_exact_at_one_nanosecond_above_js_integer_precision():
    refs = references()
    baseline = accepted(refs)
    end = int(refs[-1].recording_end_utc_ns)
    assert end > 2**53
    adjacent = window("adjacent", 10, [cell(LOW, 50, 10), cell(HIGH, 50, 30)], start_utc_ns=end)
    assert not comparison(baseline, (adjacent,)).targets[0].absence_reasons
    overlap = window("overlap", 10, [cell(LOW, 50, 10), cell(HIGH, 50, 30)], start_utc_ns=end - 1)
    with pytest.raises(ValueError):
        comparison(baseline, (overlap,))


def test_target_cannot_precede_reference_or_overlap_another_target():
    baseline = accepted()
    early = window("earlier", -1, [cell(LOW, 50, 10), cell(HIGH, 50, 30)])
    with pytest.raises(ValueError):
        comparison(baseline, (early,))
    a = window("a", 10, [cell(LOW, 50, 10), cell(HIGH, 50, 30)])
    b = window("b", 11, [cell(LOW, 50, 10), cell(HIGH, 50, 30)], start_utc_ns=int(a.recording_end_utc_ns) - 1)
    with pytest.raises(ValueError):
        comparison(baseline, (a, b))


@pytest.mark.parametrize("change", ["vehicle", "profile", "decoder", "calibration", "manual-partition"])
def test_configuration_and_manual_partitions_never_cross(change):
    fields = {"vehicle": {"vehicle_ref": "other"}, "profile": {"profile_hash": digest("other")},
              "decoder": {"decoder_version": "other"}, "calibration": {"calibrations": ("ECU=changed",)},
              "manual-partition": {}}[change]
    other = partition(configuration=configuration(**fields), label="Another declared group")
    target = window("target", 10, [cell(LOW, 50, 10), cell(HIGH, 50, 30)], group=other)
    mixed = window("mixed", 2, [cell(LOW, 50, 0), cell(HIGH, 50, 0)], group=other)
    if change != "manual-partition":
        # Keep the declared partition ID identical to isolate the independent
        # vehicle/configuration guard from the manual-group guard.
        target = HistoryWindow.model_validate({**target.model_dump(mode="json"), "window_id": "",
                                              "partition_id": PARTITION.partition_id})
        mixed = HistoryWindow.model_validate({**mixed.model_dump(mode="json"), "window_id": "",
                                             "partition_id": PARTITION.partition_id})
    with pytest.raises(ValueError):
        comparison(accepted(), (target,))
    with pytest.raises(ValueError):
        accepted((*references()[:2], mixed))


@pytest.mark.parametrize("field", ["center_mv", "q25_mv", "sample_sd_mv", "unmatched_center_mv", "recording_scores_mv"])
def test_revalidation_rejects_numerical_forgery_even_when_content_id_is_resealed(field):
    baseline = accepted()
    payload = baseline.model_dump(mode="json")
    payload["baseline_id"] = ""
    row = next(r for r in payload["blocks"] if r["block"] == 9)
    row[field] = [1, 0, 0] if field == "recording_scores_mv" else row[field] + 1
    forged = AcceptedBaseline.model_validate(payload)
    assert forged.baseline_id != baseline.baseline_id
    with pytest.raises(ValueError):
        revalidate_baseline(forged)
    with pytest.raises(ValueError):
        comparison(forged, (window("target", 10, [cell(LOW, 50, 10), cell(HIGH, 50, 30)]),))


def test_revalidation_binds_the_common_cell_set_and_actual_support_durations():
    baseline = accepted()
    for modification in ("cell", "support"):
        payload = baseline.model_dump(mode="json")
        payload["baseline_id"] = ""
        if modification == "cell":
            payload["cells"][0]["soc_band"] = "invented-cell"
        else:
            payload["support"][0]["matched_s"] = 90
            payload["support"][0]["fraction"] = 0.9
        forged = AcceptedBaseline.model_validate(payload)
        with pytest.raises(ValueError):
            revalidate_baseline(forged)


def test_model_copy_cannot_bypass_nested_seals_or_required_support():
    baseline = accepted()
    forged = baseline.model_copy(update={"blocks": ()})
    with pytest.raises(ValueError):
        revalidate_baseline(forged)
    original = window("target", 10, [cell(LOW, 50, 10), cell(HIGH, 50, 30)])
    forged_window = original.model_copy(update={"partition_id": "hp-" + "0" * 64})
    with pytest.raises(ValueError):
        comparison(baseline, (forged_window,))


def test_baseline_identity_binds_acceptance_metadata_and_equivalent_utc_is_canonical():
    baseline = accepted()
    assert accepted(accepted_utc="2029-12-31T14:00:00-10:00") == baseline
    for change in ({"title": "Different title"}, {"accepted_by": "Another reviewer"}, {"rationale": "Other rationale"},
                   {"accepted_utc": "2030-01-01T00:00:01Z"}):
        changed = accepted(**change)
        assert changed.baseline_id != baseline.baseline_id
        assert changed.blocks == baseline.blocks
    assert revalidate_baseline(baseline) == baseline


def test_display_truncation_does_not_change_scores_from_full_cell_summaries():
    refs = references()
    truncated = tuple(window(f"reference-{i}", i, w.report.strata, truncated=True) for i, w in enumerate(refs))
    full, limited = accepted(refs), accepted(truncated)
    assert limited.blocks == full.blocks and limited.cells == full.cells


@pytest.mark.parametrize("request_kind,field", [("partition", "declared_by"), ("partition", "rationale"),
                                              ("baseline", "accepted_by"), ("comparison", "created_by")])
def test_operator_acceptance_metadata_cannot_be_whitespace(request_kind, field):
    selection = HistorySelection(scope=BatteryScope(session_id="source", connection_epoch=1, start_ns=0, end_ns=NS),
                                 expected_sha256="0" * 64)
    if request_kind == "partition":
        cls = HistoryPartitionRequest
        data = dict(anchor=selection, label="Reference group", declared_by="Reviewer", rationale="Control")
    elif request_kind == "baseline":
        cls = HistoryBaselineRequest
        data = dict(partition_id=PARTITION.partition_id, references=(selection,) * 3,
                    title="Reference", accepted_by="Reviewer", rationale="Control", observed_reference_acknowledged=True)
    else:
        cls = HistoryComparisonRequest
        data = dict(partition_id=PARTITION.partition_id, targets=(selection,), title="Comparison",
                    created_by="Reviewer", unchanged_configuration_acknowledged=True)
    with pytest.raises(ValidationError):
        cls.model_validate({**data, field: " \t\n "})


@pytest.mark.parametrize("ack", [False, None])
def test_reference_acceptance_cannot_omit_or_decline_the_observed_reference_acknowledgment(ack):
    selection = dict(scope=dict(session_id="source", connection_epoch=1, start_ns=0, end_ns=NS), expected_sha256="0" * 64)
    data = dict(partition_id=PARTITION.partition_id, references=[selection] * 3,
                title="Reference", accepted_by="Reviewer", rationale="Control")
    if ack is not None:
        data["observed_reference_acknowledged"] = ack
    with pytest.raises(ValidationError):
        HistoryBaselineRequest.model_validate(data)


def test_method_minimums_cannot_be_downgraded_in_a_saved_policy():
    for change in ({"minimum_references": 2}, {"minimum_cell_s": 0.1}, {"minimum_matched_s": 1},
                   {"minimum_scope_fraction": 0.01}, {"weights": "target-duration"}):
        with pytest.raises(ValidationError):
            HistoryPolicy.model_validate(change)


def test_comparison_contract_rejects_values_when_support_requires_abstention():
    baseline = accepted()
    unsupported = window("target", 10, [cell(LOW, 100, 10)])
    result = comparison(baseline, (unsupported,))
    payload = result.model_dump(mode="json")
    payload["comparison_id"] = ""
    payload["targets"][0]["blocks"][0]["matched_mean_mv"] = 10
    payload["targets"][0]["blocks"][0]["matched_delta_mv"] = 10
    with pytest.raises(ValidationError):
        HistoryComparison.model_validate(payload)


def raw_control(folder, sid="raw-control", *, day=0, context_ms=100_000, end_ns=100 * NS):
    raw = Recording(sid)
    raw.header = raw.header.model_copy(update={"wall_clock_origin_utc": f"2026-11-{day + 1:02d}T00:00:00.123456789Z"})
    raw.context(deadline_ms=context_ms)
    raw.sweep(0, 100)
    return raw.write(folder, end_ns)


def raw_partition(snapshot, **changes):
    from toyotascan.evidence.trip import configuration_of
    return partition(configuration=configuration_of(snapshot.recording), **changes)


def rewrite_raw(path, rec):
    with SessionWriter(path, rec.header) as writer:
        for row in rec.records:
            writer.write(row)
    return path


def selection(snapshot, *, start_ns=0, end_ns=100 * NS, epoch=1):
    return HistorySelection(scope=BatteryScope(session_id=snapshot.recording.header.session_id,
                                              connection_epoch=epoch, start_ns=start_ns, end_ns=end_ns),
                            expected_sha256=snapshot.sha256)


def test_utc_nanoseconds_preserve_precision_and_timezone_equivalence():
    assert utc_ns("2026-11-01T00:00:00.123456789Z") == 1_793_491_200_123_456_789
    assert utc_ns("2026-10-31T14:00:00.123456789-10:00") == 1_793_491_200_123_456_789
    assert utc_ns("1970-01-01T00:00:00.000000001Z") == 1
    for invalid in ("2026-11-01T00:00:00", "2026-11-01T00:00:00.1234567890Z", "1969-12-31T23:59:59Z"):
        with pytest.raises(ValueError):
            utc_ns(invalid)


def test_acquisition_identity_ignores_relabeling_compression_and_user_annotations(tmp_path):
    from toyotascan.contracts import SessionEvent
    original = raw_control(tmp_path)
    snapshot = inspect_source(original)
    before = original.read_bytes()
    header = snapshot.recording.header.model_copy(update={
        "session_id": "renamed", "created_utc": "2030-01-01T00:00:00Z",
        "simulator": snapshot.recording.header.simulator.model_copy(update={"scenario": "renamed scenario", "seed": 42}),
    })
    rows = []
    for record in snapshot.recording.records:
        changes = {}
        if hasattr(record, "provenance"):
            changes["provenance"] = record.provenance.model_copy(update={"session_id": "renamed"})
        if getattr(record, "sweep_id", None) is not None:
            changes["sweep_id"] = "renamed-" + record.sweep_id
        rows.append(record.model_copy(update=changes))
    rows.extend(SessionEvent(kind=kind, epoch=1, monotonic_ns=50 * NS, wall_utc=STAMP, detail="User annotation")
                for kind in ("bookmark", "event_window", "capture_plan_report"))
    renamed = rewrite_raw(tmp_path / "renamed.jsonl.gz", SessionRecording(header=header, records=rows))
    copy = inspect_source(renamed)
    assert copy.sha256 != snapshot.sha256
    assert copy.recording.header.session_id != snapshot.recording.header.session_id
    assert copy.acquisition_fingerprint == snapshot.acquisition_fingerprint
    assert (copy.start_ns, copy.end_ns) == (snapshot.start_ns, snapshot.end_ns) == (0, 100 * NS)
    # Serializer whitespace is also outside canonical acquisition identity.
    objects = [json.loads(line) for line in before.splitlines()]
    body = b"".join((json.dumps(obj, sort_keys=True, separators=(", ", ": ")) + "\n").encode() for obj in objects[:-1])
    footer = {**objects[-1], "sha256": hashlib.sha256(body).hexdigest()}
    pretty = tmp_path / "reserialized.jsonl"
    pretty.write_bytes(body + (json.dumps(footer) + "\n").encode())
    assert inspect_source(pretty).acquisition_fingerprint == snapshot.acquisition_fingerprint
    assert original.read_bytes() == before


def test_annotation_only_tail_preserves_full_recorded_span_but_not_a_new_acquisition(tmp_path):
    from toyotascan.contracts import SessionEvent
    original = inspect_source(raw_control(tmp_path))
    rows = [*original.recording.records,
            SessionEvent(kind="bookmark", epoch=1, monotonic_ns=500 * NS, wall_utc=STAMP, detail="Late annotation")]
    rewritten = rewrite_raw(tmp_path / "tail.jsonl", SessionRecording(header=original.recording.header, records=rows))
    result = inspect_source(rewritten)
    assert result.acquisition_fingerprint == original.acquisition_fingerprint
    assert result.start_ns == 0 and result.end_ns == 500 * NS


@pytest.mark.parametrize("mutation", ["origin", "value", "deadline", "epoch-boundary", "vehicle"])
def test_acquisition_identity_retains_timing_data_configuration_and_boundaries(tmp_path, mutation):
    from toyotascan.contracts import Measurement, SessionEvent
    snapshot = inspect_source(raw_control(tmp_path))
    header, rows = snapshot.recording.header, list(snapshot.recording.records)
    if mutation == "origin":
        header = header.model_copy(update={"wall_clock_origin_utc": "2026-11-01T00:00:00.123456790Z"})
    elif mutation == "vehicle":
        header = header.model_copy(update={"vehicle": header.vehicle.model_copy(update={"pseudonym": "other"})})
    elif mutation == "epoch-boundary":
        rows.append(SessionEvent(kind="vehicle_unresponsive", epoch=1, monotonic_ns=50 * NS, wall_utc=STAMP))
    else:
        i = next(i for i, row in enumerate(rows) if isinstance(row, Measurement) and row.signal_id == CURRENT)
        rows[i] = rows[i].model_copy(update={"value": 6} if mutation == "value" else {"freshness_deadline_ms": 99_999})
    changed = SessionRecording(header=header, records=rows)
    assert acquisition_fingerprint(changed) != snapshot.acquisition_fingerprint


def test_inspection_hash_and_parsed_records_share_exactly_one_captured_snapshot(tmp_path, monkeypatch):
    original = raw_control(tmp_path, "before")
    replacement = raw_control(tmp_path, "after", day=1).read_bytes()
    captured = original.read_bytes()
    real_read = Path.read_bytes
    calls = []

    def replace_after_read(path):
        data = real_read(path)
        if path == original:
            calls.append(1)
            path.write_bytes(replacement)
        return data

    monkeypatch.setattr(Path, "read_bytes", replace_after_read)
    result = inspect_source(original, hashlib.sha256(captured).hexdigest())
    assert calls == [1]
    assert result.sha256 == hashlib.sha256(captured).hexdigest()
    assert result.recording.header.session_id == "before"
    assert result.recording.integrity == "verified"


def test_window_builder_rejects_source_change_between_inspection_and_analysis(tmp_path, monkeypatch):
    import toyotascan.evidence.longitudinal_store as module
    path = raw_control(tmp_path, "before")
    snapshot = inspect_source(path)
    replacement = raw_control(tmp_path, "after", day=1).read_bytes()
    actual = module.investigate_battery

    def race(source, *args, **kwargs):
        source.write_bytes(replacement)
        return actual(source, *args, **kwargs)

    monkeypatch.setattr(module, "investigate_battery", race)
    with pytest.raises(ValueError, match="changed|outside"):
        make_history_window(path, selection(snapshot), raw_partition(snapshot))


def test_selected_windows_keep_whole_recording_bounds_and_acquisition_identity(tmp_path):
    path = raw_control(tmp_path)
    snapshot = inspect_source(path)
    group = raw_partition(snapshot)
    first = make_history_window(path, selection(snapshot, end_ns=10 * NS), group)
    later = make_history_window(path, selection(snapshot, start_ns=90 * NS), group)
    assert first.window_id != later.window_id
    assert first.acquisition_fingerprint == later.acquisition_fingerprint
    assert first.recording_start_utc_ns == later.recording_start_utc_ns == "1793491200123456789"
    assert first.recording_end_utc_ns == later.recording_end_utc_ns == "1793491300123456789"
    assert int(later.scope_start_utc_ns) - int(first.scope_start_utc_ns) == 90 * NS


def test_raw_context_deadlines_leave_missing_time_in_the_requested_denominator(tmp_path):
    path = raw_control(tmp_path, context_ms=1000)
    snapshot = inspect_source(path)
    result = make_history_window(path, selection(snapshot), raw_partition(snapshot))
    assert result.report.voltage_coverage.scope_s == 100
    assert sum(c.eligible_s for c in result.report.strata) == 1
    assert result.report.scope.end_ns - result.report.scope.start_ns == 100 * NS


@pytest.mark.parametrize("invalid", ["hash", "session", "epoch", "outside", "configuration", "symlink"])
def test_window_builder_rejects_unbound_raw_selection(tmp_path, invalid):
    path = raw_control(tmp_path)
    snapshot = inspect_source(path)
    chosen, group = selection(snapshot), raw_partition(snapshot)
    if invalid == "hash":
        chosen = chosen.model_copy(update={"expected_sha256": "0" * 64})
    elif invalid == "configuration":
        group = PARTITION
    elif invalid == "symlink":
        alias = tmp_path / "alias.jsonl"
        alias.symlink_to(path)
        path = alias
    else:
        field, value = {"session": ("session_id", "wrong"), "epoch": ("connection_epoch", 2),
                        "outside": ("end_ns", 100 * NS + 1)}[invalid]
        chosen = chosen.model_copy(update={"scope": chosen.scope.model_copy(update={field: value})})
    with pytest.raises(ValueError):
        make_history_window(path, chosen, group)


def saved_store(tmp_path):
    store = HistoryStore(tmp_path)
    baseline = accepted()
    store.save_partition(PARTITION)
    store.save_baseline(baseline)
    return store, baseline


def test_partition_assignments_are_immutable_and_all_conflicts_preflight_before_writes(tmp_path):
    store, baseline = saved_store(tmp_path)
    other = partition(label="Declared post-change configuration")
    store.save_partition(other)
    # A new source is first so incremental assignment would leak a reservation
    # before encountering a later conflict with an accepted original source.
    mixed = (window("new", -1, [cell(LOW, 50, 0), cell(HIGH, 50, 0)], group=other),
             *references(group=other)[1:])
    candidate = accepted(mixed, group=other)
    before = {p.name: p.read_bytes() for p in store.directory.glob("*.history.json")}
    with pytest.raises(ValueError, match="partition"):
        store.save_baseline(candidate)
    assert store.assignment(mixed[0].acquisition_fingerprint) is None
    assert {p.name: p.read_bytes() for p in store.directory.glob("*.history.json")} == before
    assert store.read_baseline(baseline.baseline_id) == baseline


def test_saved_results_revalidate_numerics_links_and_required_assignments(tmp_path):
    store, baseline = saved_store(tmp_path)
    run = comparison(baseline, (window("target", 10, [cell(LOW, 50, 10), cell(HIGH, 50, 30)]),))
    saved = store.save_comparison(run)
    assert store.read_comparison(run.comparison_id) == run
    payload = run.model_dump(mode="json")
    payload["comparison_id"] = ""
    payload["targets"][0]["blocks"][8]["matched_delta_mv"] = 999
    forged = HistoryComparison.model_validate(payload)
    with pytest.raises(ValueError):
        store.save_comparison(forged)
    forged_path = store.directory / f"{forged.comparison_id}.history.json"
    forged_path.write_text(forged.model_dump_json())
    with pytest.raises(ValueError):
        store.read_comparison(forged.comparison_id)
    forged_path.unlink()
    assignment = store.directory / f"ha-{run.targets[0].window.acquisition_fingerprint}.history.json"
    assignment.unlink()
    with pytest.raises(ValueError, match="assignment"):
        store.read_comparison(run.comparison_id)
    assert saved.exists()


def test_independent_processes_cannot_assign_one_acquisition_to_two_partitions(tmp_path):
    store = HistoryStore(tmp_path / "sessions")
    groups = [PARTITION, partition(label="Competing declaration")]
    for i, group in enumerate(groups):
        store.save_partition(group)
        (tmp_path / f"input-{i}.json").write_text(accepted(references(group=group), group=group).model_dump_json())
    script = """
import pathlib, sys, time
from toyotascan.evidence.longitudinal_records import AcceptedBaseline
from toyotascan.evidence.longitudinal_store import HistoryStore
folder, index = pathlib.Path(sys.argv[1]), sys.argv[2]
baseline = AcceptedBaseline.model_validate_json((folder / ('input-' + index + '.json')).read_bytes())
(folder / ('ready-' + index)).touch()
deadline = time.monotonic() + 10
while not (folder / 'go').exists():
    if time.monotonic() > deadline: raise RuntimeError('control rendezvous timed out')
    time.sleep(.01)
try:
    HistoryStore(folder / 'sessions').save_baseline(baseline)
except ValueError as error:
    print(str(error))
    sys.exit(3)
"""
    processes = [subprocess.Popen([sys.executable, "-B", "-c", script, str(tmp_path), str(i)],
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) for i in range(2)]
    try:
        deadline = time.monotonic() + 10
        while not all((tmp_path / f"ready-{i}").exists() for i in range(2)):
            assert time.monotonic() < deadline, "claim controls did not reach rendezvous"
            time.sleep(0.01)
        (tmp_path / "go").touch()
        outputs = [p.communicate(timeout=20) for p in processes]
        assert sorted(p.returncode for p in processes) == [0, 3], outputs
        loser = next(i for i, p in enumerate(processes) if p.returncode == 3)
        assert "partition" in outputs[loser][0]
        assignments = {store.assignment(w.acquisition_fingerprint) for w in references()}
        assert assignments == {groups[1 - loser].partition_id}
        assert len(store.index().baselines) == 1
    finally:
        for process in processes:
            if process.poll() is None:
                process.kill()
                process.wait()


@pytest.mark.parametrize("identity", ["../outside", "hb-" + "f" * 64 + "/bad", "hb-" + "g" * 64])
def test_store_rejects_path_escaping_identities(tmp_path, identity):
    with pytest.raises(ValueError):
        HistoryStore(tmp_path).read_baseline(identity)


def test_store_refuses_symlink_partition_evidence(tmp_path):
    store, baseline = saved_store(tmp_path)
    source = store.directory / f"{PARTITION.partition_id}.history.json"
    outside = tmp_path / "outside.json"
    outside.write_bytes(source.read_bytes())
    source.unlink()
    source.symlink_to(outside)
    with pytest.raises(ValueError, match="symlink"):
        store.read_baseline(baseline.baseline_id)


def test_failed_baseline_publication_leaves_only_conservative_assignments(tmp_path, monkeypatch):
    store = HistoryStore(tmp_path)
    baseline = accepted()
    store.save_partition(PARTITION)
    actual_write = store._write

    def fail_publication(identity, prefix, data):
        if prefix == "hb-":
            raise OSError("independent simulated disk failure before baseline publication")
        return actual_write(identity, prefix, data)

    monkeypatch.setattr(store, "_write", fail_publication)
    with pytest.raises(OSError, match="disk failure"):
        store.save_baseline(baseline)
    assert not list(store.directory.glob("hb-*.history.json"))
    assert not list(store.directory.glob("hc-*.history.json"))
    assert all(store.assignment(w.acquisition_fingerprint) == PARTITION.partition_id for w in baseline.references)
    monkeypatch.setattr(store, "_write", actual_write)
    store.save_baseline(baseline)
    assert store.read_baseline(baseline.baseline_id) == baseline


@pytest.mark.parametrize("consumer", ["backup", "reader"])
def test_restore_serializes_linked_history_publication_with_other_process_safe_users(tmp_path, monkeypatch, consumer):
    import os
    from toyotascan.recording.backup import create_backup, restore_backup
    store, baseline = saved_store(tmp_path / "source")
    run = comparison(baseline, (window("target", 10, [cell(LOW, 50, 10), cell(HIGH, 50, 30)]),))
    store.save_comparison(run)
    archive = tmp_path / "original.tar.gz"
    create_backup(tmp_path / "source", archive)
    destination = tmp_path / "destination"
    paused, resume, consumer_started = threading.Event(), threading.Event(), threading.Event()
    actual_link = os.link

    def pause_before_partition(source, target, *args, **kwargs):
        candidate = Path(target)
        if candidate.parent == destination / "drive-history" and candidate.name.startswith("hp-"):
            paused.set()
            if not resume.wait(timeout=10):
                raise RuntimeError("independent restore rendezvous timed out")
        return actual_link(source, target, *args, **kwargs)

    def consume():
        consumer_started.set()
        if consumer == "reader":
            return HistoryStore(destination).read_comparison(run.comparison_id)
        return create_backup(destination, tmp_path / "concurrent.tar.gz")

    monkeypatch.setattr(os, "link", pause_before_partition)
    with ThreadPoolExecutor(max_workers=2) as pool:
        restoring = pool.submit(restore_backup, archive, destination)
        try:
            assert paused.wait(timeout=5), "restore did not reach the publication boundary"
            observing = pool.submit(consume)
            assert consumer_started.wait(timeout=5)
            # A partially restored collection must not become a readable run
            # or a successfully completed but irrecoverable backup snapshot.
            time.sleep(0.2)
            assert not observing.done(), "history consumer observed partially restored links"
        finally:
            resume.set()
        restoring.result(timeout=5)
        observed = observing.result(timeout=5)
    if consumer == "reader":
        assert observed == run
    else:
        restore_backup(tmp_path / "concurrent.tar.gz", tmp_path / "recovered")
        assert HistoryStore(tmp_path / "recovered").read_comparison(run.comparison_id) == run


def test_raw_to_history_backup_restoration_reproduces_exact_inputs_scores_and_abstention(tmp_path):
    from toyotascan.recording.backup import create_backup, restore_backup
    folder = tmp_path / "source"
    folder.mkdir()
    sources = [raw_control(folder, f"reference-{i}", day=i) for i in range(3)]
    target = raw_control(folder, "target", day=3, context_ms=1000)
    originals = {p.name: p.read_bytes() for p in (*sources, target)}
    snapshots = [inspect_source(p) for p in sources]
    group = raw_partition(snapshots[0])
    refs = tuple(make_history_window(p, selection(s), group) for p, s in zip(sources, snapshots))
    baseline = accepted(refs, group=group)
    assert block(baseline).center_mv == pytest.approx(100)
    assert block(baseline).sample_sd_mv == 0
    target_snapshot = inspect_source(target)
    run = comparison(baseline, (make_history_window(target, selection(target_snapshot), group),))
    assert run.targets[0].support.scope_s == 100 and run.targets[0].support.matched_s == 1
    assert run.targets[0].support.fraction == 0.01
    assert run.targets[0].absence_reasons and block(run.targets[0]).matched_delta_mv is None
    store = HistoryStore(folder)
    store.save_partition(group)
    store.save_baseline(baseline)
    store.save_comparison(run)
    archive, restored = tmp_path / "backup.tar.gz", tmp_path / "restored"
    create_backup(folder, archive)
    restore_backup(archive, restored)
    restored_store = HistoryStore(restored)
    assert restored_store.read_baseline(baseline.baseline_id) == baseline
    assert restored_store.read_comparison(run.comparison_id) == run
    rebuilt_refs = tuple(make_history_window(restored / p.name, selection(s), group) for p, s in zip(sources, snapshots))
    rebuilt_baseline = accepted(rebuilt_refs, group=group)
    rebuilt_run = comparison(rebuilt_baseline, (make_history_window(restored / target.name, selection(target_snapshot), group),))
    assert rebuilt_baseline == baseline and rebuilt_run == run
    for name, data in originals.items():
        assert (restored / name).read_bytes() == (folder / name).read_bytes() == data


@pytest.mark.parametrize("mutation", ["missing-reference", "missing-other-vehicle", "altered-target", "missing-unused-partition"])
def test_history_gate_binds_the_archive_itself_to_every_original_file(tmp_path, mutation):
    """Self-consistent archive checksums cannot conceal an incomplete archive."""
    import io
    import tarfile
    from scripts.demo_drive_history import demonstrate
    from tools.dev.qa_support import history_demo_report
    folder = tmp_path / "demonstration"
    result = demonstrate(folder)
    clean = history_demo_report(folder)
    assert clean["history_demo_evidence_complete"], clean["errors"]
    archive = folder / "backup.tar.gz"
    with tarfile.open(archive, "r:gz") as tar:
        contents = {member.name: tar.extractfile(member).read() for member in tar.getmembers()}
    manifest = json.loads(contents["manifest.json"])
    member = {
        "missing-reference": "sessions/history-reference-1.jsonl",
        "missing-other-vehicle": "sessions/history-other-vehicle.jsonl",
        "altered-target": "sessions/history-observed-shift.jsonl",
    }.get(mutation)
    if mutation == "missing-unused-partition":
        baseline = AcceptedBaseline.model_validate_json((folder / "baseline.json").read_bytes())
        member = next(name for name in contents if name.startswith("drive-history/hp-")
                      and name != f"drive-history/{baseline.partition.partition_id}.history.json")
    if mutation == "altered-target":
        contents[member] += b"\n"
        manifest["files"][member] = hashlib.sha256(contents[member]).hexdigest()
    else:
        del contents[member]
        del manifest["files"][member]
    contents["manifest.json"] = (json.dumps(manifest, indent=1) + "\n").encode()
    with tarfile.open(archive, "w:gz") as tar:
        for name, data in contents.items():
            info = tarfile.TarInfo(name)
            info.size, info.mode, info.mtime = len(data), 0o600, 0
            tar.addfile(info, io.BytesIO(data))
    result["artifacts"]["backup.tar.gz"] = hashlib.sha256(archive.read_bytes()).hexdigest()
    (folder / "result.json").write_text(json.dumps(result, indent=1) + "\n")
    checked = history_demo_report(folder)
    assert not checked["history_demo_evidence_complete"]
    assert checked["errors"] and checked["artifacts"] == {}


def restore_fixture(tmp_path):
    from toyotascan.recording.backup import create_backup
    source = tmp_path / "source"
    store, baseline = saved_store(source)
    run = comparison(baseline, (window("target", 10, [cell(LOW, 50, 10), cell(HIGH, 50, 30)]),))
    store.save_comparison(run)
    raw_control(source)
    archive = tmp_path / "backup.tar.gz"
    manifest = create_backup(source, archive)
    return archive, manifest, baseline, run


def assert_only_complete_restored_files(destination, manifest):
    for path in destination.rglob("*"):
        if not path.is_file() or path.name == ".write.lock":
            continue
        relative = path.relative_to(destination).as_posix()
        member = relative if "/" in relative else "sessions/" + relative
        assert member in manifest["files"], f"unfinished staging or unknown file remains: {relative}"
        assert hashlib.sha256(path.read_bytes()).hexdigest() == manifest["files"][member]


@pytest.mark.parametrize("location", ["raw", "history"])
def test_partial_restore_write_cannot_publish_truncated_file_or_poison_retry(tmp_path, monkeypatch, location):
    import os
    import tempfile
    from toyotascan.recording.backup import restore_backup
    archive, manifest, _, run = restore_fixture(tmp_path)
    destination = tmp_path / "destination"
    actual_mkstemp, actual_fdopen = tempfile.mkstemp, os.fdopen
    interrupted_fds = set()
    interrupted = []

    def watch_staging(*args, **kwargs):
        fd, name = actual_mkstemp(*args, **kwargs)
        parent = destination if location == "raw" else destination / "drive-history"
        if Path(name).parent == parent and Path(name).name.startswith(".restore-") and not interrupted:
            interrupted_fds.add(fd)
        return fd, name

    class PartialWriter:
        def __init__(self, stream):
            self.stream = stream

        def __enter__(self):
            return self

        def __exit__(self, *args):
            self.stream.close()

        def write(self, data):
            self.stream.write(data[:max(1, len(data) // 2)])
            self.stream.flush()
            interrupted.append(True)
            raise OSError("independent partial-write interruption")

    def interrupt_writer(fd, *args, **kwargs):
        stream = actual_fdopen(fd, *args, **kwargs)
        if fd in interrupted_fds:
            interrupted_fds.remove(fd)
            return PartialWriter(stream)
        return stream

    monkeypatch.setattr(tempfile, "mkstemp", watch_staging)
    monkeypatch.setattr(os, "fdopen", interrupt_writer)
    with pytest.raises(OSError, match="partial-write interruption"):
        restore_backup(archive, destination)
    assert interrupted == [True]
    assert_only_complete_restored_files(destination, manifest)
    restore_backup(archive, destination)
    assert_only_complete_restored_files(destination, manifest)
    assert HistoryStore(destination).read_comparison(run.comparison_id) == run


@pytest.mark.parametrize("prefix", ["hp-", "ha-", "hb-", "hc-"])
def test_restore_interruption_before_each_graph_publication_has_safe_retry(tmp_path, monkeypatch, prefix):
    import os
    from toyotascan.recording.backup import restore_backup
    archive, manifest, baseline, run = restore_fixture(tmp_path)
    destination = tmp_path / "destination"
    actual_link = os.link
    interrupted = []

    def stop_before_publication(source, target, *args, **kwargs):
        target = Path(target)
        if target.parent == destination / "drive-history" and target.name.startswith(prefix) and not interrupted:
            interrupted.append(target)
            raise OSError("independent interruption before exclusive publication")
        return actual_link(source, target, *args, **kwargs)

    monkeypatch.setattr(os, "link", stop_before_publication)
    with pytest.raises(OSError, match="exclusive publication"):
        restore_backup(archive, destination)
    assert len(interrupted) == 1 and not interrupted[0].exists()
    assert_only_complete_restored_files(destination, manifest)
    visible = HistoryStore(destination).index()
    assert not visible.comparisons
    assert len(visible.baselines) == (1 if prefix == "hc-" else 0)
    restore_backup(archive, destination)
    assert_only_complete_restored_files(destination, manifest)
    assert HistoryStore(destination).read_baseline(baseline.baseline_id) == baseline
    assert HistoryStore(destination).read_comparison(run.comparison_id) == run


@pytest.mark.parametrize("fault", ["missing-partition", "missing-assignment", "missing-baseline",
                                  "wrong-assignment", "resealed-numerics", "unexpected-history-name"])
def test_archive_history_graph_is_preflighted_before_destination_state(tmp_path, fault):
    import io
    import tarfile
    from toyotascan.recording.backup import restore_backup
    archive, _, baseline, run = restore_fixture(tmp_path)
    with tarfile.open(archive, "r:gz") as tar:
        contents = {member.name: tar.extractfile(member).read() for member in tar.getmembers()}
    assignment_name = f"drive-history/ha-{baseline.references[0].acquisition_fingerprint}.history.json"
    baseline_name = f"drive-history/{baseline.baseline_id}.history.json"
    if fault.startswith("missing-"):
        name = {"missing-partition": f"drive-history/{PARTITION.partition_id}.history.json",
                "missing-assignment": assignment_name, "missing-baseline": baseline_name}[fault]
        del contents[name]
    elif fault == "wrong-assignment":
        assignment = json.loads(contents[assignment_name])
        assignment["partition_id"] = "hp-" + "f" * 64
        contents[assignment_name] = json.dumps(assignment).encode()
    elif fault == "resealed-numerics":
        payload = baseline.model_dump(mode="json")
        payload["baseline_id"] = ""
        payload["blocks"][8]["center_mv"] = 999
        forged = AcceptedBaseline.model_validate(payload)
        del contents[baseline_name]
        contents[f"drive-history/{forged.baseline_id}.history.json"] = forged.model_dump_json().encode()
        payload = run.model_dump(mode="json")
        payload.update(comparison_id="", baseline=forged.model_dump(mode="json"))
        forged_run = HistoryComparison.model_validate(payload)
        del contents[f"drive-history/{run.comparison_id}.history.json"]
        contents[f"drive-history/{forged_run.comparison_id}.history.json"] = forged_run.model_dump_json().encode()
    else:
        contents["drive-history/unreviewed.history.json"] = b"{}"
    manifest = json.loads(contents["manifest.json"])
    manifest["files"] = {name: hashlib.sha256(data).hexdigest() for name, data in contents.items()
                         if name not in {"manifest.json", "bookmarks.json"}}
    contents["manifest.json"] = json.dumps(manifest).encode()
    with tarfile.open(archive, "w:gz") as tar:
        for name, data in contents.items():
            info = tarfile.TarInfo(name)
            info.size, info.mode, info.mtime = len(data), 0o600, 0
            tar.addfile(info, io.BytesIO(data))
    destination = tmp_path / "uncreated-destination"
    with pytest.raises((ValueError, OSError)):
        restore_backup(archive, destination)
    assert not destination.exists(), "invalid graph created destination state before complete preflight"
