#!/usr/bin/env python3
"""Synthetic AR11 backdating, immutable repair history and transition controls."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

if __package__:
    from .demo_drive_history import write_drive
else:
    from demo_drive_history import write_drive
from toyotascan.evidence.longitudinal import accept_baseline, compare_history
from toyotascan.evidence.longitudinal_records import HistoryPartition
from toyotascan.evidence.longitudinal_store import HistoryStore, inspect_source, make_history_window
from toyotascan.evidence.maintenance_records import MaintenanceMutation, TransitionAccept, TransitionRequest
from toyotascan.evidence.maintenance_runtime import MaintenanceRuntime
from toyotascan.evidence.trip import configuration_of
from toyotascan.recording.backup import create_backup, restore_backup

VEHICLE = "maintenance-demo-vehicle"
STAMP = "2026-03-01T12:00:00Z"
BOUNDARY = "2026-02-01T00:00:00Z"


def demonstrate(out: Path) -> dict:
    out.mkdir(parents=True, exist_ok=False)
    sessions = out / "sessions"
    sessions.mkdir()
    before = [write_drive(sessions, f"maintenance-before-{i+1}", i, ((5, 5, 10+i), (5, 25, 30+i)), vehicle=VEHICLE) for i in range(3)]
    after = [write_drive(sessions, f"maintenance-after-{i+1}", 40+i, ((5, 5, 12+i), (5, 25, 32+i)), vehicle=VEHICLE) for i in range(5)]
    history = HistoryStore(sessions)
    group = HistoryPartition(configuration=configuration_of(inspect_source(before[0][0]).recording),
        label="Synthetic original group", declared_by="Maintenance demo", rationale="Invented unchanged group", created_utc=STAMP)
    history.save_partition(group)
    baseline = accept_baseline(group, tuple(make_history_window(p, s, group) for p, s in before),
        title="Synthetic original reference", accepted_by="Maintenance demo", rationale="Invented observation only", accepted_utc=STAMP)
    history.save_baseline(baseline)
    comparison = compare_history(baseline, (make_history_window(*after[0], group),),
        title="Saved before maintenance history was entered", created_by="Maintenance demo", created_utc=STAMP)
    history.save_comparison(comparison)
    original = {p.name: p.read_bytes() for p in history.directory.glob("*.history.json")}
    runtime = MaintenanceRuntime(sessions, history_store=history)
    view = runtime.view(VEHICLE)
    empty_head = view.ledger.head.head_id
    def mutate(operation, observation=None, target=None, reason=None):
        nonlocal view
        view = runtime.mutate(VEHICLE, MaintenanceMutation(expected_head_id=view.ledger.head.head_id,
            operation=operation, actor="Maintenance demo", observation=observation,
            target_entry_id=target, reason=reason), recorded_utc=STAMP)
        return view.ledger.entries[-1]

    link = {"kind": "recording", "ref_id": before[0][1].scope.session_id, "expected_sha256": before[0][1].expected_sha256}
    observation = {"kind": "inspection", "occurred": {"precision": "date", "date": "2026-01-05"},
        "description": "Invented later-occurring inspection entered first", "source": "owner",
        "odometer": {"basis": "estimated", "value": 100000, "unit": "mi"},
        "quantities": [{"name": "reported coolant added", "quantity": {"basis": "unknown", "value": None, "unit": "L"}}],
        "evidence": [link]}
    first = mutate("create", observation)
    first_bytes = runtime.store.committed_files()
    earlier = mutate("create", {**observation, "description": "Invented earlier inspection entered later",
        "occurred": {"precision": "instant", "instant_utc": "2026-01-01T12:00:00.000000001Z"},
        "odometer": {"basis": "measured", "value": 99990, "unit": "mi"}})
    corrected = mutate("correct", {**observation, "description": "Corrected invented inspection note"}, first.entry_id, "Corrected transcription")
    retracted = mutate("retract", target=corrected.entry_id, reason="Duplicated service note; retained for audit")
    trigger = mutate("create", {"kind": "replacement", "occurred": {"precision": "date", "date": "2026-02-01"},
        "description": "Invented pack replacement declaration; no physical repair occurred", "source": "mechanic",
        "components": ["synthetic battery pack"], "configuration_effect": "reported_change",
        "expected_change": "Hypothesis only; later residuals do not prove a repair effect", "evidence": [link]})
    preview = runtime.preview(VEHICLE, TransitionRequest(expected_head_id=view.ledger.head.head_id,
        trigger_entry_id=trigger.entry_id, from_partition_id=group.partition_id, after_anchor=after[1][1],
        effective_at_utc=BOUNDARY, label="Synthetic declared replacement group", rationale="Explicit synthetic configuration boundary",
        actor="Maintenance demo"), created_utc=STAMP)
    stale_rejected = False
    try:
        runtime.mutate(VEHICLE, MaintenanceMutation(expected_head_id=empty_head, operation="create", actor="Demo", observation=observation))
    except RuntimeError:
        stale_rejected = True
    view = runtime.accept(VEHICLE, TransitionAccept(preview=preview, preserve_historical_results_acknowledged=True), recorded_utc=STAMP)
    transition = view.ledger.entries[-1]
    old_group_rejected = False
    try:
        history.save_comparison(compare_history(baseline, (make_history_window(*after[-1], group),),
            title="Must reject new cross-boundary analysis", created_by="Demo", created_utc=STAMP))
    except ValueError:
        old_group_rejected = True
    new_baseline = accept_baseline(preview.new_partition,
        tuple(make_history_window(p, s, preview.new_partition) for p, s in after[1:4]),
        title="New group observed reference", accepted_by="Demo", rationale="Separate synthetic era", accepted_utc=STAMP)
    history.save_baseline(new_baseline)
    new_comparison = compare_history(new_baseline, (make_history_window(*after[4], preview.new_partition),),
        title="New era descriptive comparison", created_by="Demo", created_utc=STAMP)
    history.save_comparison(new_comparison)
    mutate("retract", target=trigger.entry_id, reason="Later disputed declaration; accepted boundary is not automatically undone")
    context = runtime.context("comparison", comparison.comparison_id)
    archive = out / "backup.tar.gz"
    create_backup(sessions, archive)
    restore_backup(archive, out / "restored")
    restored = MaintenanceRuntime(out / "restored")
    restored_view = restored.view(VEHICLE)
    raw = {s.scope.session_id: s.expected_sha256 for _, s in (*before, *after)}
    checks = {
        "backdating_preserves_entry_sequence": first.sequence < earlier.sequence and earlier.observation.occurred.instant_utc == "2026-01-01T12:00:00.000000001Z",
        "quantity_basis_and_unknown_retained": first.observation.odometer.basis == "estimated" and first.observation.quantities[0].quantity.value is None and earlier.observation.odometer.basis == "measured",
        "immutable_original_entry_retained": all(runtime.store.committed_files()[n] == data for n, data in first_bytes.items() if ".head." not in n),
        "correction_targets_exact_revision": corrected.target_entry_id == first.entry_id and corrected.observation.description != first.observation.description,
        "retraction_preserves_audit": retracted.target_entry_id == corrected.entry_id and any(i.root_entry_id == first.entry_id and i.status == "retracted" for i in view.ledger.items),
        "stale_head_rejected": stale_rejected,
        "preview_discloses_old_result_conflict": any(i.ref_id == comparison.comparison_id for i in preview.impacts),
        "transition_retains_acknowledgement": transition.preserve_historical_results_acknowledged is True,
        "saved_results_and_assignments_unchanged": all((history.directory / name).read_bytes() == data for name, data in original.items()),
        "future_cross_boundary_analysis_rejected": old_group_rejected,
        "new_group_accepts_separate_reference": history.read_baseline(new_baseline.baseline_id) == new_baseline,
        "later_trigger_retraction_preserves_transition": transition.entry_id in view.ledger.transition_ids and any("later corrected or retracted" in s for s in context.warnings),
        "old_result_has_separate_current_context": context.status == "review_required" and history.read_comparison(comparison.comparison_id) == comparison,
        "raw_sources_unchanged": all(hashlib.sha256((sessions / (sid + ".jsonl")).read_bytes()).hexdigest() == digest for sid, digest in raw.items()),
        "backup_restores_exact_ledger": restored_view == view,
        "backup_restores_both_eras": restored.history.read_comparison(comparison.comparison_id) == comparison and restored.history.read_comparison(new_comparison.comparison_id) == new_comparison,
    }
    for name, model in (("preview", preview), ("view", view), ("context", context), ("original-comparison", comparison), ("new-comparison", new_comparison)):
        (out / f"{name}.json").write_text(model.model_dump_json(indent=1) + "\n")
    result = {"format": "toyotascan.maintenance-demo", "format_version": 1, "source_kind": "synthetic",
        "vehicle_ref": VEHICLE, "head_id": view.ledger.head.head_id, "original_comparison_id": comparison.comparison_id,
        "new_comparison_id": new_comparison.comparison_id, "checks": checks, "passed": all(checks.values()),
        "health_claim_allowed": False, "causal_claim_allowed": False, "raw_sha256": raw,
        "artifacts": {p.relative_to(out).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(out.rglob("*")) if p.is_file()}}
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
