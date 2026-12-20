#!/usr/bin/env python3
"""Synthetic AR12 reasoning, immutable revisions and exact restoration controls."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

if __package__:
    from .demo_drive_history import write_drive
else:
    from demo_drive_history import write_drive
from toyotascan.evidence.battery_store import BatteryStore, make_battery_case
from toyotascan.evidence.cases import CaseStore, WindowSpec, make_case
from toyotascan.evidence.investigation_records import InvestigationCreate, InvestigationUpdate
from toyotascan.evidence.investigation_runtime import InvestigationRuntime
from toyotascan.evidence.longitudinal_records import HistoryPartition
from toyotascan.evidence.maintenance import entry_bytes
from toyotascan.evidence.maintenance_records import MaintenanceMutation, TransitionAccept, TransitionRequest
from toyotascan.evidence.maintenance_runtime import MaintenanceRuntime
from toyotascan.evidence.trip import derive_trip
from toyotascan.recording.backup import create_backup, restore_backup

VEHICLE = "investigation-demo-vehicle"
STAMP = "2026-04-01T12:00:00Z"


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def seed_sources(sessions):
    """Raw/legacy starting points only; browser controls must create their cases."""
    sessions.mkdir(parents=True, exist_ok=True)
    path, before = write_drive(sessions, "investigation-before", 0, ((5, 5, 12), (5, 25, 32)), vehicle=VEHICLE)
    after_path, after = write_drive(sessions, "investigation-after", 40, ((5, 5, 18), (5, 25, 38)), vehicle=VEHICLE)
    paths = {before.scope.session_id: path}
    manifest = derive_trip([path])
    specs = [WindowSpec(session_id=before.scope.session_id, connection_epoch=1, start_ns=start, end_ns=end,
        role=role, label=label) for start, end, role, label in (
            (0, 5_000_000_000, "comparison", "Synthetic low-current window"),
            (5_000_000_000, 10_000_000_000, "symptom", "Synthetic higher-current window"))]
    cases = []
    for label in ("Synthetic investigation origin", "Synthetic tablet investigation origin"):
        case = make_case(manifest, paths, specs, title=label,
            complaint="Invented varying block residual; no vehicle diagnosis", hypothesis="Driving conditions may differ")
        case_path = CaseStore(sessions / "cases").save(case)
        BatteryStore(sessions).save(case, make_battery_case(case, paths))
        cases.append((case, case_path))
    return cases, ((path, before), (after_path, after)), manifest.configuration


def draft_from(revision):
    data = revision.content.model_dump(mode="json")
    data["evidence"] = [dict(evidence_id=e.evidence_id, kind=e.artifact.kind, ref_id=e.artifact.ref_id,
        expected_sha256=e.artifact.sha256) for e in revision.content.evidence]
    return data


def demonstrate(out: Path) -> dict:
    out.mkdir(parents=True, exist_ok=False)
    sessions = out / "sessions"
    cases, recordings, configuration = seed_sources(sessions)
    original = {p.relative_to(sessions).as_posix(): p.read_bytes() for p in sessions.rglob("*") if p.is_file()}
    runtime = InvestigationRuntime(sessions)
    group = HistoryPartition(configuration=configuration, label="Synthetic investigation group", declared_by="Demo",
        rationale="Explicit original configuration for synthetic controls", created_utc=STAMP)
    runtime.history.save_partition(group)
    maintenance = MaintenanceRuntime(sessions, history_store=runtime.history)
    note = dict(kind="inspection", occurred={"precision": "unknown"}, description="Invented inspection note", source="owner")
    mview = maintenance.view(VEHICLE)

    def mutate(operation, observation=None, target=None, reason=None):
        nonlocal mview
        mview = maintenance.mutate(VEHICLE, MaintenanceMutation(expected_head_id=mview.ledger.head.head_id,
            operation=operation, actor="Synthetic reviewer", observation=observation, target_entry_id=target, reason=reason),
            recorded_utc=STAMP)
        return mview.ledger.entries[-1]

    first_note = mutate("create", note)
    case, case_path = cases[0]
    after_path, after = recordings[1]
    origin = dict(kind="case", ref_id=case.case_id, expected_sha256=digest(case_path))
    catalogue = runtime.catalogue()
    battery = next(e for e in catalogue.evidence if e.kind == "battery_case" and e.ref_id.startswith(case.case_id))
    evidence = [dict(evidence_id="saved-case", **origin),
        dict(evidence_id="later-drive", kind="recording", ref_id=after.scope.session_id, expected_sha256=digest(after_path)),
        dict(evidence_id="service-note", kind="maintenance_entry", ref_id=first_note.entry_id,
             expected_sha256=hashlib.sha256(entry_bytes(first_note)).hexdigest()),
        dict(evidence_id="battery", kind=battery.kind, ref_id=battery.ref_id, expected_sha256=battery.sha256)]
    draft = dict(title="Synthetic competing explanations", question="Can driving conditions explain this invented residual?",
        evidence=evidence, hypotheses=[
            dict(hypothesis_id="conditions", statement="Driving conditions may explain the observation", evidence=[
                dict(evidence_id="saved-case", stance="supporting", interpretation="Current bands differ in the selected windows"),
                dict(evidence_id="later-drive", stance="contradicting", interpretation="The invented later residual persists"),
                dict(evidence_id="service-note", stance="neutral", interpretation="An inspection report cannot establish causation")]),
            dict(hypothesis_id="source", statement="The source may not represent comparable conditions")],
        tests=[dict(test_id="comparison", plan=dict(title="Review comparable recorded conditions",
            description="Record-only plan: inspect matched current bands; never execute a vehicle command",
            expected_observations="Comparable conditions or an explicit absence of comparable data", hypothesis_ids=["conditions", "source"])),
            dict(test_id="reference", plan=dict(title="Compare an independent physical reference",
                description="Record-only plan pending hardware and independent reference access",
                expected_observations="A qualified reference or a not-performed record", hypothesis_ids=["source"]))],
        unresolved_questions=["No physical vehicle or scanner has been tested."])
    first = runtime.create(InvestigationCreate(origin=origin, partition_id=group.partition_id,
        expected_maintenance_head_id=mview.ledger.head.head_id, actor="Synthetic owner", reason="Record initial question", draft=draft), recorded_utc=STAMP)
    identity = first.ledger.head.investigation_id
    prior_files = runtime.store.committed_files()
    data = draft_from(first.ledger.revisions[-1])
    test = data["tests"][0]
    test.update(status="reported", result=dict(plan_id=test["plan"]["plan_id"], result="inconclusive",
        summary="Synthetic comparison is insufficient to choose an explanation", reported_by="Synthetic mechanic",
        occurred={"precision": "unknown"}, evidence_ids=["saved-case", "later-drive"]))
    reference = data["tests"][1]
    reference.update(status="cancelled", result=dict(plan_id=reference["plan"]["plan_id"], result="not_performed",
        summary="No scanner or physical reference was available", reported_by="Synthetic mechanic",
        occurred={"precision": "unknown"}, evidence_ids=[]))
    data.update(status="closed", outcome=dict(disposition="inconclusive", summary="No cause or repair success established",
        evidence_ids=["saved-case", "later-drive"]))
    update = InvestigationUpdate(expected_head_id=first.ledger.head.head_id, expected_maintenance_head_id=mview.ledger.head.head_id,
        actor="Synthetic mechanic", reason="Record an inconclusive review", draft=data)
    second = runtime.update(identity, update, recorded_utc=STAMP)
    stale_rejected = False
    try:
        runtime.update(identity, update, recorded_utc=STAMP)
    except RuntimeError:
        stale_rejected = True
    corrected = mutate("correct", {**note, "description": "Corrected invented inspection"}, first_note.entry_id, "Correct transcription")
    mutate("retract", target=corrected.entry_id, reason="Disputed report retained for audit")
    trigger = mutate("create", {**note, "kind": "replacement", "description": "Invented configuration declaration",
        "configuration_effect": "reported_change", "components": ["synthetic pack"]})
    preview = maintenance.preview(VEHICLE, TransitionRequest(expected_head_id=mview.ledger.head.head_id,
        trigger_entry_id=trigger.entry_id, from_partition_id=group.partition_id, after_anchor=after,
        effective_at_utc="2026-02-01T00:00:00Z", label="Synthetic later era", rationale="Explicit synthetic boundary", actor="Demo"), created_utc=STAMP)
    mview = maintenance.accept(VEHICLE, TransitionAccept(preview=preview, preserve_historical_results_acknowledged=True), recorded_utc=STAMP)
    historical = runtime.view(identity, first.selected_revision_id)
    drift = runtime.view(identity)
    data = draft_from(second.ledger.revisions[-1])
    data.update(status="open", outcome=dict(disposition="unresolved", summary="Reopened after reported history changed", evidence_ids=[]))
    third = runtime.update(identity, InvestigationUpdate(expected_head_id=second.ledger.head.head_id,
        expected_maintenance_head_id=mview.ledger.head.head_id, actor="Synthetic owner", reason="Reopen without rewriting earlier conclusions",
        draft=data), recorded_utc=STAMP)
    archive = out / "backup.tar.gz"
    create_backup(sessions, archive)
    restore_backup(archive, out / "restored")
    restored = InvestigationRuntime(out / "restored").view(identity)
    checks = {
        "all_evidence_stances_retained": {e.stance for e in first.ledger.revisions[0].content.hypotheses[0].evidence} == {"supporting", "contradicting", "neutral"},
        "competing_explanations_retained": len(first.ledger.revisions[0].content.hypotheses) == 2,
        "planned_test_has_no_execution_authority": not first.ledger.revisions[0].content.tests[0].plan.execution_allowed,
        "result_binds_exact_prior_plan": second.ledger.revisions[-1].content.tests[0].result.plan_id == first.ledger.revisions[0].content.tests[0].plan.plan_id,
        "closed_outcome_explicitly_inconclusive": second.ledger.revisions[-1].content.outcome.disposition == "inconclusive",
        "unperformed_test_explicitly_recorded": second.ledger.revisions[-1].content.tests[1].result.result == "not_performed",
        "stale_case_head_rejected": stale_rejected,
        "maintenance_extension_separate": drift.context.maintenance_status == "extended",
        "retracted_report_disclosed": any(e.evidence_id == "service-note" and e.status == "retracted" for e in drift.context.evidence),
        "later_era_conflict_disclosed": any(e.evidence_id == "later-drive" and e.status == "incompatible" for e in drift.context.evidence),
        "historical_revision_unchanged": historical.ledger.revisions[0] == first.ledger.revisions[0],
        "prior_revision_bytes_unchanged": all(runtime.store.committed_files()[n] == b for n, b in prior_files.items() if ".head." not in n),
        "reopened_with_new_checkpoint": third.ledger.revisions[-1].content.status == "open" and third.ledger.revisions[-1].maintenance_checkpoint == mview.ledger.head,
        "carried_links_keep_exact_snapshot": third.ledger.revisions[-1].content.evidence == first.ledger.revisions[0].content.evidence,
        "legacy_and_raw_bytes_unchanged": all((sessions / n).read_bytes() == b for n, b in original.items()),
        "restore_retains_exact_view": restored == third,
        "restore_retains_legacy_and_raw_bytes": all((out / "restored" / n).read_bytes() == b for n, b in original.items()),
    }
    for name, model in (("first", first), ("second", second), ("historical", historical), ("drift", drift), ("latest", third)):
        (out / f"{name}.json").write_text(model.model_dump_json(indent=1) + "\n")
    result = dict(format="toyotascan.investigation-demo", format_version=1, source_kind="synthetic", vehicle_ref=VEHICLE,
        investigation_id=identity, head_id=third.ledger.head.head_id, checks=checks, passed=all(checks.values()),
        health_claim_allowed=False, causal_claim_allowed=False, execution_allowed=False,
        raw_sha256={selection.scope.session_id: digest(path) for path, selection in recordings},
        artifacts={p.relative_to(out).as_posix(): digest(p) for p in sorted(out.rglob("*")) if p.is_file()})
    (out / "result.json").write_text(json.dumps(result, indent=1) + "\n")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    result = demonstrate(parser.parse_args().out)
    print(json.dumps(result, indent=1))
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
