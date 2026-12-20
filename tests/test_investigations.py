"""Synthetic investigation controls: identity, checkpoints and atomic publication."""
from __future__ import annotations

import hashlib
import json
import multiprocessing

import pytest

from toyotascan.evidence.investigation_records import (
    ArtifactSnapshot, InvestigationContent, InvestigationEvidence, InvestigationHead, InvestigationPlan,
    InvestigationRevision, InvestigationRevisionRef, InvestigationScope,
)
from toyotascan.evidence.investigation_store import InvestigationStore
from toyotascan.evidence.investigations import head_for, project, revision_bytes
from toyotascan.evidence.longitudinal_store import HistoryStore
from toyotascan.evidence.maintenance import entry_bytes, head_for as maintenance_head
from toyotascan.evidence.maintenance_records import MaintenanceEntry, MaintenanceObservation, Occurrence
from toyotascan.evidence.records import ConfigurationEpoch

INV = "inv-" + "1" * 32
VEHICLE = "synthetic-investigation-control"
NOW = "2026-12-01T18:00:00Z"
ACTOR = "Synthetic control operator"


def scope():
    return InvestigationScope(configuration=ConfigurationEpoch(
        epoch_id=ConfigurationEpoch.make_id(VEHICLE, "0" * 64, "control-1", ()), vehicle_ref=VEHICLE,
        synthetic=True, profile_id="synthetic-control", profile_hash="0" * 64, decoder_version="control-1"))


def origin():
    return ArtifactSnapshot(kind="case", ref_id="case-" + "a" * 24, sha256="b" * 64, label="Synthetic legacy case",
                            vehicle_ref=VEHICLE, configuration=scope().configuration, spans=({
                                "session_id": "control-source", "raw_sha256": "c" * 64, "connection_epoch": 1,
                                "start_ns": 0, "end_ns": 10_000_000_000,
                                "recording_start_utc_ns": "1767225600000000000", "recording_end_utc_ns": "1767225610000000000",
                            },))


def content(**changes):
    return InvestigationContent.model_validate({"title": "Synthetic investigation", "question": "What was observed?", **changes})


def plan(**changes):
    return InvestigationPlan.model_validate({"title": "Compare captured observations", "description": "Read retained synthetic evidence",
                                             "expected_observations": "The interpretation may remain inconclusive",
                                             "hypothesis_ids": ["h1"], **changes})


def next_revision(revisions=(), **changes):
    investigation_id = changes.pop("investigation_id", INV)
    head = head_for(investigation_id, revisions)
    values = {"scope": scope(), "origin": origin(), "maintenance_checkpoint": maintenance_head(VEHICLE, ()),
              "content": content(), "actor": ACTOR, "reason": "Synthetic revision control", "recorded_utc": NOW,
              **changes}
    return InvestigationRevision(investigation_id=investigation_id, sequence=len(revisions) + 1,
                                 previous_revision_id=head.tail_revision_id, previous_head_id=head.head_id, **values)


def append(store, *, investigation_id=INV, expected=None, **changes):
    if expected is None:
        try:
            expected = store.read(investigation_id).head.head_id
        except FileNotFoundError:
            expected = head_for(investigation_id, ()).head_id
    return store.append(investigation_id, expected, **{"scope": scope(), "origin": origin(),
        "maintenance_checkpoint": maintenance_head(VEHICLE, ()), "content": content(), "actor": ACTOR,
        "reason": "Synthetic revision control", "recorded_utc": NOW, **changes})


def maintenance_entry(entries=(), **changes):
    head = maintenance_head(VEHICLE, entries)
    return MaintenanceEntry(vehicle_ref=VEHICLE, sequence=len(entries) + 1, previous_entry_id=head.tail_entry_id,
                            previous_head_id=head.head_id, operation="create", actor=ACTOR, recorded_utc=NOW,
                            observation=MaintenanceObservation(kind="observation", occurred=Occurrence(precision="unknown"),
                                source="owner", description=changes.pop("description", "Synthetic owner statement")), **changes)


def maintenance_artifact(entry, **changes):
    return ArtifactSnapshot.model_validate({"kind": "maintenance_entry", "ref_id": entry.entry_id,
        "sha256": hashlib.sha256(entry_bytes(entry)).hexdigest(), "label": "Reported maintenance context",
        "vehicle_ref": VEHICLE, "maintenance_entry": entry, "scope_basis": "vehicle_reported_context", **changes})


