"""Independent AR12 controls for immutable reasoning and exact evidence scope.

Pure fixtures author chronology, stable identities, and expected outcomes here.
They do not use a worker projection to compute the oracle. Runtime fixtures use
only newly created synthetic recordings; retained recordings remain unchanged.
"""
from __future__ import annotations

import hashlib
import importlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tarfile
import threading
import time
from types import SimpleNamespace

import pytest

from toyotascan.evidence.investigation_records import (
    ArtifactSelection, ArtifactSnapshot, EvidenceChoice, EvidenceInterpretation, EvidenceSpan,
    InvestigationContent, InvestigationCreate, InvestigationDraft, InvestigationEvidence,
    InvestigationHead, InvestigationHypothesis, InvestigationOutcome,
    InvestigationPlan, InvestigationRevision, InvestigationRevisionRef,
    InvestigationScope, InvestigationTest, InvestigationTestResult, InvestigationUpdate,
)
from toyotascan.evidence.maintenance_records import (
    MaintenanceEntry, MaintenanceEntryRef, MaintenanceHead, MaintenanceObservation,
    Occurrence,
)
from toyotascan.evidence.records import ConfigurationEpoch

VEHICLE = "independent-investigation"
INV = "inv-" + "12" * 16
STAMP = "2030-01-01T00:00:00Z"
CONFIG = ConfigurationEpoch(
    epoch_id=ConfigurationEpoch.make_id(VEHICLE, "1" * 64, "independent-1", ()),
    vehicle_ref=VEHICLE, synthetic=True, profile_id="independent", profile_hash="1" * 64,
    decoder_version="independent-1", calibrations=(),
)


def canonical(model):
    return (json.dumps(model.model_dump(mode="json"), ensure_ascii=True, sort_keys=True,
                       separators=(",", ":"), allow_nan=False) + "\n").encode("ascii")


def checkpoint(entries=(), *, vehicle=VEHICLE):
    return MaintenanceHead(vehicle_ref=vehicle, count=len(entries),
        tail_entry_id=entries[-1].entry_id if entries else None,
        entries=tuple(MaintenanceEntryRef(entry_id=e.entry_id, sha256=hashlib.sha256(canonical(e)).hexdigest())
                      for e in entries))


def maintenance_entry(description="Recorded context", *, previous=(), **changes):
    values = dict(vehicle_ref=VEHICLE, sequence=len(previous) + 1,
        previous_entry_id=previous[-1].entry_id if previous else None,
        previous_head_id=checkpoint(previous).head_id, operation="create", actor="Independent owner",
        recorded_utc=STAMP, observation=MaintenanceObservation(kind="observation",
            occurred=Occurrence(precision="unknown"), description=description, source="owner"))
    values.update(changes)
    return MaintenanceEntry(**values)


def span(session="raw-one", sha="2" * 64, *, start=0, end=100, **changes):
    values = dict(session_id=session, raw_sha256=sha, connection_epoch=1, start_ns=start, end_ns=end,
                  recording_start_utc_ns="1000", recording_end_utc_ns="1100")
    values.update(changes)
    return EvidenceSpan(**values)


def artifact(ref_id="raw-one", *, sha="2" * 64, **changes):
    values = dict(kind="recording", ref_id=ref_id, sha256=sha, label="Independent recorded evidence",
                  vehicle_ref=VEHICLE, configuration=CONFIG, spans=(span(ref_id, sha),))
    values.update(changes)
    return ArtifactSnapshot(**values)


def origin():
    return artifact("case-" + "3" * 24, sha="3" * 64, kind="case", spans=(span(),))


def evidence(evidence_id="e1", selected=None):
    return InvestigationEvidence(evidence_id=evidence_id, artifact=selected or artifact())


def plan(**changes):
    values = dict(title="A proposed comparison", description="Record observations during a later reviewed test.",
                  expected_observations="Distinguish the two stated explanations.", hypothesis_ids=("h1",))
    values.update(changes)
    return InvestigationPlan(**values)


def content(**changes):
    values = dict(title="Independent synthetic investigation", question="Which explanation remains supported?",
                  evidence=(evidence(),), hypotheses=(InvestigationHypothesis(hypothesis_id="h1",
                      statement="The recorded deviation is condition-dependent."),))
    values.update(changes)
    return InvestigationContent(**values)


def authored_head(revisions=(), *, identity=INV):
    return InvestigationHead(investigation_id=identity, count=len(revisions),
        tail_revision_id=revisions[-1].revision_id if revisions else None,
        revisions=tuple(InvestigationRevisionRef(revision_id=r.revision_id,
            sha256=hashlib.sha256(canonical(r)).hexdigest()) for r in revisions))


def revision(previous=(), **changes):
    values = dict(investigation_id=INV, sequence=len(previous) + 1,
        previous_revision_id=previous[-1].revision_id if previous else None,
        previous_head_id=authored_head(previous).head_id, scope=InvestigationScope(configuration=CONFIG),
        origin=origin(), maintenance_checkpoint=checkpoint(), content=content(), actor="Independent reviewer",
        reason="Record this explicit reasoning revision.", recorded_utc=STAMP)
    values.update(changes)
    return InvestigationRevision(**values)


@pytest.fixture
def methods():
    # No skip on missing implementation: contract-only checks can be selected
    # before the source handoff; the complete run must execute this boundary.
    return importlib.import_module("toyotascan.evidence.investigations")


def test_contract_plan_result_requires_the_exact_content_seal():
    original = plan()
    changed = plan(expected_observations="A different discriminating observation.")
    assert changed.plan_id != original.plan_id
    result = InvestigationTestResult(plan_id=original.plan_id, result="inconclusive",
        summary="No eligible observation was recorded.", reported_by="Independent owner",
        occurred=Occurrence(precision="unknown"))
    with pytest.raises(ValueError):
        InvestigationTest(test_id="test-one", plan=changed, status="reported", result=result)
    kept = InvestigationTest(test_id="test-one", plan=original, status="reported", result=result)
    assert kept.result.plan_id == original.plan_id


@pytest.mark.parametrize("status,result", [("planned", "inconclusive"), ("cancelled", "inconclusive"),
                                          ("reported", "not_performed")])
def test_contract_never_equates_planning_cancellation_and_reported_results(status, result):
    proposal = plan()
    result = InvestigationTestResult(plan_id=proposal.plan_id, result=result, summary="Explicit disposition",
        reported_by="Independent owner", occurred=Occurrence(precision="date", date="2026-12-01"))
    with pytest.raises(ValueError):
        InvestigationTest(test_id="t1", plan=proposal, status=status, result=result)


def test_contract_inconclusive_is_valid_without_invented_observations():
    proposal = plan()
    result = InvestigationTestResult(plan_id=proposal.plan_id, result="inconclusive", summary="No usable evidence",
        reported_by="Independent owner", occurred=Occurrence(precision="unknown"))
    saved = content(status="closed", tests=(InvestigationTest(test_id="t1", plan=proposal,
        status="reported", result=result),), outcome=InvestigationOutcome(disposition="inconclusive",
        summary="The proposed explanations remain unresolved."), unresolved_questions=("What would discriminate them?",))
    restored = InvestigationContent.model_validate_json(saved.model_dump_json())
    assert restored == saved and restored.tests[0].result.evidence_ids == ()
    assert restored.unresolved_questions == ("What would discriminate them?",)


@pytest.mark.parametrize("kind", ["test", "outcome"])
def test_contract_reported_observations_and_conclusions_require_evidence(kind):
    with pytest.raises(ValueError):
        if kind == "test":
            InvestigationTestResult(plan_id=plan().plan_id, result="reported_observation", summary="An assertion",
                reported_by="Independent owner", occurred=Occurrence(precision="unknown"))
        else:
            InvestigationOutcome(disposition="reported_conclusion", summary="An assertion")


def test_contract_closed_unresolved_outcome_is_rejected():
    with pytest.raises(ValueError):
        content(status="closed")


@pytest.mark.parametrize("link", ["hypothesis", "plan", "result", "outcome"])
def test_contract_rejects_dangling_local_references(link):
    options = {}
    if link == "hypothesis":
        options["hypotheses"] = (InvestigationHypothesis(hypothesis_id="h1", statement="Proposed explanation",
            evidence=(EvidenceInterpretation(evidence_id="absent", stance="contradicting", interpretation="Different scope"),)),)
    elif link == "plan":
        options["tests"] = (InvestigationTest(test_id="t1", plan=plan(hypothesis_ids=("absent",))),)
    elif link == "result":
        proposal = plan()
        options["tests"] = (InvestigationTest(test_id="t1", plan=proposal, status="reported",
            result=InvestigationTestResult(plan_id=proposal.plan_id, result="reported_observation", summary="Recorded assertion",
                reported_by="Owner", occurred=Occurrence(precision="unknown"), evidence_ids=("absent",))),)
    else:
        options["outcome"] = InvestigationOutcome(disposition="reported_conclusion", summary="Recorded interpretation", evidence_ids=("absent",))
    with pytest.raises(ValueError):
        content(**options)


