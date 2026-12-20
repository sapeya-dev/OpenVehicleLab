"""Synthetic ledger controls: exact revisions, retained heads and publication failures."""
from __future__ import annotations

import hashlib
import json
import multiprocessing

import pytest

from toyotascan.evidence.battery_records import BatteryScope
from toyotascan.evidence.longitudinal_records import HistoryCandidate, HistoryPartition, HistorySelection
from toyotascan.evidence.longitudinal_store import HistoryStore
from toyotascan.evidence.maintenance import entry_bytes, head_for, project
from toyotascan.evidence.maintenance_records import (
    MaintenanceEntry, MaintenanceObservation, MaintenanceQuantity, Occurrence, TransitionPreview, TransitionRequest,
    instant_ns,
)
from toyotascan.evidence.maintenance_store import MaintenanceStore
from toyotascan.evidence.records import ConfigurationEpoch, RawRef

VEHICLE = "synthetic-maintenance-control"
NOW = "2026-12-01T00:00:00Z"
ACTOR = "Control operator"


def observation(description="Owner observed a change", **changes):
    return MaintenanceObservation.model_validate({"kind": "observation", "occurred": {"precision": "unknown"},
                                                  "description": description, "source": "owner", **changes})


def append(store, *, vehicle=VEHICLE, expected=None, operation="create", recorded_utc=NOW, **values):
    if expected is None:
        expected = store.read(vehicle).head.head_id
    if operation == "create" and "observation" not in values:
        values["observation"] = observation()
    return store.append(vehicle, expected, operation=operation, actor=ACTOR, recorded_utc=recorded_utc, **values)


def next_entry(entries=(), *, vehicle=VEHICLE, operation="create", **values):
    head = head_for(vehicle, entries)
    if operation == "create" and "observation" not in values:
        values["observation"] = observation()
    return MaintenanceEntry(vehicle_ref=vehicle, sequence=len(entries) + 1, previous_entry_id=head.tail_entry_id,
                            previous_head_id=head.head_id, recorded_utc=NOW, actor=ACTOR, operation=operation,
                            preserve_historical_results_acknowledged=True if operation == "transition" else None,
                            **values)


def group(label="Initial configuration", *, transition_required=None):
    configuration = ConfigurationEpoch(
        epoch_id=ConfigurationEpoch.make_id(VEHICLE, "0" * 64, "control-1", ()), vehicle_ref=VEHICLE,
        synthetic=True, profile_id="synthetic-control", profile_hash="0" * 64, decoder_version="control-1",
    )
    return HistoryPartition(configuration=configuration, label=label, declared_by=ACTOR,
                            rationale="Explicit synthetic configuration", created_utc=NOW,
                            maintenance_transition_required=transition_required)


def transition(ledger, *, source=None, target=None, boundary=NOW, trigger=None):
    source = source or group()
    target = target or group("After reported change", transition_required=True)
    scope = BatteryScope(session_id="control-anchor", connection_epoch=1, start_ns=0, end_ns=1_000_000_000)
    raw = RawRef(session_id=scope.session_id, sha256="1" * 64, integrity="verified", source_mode="simulation",
                 profile_hash=target.configuration.profile_hash, decoder_version=target.configuration.decoder_version)
    start = instant_ns(boundary)
    candidate = HistoryCandidate(source=raw, configuration=target.configuration, acquisition_fingerprint="2" * 64,
                                 recording_start_utc_ns=str(start), recording_end_utc_ns=str(start + scope.end_ns),
                                 scope_start_utc_ns=str(start), scope_end_utc_ns=str(start + scope.end_ns), scope=scope)
    request = TransitionRequest(expected_head_id=ledger.head.head_id,
                                trigger_entry_id=trigger or ledger.items[0].current_entry_id,
                                from_partition_id=source.partition_id,
                                after_anchor=HistorySelection(scope=scope, expected_sha256=raw.sha256),
                                effective_at_utc=boundary, label=target.label, rationale=target.rationale, actor=ACTOR)
    return TransitionPreview(vehicle_ref=VEHICLE, request=request, from_partition=source, new_partition=target,
                             anchor=candidate, created_utc=target.created_utc)


