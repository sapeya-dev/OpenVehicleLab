"""Independent AR11 audit, revision, transition, and recovery controls.

All records are synthetic. Expected chronology, revision effects, and byte
preservation are authored here; implementation projections are not oracles.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time

import pytest
from pydantic import ValidationError

from toyotascan.evidence.maintenance import entry_bytes, head_for, project
from toyotascan.evidence.maintenance_records import (
    EvidenceSelection, MaintenanceEntry, MaintenanceHead, MaintenanceMutation,
    MaintenanceObservation, MaintenanceQuantity, ObservationInput, Occurrence,
    TransitionAccept, TransitionPreview, TransitionRequest, canonical_utc, instant_ns,
)
from toyotascan.evidence.maintenance_runtime import MaintenanceRuntime, guard_history_windows
from toyotascan.evidence.maintenance_store import MaintenanceStore
from toyotascan.evidence.longitudinal_store import HistoryStore, inspect_source
from toyotascan.recording.backup import create_backup, restore_backup

# These independent AR10 fixture builders author values and original synthetic
# recordings; no prior assertions or production-derived expected values are used.
from .test_longitudinal_controls import (
    BLOCKS, HIGH, LOW, NS, PARTITION, accepted, cell, configuration, partition,
    raw_control, references, selection, window,
)

VEHICLE = "synthetic-control"
STAMP = "2030-01-01T00:00:00Z"
BASE_NS = 1_793_491_200_000_000_000  # 2026-11-01T00:00:00Z


def observation(description="Independent observation", **changes):
    values = dict(kind="observation", occurred=Occurrence(precision="unknown"),
                  description=description, source="owner")
    values.update(changes)
    return MaintenanceObservation(**values)


def mutation(head, description="Independent observation", **changes):
    values = dict(expected_head_id=head.head_id, operation="create", actor="Independent reviewer",
                  observation=ObservationInput.model_validate(observation(description).model_dump(mode="json")))
    values.update(changes)
    return MaintenanceMutation(**values)


def append(store, description="Independent observation", *, vehicle=VEHICLE, head=None, **changes):
    head = store.read(vehicle).head if head is None else head
    values = dict(operation="create", actor="Independent reviewer", recorded_utc=STAMP,
                  observation=observation(description))
    values.update(changes)
    return store.append(vehicle, head.head_id, **values)


def ledger_paths(folder, vehicle=VEHICLE):
    prefix = "mv-" + hashlib.sha256(vehicle.encode()).hexdigest()
    directory = folder / "maintenance"
    return directory, directory / f"{prefix}.head.maintenance.json", prefix


def entry_path(folder, entry, vehicle=VEHICLE):
    directory, _, prefix = ledger_paths(folder, vehicle)
    return directory / f"{prefix}.{entry.entry_id}.maintenance.json"


def bytes_under(folder):
    return {p.relative_to(folder).as_posix(): p.read_bytes() for p in folder.rglob("*")
            if p.is_file() and p.name != ".write.lock"}


def test_occurrence_preserves_unknown_and_date_without_inventing_a_timezone():
    unknown = Occurrence(precision="unknown")
    calendar = Occurrence(precision="date", date="2026-11-01")
    assert unknown.date is None and unknown.instant_utc is None
    assert calendar.date == "2026-11-01" and calendar.instant_utc is None
    for invalid in (dict(precision="unknown", date="2026-11-01"),
                    dict(precision="date", date="2026-02-30"),
                    dict(precision="date", date="2026-11-01", instant_utc=STAMP),
                    dict(precision="instant", instant_utc="2026-11-01T00:00:00")):
        with pytest.raises(ValueError):
            Occurrence(**invalid)


def test_instant_normalization_has_exact_nanoseconds_and_is_timezone_invariant():
    first = Occurrence(precision="instant", instant_utc="2026-11-01T00:30:00.000000001Z")
    second = Occurrence(precision="instant", instant_utc="2026-10-31T23:30:00.000000001-01:00")
    assert first == second
    assert first.instant_utc == "2026-11-01T00:30:00.000000001Z"
    assert instant_ns(first.instant_utc) == BASE_NS + 1800 * NS + 1
    assert canonical_utc(canonical_utc("0001-01-01T00:00:00Z")) == "0001-01-01T00:00:00Z"


@pytest.mark.parametrize("stamp", ["9999-12-31T23:59:59-23:59", "0001-01-01T00:00:00+23:59",
                                    "2026-01-01T00:00:00+00:60", "2026-01-01T00:00:00.0000000001Z"])
def test_invalid_instant_range_is_a_validation_error(stamp):
    with pytest.raises(ValueError):
        Occurrence(precision="instant", instant_utc=stamp)


@pytest.mark.parametrize("basis,value", [("unknown", 1), ("measured", None), ("estimated", None),
                                         ("measured", float("nan")), ("estimated", float("inf"))])
def test_quantities_never_blur_unknown_with_a_numeric_value(basis, value):
    with pytest.raises(ValueError):
        MaintenanceQuantity(basis=basis, value=value, unit="km")


def test_unknown_quantity_is_distinct_from_not_recorded_and_zero():
    absent = observation()
    unknown = observation(odometer=MaintenanceQuantity(basis="unknown", value=None, unit="km"))
    zero = observation(odometer=MaintenanceQuantity(basis="measured", value=0, unit="km"))
    assert absent.odometer is None and unknown.odometer.value is None and zero.odometer.value == 0
    with pytest.raises(ValueError):
        observation(odometer=MaintenanceQuantity(basis="measured", value=-1, unit="km"))
    with pytest.raises(ValueError):
        observation(odometer=MaintenanceQuantity(basis="measured", value=1, unit="days"))


def test_correction_and_retraction_are_immutable_terminal_revisions(tmp_path):
    store = MaintenanceStore(tmp_path)
    first = append(store, "Original")
    original = first.entries[0]
    original_bytes = entry_path(tmp_path, original).read_bytes()
    corrected = append(store, "Corrected", operation="correct", target_entry_id=original.entry_id, reason="Transcription error")
    revised = corrected.entries[-1]
    assert len(corrected.items) == 1
    item = corrected.items[0]
    assert item.root_entry_id == original.entry_id and item.current_entry_id == revised.entry_id
    assert item.revision_ids == (original.entry_id, revised.entry_id)
    assert item.observation.description == "Corrected" and item.status == "active"
    retired = append(store, operation="retract", observation=None, target_entry_id=revised.entry_id, reason="Wrong event")
    tombstone = retired.entries[-1]
    item = retired.items[0]
    assert item.status == "retracted" and item.current_entry_id == tombstone.entry_id
    assert item.revision_ids == (original.entry_id, revised.entry_id, tombstone.entry_id)
    assert item.observation.description == "Corrected"
    assert retired.entries[0].observation.description == "Original"
    assert entry_path(tmp_path, original).read_bytes() == original_bytes


@pytest.mark.parametrize("operation", ["correct", "retract"])
def test_nonterminal_revision_cannot_fork_even_with_a_fresh_head(tmp_path, operation):
    store = MaintenanceStore(tmp_path)
    original = append(store).entries[0]
    append(store, "Correction A", operation="correct", target_entry_id=original.entry_id, reason="First correction")
    before = bytes_under(tmp_path)
    with pytest.raises((ValueError, RuntimeError)):
        append(store, "Competing correction", operation=operation,
               observation=observation("Competing correction") if operation == "correct" else None,
               target_entry_id=original.entry_id, reason="Stale revision target")
    assert bytes_under(tmp_path) == before


@pytest.mark.parametrize("operation", ["correct", "retract"])
def test_retracted_revision_cannot_be_implicitly_revived(tmp_path, operation):
    store = MaintenanceStore(tmp_path)
    first = append(store)
    retracted = append(store, operation="retract", observation=None, target_entry_id=first.entries[0].entry_id, reason="Withdrawn")
    before = bytes_under(tmp_path)
    with pytest.raises((ValueError, RuntimeError)):
        append(store, operation=operation, observation=observation() if operation == "correct" else None,
               target_entry_id=retracted.entries[-1].entry_id, reason="Attempted resurrection")
    assert bytes_under(tmp_path) == before


def test_entry_time_clock_step_never_reorders_the_audit_sequence(tmp_path):
    store = MaintenanceStore(tmp_path)
    append(store, "First recorded", recorded_utc="2030-01-02T00:00:00Z")
    later = append(store, "Later recorded after local clock correction", recorded_utc="2030-01-01T00:00:00Z",
                   observation=observation("Older occurrence", occurred=Occurrence(precision="date", date="1999-01-01")))
    assert [e.sequence for e in later.entries] == [1, 2]
    assert later.entries[0].recorded_utc > later.entries[1].recorded_utc
    assert later.entries[1].observation.occurred.date == "1999-01-01"


@pytest.mark.parametrize("fault", ["tail-edit", "delete-tail", "delete-head", "head-hash", "extra-entry-field"])
def test_whole_ledger_validation_detects_tail_and_head_corruption(tmp_path, fault):
    store = MaintenanceStore(tmp_path)
    append(store, "Original")
    ledger = append(store, "Final entry")
    path = entry_path(tmp_path, ledger.entries[-1])
    _, head_path, _ = ledger_paths(tmp_path)
    if fault == "delete-tail":
        path.unlink()
    elif fault == "delete-head":
        head_path.unlink()
    elif fault == "head-hash":
        payload = json.loads(head_path.read_bytes())
        payload["entries"][-1]["sha256"] = "0" * 64
        head_path.write_text(json.dumps(payload))
    else:
        payload = json.loads(path.read_bytes())
        if fault == "tail-edit":
            payload["observation"]["description"] = "Edited final entry"
        else:
            payload["unreviewed"] = "payload"
        path.write_text(json.dumps(payload))
    with pytest.raises((ValueError, OSError, RuntimeError)):
        store.read(VEHICLE)


def test_retained_head_detects_coherent_rollback_without_claiming_external_notarization(tmp_path):
    store = MaintenanceStore(tmp_path)
    first = append(store, "First")
    old = bytes_under(tmp_path)
    latest = append(store, "Second")
    for path in (tmp_path / "maintenance").iterdir():
        if path.is_file():
            path.unlink()
    for name, data in old.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    coherent = store.read(VEHICLE)
    assert coherent.head == first.head
    assert any("rollback" in limit.lower() for limit in coherent.limitations)
    with pytest.raises((ValueError, RuntimeError)):
        store.read(VEHICLE, expected_head_id=latest.head.head_id)
    with pytest.raises((ValueError, RuntimeError)):
        append(store, head=latest.head)


def test_foreign_vehicle_revision_cannot_be_a_correction_target(tmp_path):
    store = MaintenanceStore(tmp_path)
    foreign = append(store, vehicle="other-synthetic").entries[0]
    append(store)
    with pytest.raises((ValueError, RuntimeError)):
        append(store, operation="correct", target_entry_id=foreign.entry_id, reason="Wrong vehicle")


@pytest.mark.parametrize("fault", ["previous-entry", "previous-head", "sequence", "vehicle"])
def test_resealed_entries_cannot_break_chain_semantics(tmp_path, fault):
    store = MaintenanceStore(tmp_path)
    append(store, "First")
    ledger = append(store, "Second")
    payload = ledger.entries[-1].model_dump(mode="json")
    payload["entry_id"] = ""
    payload.update({"previous-entry": {"previous_entry_id": "me-" + "a" * 64},
                    "previous-head": {"previous_head_id": "mh-" + "b" * 64},
                    "sequence": {"sequence": 3}, "vehicle": {"vehicle_ref": "foreign"}}[fault])
    forged = MaintenanceEntry.model_validate(payload)
    entries = (ledger.entries[0], forged)
    with pytest.raises((ValueError, RuntimeError)):
        project(head_for(VEHICLE, entries), entries)


def test_uncommitted_entry_is_not_promoted_after_failed_head_publication(tmp_path, monkeypatch):
    store = MaintenanceStore(tmp_path)
    previous = append(store, "Committed first")
    _, head_path, _ = ledger_paths(tmp_path)
    actual_replace = os.replace
    attempts = []

    def interrupt_head(source, target, *args, **kwargs):
        if Path(target) == head_path:
            payload = json.loads(Path(source).read_bytes())
            if payload["count"] == 2:
                attempts.append(payload)
                raise OSError("independent crash before head publication")
        return actual_replace(source, target, *args, **kwargs)

    monkeypatch.setattr(os, "replace", interrupt_head)
    with pytest.raises(OSError, match="head publication"):
        append(store, "Pending second", head=previous.head)
    assert attempts and store.read(VEHICLE) == previous
    pending_id = attempts[0]["tail_entry_id"]
    assert all(pending_id not in name for name in store.committed_files())
    monkeypatch.setattr(os, "replace", actual_replace)
    retried = append(store, "Pending second", head=previous.head)
    assert retried.head.count == 2 and retried.entries[-1].entry_id == pending_id


def test_two_processes_with_one_expected_head_have_exactly_one_winner(tmp_path):
    store = MaintenanceStore(tmp_path / "sessions")
    empty = store.read(VEHICLE).head
    script = """