def revision_with_maintenance(entry, checkpoint=None, **artifact_changes):
    return next_revision(maintenance_checkpoint=checkpoint or maintenance_head(VEHICLE, (entry,)),
                         content=content(evidence=[InvestigationEvidence(evidence_id="m1", artifact=maintenance_artifact(entry, **artifact_changes))]))


def test_unknown_read_and_first_publication_preserve_old_revision_bytes(tmp_path):
    store = InvestigationStore(tmp_path)
    with pytest.raises(FileNotFoundError, match="unknown"):
        store.read(INV)
    assert store.investigation_ids() == () and store.committed_files() == {}
    assert not store.directory.exists()
    first = append(store)
    original = revision_bytes(first.revisions[0])
    last = append(store, content=content(title="Revised question"), recorded_utc="2026-11-30T00:00:00Z")
    assert last.head.count == 2 and store.read(INV) == last
    assert last.revisions[1].recorded_utc < last.revisions[0].recorded_utc
    assert store.investigation_ids() == (INV,)
    assert original in store.committed_files().values()
    assert last.revisions[0] == first.revisions[0]


def test_stale_head_cannot_append_or_replace_a_committed_revision(tmp_path):
    store = InvestigationStore(tmp_path)
    genesis = head_for(INV, ()).head_id
    first = append(store, expected=genesis)
    before = store.committed_files()
    with pytest.raises(RuntimeError, match="head changed"):
        append(store, expected=genesis, content=content(title="Competing writer"))
    with pytest.raises(RuntimeError, match="head changed"):
        store.read(INV, expected_head_id=genesis)
    assert store.read(INV) == first and store.committed_files() == before


@pytest.mark.parametrize("kind", ["evidence", "hypothesis", "test"])
def test_entity_id_cannot_be_rebound_after_it_was_removed(kind):
    initial = content(evidence=[{"evidence_id": "e1", "artifact": origin()}],
                      hypotheses=[{"hypothesis_id": "h1", "statement": "Original assertion"}],
                      tests=[{"test_id": "t1", "plan": plan()}])
    first = next_revision(content=initial)
    removed = next_revision((first,), content=content())
    data = initial.model_dump(mode="json")
    if kind == "evidence":
        data["evidence"][0]["artifact"]["sha256"] = "d" * 64
    elif kind == "hypothesis":
        data["hypotheses"][0]["statement"] = "Different assertion"
    else:
        data["tests"][0]["plan"].update(plan_id="", description="Different plan")
    rebound = next_revision((first, removed), content=InvestigationContent.model_validate(data))
    with pytest.raises(ValueError, match="cannot be rebound"):
        project(head_for(INV, (first, removed, rebound)), (first, removed, rebound))
    restored = next_revision((first, removed), content=initial)
    assert project(head_for(INV, (first, removed, restored)), (first, removed, restored)).revisions[-1].content == initial


def test_interpretations_and_results_can_change_without_changing_the_plan_or_evidence():
    evidence = [{"evidence_id": "e1", "artifact": origin()}]
    hypothesis = {"hypothesis_id": "h1", "statement": "Reported hypothesis", "evidence": [
        {"evidence_id": "e1", "stance": "supporting", "interpretation": "Initial operator interpretation"}]}
    test = {"test_id": "t1", "plan": plan()}
    first = next_revision(content=content(evidence=evidence, hypotheses=[hypothesis], tests=[test]))
    hypothesis = {**hypothesis, "disposition": "inconclusive", "evidence": [
        {"evidence_id": "e1", "stance": "neutral", "interpretation": "Insufficient distinguishing evidence"}]}
    test = {**test, "status": "reported", "result": {"plan_id": test["plan"].plan_id,
        "result": "inconclusive", "summary": "The comparison did not resolve the question", "reported_by": ACTOR,
        "occurred": {"precision": "date", "date": "2026-11-30"}}}
    second = next_revision((first,), content=content(evidence=evidence, hypotheses=[hypothesis], tests=[test],
        status="closed", outcome={"disposition": "inconclusive", "summary": "Question remains open scientifically"}))
    assert project(head_for(INV, (first, second)), (first, second)).revisions[-1].content.status == "closed"
    assert first.content.tests[0].status == "planned"