def test_contract_origin_status_token_cannot_collide_with_a_local_id():
    choice = EvidenceChoice(kind="recording", ref_id="raw-one", expected_sha256="2" * 64, evidence_id="origin")
    assert choice.evidence_id == "origin"
    with pytest.raises(ValueError):
        EvidenceChoice(**{**choice.model_dump(), "evidence_id": "$origin"})


@pytest.mark.parametrize("field,value", [("raw_sha256", "4" * 64), ("recording_start_utc_ns", "999"),
                                        ("recording_end_utc_ns", "1101")])
def test_contract_repeated_recording_spans_share_one_hash_and_complete_bounds(field, value):
    second = span(start=50, end=100, **{field: value})
    with pytest.raises(ValueError):
        artifact(spans=(span(start=0, end=50), second))


def test_contract_duplicate_artifacts_are_not_additional_independent_evidence():
    with pytest.raises(ValueError):
        content(evidence=(evidence("e1"), evidence("e2")))


def test_projection_preserves_opposing_interpretations_and_explicit_inconclusive_outcome(methods):
    hypotheses = tuple(InvestigationHypothesis(hypothesis_id=identity, statement=statement, evidence=(
        EvidenceInterpretation(evidence_id="e1", stance=stance, interpretation=explanation),))
        for identity, statement, stance, explanation in (
            ("h1", "A condition-dependent deviation", "supporting", "The bounded recording supports this interpretation."),
            ("h2", "A persistent difference", "contradicting", "The same bounded evidence contradicts persistence.")))
    first = revision(content=content(hypotheses=hypotheses))
    second = revision((first,), content=content(hypotheses=hypotheses, status="closed",
        outcome=InvestigationOutcome(disposition="inconclusive", summary="Neither explanation has sufficient discriminating evidence."),
        unresolved_questions=("Can the observation be repeated?",)))
    before = canonical(first)
    ledger = methods.project(authored_head((first, second)), (first, second))
    assert ledger.revisions == (first, second)
    assert [h.evidence[0].stance for h in ledger.revisions[-1].content.hypotheses] == ["supporting", "contradicting"]
    assert ledger.revisions[-1].content.outcome.disposition == "inconclusive"
    assert canonical(ledger.revisions[0]) == before
    assert methods.revision_bytes(first) == before


def test_projection_entry_time_does_not_order_or_overwrite_revisions(methods):
    first = revision(recorded_utc="2030-01-02T00:00:00Z")
    second = revision((first,), recorded_utc="2030-01-01T00:00:00Z", content=content(title="Later entered revision"))
    ledger = methods.project(authored_head((first, second)), (first, second))
    assert [r.sequence for r in ledger.revisions] == [1, 2]
    assert ledger.revisions[1].content.title == "Later entered revision"


@pytest.mark.parametrize("fault", ["sequence", "previous-revision", "previous-head", "foreign-investigation"])
def test_projection_rejects_resealed_invalid_chains(methods, fault):
    first = revision()
    updates = {"sequence": {"sequence": 1}, "previous-revision": {"previous_revision_id": None},
               "previous-head": {"previous_head_id": authored_head().head_id},
               "foreign-investigation": {"investigation_id": "inv-" + "34" * 16}}[fault]
    second = revision((first,), **updates)
    with pytest.raises(ValueError):
        methods.project(authored_head((first, second)), (first, second))


@pytest.mark.parametrize("entity", ["evidence", "hypothesis", "test"])
def test_projection_removed_local_ids_cannot_be_rebound(methods, entity):
    first = revision(content=content(tests=(InvestigationTest(test_id="t1", plan=plan()),)))
    empty = content(evidence=(), hypotheses=(), tests=())
    removed = revision((first,), content=empty)
    options = {}
    if entity == "evidence":
        options["evidence"] = (evidence("e1", artifact("other-source", sha="4" * 64)),)
    elif entity == "hypothesis":
        options["hypotheses"] = (InvestigationHypothesis(hypothesis_id="h1", statement="A different explanation"),)
    else:
        options["tests"] = (InvestigationTest(test_id="t1", plan=plan(description="A different test method.")),)
    rebound = revision((first, removed), content=content(**options))
    with pytest.raises(ValueError):
        methods.project(authored_head((first, removed, rebound)), (first, removed, rebound))


def test_projection_same_identity_can_reappear_with_its_original_meaning(methods):
    first = revision(content=content(tests=(InvestigationTest(test_id="t1", plan=plan()),)))
    removed = revision((first,), content=content(evidence=(), hypotheses=(), tests=()))
    restored = revision((first, removed), content=first.content)
    ledger = methods.project(authored_head((first, removed, restored)), (first, removed, restored))
    assert ledger.revisions[-1].content == first.content


def test_projection_checkpoint_may_stay_equal_or_extend_exact_refs(methods):
    one = maintenance_entry()
    two = maintenance_entry("Later correction context", previous=(one,))
    first = revision(maintenance_checkpoint=checkpoint((one,)))
    same = revision((first,), maintenance_checkpoint=checkpoint((one,)))
    extended = revision((first, same), maintenance_checkpoint=checkpoint((one, two)))
    ledger = methods.project(authored_head((first, same, extended)), (first, same, extended))
    assert [r.maintenance_checkpoint.count for r in ledger.revisions] == [1, 1, 2]


@pytest.mark.parametrize("fault", ["rollback", "different-entry", "changed-byte-hash"])
def test_projection_checkpoint_extension_compares_full_refs_not_only_count_or_ids(methods, fault):
    one = maintenance_entry()
    original = checkpoint((one,))
    first = revision(maintenance_checkpoint=original)
    if fault == "rollback":
        next_head = checkpoint()
    elif fault == "different-entry":
        next_head = checkpoint((maintenance_entry("Different entry"),))
    else:
        next_head = MaintenanceHead(vehicle_ref=VEHICLE, count=1, tail_entry_id=one.entry_id,
            entries=(MaintenanceEntryRef(entry_id=one.entry_id, sha256="0" * 64),))
    second = revision((first,), maintenance_checkpoint=next_head)
    with pytest.raises(ValueError):
        methods.project(authored_head((first, second)), (first, second))


@pytest.mark.parametrize("fault", ["sha", "outside-prefix", "wrong-position", "wrong-prior-head"])
def test_projection_maintenance_entry_requires_canonical_bytes_and_exact_prefix_position(methods, fault):
    entry = maintenance_entry()
    if fault == "wrong-position":
        entry = maintenance_entry(previous=(maintenance_entry("Earlier entry"),))
    elif fault == "wrong-prior-head":
        entry = maintenance_entry(previous_head_id="mh-" + "0" * 64)
    selected = ArtifactSnapshot(kind="maintenance_entry", ref_id=entry.entry_id,
        sha256="0" * 64 if fault == "sha" else hashlib.sha256(canonical(entry)).hexdigest(),
        label="Captured context", vehicle_ref=VEHICLE, scope_basis="vehicle_reported_context", maintenance_entry=entry)
    head = checkpoint() if fault == "outside-prefix" else checkpoint((entry,))
    first = revision(maintenance_checkpoint=head, content=content(evidence=(evidence("e1", selected),)))
    with pytest.raises(ValueError):
        methods.project(authored_head((first,)), (first,))


def test_projection_nested_model_copy_cannot_bypass_plan_result_validation(methods):
    proposal = plan()
    reported = InvestigationTest(test_id="t1", plan=proposal, status="reported",
        result=InvestigationTestResult(plan_id=proposal.plan_id, result="inconclusive", summary="Unknown result",
            reported_by="Owner", occurred=Occurrence(precision="unknown")))
    bad = reported.model_copy(update={"result": reported.result.model_copy(update={"plan_id": "ip-" + "0" * 64})})
    first = revision(content=content().model_copy(update={"tests": (bad,)}))
    with pytest.raises(ValueError):
        methods.project(authored_head((first,)), (first,))


def test_contract_draft_retains_command_like_text_without_an_execution_field():
    proposal = plan(description="$(touch /tmp/should-never-exist); python -c 'raise SystemExit(9)'", expected_observations="No command is run.")
    draft = InvestigationDraft(title="Inert proposal", question="What should a person observe?",
        hypotheses=(InvestigationHypothesis(hypothesis_id="h1", statement="An operator question"),),
        tests=(InvestigationTest(test_id="t1", plan=proposal),))
    assert draft.tests[0].status == "planned" and draft.tests[0].result is None
    assert draft.tests[0].plan.execution_allowed is False
    assert "$(touch" in draft.tests[0].plan.description