def test_genesis_read_is_not_a_persisted_observation(tmp_path):
    store = MaintenanceStore(tmp_path)
    empty = store.read(VEHICLE)
    assert empty.head == head_for(VEHICLE, ())
    assert empty.entries == empty.items == empty.transition_ids == ()
    assert store.vehicles() == () and store.committed_files() == {}
    assert not store.directory.exists()


def test_full_revision_history_and_retraction_retain_exact_original_bytes(tmp_path):
    store = MaintenanceStore(tmp_path)
    first = append(store, observation=observation("Original", occurred={"precision": "date", "date": "2026-11-20"}))
    original_bytes = entry_bytes(first.entries[0])
    second = append(store, operation="correct", target_entry_id=first.head.tail_entry_id, reason="Correct description",
                    observation=observation("Corrected"), recorded_utc="2026-11-30T23:59:00Z")
    final = append(store, operation="retract", target_entry_id=second.head.tail_entry_id, reason="Owner withdrew report")
    assert [e.sequence for e in final.entries] == [1, 2, 3]
    assert final.items[0].root_entry_id == first.head.tail_entry_id
    assert final.items[0].current_entry_id == final.head.tail_entry_id
    assert final.items[0].revision_ids == tuple(e.entry_id for e in final.entries)
    assert final.items[0].status == "retracted" and final.items[0].observation.description == "Corrected"
    assert final.entries[0].observation.occurred.date == "2026-11-20"
    assert final.entries[1].recorded_utc < final.entries[0].recorded_utc  # Sequence remains authoritative.
    assert original_bytes in store.committed_files().values()
    assert store.read(VEHICLE) == final


@pytest.mark.parametrize("operation", ["correct", "retract"])
def test_stale_revision_and_retracted_revision_cannot_be_reused(tmp_path, operation):
    store = MaintenanceStore(tmp_path)
    first = append(store)
    second = append(store, operation="correct", target_entry_id=first.head.tail_entry_id, reason="Updated report",
                    observation=observation("Second"))
    values = {"observation": observation("Third")} if operation == "correct" else {}
    with pytest.raises(RuntimeError, match="revision changed"):
        append(store, operation=operation, target_entry_id=first.head.tail_entry_id, reason="Stale", **values)
    final = append(store, operation="retract", target_entry_id=second.head.tail_entry_id, reason="Withdrawn")
    with pytest.raises(RuntimeError, match="no longer active"):
        append(store, operation=operation, target_entry_id=final.head.tail_entry_id, reason="Resurrect", **values)
    assert store.read(VEHICLE) == final


def test_expected_head_conflict_does_not_write(tmp_path):
    store = MaintenanceStore(tmp_path)
    old = store.read(VEHICLE).head.head_id
    current = append(store, expected=old)
    files = store.committed_files()
    with pytest.raises(RuntimeError, match="head changed"):
        append(store, expected=old)
    with pytest.raises(RuntimeError, match="head changed"):
        store.read(VEHICLE, expected_head_id=old)
    assert store.committed_files() == files and store.read(VEHICLE) == current


def _racing_writer(directory, expected, barrier, results):
    try:
        store = MaintenanceStore(directory)
        barrier.wait(timeout=10)
        result = append(store, expected=expected)
        results.put(("committed", result.head.head_id))
    except RuntimeError as exc:
        results.put(("conflict", str(exc)))
    except BaseException as exc:
        results.put(("unexpected", repr(exc)))


def test_two_real_processes_with_same_expected_head_have_exactly_one_winner(tmp_path):
    store = MaintenanceStore(tmp_path)
    expected = store.read(VEHICLE).head.head_id
    context = multiprocessing.get_context("spawn")
    barrier, results = context.Barrier(2), context.Queue()
    workers = [context.Process(target=_racing_writer, args=(tmp_path, expected, barrier, results)) for _ in range(2)]
    try:
        for worker in workers:
            worker.start()
        outcomes = [results.get(timeout=15) for _ in workers]
        for worker in workers:
            worker.join(timeout=10)
        assert [worker.exitcode for worker in workers] == [0, 0]
        assert sorted(kind for kind, _ in outcomes) == ["committed", "conflict"]
        assert store.read(VEHICLE).head.count == 1
        assert len(store.committed_files()) == 2
    finally:
        for worker in workers:
            if worker.is_alive():
                worker.terminate()
            worker.join(timeout=5)
        results.close()