def test_embedded_maintenance_entry_is_bound_to_canonical_bytes_and_checkpoint():
    entry = maintenance_entry()
    revision = revision_with_maintenance(entry)
    assert project(head_for(INV, (revision,)), (revision,)).revisions == (revision,)
    bad = revision_with_maintenance(entry, sha256="0" * 64)
    with pytest.raises(ValueError, match="canonical entry byte hash"):
        project(head_for(INV, (bad,)), (bad,))
    missing = revision_with_maintenance(entry, checkpoint=maintenance_head(VEHICLE, ()))
    with pytest.raises(ValueError, match="absent from"):
        project(head_for(INV, (missing,)), (missing,))
    other = maintenance_entry(description="A different statement")
    mismatched = revision_with_maintenance(entry, checkpoint=maintenance_head(VEHICLE, (other,)))
    with pytest.raises(ValueError, match="position or byte hash"):
        project(head_for(INV, (mismatched,)), (mismatched,))


@pytest.mark.parametrize("link", ["previous_head_id", "previous_entry_id"])
def test_resealed_maintenance_predecessor_must_match_the_checkpoint_prefix(link):
    first = maintenance_entry()
    second = maintenance_entry((first,), description="Second statement")
    data = second.model_dump(mode="json")
    data.update(entry_id="", **{link: ("mh-" if link == "previous_head_id" else "me-") + "f" * 64})
    forged = MaintenanceEntry.model_validate(data)
    revision = revision_with_maintenance(forged, checkpoint=maintenance_head(VEHICLE, (first, forged)))
    with pytest.raises(ValueError, match="predecessor differs"):
        project(head_for(INV, (revision,)), (revision,))


@pytest.mark.parametrize("change", ["rollback", "divergence"])
def test_checkpoint_must_be_the_same_prefix_or_extend_it(change):
    first = maintenance_entry()
    second = maintenance_entry((first,), description="Second statement")
    initial = next_revision(maintenance_checkpoint=maintenance_head(VEHICLE, (first, second)))
    earlier = (first,) if change == "rollback" else (first, maintenance_entry((first,), description="Different second statement"))
    bad = next_revision((initial,), maintenance_checkpoint=maintenance_head(VEHICLE, earlier))
    with pytest.raises(ValueError, match="extend the preceding"):
        project(head_for(INV, (initial, bad)), (initial, bad))
    third = maintenance_entry((first, second), description="Third statement")
    good = next_revision((initial,), maintenance_checkpoint=maintenance_head(VEHICLE, (first, second, third)))
    assert project(head_for(INV, (initial, good)), (initial, good)).head.count == 2


@pytest.mark.parametrize("damage", ["tail-edit", "tail-delete", "head-delete", "head-format"])
def test_head_snapshot_rejects_tail_edits_and_missing_files(tmp_path, damage):
    store = InvestigationStore(tmp_path)
    append(store)
    ledger = append(store, content=content(title="Second"))
    head_path = store._head_path(INV)
    revision_path = store._revision_path(INV, ledger.head.tail_revision_id)
    if damage == "tail-edit":
        data = json.loads(revision_path.read_bytes())
        data["revision_id"] = ""
        data["content"]["question"] = "Changed after publication"
        revision_path.write_bytes(revision_bytes(InvestigationRevision.model_validate(data)))
    elif damage == "tail-delete":
        revision_path.unlink()
    elif damage == "head-delete":
        head_path.unlink()
    else:
        head_path.write_bytes(head_path.read_bytes() + b" ")
    for read in (lambda: store.read(INV), store.investigation_ids, store.committed_files):
        with pytest.raises(ValueError):
            read()


def test_interrupted_first_publication_retains_genesis_and_excludes_orphan(tmp_path, monkeypatch):
    store = InvestigationStore(tmp_path)
    original = store._publish

    def fail_head(path, data, *, replace):
        if replace:
            raise OSError("controlled failure before head publication")
        return original(path, data, replace=replace)

    monkeypatch.setattr(store, "_publish", fail_head)
    with pytest.raises(OSError, match="controlled"):
        append(store)
    assert store.read(INV).head.count == 0
    assert store.investigation_ids() == (INV,)
    assert list(store.committed_files()) == [store._head_path(INV).name]
    assert len(list(store.directory.glob("*.investigation.json"))) == 2
    monkeypatch.setattr(store, "_publish", original)
    result = append(store)
    assert result.head.count == 1 and len(store.committed_files()) == 2
    assert len(list(store.directory.glob("*.investigation.json"))) == 2