def new_store(folder):
    from toyotascan.evidence.investigation_store import InvestigationStore
    from toyotascan.evidence.longitudinal_store import HistoryStore
    return InvestigationStore(folder, history_store=HistoryStore(folder))


def append_revision(store, *, expected=None, **changes):
    if expected is None:
        try:
            expected = store.read(INV).head.head_id
        except FileNotFoundError:
            expected = authored_head().head_id
    values = dict(scope=InvestigationScope(configuration=CONFIG), origin=origin(),
        maintenance_checkpoint=checkpoint(), content=content(), actor="Independent reviewer",
        reason="Explicit saved reasoning", recorded_utc=STAMP)
    values.update(changes)
    return store.append(INV, expected, **values)


def stored_bytes(folder):
    return {path.relative_to(folder).as_posix(): path.read_bytes() for path in folder.rglob("*")
            if path.is_file() and path.name != ".write.lock"}


def investigation_paths(folder, ledger):
    directory = folder / "investigations"
    return (directory / f"{INV}.head.investigation.json",
            directory / f"{INV}.{ledger.revisions[-1].revision_id}.investigation.json")


def test_store_unknown_identity_is_not_a_published_empty_case(tmp_path):
    store = new_store(tmp_path)
    with pytest.raises(FileNotFoundError):
        store.read(INV)
    assert store.investigation_ids() == () and store.committed_files() == {}


def test_store_persists_exact_independently_canonicalized_bytes(tmp_path):
    store = new_store(tmp_path)
    ledger = append_revision(store, content=content(title="Observation — æøå"))
    head_path, revision_path = investigation_paths(tmp_path, ledger)
    assert head_path.read_bytes() == canonical(ledger.head)
    assert revision_path.read_bytes() == canonical(ledger.revisions[0])
    assert store.read(INV) == ledger
    assert store.committed_files() == {head_path.name: head_path.read_bytes(), revision_path.name: revision_path.read_bytes()}


def test_store_stale_head_never_implicitly_merges_an_edit(tmp_path):
    store = new_store(tmp_path)
    first = append_revision(store)
    second = append_revision(store, content=content(title="Another reviewer saved first"))
    before = stored_bytes(tmp_path)
    with pytest.raises(RuntimeError):
        append_revision(store, expected=first.head.head_id, content=content(title="Stale draft"))
    with pytest.raises(RuntimeError):
        store.read(INV, expected_head_id=first.head.head_id)
    assert stored_bytes(tmp_path) == before and store.read(INV) == second


@pytest.mark.parametrize("fault", ["tail-edit", "tail-delete", "head-delete", "head-hash", "noncanonical-bytes"])
def test_store_rejects_corrupted_tail_or_head_before_returning_saved_reasoning(tmp_path, fault):
    store = new_store(tmp_path)
    append_revision(store)
    ledger = append_revision(store, content=content(title="Final saved revision"))
    head_path, tail = investigation_paths(tmp_path, ledger)
    if fault == "tail-delete":
        tail.unlink()
    elif fault == "head-delete":
        head_path.unlink()
    elif fault == "head-hash":
        data = json.loads(head_path.read_bytes())
        data["revisions"][-1]["sha256"] = "0" * 64
        head_path.write_text(json.dumps(data))
    elif fault == "noncanonical-bytes":
        tail.write_bytes(tail.read_bytes() + b"\n")
    else:
        data = json.loads(tail.read_bytes())
        data["content"]["outcome"]["summary"] = "Altered last conclusion"
        tail.write_text(json.dumps(data))
    with pytest.raises((ValueError, OSError)):
        store.read(INV)
    with pytest.raises((ValueError, OSError)):
        store.committed_files()


def test_store_retained_head_detects_complete_rollback_without_claiming_notarization(tmp_path):
    store = new_store(tmp_path)
    first = append_revision(store)
    old = stored_bytes(tmp_path)
    latest = append_revision(store, content=content(title="A later saved conclusion"))
    for path in store.directory.iterdir():
        path.unlink()
    for name, data in old.items():
        (tmp_path / name).write_bytes(data)
    assert store.read(INV) == first  # A coherent whole-state rollback has no internal witness.
    with pytest.raises(RuntimeError):
        store.read(INV, expected_head_id=latest.head.head_id)
    with pytest.raises(RuntimeError):
        append_revision(store, expected=latest.head.head_id)
    assert stored_bytes(tmp_path) == old


@pytest.mark.parametrize("existing", [False, True])
def test_store_failed_head_publication_preserves_prior_visibility_and_exact_retry(tmp_path, monkeypatch, existing):
    store = new_store(tmp_path)
    prior = append_revision(store) if existing else None
    expected = prior.head.head_id if prior else authored_head().head_id
    actual_replace = os.replace

    def interrupted(source, destination):
        if str(destination).endswith(".head.investigation.json"):
            raise OSError("independent interruption before head publication")
        return actual_replace(source, destination)

    monkeypatch.setattr(os, "replace", interrupted)
    with pytest.raises(OSError, match="independent interruption"):
        append_revision(store, expected=expected, content=content(title="Pending explicit revision"))
    current = store.read(INV)
    assert current.head.head_id == expected
    assert current.revisions == (prior.revisions if prior else ())
    assert store.investigation_ids() == (INV,)
    committed = store.committed_files()
    assert len(committed) == (2 if existing else 1)
    all_revisions = tuple(store.directory.glob("*.ir-*.investigation.json"))
    assert len(all_revisions) == (2 if existing else 1)
    monkeypatch.setattr(os, "replace", actual_replace)
    recovered = append_revision(store, expected=expected, content=content(title="Pending explicit revision"))
    assert recovered.head.count == (2 if existing else 1)
    assert recovered.revisions[-1].content.title == "Pending explicit revision"
    assert len(tuple(store.directory.glob("*.ir-*.investigation.json"))) == len(all_revisions)


def test_store_lost_ack_after_head_replace_requires_reload_instead_of_duplicate_append(tmp_path, monkeypatch):
    store = new_store(tmp_path)
    actual_replace = os.replace

    def lost_ack(source, destination):
        actual_replace(source, destination)
        raise OSError("independent lost acknowledgement after publication")

    monkeypatch.setattr(os, "replace", lost_ack)
    genesis = authored_head().head_id
    with pytest.raises(OSError, match="lost acknowledgement"):
        append_revision(store, expected=genesis)
    committed = store.read(INV)
    assert committed.head.count == 1
    monkeypatch.setattr(os, "replace", actual_replace)
    with pytest.raises(RuntimeError):
        append_revision(store, expected=genesis)
    assert store.read(INV) == committed


@pytest.mark.parametrize("identity", ["../outside", "inv-" + "1" * 31, "inv-" + "1" * 32 + "/child"])
def test_store_identity_cannot_escape_its_namespace(tmp_path, identity):
    store = new_store(tmp_path)
    with pytest.raises(ValueError):
        store.read(identity)
    assert not (tmp_path.parent / "outside").exists()
    assert store.investigation_ids() == ()


def test_store_symlinked_revision_is_not_verified_evidence(tmp_path):
    store = new_store(tmp_path / "sessions")
    ledger = append_revision(store)
    _, target = investigation_paths(tmp_path / "sessions", ledger)
    outside = tmp_path / "same-bytes-elsewhere.json"
    outside.write_bytes(target.read_bytes())
    target.unlink()
    target.symlink_to(outside)
    with pytest.raises(ValueError):
        store.read(INV)