@pytest.mark.parametrize("damage", ["last-entry-edit", "last-entry-delete", "head-delete", "head-format"])
def test_retained_head_detects_terminal_edits_and_truncation(tmp_path, damage):
    store = MaintenanceStore(tmp_path)
    append(store)
    final = append(store, observation=observation("Second"))
    head_path = store._head_path(VEHICLE)
    path = store._entry_path(VEHICLE, final.head.tail_entry_id)
    if damage == "last-entry-edit":
        data = json.loads(path.read_bytes())
        data["observation"]["description"] = "Changed terminal observation"
        data["entry_id"] = ""
        path.write_bytes(entry_bytes(MaintenanceEntry.model_validate(data)))
    elif damage == "last-entry-delete":
        path.unlink()
    elif damage == "head-delete":
        head_path.unlink()
    else:
        head_path.write_bytes(head_path.read_bytes() + b" ")
    for read in (lambda: store.read(VEHICLE), store.committed_files, store.vehicles):
        with pytest.raises(ValueError):
            read()


def test_coherent_whole_state_rollback_needs_independently_retained_head(tmp_path):
    store = MaintenanceStore(tmp_path)
    first = append(store)
    saved = store.committed_files()
    second = append(store, observation=observation("Second"))
    for path in store.directory.glob("*.maintenance.json"):
        if path.name not in saved:
            path.unlink()
    for name, data in saved.items():
        (store.directory / name).write_bytes(data)
    assert store.read(VEHICLE) == first
    with pytest.raises(RuntimeError, match="head changed"):
        store.read(VEHICLE, expected_head_id=second.head.head_id)
    assert any("rollback" in value for value in first.limitations)


def test_failed_head_publication_leaves_unpromoted_orphan_then_retry(tmp_path, monkeypatch):
    store = MaintenanceStore(tmp_path)
    original = store._publish

    def fail_head(path, data, *, replace):
        if replace:
            raise OSError("injected failure before head publication")
        return original(path, data, replace=replace)

    monkeypatch.setattr(store, "_publish", fail_head)
    with pytest.raises(OSError, match="injected"):
        append(store)
    assert store.read(VEHICLE).head.count == 0
    assert len(list(store.directory.glob("*.maintenance.json"))) == 2
    assert list(store.committed_files()) == [store._head_path(VEHICLE).name]
    monkeypatch.setattr(store, "_publish", original)
    final = append(store)
    assert final.head.count == 1 and len(store.committed_files()) == 2
    assert len(list(store.directory.glob("*.maintenance.json"))) == 2  # Same immutable orphan is safely reused.


def test_genesis_publication_failure_cannot_leave_a_visible_observation(tmp_path, monkeypatch):
    store = MaintenanceStore(tmp_path)

    def fail_genesis(*args, **kwargs):
        raise OSError("injected genesis failure")

    monkeypatch.setattr(store, "_publish", fail_genesis)
    with pytest.raises(OSError, match="genesis"):
        append(store)
    assert store.read(VEHICLE).head.count == 0
    assert store.committed_files() == {}
    assert not list(store.directory.glob("*.maintenance.json"))


def test_orphan_and_staging_files_never_promote_and_are_not_backup_snapshots(tmp_path, monkeypatch):
    store = MaintenanceStore(tmp_path)
    first = append(store)
    old_files = store.committed_files()
    original = store._publish

    def fail_next_head(path, data, *, replace):
        if replace:
            raise OSError("injected before head publication")
        return original(path, data, replace=replace)

    monkeypatch.setattr(store, "_publish", fail_next_head)
    with pytest.raises(OSError, match="injected"):
        append(store, observation=observation("Uncommitted payload"))
    (store.directory / ".staging-crashed-head").write_bytes(b"uncommitted or partial head")
    assert store.read(VEHICLE) == first
    assert store.committed_files() == old_files
    monkeypatch.setattr(store, "_publish", original)
    later = append(store, observation=observation("Different retry payload"))
    assert [e.observation.description for e in later.entries] == ["Owner observed a change", "Different retry payload"]
    assert len(list(store.directory.glob("*.maintenance.json"))) == 4
    assert len(store.committed_files()) == 3