def _competing_append(directory, expected, barrier, result):
    try:
        store = InvestigationStore(directory)
        barrier.wait(timeout=10)
        ledger = append(store, expected=expected)
        result.put(("committed", ledger.head.head_id))
    except RuntimeError as exc:
        result.put(("conflict", str(exc)))
    except BaseException as exc:
        result.put(("unexpected", repr(exc)))


def test_real_process_writers_share_cas_and_publish_one_revision(tmp_path):
    context = multiprocessing.get_context("spawn")
    barrier, result = context.Barrier(2), context.Queue()
    expected = head_for(INV, ()).head_id
    workers = [context.Process(target=_competing_append, args=(tmp_path, expected, barrier, result)) for _ in range(2)]
    try:
        for worker in workers:
            worker.start()
        outcomes = [result.get(timeout=15) for _ in workers]
        for worker in workers:
            worker.join(timeout=10)
        assert [worker.exitcode for worker in workers] == [0, 0]
        assert sorted(kind for kind, _ in outcomes) == ["committed", "conflict"]
        store = InvestigationStore(tmp_path)
        assert store.read(INV).head.count == 1 and len(store.committed_files()) == 2
    finally:
        for worker in workers:
            if worker.is_alive():
                worker.terminate()
            worker.join(timeout=5)
        result.close()


def test_shared_history_instance_is_reentrant_and_snapshot_handoff_is_exact_bytes(tmp_path):
    history = HistoryStore(tmp_path)
    store = InvestigationStore(tmp_path, history_store=history)
    with history._lock():
        saved = append(store)
        snapshot = store.committed_files()
    assert store.history_store is history
    assert all(isinstance(value, bytes) for value in snapshot.values())
    store._revision_path(INV, saved.head.tail_revision_id).write_bytes(b"changed after retained snapshot")
    assert revision_bytes(saved.revisions[0]) in snapshot.values()
    with pytest.raises(ValueError, match="exact sessions directory"):
        InvestigationStore(tmp_path / "different", history_store=history)


def test_genesis_failure_cannot_publish_or_register_a_revision(tmp_path, monkeypatch):
    store = InvestigationStore(tmp_path)

    def fail(*args, **kwargs):
        raise OSError("controlled genesis publication failure")

    monkeypatch.setattr(store, "_publish", fail)
    with pytest.raises(OSError, match="genesis"):
        append(store)
    with pytest.raises(FileNotFoundError):
        store.read(INV)
    assert store.investigation_ids() == () and store.committed_files() == {}
    assert not list(store.directory.glob("*.investigation.json"))


def test_different_retry_payload_never_promotes_failed_orphan(tmp_path, monkeypatch):
    store = InvestigationStore(tmp_path)
    first = append(store)
    before = store.committed_files()
    publish = store._publish

    def fail_head(path, data, *, replace):
        if replace:
            raise OSError("controlled failure before replacing head")
        return publish(path, data, replace=replace)

    monkeypatch.setattr(store, "_publish", fail_head)
    with pytest.raises(OSError, match="controlled"):
        append(store, content=content(title="Unpublished title"))
    (store.directory / ".staging-incomplete-head").write_bytes(b"partial staging bytes")
    assert store.read(INV) == first and store.committed_files() == before
    monkeypatch.setattr(store, "_publish", publish)
    result = append(store, content=content(title="Explicit retry title"))
    assert [r.content.title for r in result.revisions] == ["Synthetic investigation", "Explicit retry title"]
    assert len(list(store.directory.glob("*.investigation.json"))) == 4
    assert len(store.committed_files()) == 3


def test_error_after_head_replace_requires_reread_and_stale_retry_fails(tmp_path, monkeypatch):
    store = InvestigationStore(tmp_path)
    expected = head_for(INV, ()).head_id
    sync = store._sync_directory

    def fail_after_replace(directory):
        path = store._head_path(INV)
        if path.exists() and json.loads(path.read_bytes())["count"] == 1:
            raise OSError("controlled fsync failure after head replacement")
        return sync(directory)

    monkeypatch.setattr(store, "_sync_directory", fail_after_replace)
    with pytest.raises(OSError, match="after head"):
        append(store, expected=expected)
    assert store.read(INV).head.count == 1
    with pytest.raises(RuntimeError, match="head changed"):
        append(store, expected=expected)
    assert not list(store.directory.glob(".staging-*"))