import pathlib,sys,time
from toyotascan.evidence.maintenance_records import MaintenanceObservation,Occurrence
from toyotascan.evidence.maintenance_store import MaintenanceStore
folder,index,head=sys.argv[1:]
folder=pathlib.Path(folder)
(folder/('ready-'+index)).touch()
deadline=time.monotonic()+10
while not (folder/'go').exists():
    if time.monotonic()>deadline: raise RuntimeError('independent rendezvous timed out')
    time.sleep(.01)
try:
    MaintenanceStore(folder/'sessions').append('synthetic-control',head,operation='create',actor='Reviewer',
        recorded_utc='2030-01-01T00:00:00Z',observation=MaintenanceObservation(kind='observation',
        occurred=Occurrence(precision='unknown'),description='Competitor '+index,source='owner'))
except (ValueError,RuntimeError):
    sys.exit(3)
"""
    processes = [subprocess.Popen([sys.executable, "-B", "-c", script, str(tmp_path), str(i), empty.head_id],
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) for i in range(2)]
    try:
        deadline = time.monotonic() + 10
        while not all((tmp_path / f"ready-{i}").exists() for i in range(2)):
            assert time.monotonic() < deadline, "workers did not reach independent rendezvous"
            time.sleep(0.01)
        (tmp_path / "go").touch()
        outputs = [p.communicate(timeout=20) for p in processes]
        assert sorted(p.returncode for p in processes) == [0, 3], outputs
        result = store.read(VEHICLE)
        assert result.head.count == 1 and len(result.items) == 1
        winner = next(i for i, p in enumerate(processes) if p.returncode == 0)
        assert result.items[0].observation.description == f"Competitor {winner}"
    finally:
        for process in processes:
            if process.poll() is None:
                process.kill()
                process.wait()


def runtime_fixture(folder, *, baseline=False):
    folder.mkdir(parents=True, exist_ok=True)
    history = HistoryStore(folder)
    history.save_partition(PARTITION)
    result = None
    if baseline:
        refs = tuple(window(f"historic-{i}", i, [cell(LOW, 50, 0), cell(HIGH, 50, 0)],
                            start_utc_ns=BASE_NS + i * 86400 * NS) for i in range(3))
        result = accepted(refs)
        history.save_baseline(result)
    anchor = raw_control(folder, "after-anchor", day=3)
    runtime = MaintenanceRuntime(folder, history_store=history)
    current = runtime.view(VEHICLE).ledger
    body = mutation(current.head, observation=ObservationInput.model_validate(observation(
        "Reported pack change", kind="replacement", components=("battery pack",),
        configuration_effect="reported_change", occurred=Occurrence(precision="date", date="2026-11-02")
    ).model_dump(mode="json")))
    view = runtime.mutate(VEHICLE, body, recorded_utc=STAMP)
    return runtime, anchor, view, result


def preview(runtime, path, view=None, *, previous=PARTITION, boundary="2026-11-02T12:00:00Z", **changes):
    view = runtime.view(VEHICLE) if view is None else view
    chosen = selection(inspect_source(path))
    values = dict(expected_head_id=view.ledger.head.head_id,
                  trigger_entry_id=next(item.current_entry_id for item in view.ledger.items if item.status == "active"),
                  from_partition_id=previous.partition_id, after_anchor=chosen, effective_at_utc=boundary,
                  label="After reported pack change", rationale="Independent transition control", actor="Reviewer")
    values.update(changes)
    return runtime.preview(VEHICLE, TransitionRequest(**values), created_utc=STAMP)


def accept_preview(runtime, proposed, *, recorded_utc=STAMP):
    return runtime.accept(VEHICLE, TransitionAccept(preview=proposed, preserve_historical_results_acknowledged=True),
                          recorded_utc=recorded_utc)


def test_transition_is_explicit_and_backdating_preserves_prior_results_and_assignments(tmp_path):
    runtime, anchor, view, baseline = runtime_fixture(tmp_path, baseline=True)
    original = {name: data for name, data in bytes_under(tmp_path).items() if name.startswith("drive-history/")}
    baseline_before = runtime.history.read_baseline(baseline.baseline_id)
    assert baseline_before == baseline
    assert all(runtime.history.assignment(w.acquisition_fingerprint) == PARTITION.partition_id
               for w in baseline.references)
    proposed = preview(runtime, anchor, view)
    assert any(i.kind == "baseline" and i.ref_id == baseline.baseline_id for i in proposed.impacts)
    assert any("date" in warning.lower() for warning in proposed.warnings)
    assert runtime.store.read(VEHICLE) == view.ledger  # preview is not a commit
    accepted_view = accept_preview(runtime, proposed)
    transition = accepted_view.ledger.entries[-1]
    assert transition.operation == "transition" and transition.transition == proposed
    assert transition.preserve_historical_results_acknowledged is True
    assert runtime.history.read_baseline(baseline.baseline_id) == baseline_before
    assert all((tmp_path / name).read_bytes() == data for name, data in original.items())
    assert runtime.history.assignment(proposed.anchor.acquisition_fingerprint) is None
    context = runtime.context("baseline", baseline.baseline_id)
    assert context.status == "review_required" and context.historical_result_preserved
    assert context.warnings


@pytest.mark.parametrize("action", ["correct", "retract"])
def test_later_trigger_revision_changes_do_not_rewrite_or_invalidate_committed_transition(tmp_path, action):
    runtime, anchor, view, _ = runtime_fixture(tmp_path)
    proposed = preview(runtime, anchor, view)
    committed = accept_preview(runtime, proposed)
    trigger = proposed.request.trigger_entry_id
    transition = committed.ledger.entries[-1]
    before = entry_path(tmp_path, transition).read_bytes()
    body = mutation(committed.ledger.head, operation=action,
                    observation=ObservationInput.model_validate(observation("Corrected assertion").model_dump(mode="json"))
                    if action == "correct" else None,
                    target_entry_id=trigger, reason="Later review of the assertion")
    result = runtime.mutate(VEHICLE, body, recorded_utc="2030-01-02T00:00:00Z")
    assert result.ledger.transition_ids == committed.ledger.transition_ids == (transition.entry_id,)
    assert result.ledger.entries[-2] == transition and result.warnings
    assert entry_path(tmp_path, transition).read_bytes() == before
    assert runtime.view(VEHICLE) == result


@pytest.mark.parametrize("fault", ["new-head", "raw-changed", "anchor-assigned", "forged-preview"])
def test_changed_state_or_resealed_preview_cannot_be_accepted(tmp_path, fault):
    runtime, anchor, view, _ = runtime_fixture(tmp_path)
    proposed = preview(runtime, anchor, view)
    if fault == "new-head":
        runtime.mutate(VEHICLE, mutation(view.ledger.head, "Another observation"), recorded_utc=STAMP)
    elif fault == "raw-changed":
        anchor.write_bytes(anchor.read_bytes() + b"\n")
    elif fault == "anchor-assigned":
        with runtime.history._lock():
            runtime.history._assign([(proposed.anchor.acquisition_fingerprint, PARTITION.partition_id)])
    else:
        payload = proposed.model_dump(mode="json")
        payload["preview_id"] = ""
        payload["warnings"] = ["Invented approval"]
        proposed = TransitionPreview.model_validate(payload)
    before = bytes_under(tmp_path)
    with pytest.raises((ValueError, RuntimeError, OSError)):
        accept_preview(runtime, proposed)
    assert bytes_under(tmp_path) == before


def test_single_vehicle_chain_cannot_fork_from_unrelated_manual_group(tmp_path):
    runtime, anchor, view, _ = runtime_fixture(tmp_path)
    first = preview(runtime, anchor, view)
    accept_preview(runtime, first)
    unrelated = partition(label="Unrelated existing group")
    runtime.history.save_partition(unrelated)
    later_anchor = raw_control(tmp_path, "later-anchor", day=5)
    before = bytes_under(tmp_path)
    for previous in (PARTITION, unrelated):
        with pytest.raises((ValueError, RuntimeError)):
            preview(runtime, later_anchor, previous=previous, boundary="2026-11-05T00:00:00Z")
    assert bytes_under(tmp_path) == before


@pytest.mark.parametrize("delta", [-1, 0])
def test_later_vehicle_transition_must_advance_the_boundary_strictly(tmp_path, delta):
    runtime, anchor, view, _ = runtime_fixture(tmp_path)
    first = preview(runtime, anchor, view, boundary="2026-11-02T12:00:00.000000001Z")
    accept_preview(runtime, first)
    later_anchor = raw_control(tmp_path, "later-anchor", day=5)
    boundary = "2026-11-02T12:00:00Z" if delta == -1 else "2026-11-02T12:00:00.000000001Z"
    with pytest.raises((ValueError, RuntimeError)):
        preview(runtime, later_anchor, previous=first.new_partition, boundary=boundary)


def test_guard_uses_whole_recording_bounds_and_exact_nanosecond_eras(tmp_path):
    runtime, anchor, view, _ = runtime_fixture(tmp_path)
    proposed = preview(runtime, anchor, view, boundary="2026-11-02T12:00:00.000000001Z")
    accept_preview(runtime, proposed)
    boundary = BASE_NS + 36 * 3600 * NS + 1
    before = window("before", 0, [cell(LOW, 50, 0), cell(HIGH, 50, 0)], start_utc_ns=boundary - 100 * NS)
    after = window("after", 0, [cell(LOW, 50, 0), cell(HIGH, 50, 0)],
                   start_utc_ns=boundary, group=proposed.new_partition)
    guard_history_windows(runtime.history, PARTITION, (before,))
    guard_history_windows(runtime.history, proposed.new_partition, (after,))
    crossing = window("crossing", 0, [cell(LOW, 50, 0), cell(HIGH, 50, 0)],
                      start_utc_ns=boundary - 1, before_ns=2, group=proposed.new_partition)
    assert int(crossing.scope_start_utc_ns) > boundary
    with pytest.raises(ValueError):
        guard_history_windows(runtime.history, proposed.new_partition, (crossing,))
    for group, chosen in ((PARTITION, after), (proposed.new_partition, before)):
        with pytest.raises(ValueError):
            guard_history_windows(runtime.history, group, (chosen,))


@pytest.mark.parametrize("era", ["before", "after", "mixed"])
def test_unrelated_manual_group_cannot_bypass_known_vehicle_eras(tmp_path, era):
    runtime, anchor, view, _ = runtime_fixture(tmp_path)
    proposed = preview(runtime, anchor, view)
    accept_preview(runtime, proposed)
    unrelated = partition(label="Unrelated manual group", configuration=proposed.new_partition.configuration)
    runtime.history.save_partition(unrelated)
    choices = {"before": (BASE_NS,), "after": (BASE_NS + 4 * 86400 * NS,),
               "mixed": (BASE_NS, BASE_NS + 4 * 86400 * NS)}[era]
    windows = tuple(window(f"unrelated-{i}", i, [cell(LOW, 50, 0), cell(HIGH, 50, 0)],
                           start_utc_ns=start, group=unrelated) for i, start in enumerate(choices))
    with pytest.raises(ValueError):
        guard_history_windows(runtime.history, unrelated, windows)


def test_failed_transition_head_leaves_reserved_group_unusable_even_after_restore(tmp_path, monkeypatch):
    folder = tmp_path / "source"
    runtime, anchor, view, _ = runtime_fixture(folder)
    proposed = preview(runtime, anchor, view)
    actual_append = runtime.store.append

    def interrupt_commit(*args, **kwargs):
        raise OSError("independent interruption after group publication")

    monkeypatch.setattr(runtime.store, "append", interrupt_commit)
    with pytest.raises(OSError, match="group publication"):
        accept_preview(runtime, proposed)
    assert runtime.store.read(VEHICLE) == view.ledger
    assert runtime.history.read_partition(proposed.new_partition.partition_id) == proposed.new_partition
    test_window = window("after", 0, [cell(LOW, 50, 0), cell(HIGH, 50, 0)],
                         start_utc_ns=BASE_NS + 4 * 86400 * NS, group=proposed.new_partition)
    with pytest.raises(ValueError):
        guard_history_windows(runtime.history, proposed.new_partition, (test_window,))
    later_anchor = raw_control(folder, "later-anchor", day=5)
    with pytest.raises(ValueError):
        preview(runtime, later_anchor, previous=proposed.new_partition,
                boundary="2026-11-05T00:00:00Z", label="Attempted chain from pending group")
    archive, restored = tmp_path / "backup.tar.gz", tmp_path / "restored"
    create_backup(folder, archive)
    restore_backup(archive, restored)
    restored_history = HistoryStore(restored)
    with pytest.raises(ValueError):
        guard_history_windows(restored_history, proposed.new_partition, (test_window,))
    with pytest.raises(ValueError):
        preview(MaintenanceRuntime(restored, history_store=restored_history), restored / later_anchor.name,
                previous=proposed.new_partition, boundary="2026-11-05T00:00:00Z",
                label="Attempted chain from restored pending group")
    monkeypatch.setattr(runtime.store, "append", actual_append)
    committed = accept_preview(runtime, proposed)
    assert len(committed.ledger.transition_ids) == 1
    guard_history_windows(runtime.history, proposed.new_partition, (test_window,))


def test_transition_cannot_adopt_a_preexisting_manual_group_with_identical_metadata(tmp_path):
    runtime, anchor, view, _ = runtime_fixture(tmp_path)
    proposed = preview(runtime, anchor, view)
    runtime.history.save_partition(proposed.new_partition)
    before = bytes_under(tmp_path)
    with pytest.raises(ValueError):
        accept_preview(runtime, proposed)
    assert runtime.store.read(VEHICLE) == view.ledger
    assert bytes_under(tmp_path) == before
    assert not list(runtime.history.directory.glob("ht-*.history.json"))


def test_pending_retry_must_match_the_full_preview_even_when_new_group_id_is_identical(tmp_path, monkeypatch):
    runtime, anchor, view, _ = runtime_fixture(tmp_path)
    original = preview(runtime, anchor, view)
    alternative = preview(runtime, anchor, view, boundary="2026-11-02T12:00:01Z")
    assert alternative.new_partition == original.new_partition
    assert alternative.preview_id != original.preview_id
    actual_append = runtime.store.append

    def stop_before_head(*args, **kwargs):
        raise OSError("independent interrupted alternative preview")

    monkeypatch.setattr(runtime.store, "append", stop_before_head)
    with pytest.raises(OSError, match="alternative preview"):
        accept_preview(runtime, alternative)
    monkeypatch.setattr(runtime.store, "append", actual_append)
    before = bytes_under(tmp_path)
    with pytest.raises(RuntimeError):
        accept_preview(runtime, original)
    assert runtime.store.read(VEHICLE) == view.ledger
    assert bytes_under(tmp_path) == before
    retried = accept_preview(runtime, alternative)
    assert retried.ledger.entries[-1].transition == alternative


def test_transition_marker_preserves_preexisting_ar10_partition_identity_and_bytes():
    # Captured before the optional AR11 field was introduced; this is an
    # immutable compatibility oracle, not a newly regenerated baseline.
    assert PARTITION.partition_id == "hp-e5a6126ee42dc4bb0e71531f50a075a582cec3f1499eeeb4706c2e260084c124"
    raw = PARTITION.model_dump_json(indent=1).encode()
    assert hashlib.sha256(raw).hexdigest() == "91d5fba1490f1063a9f403d93cc4d8a66e7efcb463819ebab8da30c7f2b1f761"
    assert "maintenance_transition_required" not in json.loads(raw)
    assert type(PARTITION).model_validate_json(raw) == PARTITION


@pytest.mark.parametrize("deleted", ["reservation", "source-group"])
def test_pending_transition_graph_cannot_lose_a_required_link_before_backup_or_restore(tmp_path, monkeypatch, deleted):
    import io
    import tarfile
    folder = tmp_path / "source"
    runtime, anchor, view, _ = runtime_fixture(folder)
    proposed = preview(runtime, anchor, view)

    def stop_before_head(*args, **kwargs):
        raise OSError("independent pending-graph interruption")

    monkeypatch.setattr(runtime.store, "append", stop_before_head)
    with pytest.raises(OSError, match="pending-graph"):
        accept_preview(runtime, proposed)
    archive = tmp_path / "valid-pending.tar.gz"
    create_backup(folder, archive)
    name = f"ht-{proposed.new_partition.partition_id.removeprefix('hp-')}.history.json" if deleted == "reservation" \
        else f"{proposed.from_partition.partition_id}.history.json"
    (runtime.history.directory / name).unlink()
    if deleted == "reservation":
        with pytest.raises((ValueError, OSError)):
            runtime.history.read_partition(proposed.new_partition.partition_id)
        refs = tuple(window(f"unaccepted-{i}", i, [cell(LOW, 50, 0), cell(HIGH, 50, 0)],
                            start_utc_ns=BASE_NS + (5 + i) * 86400 * NS, group=proposed.new_partition)
                     for i in range(3))
        with pytest.raises((ValueError, OSError)):
            runtime.history.save_baseline(accepted(refs, group=proposed.new_partition))
    with pytest.raises((ValueError, OSError)):
        create_backup(folder, tmp_path / "invalid-pending.tar.gz")
    assert runtime.store.read(VEHICLE) == view.ledger
    with tarfile.open(archive, "r:gz") as tar:
        contents = {member.name: tar.extractfile(member).read() for member in tar.getmembers()}
    member = "drive-history/" + name
    del contents[member]
    manifest = json.loads(contents["manifest.json"])
    del manifest["files"][member]
    contents["manifest.json"] = json.dumps(manifest).encode()
    with tarfile.open(archive, "w:gz") as tar:
        for member, data in contents.items():
            info = tarfile.TarInfo(member)
            info.size, info.mode, info.mtime = len(data), 0o600, 0
            tar.addfile(info, io.BytesIO(data))
    destination = tmp_path / "uncreated-restoration"
    with pytest.raises((ValueError, OSError, RuntimeError)):
        restore_backup(archive, destination)
    assert not destination.exists()


def test_reservation_before_target_publication_remains_recoverable_after_restore(tmp_path, monkeypatch):
    folder = tmp_path / "source"
    runtime, anchor, view, _ = runtime_fixture(folder)
    proposed = preview(runtime, anchor, view)
    actual_save = runtime.history.save_partition

    def stop_before_target(group):
        if group == proposed.new_partition:
            raise OSError("independent interruption before target group")
        return actual_save(group)

    monkeypatch.setattr(runtime.history, "save_partition", stop_before_target)
    with pytest.raises(OSError, match="before target group"):
        accept_preview(runtime, proposed)
    assert not (runtime.history.directory / f"{proposed.new_partition.partition_id}.history.json").exists()
    assert (runtime.history.directory / f"ht-{proposed.new_partition.partition_id.removeprefix('hp-')}.history.json").is_file()
    archive, restored = tmp_path / "pending.tar.gz", tmp_path / "restored"
    create_backup(folder, archive)
    restore_backup(archive, restored)
    recovered = MaintenanceRuntime(restored)
    assert recovered.store.read(VEHICLE) == view.ledger
    result = accept_preview(recovered, proposed)
    assert result.ledger.entries[-1].transition == proposed
    assert recovered.history.read_partition(proposed.new_partition.partition_id) == proposed.new_partition


@pytest.mark.parametrize("fault", ["missing-head-prefix", "forged-trigger"])
def test_pending_reservation_must_bind_a_real_historical_head_and_active_trigger(tmp_path, monkeypatch, fault):
    runtime, anchor, view, _ = runtime_fixture(tmp_path / "source")
    proposed = preview(runtime, anchor, view)

    def stop_before_head(*args, **kwargs):
        raise OSError("independent historical-prefix interruption")

    monkeypatch.setattr(runtime.store, "append", stop_before_head)
    with pytest.raises(OSError, match="historical-prefix"):
        accept_preview(runtime, proposed)
    payload = proposed.model_dump(mode="json")
    payload["preview_id"] = ""
    key, value = ("expected_head_id", "mh-" + "1" * 64) if fault == "missing-head-prefix" \
        else ("trigger_entry_id", "me-" + "2" * 64)
    payload["request"][key] = value
    forged = TransitionPreview.model_validate(payload)
    reservation = runtime.history.directory / f"ht-{proposed.new_partition.partition_id.removeprefix('hp-')}.history.json"
    reservation.write_text(forged.model_dump_json(indent=1))
    assert runtime.store.read(VEHICLE) == view.ledger
    with pytest.raises((ValueError, RuntimeError)):
        create_backup(runtime.sessions_dir, tmp_path / "invalid.tar.gz")
    with pytest.raises((ValueError, RuntimeError)):
        runtime.view(VEHICLE)


def test_pending_preview_remains_historically_valid_after_later_correction_but_cannot_be_promoted(tmp_path, monkeypatch):
    folder = tmp_path / "source"
    runtime, anchor, view, _ = runtime_fixture(folder)
    proposed = preview(runtime, anchor, view)
    actual_append = runtime.store.append

    def stop_before_head(*args, **kwargs):
        raise OSError("independent pending correction control")

    monkeypatch.setattr(runtime.store, "append", stop_before_head)
    with pytest.raises(OSError, match="pending correction"):
        accept_preview(runtime, proposed)
    monkeypatch.setattr(runtime.store, "append", actual_append)
    revised = runtime.mutate(VEHICLE, mutation(view.ledger.head, operation="correct",
        target_entry_id=proposed.request.trigger_entry_id, reason="Later review before acceptance",
        observation=ObservationInput.model_validate(observation("Corrected after interrupted acceptance").model_dump(mode="json"))),
        recorded_utc="2030-01-02T00:00:00Z")
    assert not revised.ledger.transition_ids
    archive, restored = tmp_path / "valid-stale-reservation.tar.gz", tmp_path / "restored"
    create_backup(folder, archive)
    restore_backup(archive, restored)
    recovered = MaintenanceRuntime(restored)
    assert recovered.view(VEHICLE) == revised
    with pytest.raises(RuntimeError):
        accept_preview(recovered, proposed)
    assert recovered.store.read(VEHICLE) == revised.ledger


@pytest.mark.parametrize("fault", ["foreign-vehicle", "changed-hash", "wrong-id", "duplicate-link"])
def test_evidence_mutation_cannot_cross_vehicle_hash_or_identity(tmp_path, fault):
    runtime, anchor, view, _ = runtime_fixture(tmp_path)
    snapshot = inspect_source(anchor)
    chosen = EvidenceSelection(kind="recording", ref_id="after-anchor", expected_sha256=snapshot.sha256)
    vehicle = VEHICLE
    if fault == "foreign-vehicle":
        other = partition(configuration=configuration(vehicle_ref="other-synthetic"))
        runtime.history.save_partition(other)
        vehicle = "other-synthetic"
        view = runtime.view(vehicle)
    elif fault == "changed-hash":
        chosen = chosen.model_copy(update={"expected_sha256": "0" * 64})
    elif fault == "wrong-id":
        chosen = chosen.model_copy(update={"ref_id": "missing-identity"})
    links = (chosen, chosen) if fault == "duplicate-link" else (chosen,)
    fields = ObservationInput.model_validate(observation("Linked observation").model_dump(mode="json"))
    fields = fields.model_copy(update={"evidence": links})
    before = bytes_under(tmp_path)
    with pytest.raises((ValueError, RuntimeError, OSError)):
        runtime.mutate(vehicle, mutation(view.ledger.head, observation=fields), recorded_utc=STAMP)
    assert bytes_under(tmp_path) == before


@pytest.mark.parametrize("fault", ["changed", "missing"])
def test_current_evidence_availability_does_not_rewrite_immutable_entry(tmp_path, fault):
    runtime, anchor, view, _ = runtime_fixture(tmp_path)
    snapshot = inspect_source(anchor)
    fields = ObservationInput.model_validate(observation("Linked observation").model_dump(mode="json"))
    fields = fields.model_copy(update={"evidence": (
        EvidenceSelection(kind="recording", ref_id="after-anchor", expected_sha256=snapshot.sha256),)})
    linked = runtime.mutate(VEHICLE, mutation(view.ledger.head, observation=fields), recorded_utc=STAMP)
    entry = linked.ledger.entries[-1]
    before = entry_path(tmp_path, entry).read_bytes()
    if fault == "changed":
        anchor.write_bytes(anchor.read_bytes() + b"\n")
    else:
        anchor.unlink()
    reopened = runtime.view(VEHICLE)
    status, = reopened.evidence_availability
    assert status.status == fault and status.reason
    assert reopened.warnings
    assert reopened.ledger == linked.ledger
    assert entry_path(tmp_path, entry).read_bytes() == before


def discovery_recording(folder, sid, *, vehicle=VEHICLE, fault=None):
    """Create distinct raw identities without borrowing catalogue expectations."""
    from .test_battery_controls import Recording
    raw = Recording(sid)
    raw.header = raw.header.model_copy(update={"vehicle": raw.header.vehicle.model_copy(update={
        "pseudonym": vehicle, "synthetic": fault != "not-synthetic"})})
    raw.context()
    raw.sweep(0, 100)
    if fault == "bad-unit":
        raw.records[1] = raw.records[1].model_copy(update={"unit": "V"})
    elif fault == "foreign-provenance":
        first = raw.records[1]
        raw.records[1] = first.model_copy(update={"provenance": first.provenance.model_copy(
            update={"session_id": "another-recording"})})
    path = raw.write(folder, 100 * NS)
    if fault == "wrong-filename":
        path = path.rename(folder / "alias.jsonl")
    elif fault == "unclean":
        lines = path.read_text().splitlines()
        footer = json.loads(lines[-1])
        footer["ended_cleanly"] = False
        lines[-1] = json.dumps(footer)
        path.write_text("\n".join(lines) + "\n")
    return path


def deny_unrelated_raw_reads(monkeypatch, paths):
    """Allow inexpensive header reads; fail if an unrelated payload is read."""
    forbidden = set(paths)
    original = Path.read_bytes
    observed = []

    def read_bytes(path):
        observed.append(path)
        assert path not in forbidden, f"unrelated recording payload was read: {path.name}"
        return original(path)

    monkeypatch.setattr(Path, "read_bytes", read_bytes)
    return observed


@pytest.mark.parametrize("identity_source", ["ledger", "partition", "case", "recording"])
def test_vehicle_discovery_and_edit_skip_unrelated_recording_payloads(tmp_path, monkeypatch, identity_source):
    runtime = MaintenanceRuntime(tmp_path)
    primary = None
    if identity_source == "ledger":
        append(runtime.store, "Already recorded identity")
    elif identity_source == "partition":
        runtime.history.save_partition(PARTITION)
    else:
        primary = discovery_recording(tmp_path, "selected-identity")
        if identity_source == "case":
            from toyotascan.evidence.cases import WindowSpec, make_case
            from toyotascan.evidence.trip import derive_trip
            case = make_case(derive_trip([primary]), {"selected-identity": primary}, [
                WindowSpec(session_id="selected-identity", connection_epoch=1,
                           start_ns=0, end_ns=50 * NS, role="comparison", label="First half"),
                WindowSpec(session_id="selected-identity", connection_epoch=1,
                           start_ns=50 * NS, end_ns=100 * NS, role="symptom", label="Second half"),
            ], title="Retained case identity", complaint="Synthetic identity control")
            runtime.cases.save(case)
            primary.unlink()  # A verified case snapshot is sufficient on its own.
    unrelated = [discovery_recording(tmp_path, f"unrelated-{i}", vehicle=f"other-vehicle-{i}")
                 for i in range(3)]
    reads = deny_unrelated_raw_reads(monkeypatch, unrelated)
    initial = runtime.view(VEHICLE)
    made = runtime.mutate(VEHICLE, mutation(initial.ledger.head, "New owner observation"), recorded_utc=STAMP)
    assert made.ledger.head.vehicle_ref == VEHICLE
    assert made.ledger.head.count == initial.ledger.head.count + 1
    assert made.ledger.items[-1].observation.description == "New owner observation"
    assert runtime.view(VEHICLE) == made
    if identity_source == "recording":
        assert primary in reads  # Matching raw-only identity must still be verified.
    else:
        assert not any(path.suffix == ".jsonl" for path in reads)


def test_unknown_vehicle_is_rejected_without_analyzing_other_vehicle_payloads(tmp_path, monkeypatch):
    unrelated = discovery_recording(tmp_path, "other-identity", vehicle="other-vehicle")
    runtime = MaintenanceRuntime(tmp_path)
    current = runtime.store.read(VEHICLE)
    before = bytes_under(tmp_path)
    deny_unrelated_raw_reads(monkeypatch, [unrelated])
    with pytest.raises(FileNotFoundError, match="unknown"):
        runtime.view(VEHICLE)
    with pytest.raises(FileNotFoundError, match="unknown"):
        runtime.mutate(VEHICLE, mutation(current.head), recorded_utc=STAMP)
    assert not runtime.store.vehicles()
    monkeypatch.undo()
    assert bytes_under(tmp_path) == before


@pytest.mark.parametrize("fault", ["bad-unit", "foreign-provenance", "not-synthetic", "wrong-filename", "unclean"])
def test_raw_only_vehicle_requires_complete_original_source_eligibility(tmp_path, fault):
    discovery_recording(tmp_path, "selected-identity", fault=fault)
    runtime = MaintenanceRuntime(tmp_path)
    before = bytes_under(tmp_path)
    with pytest.raises(FileNotFoundError, match="unknown"):
        runtime.view(VEHICLE)
    assert bytes_under(tmp_path) == before


@pytest.mark.parametrize("fault", ["changed", "missing"])
def test_fast_vehicle_lookup_rechecks_selected_links_and_discloses_old_links(tmp_path, monkeypatch, fault):
    runtime, selected, initial, _ = runtime_fixture(tmp_path)
    digest = hashlib.sha256(selected.read_bytes()).hexdigest()
    fields = ObservationInput.model_validate(observation("Selected evidence").model_dump(mode="json"))
    fields = fields.model_copy(update={"evidence": (
        EvidenceSelection(kind="recording", ref_id="after-anchor", expected_sha256=digest),)})
    unrelated = discovery_recording(tmp_path, "other-identity", vehicle="other-vehicle")
    reads = deny_unrelated_raw_reads(monkeypatch, [unrelated])
    linked = runtime.mutate(VEHICLE, mutation(initial.ledger.head, observation=fields), recorded_utc=STAMP)
    assert selected in reads and linked.evidence_availability[0].status == "verified"
    if fault == "changed":
        selected.write_bytes(selected.read_bytes() + b"\n")
    else:
        selected.unlink()
    ledger_files = {path: path.read_bytes() for path in runtime.store.directory.iterdir()}
    reopened = runtime.view(VEHICLE)
    assert reopened.ledger == linked.ledger
    assert reopened.evidence_availability[0].status == fault and reopened.warnings
    with pytest.raises((FileNotFoundError, ValueError)):
        runtime.mutate(VEHICLE, mutation(linked.ledger.head, observation=fields), recorded_utc=STAMP)
    assert {path: path.read_bytes() for path in runtime.store.directory.iterdir()} == ledger_files


@pytest.mark.parametrize("fault", ["entry-edited", "tail-missing", "head-missing"])
def test_fast_vehicle_lookup_never_bypasses_current_ledger_validation(tmp_path, monkeypatch, fault):
    runtime, _, view, _ = runtime_fixture(tmp_path)
    unrelated = discovery_recording(tmp_path, "other-identity", vehicle="other-vehicle")
    target = entry_path(tmp_path, view.ledger.entries[-1])
    if fault == "entry-edited":
        data = json.loads(target.read_bytes())
        data["observation"]["description"] = "Altered final observation"
        target.write_text(json.dumps(data))
    elif fault == "tail-missing":
        target.unlink()
    else:
        ledger_paths(tmp_path)[1].unlink()
    before = bytes_under(tmp_path)
    deny_unrelated_raw_reads(monkeypatch, [unrelated])
    with pytest.raises((ValueError, OSError, RuntimeError)):
        runtime.view(VEHICLE)
    with pytest.raises((ValueError, OSError, RuntimeError)):
        runtime.mutate(VEHICLE, mutation(view.ledger.head), recorded_utc=STAMP)
    monkeypatch.undo()
    assert bytes_under(tmp_path) == before


def test_catalogue_reuses_verified_candidate_snapshot_without_reopening_raw(tmp_path, monkeypatch):
    path = discovery_recording(tmp_path, "catalogue-identity")
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    original = Path.read_bytes
    reads = []

    def read_bytes(candidate):
        if candidate == path:
            reads.append(candidate)
        return original(candidate)

    monkeypatch.setattr(Path, "read_bytes", read_bytes)
    catalogue = MaintenanceRuntime(tmp_path).catalogue()
    assert not catalogue.excluded
    evidence, = catalogue.evidence
    candidate, = catalogue.recordings
    assert evidence.vehicle_ref == candidate.configuration.vehicle_ref == VEHICLE
    assert evidence.ref_id == candidate.source.session_id == "catalogue-identity"
    assert evidence.sha256 == candidate.source.sha256 == digest
    assert len(reads) == 2  # One source snapshot plus its hash-bound AR07 validation.


def test_backup_roundtrip_preserves_ledger_transitions_and_raw_bytes(tmp_path):
    folder = tmp_path / "source"
    runtime, anchor, view, baseline = runtime_fixture(folder, baseline=True)
    accepted_view = accept_preview(runtime, preview(runtime, anchor, view))
    originals = bytes_under(folder)
    archive, restored = tmp_path / "backup.tar.gz", tmp_path / "restored"
    create_backup(folder, archive)
    restore_backup(archive, restored)
    reopened = MaintenanceRuntime(restored).view(VEHICLE)
    assert reopened == accepted_view
    assert HistoryStore(restored).read_baseline(baseline.baseline_id) == baseline
    for name, data in originals.items():
        assert (restored / name).read_bytes() == (folder / name).read_bytes() == data


def test_restoring_a_different_retained_head_never_rewinds_current_history(tmp_path):
    folder = tmp_path / "sessions"
    store = MaintenanceStore(folder)
    append(store, "Before backup")
    archive = tmp_path / "old.tar.gz"
    create_backup(folder, archive)
    latest = append(store, "After backup")
    before = bytes_under(folder)
    with pytest.raises((ValueError, OSError, RuntimeError)):
        restore_backup(archive, folder)
    assert bytes_under(folder) == before
    assert store.read(VEHICLE, expected_head_id=latest.head.head_id) == latest


def test_restore_head_is_published_after_complete_entries_and_retry_recovers(tmp_path, monkeypatch):
    source = tmp_path / "source"
    store = MaintenanceStore(source)
    append(store, "First")
    ledger = append(store, "Last")
    archive, destination = tmp_path / "backup.tar.gz", tmp_path / "destination"
    create_backup(source, archive)
    _, target_head, _ = ledger_paths(destination)
    actual_link = os.link
    attempted = []

    def stop_before_head(staging, target, *args, **kwargs):
        if Path(target) == target_head and not attempted:
            attempted.append(Path(staging).read_bytes())
            for entry in ledger.entries:
                assert entry_path(destination, entry).read_bytes() == entry_path(source, entry).read_bytes()
            raise OSError("independent interruption before restored head")
        return actual_link(staging, target, *args, **kwargs)

    monkeypatch.setattr(os, "link", stop_before_head)
    with pytest.raises(OSError, match="restored head"):
        restore_backup(archive, destination)
    assert attempted and not target_head.exists()
    assert not list(destination.rglob(".restore-*"))
    with pytest.raises((ValueError, OSError, RuntimeError)):
        MaintenanceStore(destination).read(VEHICLE)
    restore_backup(archive, destination)
    assert MaintenanceStore(destination).read(VEHICLE) == ledger


def test_backup_excludes_valid_but_uncommitted_orphan_entries(tmp_path):
    source = tmp_path / "source"
    store = MaintenanceStore(source)
    ledger = append(store, "Committed")
    pending = MaintenanceEntry(vehicle_ref=VEHICLE, sequence=2,
        previous_entry_id=ledger.entries[-1].entry_id, previous_head_id=ledger.head.head_id,
        recorded_utc=STAMP, actor="Reviewer", operation="create", observation=observation("Orphan"))
    path = entry_path(source, pending)
    path.write_bytes(entry_bytes(pending))
    assert store.read(VEHICLE) == ledger
    archive, destination = tmp_path / "backup.tar.gz", tmp_path / "destination"
    manifest = create_backup(source, archive)
    assert not any(pending.entry_id in name for name in manifest["files"])
    restore_backup(archive, destination)
    assert MaintenanceStore(destination).read(VEHICLE) == ledger
    assert not entry_path(destination, pending).exists()


@pytest.mark.parametrize("fault", ["missing-tail", "head-list-shortened", "missing-reservation", "missing-new-group",
                                  "uncommitted-entry", "wrong-vehicle-head"])
def test_restore_rejects_rebound_malformed_ledger_graph_before_creating_destination(tmp_path, fault):
    import io
    import tarfile
    source = tmp_path / "source"
    runtime, anchor, view, _ = runtime_fixture(source)
    proposed = preview(runtime, anchor, view)
    committed = accept_preview(runtime, proposed).ledger
    archive = tmp_path / "backup.tar.gz"
    create_backup(source, archive)
    with tarfile.open(archive, "r:gz") as tar:
        contents = {member.name: tar.extractfile(member).read() for member in tar.getmembers()}
    _, head_path, _ = ledger_paths(source)
    head_name = "maintenance/" + head_path.name
    if fault == "missing-tail":
        del contents["maintenance/" + entry_path(source, committed.entries[-1]).name]
    elif fault == "head-list-shortened":
        shortened = head_for(VEHICLE, committed.entries[:-1])
        # A complete remaining entry is still present but no longer committed.
        contents[head_name] = (json.dumps(shortened.model_dump(mode="json"), sort_keys=True,
                                         separators=(",", ":"), ensure_ascii=True) + "\n").encode()
    elif fault == "missing-reservation":
        del contents[f"drive-history/ht-{proposed.new_partition.partition_id.removeprefix('hp-')}.history.json"]
    elif fault == "missing-new-group":
        del contents[f"drive-history/{proposed.new_partition.partition_id}.history.json"]
    elif fault == "wrong-vehicle-head":
        payload = committed.head.model_dump(mode="json")
        payload.update(head_id="", vehicle_ref="other-synthetic")
        foreign = MaintenanceHead.model_validate(payload)
        contents[head_name] = (json.dumps(foreign.model_dump(mode="json"), sort_keys=True,
                                         separators=(",", ":"), ensure_ascii=True) + "\n").encode()
    else:
        orphan = MaintenanceEntry(vehicle_ref=VEHICLE, sequence=3,
            previous_entry_id=committed.entries[-1].entry_id, previous_head_id=committed.head.head_id,
            recorded_utc=STAMP, actor="Reviewer", operation="create", observation=observation("Uncommitted"))
        contents["maintenance/" + entry_path(source, orphan).name] = entry_bytes(orphan)
    manifest = json.loads(contents["manifest.json"])
    manifest["files"] = {name: hashlib.sha256(data).hexdigest() for name, data in contents.items()
                         if name not in {"manifest.json", "bookmarks.json"}}
    contents["manifest.json"] = json.dumps(manifest).encode()
    with tarfile.open(archive, "w:gz") as tar:
        for name, data in contents.items():
            info = tarfile.TarInfo(name)
            info.size, info.mode, info.mtime = len(data), 0o600, 0
            tar.addfile(info, io.BytesIO(data))
    destination = tmp_path / "uncreated"
    with pytest.raises((ValueError, OSError, RuntimeError)):
        restore_backup(archive, destination)
    assert not destination.exists()


def test_hashed_vehicle_filenames_cannot_escape_the_maintenance_directory(tmp_path):
    store = MaintenanceStore(tmp_path)
    vehicle = "../outside/synthetic"
    ledger = append(store, vehicle=vehicle)
    directory, head_path, _ = ledger_paths(tmp_path, vehicle)
    assert head_path.is_file() and head_path.parent == directory
    assert store.read(vehicle) == ledger
    assert not (tmp_path.parent / "outside").exists()


def test_symlinked_committed_entry_is_never_trusted(tmp_path):
    store = MaintenanceStore(tmp_path)
    ledger = append(store)
    path = entry_path(tmp_path, ledger.entries[0])
    outside = tmp_path / "outside.json"
    outside.write_bytes(path.read_bytes())
    path.unlink()
    path.symlink_to(outside)
    with pytest.raises((ValueError, OSError, RuntimeError)):
        store.read(VEHICLE)


def test_api_replay_source_is_unavailable_for_new_evidence_until_stopped(tmp_path):
    from fastapi.testclient import TestClient
    from toyotascan.api.app import create_app
    from .conftest import SIM_PROFILE
    from .test_api import H, TOKEN
    path = raw_control(tmp_path, "recorded-source")
    HistoryStore(tmp_path).save_partition(PARTITION)
    raw_before = path.read_bytes()
    app = create_app(SIM_PROFILE, tmp_path, token=TOKEN, allowed_hosts=("testserver",))
    url = f"/api/v1/maintenance/vehicles/{VEHICLE}"
    with TestClient(app) as client:
        original = client.get(url, headers=H)
        assert original.status_code == 200, original.text
        fields = ObservationInput.model_validate(observation("Link while replaying").model_dump(mode="json"))
        fields = fields.model_copy(update={"evidence": (EvidenceSelection(kind="recording", ref_id="recorded-source",
                                             expected_sha256=hashlib.sha256(raw_before).hexdigest()),)})
        body = mutation(MaintenanceHead.model_validate(original.json()["ledger"]["head"]), observation=fields)
        assert client.post(url + "/entries", json=body.model_dump(mode="json")).status_code == 401
        replay = client.post("/api/v1/sessions", headers=H,
                             json={"mode": "replay", "source_session": "recorded-source", "speed": 0.1})
        assert replay.status_code == 201, replay.text
        denied = client.post(url + "/entries", headers=H, json=body.model_dump(mode="json"))
        assert denied.status_code == 409, denied.text
        assert client.get(url, headers=H).json()["ledger"] == original.json()["ledger"]
        stopped = client.post(f"/api/v1/sessions/{replay.json()['id']}/stop", headers=H)
        assert stopped.status_code == 200, stopped.text
        accepted = client.post(url + "/entries", headers=H, json=body.model_dump(mode="json"))
        assert accepted.status_code == 201, accepted.text
    assert path.read_bytes() == raw_before


@pytest.fixture(scope="module")
def maintenance_gate_fixture(tmp_path_factory):
    from scripts.demo_maintenance_history import demonstrate
    from tools.dev.qa_support import maintenance_demo_report
    folder = tmp_path_factory.mktemp("independent-maintenance-gate") / "demo"
    demonstrate(folder)
    checked = maintenance_demo_report(folder)
    assert checked["maintenance_demo_evidence_complete"], checked["errors"]
    return folder


@pytest.mark.parametrize("fault", ["archive-head", "archive-raw", "view-head", "context", "false-check"])
def test_maintenance_gate_rejects_missing_or_rebound_proof(tmp_path, maintenance_gate_fixture, fault):
    import io
    import shutil
    import tarfile
    from tools.dev.qa_support import maintenance_demo_report
    folder = tmp_path / "demo"
    shutil.copytree(maintenance_gate_fixture, folder)
    result = json.loads((folder / "result.json").read_bytes())
    if fault.startswith("archive-"):
        archive = folder / "backup.tar.gz"
        with tarfile.open(archive, "r:gz") as tar:
            contents = {member.name: tar.extractfile(member).read() for member in tar.getmembers()}
        missing = next(name for name in contents if name.startswith("maintenance/") and ".head." in name) \
            if fault == "archive-head" else "sessions/maintenance-after-5.jsonl"
        del contents[missing]
        manifest = json.loads(contents["manifest.json"])
        del manifest["files"][missing]
        contents["manifest.json"] = json.dumps(manifest).encode()
        with tarfile.open(archive, "w:gz") as tar:
            for name, data in contents.items():
                info = tarfile.TarInfo(name)
                info.size, info.mode, info.mtime = len(data), 0o600, 0
                tar.addfile(info, io.BytesIO(data))
    elif fault == "view-head":
        path = folder / "view.json"
        view = json.loads(path.read_bytes())
        view["ledger"]["head"] = head_for(result["vehicle_ref"], ()).model_dump(mode="json")
        result["head_id"] = view["ledger"]["head"]["head_id"]
        path.write_text(json.dumps(view))
    elif fault == "context":
        path = folder / "context.json"
        context = json.loads(path.read_bytes())
        context["warnings"], context["status"] = [], "context_available"
        path.write_text(json.dumps(context))
    else:
        result["checks"]["stale_head_rejected"] = False
    result["artifacts"] = {p.relative_to(folder).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                           for p in folder.rglob("*") if p.is_file() and p.name != "result.json"}
    (folder / "result.json").write_text(json.dumps(result))
    checked = maintenance_demo_report(folder)
    assert not checked["maintenance_demo_evidence_complete"]
    assert checked["errors"] and checked["artifacts"] == {}


def test_maintenance_gate_reexecutes_the_future_boundary_guard(maintenance_gate_fixture, monkeypatch):
    import toyotascan.evidence.maintenance_runtime as runtime_module
    from tools.dev.qa_support import maintenance_demo_report
    monkeypatch.setattr(runtime_module, "guard_history_windows", lambda *args: None)
    checked = maintenance_demo_report(maintenance_gate_fixture)
    assert not checked["maintenance_demo_evidence_complete"]
    assert any("future reuse" in error for error in checked["errors"])