def test_store_competing_processes_cannot_publish_two_revisions_from_one_head(tmp_path):
    folder = tmp_path / "sessions"
    store = new_store(folder)
    initial = append_revision(store)
    script = r'''
import json,sys,time
from pathlib import Path
from tests.test_investigation_controls import append_revision,content,new_store
folder,gate,ready,expected,title=sys.argv[1:]
store=new_store(Path(folder))
Path(ready).touch()
deadline=time.monotonic()+15
while not Path(gate).exists():
    if time.monotonic()>deadline: raise RuntimeError("start gate timeout")
    time.sleep(.01)
try:
    result=append_revision(store,expected=expected,content=content(title=title))
    print(json.dumps({"status":"published","head":result.head.head_id,"title":title}))
except RuntimeError:
    print(json.dumps({"status":"conflict","title":title}))
'''
    gate = tmp_path / "start"
    processes = []
    try:
        for index in range(2):
            processes.append(subprocess.Popen([sys.executable, "-B", "-c", script, str(folder), str(gate),
                str(tmp_path / f"ready-{index}"), initial.head.head_id, f"Reviewer {index}"],
                cwd=Path(__file__).parents[1], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True))
        deadline = time.monotonic() + 15
        while not all((tmp_path / f"ready-{i}").exists() for i in range(2)):
            assert time.monotonic() < deadline, "child process did not reach the start gate"
            time.sleep(.01)
        gate.touch()
        results = []
        for process in processes:
            stdout, stderr = process.communicate(timeout=20)
            assert process.returncode == 0, stderr
            results.append(json.loads(stdout))
        assert sorted(r["status"] for r in results) == ["conflict", "published"]
        final = store.read(INV)
        assert final.head.count == 2 and final.revisions[0] == initial.revisions[0]
        winner = next(r for r in results if r["status"] == "published")
        assert final.head.head_id == winner["head"] and final.revisions[-1].content.title == winner["title"]
    finally:
        for process in processes:
            if process.poll() is None:
                process.kill()
                process.wait()


def legacy_source(folder, *, sid="independent-case-source", vehicle=VEHICLE, decoder="independent-control-1", day=1):
    from toyotascan.evidence.cases import CaseStore, WindowSpec, make_case
    from toyotascan.evidence.trip import derive_trip, write_sidecar
    from .test_battery_controls import Recording
    folder.mkdir(parents=True, exist_ok=True)
    raw = Recording(sid)
    raw.header = raw.header.model_copy(update={"vehicle": raw.header.vehicle.model_copy(update={"pseudonym": vehicle}),
        "decoder_version": decoder, "wall_clock_origin_utc": f"2026-11-{day:02d}T00:00:00.000000001Z"})
    raw.context()
    raw.sweep(0, 100)
    raw.sweep(20_000_000_000, 200)
    path = raw.write(folder, 60_000_000_000)
    manifest = derive_trip([path])
    derived_path = write_sidecar(manifest, folder / "derived")
    case = make_case(manifest, {sid: path}, [
        WindowSpec(session_id=sid, connection_epoch=1, start_ns=0, end_ns=10_000_000_000,
                   role="comparison", label="Initial observed interval"),
        WindowSpec(session_id=sid, connection_epoch=1, start_ns=20_000_000_000, end_ns=30_000_000_000,
                   role="symptom", label="Later observed interval"),
    ], title="Independent recorded case", complaint="A synthetic question, without a diagnosis")
    case_path = CaseStore(folder / "cases").save(case)
    return SimpleNamespace(folder=folder, raw=path, manifest=manifest, derived_path=derived_path,
                           case=case, case_path=case_path)


def runtime_fixture(folder):
    from toyotascan.evidence.investigation_runtime import InvestigationRuntime
    from toyotascan.evidence.longitudinal_store import HistoryStore
    from toyotascan.evidence.maintenance_store import MaintenanceStore
    fixture = legacy_source(folder)
    fixture.history = HistoryStore(folder)
    fixture.runtime = InvestigationRuntime(folder, history_store=fixture.history)
    fixture.maintenance = MaintenanceStore(folder, history_store=fixture.history)
    fixture.selection = ArtifactSelection(kind="case", ref_id=fixture.case.case_id,
        expected_sha256=hashlib.sha256(fixture.case_path.read_bytes()).hexdigest())
    fixture.draft = InvestigationDraft(title="Independent recorded investigation", question="What would distinguish these explanations?",
        evidence=(EvidenceChoice(**fixture.selection.model_dump(), evidence_id="origin"),),
        hypotheses=(InvestigationHypothesis(hypothesis_id="h1", statement="The difference depends on operating conditions",
            evidence=(EvidenceInterpretation(evidence_id="origin", stance="supporting",
                interpretation="This comparison is one bounded supporting observation."),)),))
    return fixture


def create_investigation(fixture, *, draft=None, partition_id=None):
    body = InvestigationCreate(origin=fixture.selection, partition_id=partition_id,
        expected_maintenance_head_id=fixture.maintenance.read(fixture.case.vehicle_ref).head.head_id,
        actor="Independent reviewer", reason="Open this recorded question", draft=draft or fixture.draft)
    return fixture.runtime.create(body, recorded_utc=STAMP)


def update_request(fixture, view, *, draft=None, **changes):
    values = dict(expected_head_id=view.ledger.head.head_id,
        expected_maintenance_head_id=fixture.maintenance.read(fixture.case.vehicle_ref).head.head_id,
        actor="Independent reviewer", reason="Record new interpretation", draft=draft or fixture.draft)
    values.update(changes)
    return InvestigationUpdate(**values)


def add_maintenance(fixture, description="Independent reported context", **changes):
    values = dict(operation="create", actor="Owner", recorded_utc=STAMP,
        observation=MaintenanceObservation(kind="observation", occurred=Occurrence(precision="unknown"),
            description=description, source="owner"))
    values.update(changes)
    current = fixture.maintenance.read(fixture.case.vehicle_ref)
    return fixture.maintenance.append(fixture.case.vehicle_ref, current.head.head_id, **values)


def inconclusive_draft(draft):
    return draft.model_copy(update={"status": "closed", "outcome": InvestigationOutcome(disposition="inconclusive",
        summary="The original evidence is insufficient; no repair success is established."),
        "unresolved_questions": ("What evidence is still needed?",)})


def test_runtime_preserves_legacy_bytes_and_distinguishes_origin_status_from_local_origin(tmp_path):
    fixture = runtime_fixture(tmp_path)
    originals = stored_bytes(tmp_path)
    initial = create_investigation(fixture)
    identity = initial.ledger.head.investigation_id
    before = canonical(initial.ledger.revisions[0])
    closed = fixture.runtime.update(identity, update_request(fixture, initial,
        draft=inconclusive_draft(fixture.draft)), recorded_utc="2030-01-02T00:00:00Z")
    assert closed.ledger.head.investigation_id == identity and closed.ledger.head.count == 2
    assert canonical(closed.ledger.revisions[0]) == before
    assert closed.ledger.revisions[-1].content.outcome.disposition == "inconclusive"
    assert {item.evidence_id for item in closed.context.evidence} == {"$origin", "origin"}
    assert all(item.status == "verified" for item in closed.context.evidence)
    historical = fixture.runtime.view(identity, initial.selected_revision_id)
    assert historical.selected_revision_id == initial.selected_revision_id
    assert historical.ledger.revisions[0] == initial.ledger.revisions[0]
    assert all((tmp_path / name).read_bytes() == data for name, data in originals.items())


def test_runtime_identical_initial_content_still_creates_distinct_investigations(tmp_path):
    fixture = runtime_fixture(tmp_path)
    first, second = create_investigation(fixture), create_investigation(fixture)
    assert first.ledger.head.investigation_id != second.ledger.head.investigation_id
    assert first.selected_revision_id != second.selected_revision_id
    assert first.ledger.revisions[0].content == second.ledger.revisions[0].content
    with pytest.raises(FileNotFoundError):
        fixture.runtime.view(first.ledger.head.investigation_id, second.selected_revision_id)


def test_runtime_stale_maintenance_head_is_not_silently_recaptured(tmp_path):
    fixture = runtime_fixture(tmp_path)
    initial = create_investigation(fixture)
    body = update_request(fixture, initial)
    maintenance = add_maintenance(fixture)
    saved = fixture.runtime.store.committed_files()
    with pytest.raises(RuntimeError):
        fixture.runtime.update(initial.ledger.head.investigation_id, body, recorded_utc=STAMP)
    current = fixture.runtime.view(initial.ledger.head.investigation_id)
    assert current.ledger == initial.ledger
    assert current.context.maintenance_status == "extended"
    assert current.context.current_head == maintenance.head
    assert current.context.captured_head_id == initial.ledger.revisions[0].maintenance_checkpoint.head_id
    assert fixture.runtime.store.committed_files() == saved
    revised = fixture.runtime.update(initial.ledger.head.investigation_id,
        update_request(fixture, current), recorded_utc=STAMP)
    assert revised.ledger.revisions[-1].maintenance_checkpoint == maintenance.head