def test_coherent_prefix_rollback_needs_independently_retained_head(tmp_path):
    store = InvestigationStore(tmp_path)
    first = append(store)
    snapshot = store.committed_files()
    second = append(store, content=content(title="Later attributed revision"))
    # Leave the later immutable revision on disk: it must not be auto-promoted.
    (store.directory / store._head_path(INV).name).write_bytes(snapshot[store._head_path(INV).name])
    assert store.read(INV) == first
    with pytest.raises(RuntimeError, match="head changed"):
        store.read(INV, expected_head_id=second.head.head_id)
    assert store.committed_files() == snapshot


@pytest.mark.parametrize("location", ["directory", "head", "revision", "dangling-head"])
def test_symlinked_evidence_paths_are_rejected(tmp_path, location):
    store = InvestigationStore(tmp_path)
    saved = append(store)
    if location == "directory":
        moved = tmp_path / "elsewhere"
        store.directory.rename(moved)
        store.directory.symlink_to(moved, target_is_directory=True)
    else:
        path = store._revision_path(INV, saved.head.tail_revision_id) if location == "revision" else store._head_path(INV)
        outside = tmp_path / "outside"
        if location != "dangling-head":
            outside.write_bytes(path.read_bytes())
        path.unlink()
        path.symlink_to(outside)
    for read in (lambda: store.read(INV), store.investigation_ids, store.committed_files):
        with pytest.raises(ValueError):
            read()


@pytest.mark.parametrize("identity", ["../outside", "inv-" + "g" * 32, "INV-" + "1" * 32, "inv-" + "1" * 31, INV + "/file"])
def test_invalid_investigation_identity_never_becomes_a_path(tmp_path, identity):
    store = InvestigationStore(tmp_path)
    with pytest.raises(ValueError, match="identity"):
        store.read(identity)
    with pytest.raises(ValueError, match="identity"):
        append(store, investigation_id=identity, expected=head_for(INV, ()).head_id)
    assert not store.directory.exists()


def test_other_investigation_revision_cannot_be_rebound_by_a_resealed_head():
    first = next_revision()
    with pytest.raises(ValueError, match="another investigation"):
        head_for("inv-" + "2" * 32, (first,))


@pytest.mark.parametrize("field,value", [("sequence", 3), ("previous_head_id", "ih-" + "f" * 64),
                                        ("previous_revision_id", "ir-" + "f" * 64)])
def test_resealed_revision_predecessors_are_checked(field, value):
    first = next_revision()
    second = next_revision((first,))
    payload = second.model_dump(mode="json")
    payload.update(revision_id="", **{field: value})
    forged = InvestigationRevision.model_validate(payload)
    with pytest.raises(ValueError, match="previous"):
        project(head_for(INV, (first, forged)), (first, forged))


def test_first_revision_cannot_cite_a_predecessor_even_with_a_fresh_seal():
    first = next_revision()
    payload = first.model_dump(mode="json")
    payload.update(revision_id="", previous_revision_id="ir-" + "f" * 64)
    forged = InvestigationRevision.model_validate(payload)
    with pytest.raises(ValueError, match="previous revision"):
        project(head_for(INV, (forged,)), (forged,))


@pytest.mark.parametrize("change", ["origin", "full-configuration"])
def test_origin_and_full_scope_are_immutable_across_revisions(change):
    first = next_revision()
    changed_scope, changed_origin = scope(), origin()
    if change == "origin":
        changed_origin = ArtifactSnapshot.model_validate({**changed_origin.model_dump(mode="json"), "label": "Rebound origin"})
    else:
        config = ConfigurationEpoch.model_validate({**changed_scope.configuration.model_dump(mode="json"), "profile_id": "different-profile-label"})
        assert config.epoch_id == changed_scope.configuration.epoch_id
        changed_scope = InvestigationScope(configuration=config)
        changed_origin = ArtifactSnapshot.model_validate({**changed_origin.model_dump(mode="json"), "configuration": config})
    second = next_revision((first,), scope=changed_scope, origin=changed_origin)
    with pytest.raises(ValueError, match="scope and legacy origin"):
        project(head_for(INV, (first, second)), (first, second))