def test_failure_after_head_replace_has_committed_visibility_and_stale_retry(tmp_path, monkeypatch):
    store = MaintenanceStore(tmp_path)
    old = store.read(VEHICLE).head.head_id
    original = store._sync_directory

    def fail_after_replace(directory):
        head_path = store._head_path(VEHICLE)
        if head_path.exists() and json.loads(head_path.read_bytes())["count"] == 1:
            raise OSError("injected directory fsync failure after replace")
        return original(directory)

    monkeypatch.setattr(store, "_sync_directory", fail_after_replace)
    with pytest.raises(OSError, match="after replace"):
        append(store, expected=old)
    assert store.read(VEHICLE).head.count == 1
    with pytest.raises(RuntimeError, match="head changed"):
        append(store, expected=old)
    assert not list(store.directory.glob(".staging-*"))


def test_exact_shared_history_store_lock_is_reentrant_and_snapshot_is_bytes(tmp_path):
    history = HistoryStore(tmp_path)
    store = MaintenanceStore(tmp_path, history_store=history)
    with history._lock():
        ledger = append(store)
        files = store.committed_files()
    assert store.history_store is history
    assert all(isinstance(data, bytes) for data in files.values())
    path = store._entry_path(VEHICLE, ledger.head.tail_entry_id)
    path.write_bytes(b"corruption after retained snapshot")
    assert entry_bytes(ledger.entries[0]) in files.values()
    with pytest.raises(ValueError, match="exact sessions"):
        MaintenanceStore(tmp_path / "other", history_store=history)


@pytest.mark.parametrize("vehicle", ["../outside", "Vehicle", "vehicle", "\u65e5\u672c/\u8eca", "a:b"])
def test_arbitrary_vehicle_pseudonyms_have_exact_isolated_hash_paths(tmp_path, vehicle):
    store = MaintenanceStore(tmp_path)
    one = append(store, vehicle=vehicle)
    two = append(store, vehicle=vehicle + "x")
    assert store.read(vehicle) == one and store.read(vehicle + "x") == two
    assert set(store.vehicles()) == {vehicle, vehicle + "x"}
    assert len(store.committed_files()) == 4
    expected = hashlib.sha256(vehicle.encode()).hexdigest()
    assert store._head_path(vehicle).name == f"mv-{expected}.head.maintenance.json"


@pytest.mark.parametrize("kind", ["directory", "head", "entry", "dangling-head"])
def test_symlinked_persistence_is_rejected(tmp_path, kind):
    store = MaintenanceStore(tmp_path)
    ledger = append(store)
    if kind == "directory":
        moved = tmp_path / "moved"
        store.directory.rename(moved)
        store.directory.symlink_to(moved, target_is_directory=True)
    else:
        path = store._entry_path(VEHICLE, ledger.head.tail_entry_id) if kind == "entry" else store._head_path(VEHICLE)
        target = tmp_path / "external"
        if kind != "dangling-head":
            target.write_bytes(path.read_bytes())
        path.unlink()
        path.symlink_to(target)
    with pytest.raises(ValueError):
        store.read(VEHICLE)
    with pytest.raises(ValueError):
        store.committed_files()


def test_transition_uses_historical_active_trigger_and_retains_acknowledgement(tmp_path):
    store = MaintenanceStore(tmp_path)
    created = append(store, observation=observation(configuration_effect="reported_change"))
    changed = append(store, operation="transition", transition=transition(created))
    assert changed.entries[-1].preserve_historical_results_acknowledged is True
    assert changed.items[0].current_entry_id == created.head.tail_entry_id
    assert changed.items[0].transition_entry_ids == changed.transition_ids == (changed.head.tail_entry_id,)
    corrected = append(store, operation="correct", target_entry_id=created.head.tail_entry_id, reason="Owner corrected account",
                       observation=observation("No change claimed", configuration_effect="no_change_reported"))
    retracted = append(store, operation="retract", target_entry_id=corrected.head.tail_entry_id, reason="Withdrawn")
    assert store.read(VEHICLE) == retracted
    assert retracted.transition_ids == changed.transition_ids
    assert retracted.items[0].transition_entry_ids == changed.transition_ids
    assert retracted.entries[0].observation.configuration_effect == "reported_change"