@pytest.mark.parametrize("fault", ["missing", "changed"])
def test_runtime_missing_or_changed_carried_evidence_is_retained_but_cannot_be_newly_selected(tmp_path, fault):
    fixture = runtime_fixture(tmp_path)
    initial = create_investigation(fixture)
    captured = initial.ledger.revisions[0].content.evidence[0]
    if fault == "missing":
        fixture.raw.unlink()
    else:
        fixture.raw.write_bytes(fixture.raw.read_bytes() + b"\n")
    identity = initial.ledger.head.investigation_id
    current = fixture.runtime.view(identity)
    assert current.ledger == initial.ledger
    assert all(item.status == fault for item in current.context.evidence)
    closed = fixture.runtime.update(identity, update_request(fixture, current,
        draft=inconclusive_draft(fixture.draft)), recorded_utc=STAMP)
    assert closed.ledger.revisions[-1].content.evidence == (captured,)
    new_choice = fixture.draft.evidence[0].model_copy(update={"evidence_id": "new-origin"})
    fresh = InvestigationDraft(title="New selection", question="Can unavailable evidence be newly selected?", evidence=(new_choice,))
    before = fixture.runtime.store.committed_files()
    with pytest.raises((ValueError, OSError)):
        fixture.runtime.update(identity, update_request(fixture, closed, draft=fresh), recorded_utc=STAMP)
    assert fixture.runtime.store.committed_files() == before


def test_runtime_removed_evidence_returns_as_the_same_snapshot_when_source_is_lost(tmp_path):
    fixture = runtime_fixture(tmp_path)
    initial = create_investigation(fixture)
    empty = InvestigationDraft(title="Evidence temporarily removed", question="A retained question")
    removed = fixture.runtime.update(initial.ledger.head.investigation_id,
        update_request(fixture, initial, draft=empty), recorded_utc=STAMP)
    fixture.raw.unlink()
    restored = fixture.runtime.update(initial.ledger.head.investigation_id,
        update_request(fixture, removed, draft=inconclusive_draft(fixture.draft)), recorded_utc=STAMP)
    assert restored.ledger.revisions[-1].content.evidence == initial.ledger.revisions[0].content.evidence
    assert next(item for item in restored.context.evidence if item.evidence_id == "origin").status == "missing"


@pytest.mark.parametrize("fault", ["entry-edited", "head-missing", "coherent-rollback"])
def test_runtime_invalid_current_maintenance_cannot_hide_history_or_enable_saves(tmp_path, fault):
    fixture = runtime_fixture(tmp_path)
    first_maintenance = add_maintenance(fixture, "Earlier maintenance")
    earlier_files = {p.name: p.read_bytes() for p in fixture.maintenance.directory.iterdir()}
    latest = add_maintenance(fixture, "Later maintenance")
    initial = create_investigation(fixture)
    head_file = next(fixture.maintenance.directory.glob("*.head.maintenance.json"))
    if fault == "head-missing":
        head_file.unlink()
    elif fault == "coherent-rollback":
        for p in fixture.maintenance.directory.iterdir():
            p.unlink()
        for name, data in earlier_files.items():
            (fixture.maintenance.directory / name).write_bytes(data)
    else:
        path = next(fixture.maintenance.directory.glob(f"*.{latest.entries[-1].entry_id}.maintenance.json"))
        data = json.loads(path.read_bytes())
        data["observation"]["description"] = "Changed recorded context"
        path.write_text(json.dumps(data))
    current = fixture.runtime.view(initial.ledger.head.investigation_id)
    assert current.ledger == initial.ledger and current.context.save_blocked_reason
    assert current.context.maintenance_status == ("invalid_prefix" if fault == "coherent-rollback" else "unavailable")
    before = fixture.runtime.store.committed_files()
    body = InvestigationUpdate(expected_head_id=initial.ledger.head.head_id,
        expected_maintenance_head_id=first_maintenance.head.head_id if fault == "coherent-rollback" else latest.head.head_id,
        actor="Owner", reason="Must not save over invalid context", draft=fixture.draft)
    with pytest.raises((ValueError, OSError, RuntimeError)):
        fixture.runtime.update(initial.ledger.head.investigation_id, body, recorded_utc=STAMP)
    assert fixture.runtime.store.committed_files() == before


@pytest.mark.parametrize("operation,status", [("correct", "superseded"), ("retract", "retracted")])
def test_runtime_later_maintenance_revision_changes_only_current_disclosure(tmp_path, operation, status):
    fixture = runtime_fixture(tmp_path)
    entry = add_maintenance(fixture).entries[-1]
    selected = EvidenceChoice(kind="maintenance_entry", ref_id=entry.entry_id,
        expected_sha256=hashlib.sha256(canonical(entry)).hexdigest(), evidence_id="reported-context")
    draft = fixture.draft.model_copy(update={"evidence": (*fixture.draft.evidence, selected)})
    initial = create_investigation(fixture, draft=draft)
    before = fixture.runtime.store.committed_files()
    add_maintenance(fixture, "Corrected owner report", operation=operation, target_entry_id=entry.entry_id,
        reason="Later explicit revision", **({"observation": None} if operation == "retract" else {}))
    current = fixture.runtime.view(initial.ledger.head.investigation_id)
    assert current.ledger == initial.ledger and current.context.maintenance_status == "extended"
    assert next(e for e in current.context.evidence if e.evidence_id == "reported-context").status == status
    assert fixture.runtime.store.committed_files() == before


@pytest.mark.parametrize("foreign", ["vehicle", "configuration"])
def test_runtime_new_evidence_cannot_cross_vehicle_or_observed_configuration(tmp_path, foreign):
    fixture = runtime_fixture(tmp_path)
    initial = create_investigation(fixture)
    other = legacy_source(tmp_path, sid="other-recording", vehicle="different-vehicle" if foreign == "vehicle" else VEHICLE,
        decoder="another-decoder" if foreign == "configuration" else "independent-control-1")
    selected = EvidenceChoice(kind="case", ref_id=other.case.case_id,
        expected_sha256=hashlib.sha256(other.case_path.read_bytes()).hexdigest(), evidence_id="foreign")
    draft = fixture.draft.model_copy(update={"evidence": (*fixture.draft.evidence, selected)})
    before = fixture.runtime.store.committed_files()
    with pytest.raises(ValueError):
        fixture.runtime.update(initial.ledger.head.investigation_id,
            update_request(fixture, initial, draft=draft), recorded_utc=STAMP)
    assert fixture.runtime.store.committed_files() == before


def test_runtime_known_edit_does_not_read_unrelated_raw_payloads(tmp_path, monkeypatch):
    fixture = runtime_fixture(tmp_path)
    initial = create_investigation(fixture)
    other = legacy_source(tmp_path, sid="unrelated-recording", vehicle="other-vehicle")
    original = Path.read_bytes

    def guarded(path):
        assert path != other.raw, "known-investigation edit analyzed unrelated raw"
        return original(path)

    monkeypatch.setattr(Path, "read_bytes", guarded)
    revised = fixture.runtime.update(initial.ledger.head.investigation_id,
        update_request(fixture, initial, draft=inconclusive_draft(fixture.draft)), recorded_utc=STAMP)
    assert revised.ledger.head.count == 2


def test_runtime_plan_text_never_invokes_process_execution(tmp_path, monkeypatch):
    fixture = runtime_fixture(tmp_path)
    sentinel = tmp_path / "must-not-be-created"
    proposal = plan(description=f"touch {sentinel}; $(python -c 'raise SystemExit(9)')")
    draft = fixture.draft.model_copy(update={"tests": (InvestigationTest(test_id="t1", plan=proposal),)})

    def forbidden(*args, **kwargs):
        raise AssertionError("A recorded plan attempted process execution")

    monkeypatch.setattr(subprocess, "Popen", forbidden)
    monkeypatch.setattr(os, "system", forbidden)
    view = create_investigation(fixture, draft=draft)
    assert view.ledger.revisions[0].content.tests[0].plan.description == proposal.description
    assert view.ledger.revisions[0].execution_allowed is False and not sentinel.exists()


def history_fixture(fixture, *, end_ns=60_000_000_000):
    from toyotascan.evidence.battery_records import BatteryScope
    from toyotascan.evidence.longitudinal import accept_baseline
    from toyotascan.evidence.longitudinal_records import HistoryPartition, HistorySelection
    from toyotascan.evidence.longitudinal_store import make_history_window
    partition = HistoryPartition(configuration=fixture.manifest.configuration,
        label="Explicit synthetic configuration", declared_by="Independent owner",
        rationale="Three distinct original recordings", created_utc=STAMP)
    fixture.history.save_partition(partition)
    sources = [fixture, *(legacy_source(fixture.folder, sid=f"reference-{n}", day=n) for n in (2, 3))]
    windows = tuple(make_history_window(source.raw, HistorySelection(
        scope=BatteryScope(session_id=source.manifest.raw[0].session_id, connection_epoch=1,
            start_ns=0, end_ns=end_ns),
        expected_sha256=hashlib.sha256(source.raw.read_bytes()).hexdigest()), partition) for source in sources)
    baseline = accept_baseline(partition, windows, title="Recorded reference evidence", accepted_by="Independent owner",
        rationale="Descriptive reference only", accepted_utc=STAMP)
    path = fixture.history.save_baseline(baseline)
    return SimpleNamespace(partition=partition, baseline=baseline, path=path, sources=sources)