def test_nested_model_copy_cannot_bypass_content_validation_or_seals():
    first = next_revision()
    changed = first.model_copy(update={"content": first.content.model_copy(update={"question": "Changed"})})
    with pytest.raises(ValueError):
        revision_bytes(changed)
    invalid = first.model_copy(update={"revision_id": "", "content": first.content.model_copy(update={"status": "closed"})})
    with pytest.raises(ValueError, match="close with"):
        head_for(INV, (invalid,))
    bad_checkpoint = first.maintenance_checkpoint.model_copy(update={"head_id": "mh-" + "f" * 64})
    with pytest.raises(ValueError):
        revision_bytes(first.model_copy(update={"revision_id": "", "maintenance_checkpoint": bad_checkpoint}))


def test_revision_limit_accepts_250_and_rejects_next_before_writing(tmp_path):
    store = InvestigationStore(tmp_path)
    refs, revisions = [], []
    head = head_for(INV, ())
    for index in range(250):
        revision = InvestigationRevision(investigation_id=INV, sequence=index + 1, previous_revision_id=head.tail_revision_id,
            previous_head_id=head.head_id, scope=scope(), origin=origin(), maintenance_checkpoint=maintenance_head(VEHICLE, ()),
            content=content(), actor=ACTOR, reason="Synthetic boundary fixture", recorded_utc=NOW)
        revisions.append(revision)
        refs.append(InvestigationRevisionRef(revision_id=revision.revision_id, sha256=hashlib.sha256(revision_bytes(revision)).hexdigest()))
        head = InvestigationHead(investigation_id=INV, count=len(refs), revisions=tuple(refs), tail_revision_id=revision.revision_id)
    assert project(head, revisions).head.count == 250
    store.directory.mkdir()
    head_bytes = (json.dumps(head.model_dump(mode="json"), sort_keys=True, separators=(",", ":")) + "\n").encode()
    store._head_path(INV).write_bytes(head_bytes)
    for revision in revisions:
        store._revision_path(INV, revision.revision_id).write_bytes(revision_bytes(revision))
    assert store.read(INV).head == head
    with pytest.raises(ValueError, match="250"):
        append(store, expected=head.head_id)
    assert store._head_path(INV).read_bytes() == head_bytes
    assert len(list(store.directory.glob("*.investigation.json"))) == 251
    with pytest.raises(ValueError, match="250"):
        head_for(INV, (*revisions, revisions[-1]))


def test_plan_text_is_retained_as_inert_text_and_cancelled_does_not_mean_performed(tmp_path):
    sentinel = tmp_path / "must-not-exist"
    proposed = plan(description=f"touch {sentinel}; $(echo inert); `echo inert`")
    test = {"test_id": "t1", "plan": proposed, "status": "cancelled", "result": {
        "plan_id": proposed.plan_id, "result": "not_performed", "summary": "Only a proposed test; it was not run",
        "reported_by": ACTOR, "occurred": {"precision": "unknown"}}}
    saved = append(InvestigationStore(tmp_path), content=content(
        hypotheses=[{"hypothesis_id": "h1", "statement": "Unresolved statement"}], tests=[test]))
    result = saved.revisions[0].content.tests[0]
    assert result.plan.description == proposed.description
    assert result.plan.execution_allowed is False and result.result.result == "not_performed"
    assert not sentinel.exists()


@pytest.mark.parametrize("values", [{"expected": None}, {"expected": "bad"}, {"actor": " "},
                                    {"reason": " "}, {"recorded_utc": "2026-12-01T18:00:00"}, {"content": None}])
def test_invalid_append_never_creates_a_registered_head(tmp_path, values):
    store = InvestigationStore(tmp_path)
    arguments = {"expected_head_id": head_for(INV, ()).head_id, "scope": scope(), "origin": origin(),
                 "maintenance_checkpoint": maintenance_head(VEHICLE, ()), "content": content(), "actor": ACTOR,
                 "reason": "Control", "recorded_utc": NOW}
    arguments.update({"expected_head_id" if key == "expected" else key: value for key, value in values.items()})
    with pytest.raises(ValueError):
        store.append(INV, **arguments)
    assert store.investigation_ids() == () and store.committed_files() == {}
    assert not store.directory.exists()