@pytest.mark.parametrize("failure", ["stale-trigger", "unreported-change", "fork", "equal-boundary", "cycle"])
def test_transition_rejects_invalid_trigger_or_configuration_chain(tmp_path, failure):
    store = MaintenanceStore(tmp_path)
    initial = append(store, observation=observation(configuration_effect="reported_change"))
    if failure == "unreported-change":
        current = append(store, operation="correct", target_entry_id=initial.head.tail_entry_id, reason="Correction",
                         observation=observation())
        preview = transition(current)
    elif failure == "stale-trigger":
        current = append(store, operation="correct", target_entry_id=initial.head.tail_entry_id, reason="Correction",
                         observation=observation(configuration_effect="reported_change"))
        preview = transition(current, trigger=initial.head.tail_entry_id)
    else:
        first = transition(initial)
        current = append(store, operation="transition", transition=first)
        third = group("Third group", transition_required=True)
        if failure == "cycle":
            second = transition(current, source=first.new_partition, target=third,
                                boundary="2026-12-01T00:00:00.000000001Z")
            current = append(store, operation="transition", transition=second)
            preview = transition(current, source=third, target=first.new_partition,
                                 boundary="2026-12-01T00:00:00.000000002Z")
        else:
            preview = transition(current, source=first.new_partition if failure != "fork" else first.from_partition,
                                 target=third, boundary=NOW if failure == "equal-boundary" else "2026-12-01T00:00:00.000000001Z")
    before = store.committed_files()
    with pytest.raises(RuntimeError if failure == "stale-trigger" else ValueError):
        append(store, operation="transition", transition=preview)
    assert store.committed_files() == before


def test_contiguous_transition_boundary_accepts_one_nanosecond_later(tmp_path):
    store = MaintenanceStore(tmp_path)
    initial = append(store, observation=observation(configuration_effect="reported_change"))
    first = transition(initial)
    changed = append(store, operation="transition", transition=first)
    second = transition(changed, source=first.new_partition, target=group("Third group", transition_required=True),
                        boundary="2026-12-01T00:00:00.000000001Z")
    result = append(store, operation="transition", transition=second)
    assert len(result.transition_ids) == 2
    assert store.read(VEHICLE) == result


def test_legacy_partition_omits_marker_and_retains_original_content_id_and_bytes():
    # Captured from the pre-marker contract at a6f4fc0; this is a compatibility
    # oracle, not a regenerated expectation based on the new serializer.
    legacy = group("Legacy partition")
    original_id = "hp-2018093ebe0eaa407ef08b541a5d02d09c5d7497e0dc72c6db016c3bf45daaa9"
    original_bytes_sha = "902e6472dcd6cfde18d8692b4ca020b5e27f7996dbddb2709e0e7c41c8cd12d4"
    assert legacy.partition_id == original_id
    assert hashlib.sha256(legacy.model_dump_json(indent=1).encode()).hexdigest() == original_bytes_sha
    for mode in ("python", "json"):
        dumped = legacy.model_dump(mode=mode)
        assert "maintenance_transition_required" not in dumped
        assert HistoryPartition.model_validate(dumped) == legacy
        assert HistoryPartition.model_validate({**dumped, "maintenance_transition_required": None}) == legacy
    assert "maintenance_transition_required" not in legacy.model_dump_json()
    assert HistoryPartition.model_validate_json(legacy.model_dump_json()).partition_id == original_id
    marked = group("Legacy partition", transition_required=True)
    assert marked.partition_id != original_id
    assert marked.model_dump(mode="json")["maintenance_transition_required"] is True
    assert HistoryPartition.model_validate_json(marked.model_dump_json()) == marked


@pytest.mark.parametrize("field,value", [("sequence", 3), ("previous_head_id", "mh-" + "1" * 64),
                                        ("previous_entry_id", "me-" + "1" * 64)])
def test_resealed_chain_links_are_checked_not_only_entry_hashes(field, value):
    first = next_entry()
    second = next_entry((first,))
    payload = second.model_dump(mode="json")
    payload.update(entry_id="", **{field: value})
    changed = MaintenanceEntry.model_validate(payload)
    with pytest.raises(ValueError, match="previous"):
        project(head_for(VEHICLE, (first, changed)), (first, changed))