def shifted_report(report):
    """A self-consistent +100 mV block-9 forgery, without changing raw evidence."""
    def shifted(values, amount):
        return tuple(v + amount if i == 8 else v for i, v in enumerate(values))
    return type(report).model_validate(report.model_copy(update={
        "intervals": tuple(i.model_copy(update={"voltages_v": shifted(i.voltages_v, .1),
            "residuals_mv": shifted(i.residuals_mv, 100)}) for i in report.intervals),
        "traces": tuple(t.model_copy(update={"intervals": tuple(i.model_copy(update={"value": i.value + .1})
            for i in t.intervals)}) if t.signal_id == "hv_battery.block_voltage.09" else t for t in report.traces),
        "residuals": tuple(r.model_copy(update={k: getattr(r, k) + 100 if getattr(r, k) is not None else None
            for k in ("mean_mv", "min_mv", "max_mv")}) if r.block == 9 else r for r in report.residuals),
        "strata": tuple(s.model_copy(update={"residual_mean_mv": shifted(s.residual_mean_mv, 100)})
            for s in report.strata),
    }).model_dump())


@pytest.mark.parametrize("kind", ["battery_case", "baseline"])
def test_runtime_resealed_numerical_forgery_is_changed_rejects_new_selection_and_backup(tmp_path, kind):
    from toyotascan.evidence.battery import compare_battery
    from toyotascan.evidence.battery_store import make_battery_case
    from toyotascan.evidence.longitudinal import accept_baseline
    from toyotascan.evidence.longitudinal_records import HistoryWindow
    from toyotascan.recording.backup import create_backup
    fixture = runtime_fixture(tmp_path / "sessions")
    source_bytes = fixture.raw.read_bytes()
    if kind == "battery_case":
        good = make_battery_case(fixture.case, {fixture.manifest.raw[0].session_id: fixture.raw})
        path = fixture.runtime.battery.save(fixture.case, good)
        selected = ArtifactSelection(kind=kind, ref_id=path.name.removesuffix(".battery-case.json"),
            expected_sha256=hashlib.sha256(path.read_bytes()).hexdigest())
        exact = fixture.runtime.resolve(selected)
        shifted = shifted_report(good.symptom)
        # The authored recordings have block 9 at 100 then 200 mV, not 300.
        assert good.symptom.strata[0].residual_mean_mv[8] == pytest.approx(200)
        assert shifted.strata[0].residual_mean_mv[8] == pytest.approx(300)
        forged = type(good).model_validate(good.model_copy(update={"symptom": shifted,
            "assessment": compare_battery(good.comparison, shifted)}).model_dump())
        bad_path = fixture.runtime.battery.save(fixture.case, forged)
        bad_id = bad_path.name.removesuffix(".battery-case.json")
        partition_id = None
    else:
        history = history_fixture(fixture)
        good = history.baseline
        selected = ArtifactSelection(kind=kind, ref_id=good.baseline_id,
            expected_sha256=hashlib.sha256(history.path.read_bytes()).hexdigest())
        exact = fixture.runtime.resolve(selected)
        forged_windows = tuple(HistoryWindow.model_validate(w.model_copy(update={"window_id": "",
            "report": shifted_report(w.report)}).model_dump()) for w in good.references)
        forged = accept_baseline(history.partition, forged_windows, title=good.title, accepted_by=good.accepted_by,
            rationale=good.rationale, accepted_utc=good.accepted_utc)
        # 20 s at 100 + 40 s at 200 gives 500/3 mV per independent recording.
        assert good.references[0].report.strata[0].residual_mean_mv[8] == pytest.approx(500 / 3)
        assert forged.references[0].report.strata[0].residual_mean_mv[8] == pytest.approx(800 / 3)
        bad_path = fixture.history.save_baseline(forged)
        bad_id, partition_id = forged.baseline_id, history.partition.partition_id
    bad_sha = hashlib.sha256(bad_path.read_bytes()).hexdigest()
    initial = create_investigation(fixture, partition_id=partition_id)
    selection = EvidenceChoice(kind=kind, ref_id=bad_id, expected_sha256=bad_sha, evidence_id="forged")
    draft = fixture.draft.model_copy(update={"evidence": (*fixture.draft.evidence, selection)})
    with pytest.raises(ValueError, match="exact recorded source"):
        fixture.runtime.update(initial.ledger.head.investigation_id,
            update_request(fixture, initial, draft=draft), recorded_utc=STAMP)
    assert fixture.runtime.store.read(initial.ledger.head.investigation_id) == initial.ledger
    # Simulate a structurally sound revision written before raw rederivation was
    # introduced. Pure projection is intentionally not an external-file oracle.
    old = initial.ledger.revisions[-1]
    bad_snapshot = exact.model_copy(update={"ref_id": bad_id, "sha256": bad_sha})
    imported = fixture.runtime.store.append(initial.ledger.head.investigation_id, initial.ledger.head.head_id,
        scope=old.scope, origin=old.origin, maintenance_checkpoint=old.maintenance_checkpoint,
        content=old.content.model_copy(update={"evidence": (*old.content.evidence,
            InvestigationEvidence(evidence_id="forged", artifact=bad_snapshot))}),
        actor="Historical importer", reason="Retain the pre-fix saved reasoning", recorded_utc=STAMP)
    disclosed = fixture.runtime.view(initial.ledger.head.investigation_id)
    assert disclosed.ledger == imported
    assert next(s for s in disclosed.context.evidence if s.evidence_id == "forged").status == "changed"
    archive = tmp_path / "must-not-publish.tgz"
    with pytest.raises(ValueError, match="exact recorded source"):
        create_backup(fixture.folder, archive)
    assert not archive.exists() and fixture.raw.read_bytes() == source_bytes


def test_runtime_manual_partition_assignment_cannot_be_omitted_or_substituted(tmp_path):
    from toyotascan.evidence.longitudinal_records import HistoryPartition
    fixture = runtime_fixture(tmp_path)
    history = history_fixture(fixture)
    with pytest.raises(ValueError):
        create_investigation(fixture)
    wrong = HistoryPartition(configuration=history.partition.configuration, label="Another declaration",
        declared_by="Another owner", rationale="Separate immutable grouping", created_utc=STAMP)
    fixture.history.save_partition(wrong)
    with pytest.raises(ValueError):
        create_investigation(fixture, partition_id=wrong.partition_id)
    view = create_investigation(fixture, partition_id=history.partition.partition_id)
    assert view.ledger.revisions[0].scope.partition == history.partition
    assert all(e.status == "verified" for e in view.context.evidence)


def test_runtime_later_assignment_discloses_incompatibility_without_rewriting_saved_scope(tmp_path):
    fixture = runtime_fixture(tmp_path)
    initial = create_investigation(fixture)
    history_fixture(fixture)
    current = fixture.runtime.view(initial.ledger.head.investigation_id)
    assert current.ledger == initial.ledger
    assert all(e.status == "incompatible" for e in current.context.evidence)
    revised = fixture.runtime.update(initial.ledger.head.investigation_id,
        update_request(fixture, current, draft=inconclusive_draft(fixture.draft)), recorded_utc=STAMP)
    assert revised.ledger.revisions[-1].scope.partition is None
    fresh = fixture.draft.model_copy(update={"evidence": (fixture.draft.evidence[0].model_copy(
        update={"evidence_id": "new-selection"}),)})
    with pytest.raises(ValueError):
        fixture.runtime.update(initial.ledger.head.investigation_id,
            update_request(fixture, revised, draft=fresh), recorded_utc=STAMP)