def test_nested_model_copy_cannot_bypass_seals_or_observation_validation():
    first = next_entry()
    forged = first.model_copy(update={"observation": first.observation.model_copy(update={"description": "different"})})
    with pytest.raises(ValueError):
        entry_bytes(forged)
    forged = first.model_copy(update={"entry_id": "", "observation": first.observation.model_copy(update={"odometer":
        MaintenanceQuantity.model_construct(basis="measured", value=float("inf"), unit="km")})})
    with pytest.raises(ValueError):
        head_for(VEHICLE, (forged,))


def test_resealed_semantically_invalid_correction_is_corruption_not_user_conflict():
    first = next_entry()
    second = next_entry((first,), operation="correct", target_entry_id=first.entry_id, reason="Full correction",
                        observation=observation("Corrected"))
    third = next_entry((first, second), operation="retract", target_entry_id=first.entry_id, reason="Stale target")
    entries = (first, second, third)
    with pytest.raises(ValueError, match="currently active"):
        project(head_for(VEHICLE, entries), entries)


def test_exact_vehicle_binding_also_applies_to_evidence_and_pure_entry_snapshots():
    record = observation(evidence=({"kind": "recording", "ref_id": "test", "sha256": "0" * 64,
                                   "vehicle_ref": "different-vehicle", "configuration_epoch_id": "cfg-test",
                                   "label": "Synthetic fixture"},))
    with pytest.raises(ValueError, match="another vehicle"):
        next_entry(observation=record)
    first = next_entry()
    with pytest.raises(ValueError, match="another vehicle"):
        head_for(VEHICLE + "x", (first,))


def test_ledger_bound_is_explicit_and_cannot_silently_drop_entries():
    first = next_entry()
    with pytest.raises(ValueError, match="2000"):
        head_for(VEHICLE, (first,) * 2001)
    with pytest.raises(ValueError, match="duplicate"):
        head_for(VEHICLE, (first, first))


@pytest.mark.parametrize("values", [{"expected_head_id": None}, {"expected_head_id": "bad"},
                                    {"operation": "unknown"}, {"operation": "transition", "transition": None},
                                    {"actor": " "}, {"recorded_utc": "not-an-instant"}])
def test_invalid_append_input_does_not_create_persistent_evidence(tmp_path, values):
    store = MaintenanceStore(tmp_path)
    arguments = {"expected_head_id": store.read(VEHICLE).head.head_id, "operation": "create", "actor": ACTOR,
                 "recorded_utc": NOW, "observation": observation(), **values}
    with pytest.raises(ValueError):
        store.append(VEHICLE, **arguments)
    assert store.committed_files() == {} and not store.directory.exists()


@pytest.mark.parametrize("data", [{"precision": "unknown", "date": "2026-12-01"},
                                  {"precision": "date", "date": "2026-02-30"},
                                  {"precision": "instant", "instant_utc": "2026-12-01T00:00:00"},
                                  {"precision": "instant", "instant_utc": "2026-12-01T00:00:00.0000000001Z"}])
def test_occurrence_precision_never_invents_an_instant(data):
    with pytest.raises(ValueError):
        Occurrence.model_validate(data)


def test_occurrence_and_quantity_basis_survive_audit_roundtrip(tmp_path):
    store = MaintenanceStore(tmp_path)
    record = observation(occurred={"precision": "instant", "instant_utc": "2026-12-01T01:00:00.123456789+01:00"},
                         odometer={"basis": "estimated", "value": 12345.5, "unit": "km"},
                         quantities=({"name": "Replaced amount", "quantity": {"basis": "unknown", "value": None, "unit": "L"}},))
    result = append(store, observation=record)
    value = store.read(VEHICLE).items[0].observation
    assert value.occurred.instant_utc == "2026-12-01T00:00:00.123456789Z"
    assert value.odometer.basis == "estimated" and value.odometer.value == 12345.5
    assert value.quantities[0].quantity.basis == "unknown" and value.quantities[0].quantity.value is None
    assert result.entries[0].recorded_utc == NOW


@pytest.mark.parametrize("basis,value", [("measured", None), ("estimated", None), ("unknown", 1),
                                        ("measured", float("nan")), ("estimated", float("inf")), ("measured", True)])
def test_quantity_basis_and_finite_value_are_required(basis, value):
    with pytest.raises(ValueError):
        MaintenanceQuantity(basis=basis, value=value, unit="km")