@pytest.mark.parametrize("fault", ["fingerprint", "selected-absolute-nanosecond", "whole-recording-nanosecond"])
def test_runtime_history_provenance_is_rebuilt_not_merely_resealed(tmp_path, fault):
    from toyotascan.evidence.longitudinal import accept_baseline
    from toyotascan.evidence.longitudinal_records import HistoryWindow
    fixture = runtime_fixture(tmp_path)
    history = history_fixture(fixture, end_ns=10_000_000_000)
    before = {p.raw: p.raw.read_bytes() for p in history.sources}
    window = history.baseline.references[0]
    changes = {"window_id": ""}
    if fault == "fingerprint":
        changes["acquisition_fingerprint"] = "f" * 64
    elif fault == "selected-absolute-nanosecond":
        changes.update(scope_start_utc_ns=str(int(window.scope_start_utc_ns) + 1),
                       scope_end_utc_ns=str(int(window.scope_end_utc_ns) + 1))
    else:
        changes["recording_end_utc_ns"] = str(int(window.recording_end_utc_ns) + 1)
    forged_window = HistoryWindow.model_validate(window.model_copy(update=changes).model_dump())
    forged = accept_baseline(history.partition, (forged_window, *history.baseline.references[1:]),
        title="Resealed provenance", accepted_by="Independent reviewer", rationale="Adversarial synthetic fixture",
        accepted_utc=STAMP)
    path = fixture.history.save_baseline(forged)
    selected = ArtifactSelection(kind="baseline", ref_id=forged.baseline_id,
        expected_sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    with pytest.raises(ValueError, match="provenance differs"):
        fixture.runtime.resolve(selected)
    assert all(p.read_bytes() == data for p, data in before.items())


def archived_investigation(folder, archive):
    from toyotascan.recording.backup import create_backup
    fixture = runtime_fixture(folder)
    add_maintenance(fixture)
    initial = create_investigation(fixture)
    latest = fixture.runtime.update(initial.ledger.head.investigation_id,
        update_request(fixture, initial, draft=inconclusive_draft(fixture.draft)), recorded_utc=STAMP)
    create_backup(folder, archive)
    return fixture, initial, latest


def archive_contents(path):
    with tarfile.open(path, "r:gz") as archive:
        return {m.name: archive.extractfile(m).read() for m in archive.getmembers()}


def rewritten_archive(path, contents):
    """Rebind archive checksums so graph checks, not trivial hashes, are tested."""
    manifest = json.loads(contents["manifest.json"])
    manifest["files"] = {n: hashlib.sha256(b).hexdigest() for n, b in contents.items()
                         if n not in {"manifest.json", "bookmarks.json"}}
    contents = dict(contents, **{"manifest.json": json.dumps(manifest).encode()})
    with tarfile.open(path, "w:gz") as archive:
        for name, data in contents.items():
            item = tarfile.TarInfo(name)
            item.size = len(data)
            archive.addfile(item, io.BytesIO(data))


def test_backup_roundtrip_preserves_legacy_and_all_saved_reasoning_bytes(tmp_path):
    from toyotascan.evidence.investigation_runtime import InvestigationRuntime
    from toyotascan.recording.backup import restore_backup
    archive = tmp_path / "backup.tgz"
    fixture, initial, latest = archived_investigation(tmp_path / "original", archive)
    before = stored_bytes(fixture.folder)
    restored = tmp_path / "restored"
    restore_backup(archive, restored)
    assert stored_bytes(restored) == before
    runtime = InvestigationRuntime(restored)
    assert runtime.view(latest.ledger.head.investigation_id) == latest
    assert runtime.view(latest.ledger.head.investigation_id, initial.selected_revision_id).ledger == latest.ledger
    assert stored_bytes(fixture.folder) == before


@pytest.mark.parametrize("fault", ["origin-missing", "maintenance-missing", "revision-missing", "raw-changed",
                                         "uncommitted-revision", "rewound-head", "unsafe-name"])
def test_restore_rebound_manifest_cannot_bypass_investigation_graph_preflight(tmp_path, fault):
    from toyotascan.recording.backup import restore_backup
    archive = tmp_path / "backup.tgz"
    fixture, initial, latest = archived_investigation(tmp_path / "original", archive)
    contents = archive_contents(archive)
    head_name = f"investigations/{latest.ledger.head.investigation_id}.head.investigation.json"
    if fault == "origin-missing":
        del contents[f"cases/{fixture.case_path.name}"]
    elif fault == "maintenance-missing":
        contents = {n: b for n, b in contents.items() if not n.startswith("maintenance/")}
    elif fault == "revision-missing":
        del contents[f"investigations/{latest.ledger.head.investigation_id}.{latest.selected_revision_id}.investigation.json"]
    elif fault == "raw-changed":
        contents[f"sessions/{fixture.raw.name}"] += b"\n"
    elif fault == "uncommitted-revision":
        old = latest.ledger.revisions[-1]
        orphan = InvestigationRevision(**{**old.model_dump(), "revision_id": "", "sequence": 3,
            "previous_revision_id": old.revision_id, "previous_head_id": latest.ledger.head.head_id,
            "reason": "Unpublished attempted revision"})
        contents[f"investigations/{old.investigation_id}.{orphan.revision_id}.investigation.json"] = canonical(orphan)
    elif fault == "rewound-head":
        contents[head_name] = canonical(initial.ledger.head)
    else:
        contents[head_name.replace("investigations/", "investigations/../investigations/")] = contents.pop(head_name)
    bad_archive = tmp_path / "rebound.tgz"
    rewritten_archive(bad_archive, contents)
    destination = tmp_path / "destination"
    with pytest.raises((ValueError, OSError, RuntimeError)):
        restore_backup(bad_archive, destination)
    assert not destination.exists(), "invalid graph was published before validation"


def test_restore_interruption_before_head_publication_retains_dependencies_and_retries(tmp_path, monkeypatch):
    from toyotascan.evidence.investigation_runtime import InvestigationRuntime
    from toyotascan.recording.backup import restore_backup
    archive = tmp_path / "backup.tgz"
    fixture, _, latest = archived_investigation(tmp_path / "original", archive)
    destination = tmp_path / "destination"
    original_link = os.link
    interrupted = []

    def fail_head(source, target, *args, **kwargs):
        target = Path(target)
        if target.is_relative_to(destination) and target.name.endswith(".head.investigation.json"):
            assert (destination / fixture.raw.name).read_bytes() == fixture.raw.read_bytes()
            assert (destination / "cases" / fixture.case_path.name).read_bytes() == fixture.case_path.read_bytes()
            assert tuple((destination / "maintenance").glob("*.head.maintenance.json"))
            assert len(tuple((destination / "investigations").glob("*.ir-*.investigation.json"))) == 2
            interrupted.append(target)
            raise OSError("independent interruption before visible investigation head")
        return original_link(source, target, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(os, "link", fail_head)
        with pytest.raises(OSError, match="independent interruption"):
            restore_backup(archive, destination)
    assert len(interrupted) == 1 and not interrupted[0].exists()
    assert not tuple(destination.rglob(".restore-*"))
    restore_backup(archive, destination)
    assert stored_bytes(destination) == stored_bytes(fixture.folder)
    assert InvestigationRuntime(destination).view(latest.ledger.head.investigation_id) == latest


def test_restore_readers_wait_for_the_investigation_publication_transaction(tmp_path, monkeypatch):
    from toyotascan.evidence.investigation_runtime import InvestigationRuntime
    from toyotascan.recording.backup import restore_backup
    archive = tmp_path / "backup.tgz"
    _, _, latest = archived_investigation(tmp_path / "original", archive)
    destination = tmp_path / "destination"
    at_head, permit_head, read_started, read_done = (threading.Event() for _ in range(4))
    results, errors = [], []
    original_link = os.link

    def pause_head(source, target, *args, **kwargs):
        target = Path(target)
        if target.is_relative_to(destination) and target.name.endswith(".head.investigation.json"):
            at_head.set()
            if not permit_head.wait(10):
                raise AssertionError("test did not release publication barrier")
        return original_link(source, target, *args, **kwargs)

    def restore():
        try:
            restore_backup(archive, destination)
        except BaseException as exc:
            errors.append(exc)

    def read():
        try:
            runtime = InvestigationRuntime(destination)
            read_started.set()
            results.append(runtime.view(latest.ledger.head.investigation_id))
        except BaseException as exc:
            errors.append(exc)
        finally:
            read_done.set()

    monkeypatch.setattr(os, "link", pause_head)
    writer, reader = threading.Thread(target=restore), threading.Thread(target=read)
    writer.start()
    try:
        assert at_head.wait(10)
        reader.start()
        assert read_started.wait(10)
        assert not read_done.wait(.1), "reader escaped the shared lock into an unpublished restore"
    finally:
        permit_head.set()
        writer.join(10)
        if reader.ident is not None:
            reader.join(10)
    assert not writer.is_alive() and not reader.is_alive()
    assert not errors and results == [latest]


def test_restore_different_existing_head_rejects_without_rewind(tmp_path):
    from toyotascan.recording.backup import restore_backup
    archive = tmp_path / "backup.tgz"
    fixture, _, latest = archived_investigation(tmp_path / "original", archive)
    fixture.runtime.update(latest.ledger.head.investigation_id,
        update_request(fixture, latest, draft=inconclusive_draft(fixture.draft)), recorded_utc=STAMP)
    before = stored_bytes(fixture.folder)
    with pytest.raises(ValueError, match="existing destination differs"):
        restore_backup(archive, fixture.folder)
    assert stored_bytes(fixture.folder) == before


def test_runtime_operator_filename_is_resolved_by_unique_header_and_restores(tmp_path):
    from toyotascan.evidence.investigation_runtime import InvestigationRuntime
    from toyotascan.recording.backup import create_backup, restore_backup
    fixture = runtime_fixture(tmp_path / "original")
    before = fixture.raw.read_bytes()
    fixture.raw.rename(fixture.folder / "operator-selected-name.jsonl")
    initial = create_investigation(fixture)
    assert all(e.status == "verified" for e in initial.context.evidence)
    archive, destination = tmp_path / "backup.tgz", tmp_path / "restored"
    create_backup(fixture.folder, archive)
    restore_backup(archive, destination)
    assert (destination / "operator-selected-name.jsonl").read_bytes() == before
    assert InvestigationRuntime(destination).view(initial.ledger.head.investigation_id) == initial


def test_runtime_duplicate_header_identity_cannot_choose_one_raw_silently(tmp_path):
    from toyotascan.recording.backup import create_backup
    fixture = runtime_fixture(tmp_path / "original")
    initial = create_investigation(fixture)
    (fixture.folder / "duplicate-header.jsonl").write_bytes(fixture.raw.read_bytes())
    view = fixture.runtime.view(initial.ledger.head.investigation_id)
    assert view.ledger == initial.ledger
    assert all(e.status == "unavailable" and "multiple recordings" in e.detail for e in view.context.evidence)
    with pytest.raises(RuntimeError, match="multiple recordings"):
        create_investigation(fixture)
    archive = tmp_path / "must-not-publish.tgz"
    with pytest.raises(RuntimeError, match="multiple recordings"):
        create_backup(fixture.folder, archive)
    assert not archive.exists()


def test_runtime_resealed_legacy_overlapping_windows_are_not_valid_origin(tmp_path):
    from toyotascan.evidence.cases import compare_windows, window_evidence
    from toyotascan.evidence.records import content_digest
    fixture = runtime_fixture(tmp_path)
    old = fixture.case.windows
    comparison = next(w for w in old if w.spec.role == "comparison")
    symptom = next(w for w in old if w.spec.role == "symptom")
    overlapping = window_evidence(fixture.manifest, fixture.raw,
        symptom.spec.model_copy(update={"start_ns": 5_000_000_000, "end_ns": 15_000_000_000}))
    case = fixture.case.model_copy(update={"case_id": "pending", "windows": (comparison, overlapping),
        "comparison": compare_windows(overlapping, comparison)})
    case = case.model_copy(update={"case_id": "case-" + content_digest(case)[:24]})
    path = fixture.runtime.cases.save(case)
    fixture.selection = ArtifactSelection(kind="case", ref_id=case.case_id,
        expected_sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    with pytest.raises(ValueError, match="overlap"):
        create_investigation(fixture)
    assert not fixture.runtime.store.committed_files()


@pytest.mark.parametrize("fault", [None, "epoch", "fingerprint", "absolute-nanosecond"])
def test_runtime_transition_anchor_requires_exact_recorded_provenance(tmp_path, fault):
    from toyotascan.evidence.battery_records import BatteryScope
    from toyotascan.evidence.investigation_runtime import InvestigationRuntime
    from toyotascan.evidence.longitudinal_records import HistoryPartition, HistorySelection
    from toyotascan.evidence.maintenance_records import TransitionPreview, TransitionRequest
    from toyotascan.evidence.maintenance_runtime import MaintenanceRuntime
    from toyotascan.recording.backup import create_backup, restore_backup
    fixture = runtime_fixture(tmp_path / "sessions")
    after = legacy_source(fixture.folder, sid="after-declared-change", day=4)
    raw_before = {p: p.read_bytes() for p in (fixture.raw, after.raw)}
    group = HistoryPartition(configuration=fixture.manifest.configuration, label="Earlier declared group",
        declared_by="Independent owner", rationale="Explicit earlier configuration", created_utc=STAMP)
    fixture.history.save_partition(group)
    trigger = add_maintenance(fixture, observation=MaintenanceObservation(kind="replacement",
        occurred=Occurrence(precision="unknown"), description="Owner-reported pack replacement",
        components=("synthetic pack",), source="owner", configuration_effect="reported_change"))
    maintenance = MaintenanceRuntime(fixture.folder, history_store=fixture.history)
    selection = HistorySelection(scope=BatteryScope(session_id="after-declared-change", connection_epoch=1,
        start_ns=0, end_ns=60_000_000_000), expected_sha256=hashlib.sha256(after.raw.read_bytes()).hexdigest())
    preview = maintenance.preview(VEHICLE, TransitionRequest(expected_head_id=trigger.head.head_id,
        trigger_entry_id=trigger.entries[-1].entry_id, from_partition_id=group.partition_id,
        after_anchor=selection, effective_at_utc="2026-11-04T00:00:00Z", label="Later declared group",
        rationale="Independent explicit era boundary", actor="Independent owner"), created_utc=STAMP)
    data = preview.model_dump(mode="json")
    if fault == "epoch":
        data["anchor"]["scope"]["connection_epoch"] = 999
        data["request"]["after_anchor"]["scope"]["connection_epoch"] = 999
    elif fault == "fingerprint":
        data["anchor"]["acquisition_fingerprint"] = "f" * 64
    elif fault == "absolute-nanosecond":
        for key in ("recording_start_utc_ns", "recording_end_utc_ns", "scope_start_utc_ns", "scope_end_utc_ns"):
            data["anchor"][key] = str(int(data["anchor"][key]) + 1)
    data["preview_id"] = ""
    resealed = TransitionPreview.model_validate(data)
    # Construct an internally consistent historical graph. External raw binding
    # must hold even when all content IDs, references and entry bytes agree.
    reservation = fixture.history.directory / ("ht-" + resealed.new_partition.partition_id[3:] + ".history.json")
    reservation.write_text(resealed.model_dump_json(indent=1))
    fixture.history.save_partition(resealed.new_partition)
    ledger = fixture.maintenance.append(VEHICLE, trigger.head.head_id, operation="transition",
        actor=resealed.request.actor, recorded_utc=STAMP, transition=resealed)
    entry = ledger.entries[-1]
    chosen = EvidenceChoice(kind="maintenance_entry", ref_id=entry.entry_id, evidence_id="transition",
        expected_sha256=hashlib.sha256(canonical(entry)).hexdigest())
    fixture.selection = ArtifactSelection(kind="case", ref_id=after.case.case_id,
        expected_sha256=hashlib.sha256(after.case_path.read_bytes()).hexdigest())
    draft = InvestigationDraft(title="Later recorded question", question="What does the reported change establish?",
        evidence=(chosen,))
    archive = tmp_path / "backup.tgz"
    if fault is None:
        view = create_investigation(fixture, draft=draft, partition_id=resealed.new_partition.partition_id)
        assert all(s.status == "verified" for s in view.context.evidence)
        create_backup(fixture.folder, archive)
        restored = tmp_path / "restored"
        restore_backup(archive, restored)
        assert InvestigationRuntime(restored).view(view.ledger.head.investigation_id) == view
    else:
        with pytest.raises(ValueError):
            create_investigation(fixture, draft=draft, partition_id=resealed.new_partition.partition_id)
        empty = draft.model_copy(update={"evidence": ()})
        view = create_investigation(fixture, draft=empty, partition_id=resealed.new_partition.partition_id)
        old = view.ledger.revisions[-1]
        snapshot = ArtifactSnapshot(kind="maintenance_entry", ref_id=entry.entry_id, sha256=chosen.expected_sha256,
            label="Reported transition: configuration transition", vehicle_ref=VEHICLE, configuration=None,
            spans=(), dependencies=(ArtifactSelection(kind="recording", ref_id="after-declared-change",
                expected_sha256=selection.expected_sha256),), maintenance_entry=entry,
            scope_basis="vehicle_reported_context")
        saved = fixture.runtime.store.append(view.ledger.head.investigation_id, view.ledger.head.head_id,
            scope=old.scope, origin=old.origin, maintenance_checkpoint=old.maintenance_checkpoint,
            content=old.content.model_copy(update={"evidence": (InvestigationEvidence(
                evidence_id="transition", artifact=snapshot),)}), actor="Historical importer",
            reason="Retain pre-fix saved transition evidence", recorded_utc=STAMP)
        current = fixture.runtime.view(view.ledger.head.investigation_id)
        assert current.ledger == saved
        assert next(s for s in current.context.evidence if s.evidence_id == "transition").status == "changed"
        with pytest.raises(ValueError):
            create_backup(fixture.folder, archive)
        assert not archive.exists()
    assert all(p.read_bytes() == data for p, data in raw_before.items())
