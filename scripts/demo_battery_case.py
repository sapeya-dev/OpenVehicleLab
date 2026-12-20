#!/usr/bin/env python3
"""Reproducible synthetic battery investigation, event case and restored evidence."""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path

from toyotascan.contracts import BatterySweep, Measurement, SessionEvent, SourceMode, load_profile
from toyotascan.evidence import derive_trip, write_sidecar
from toyotascan.evidence.battery_records import battery_digest
from toyotascan.evidence.battery_store import BatteryStore, make_battery_case
from toyotascan.evidence.cases import CaseStore, WindowSpec, make_case
from toyotascan.evidence.events import EventStore, case_event_links, event_evidence
from toyotascan.recording import SessionWriter, read_session
from toyotascan.recording.backup import create_backup, restore_backup
from toyotascan.recording.replay import ReplaySession
from toyotascan.session.capture import load_plans
from toyotascan.session.simulation import SimulationSession
from toyotascan.simulator import get_scenario

ROOT = Path(__file__).resolve().parents[1]


def replay_evidence_matches(recording, replayed) -> bool:
    """Compare each evidence stream in order, including every timestamp/reference.

    Re-normalization groups exchange-derived records before a same-time event;
    cross-type emission order is not an equality claim. Within each record type,
    only replay's intentional source label differs.
    """
    kinds = (Measurement, BatterySweep, SessionEvent)
    expected = {kind: [r.model_dump(mode="json") for r in recording.records if isinstance(r, kind)] for kind in kinds}
    actual = {kind: [] for kind in kinds}
    for record in replayed:
        if not isinstance(record, kinds):
            continue
        value = record.model_dump(mode="json")
        if isinstance(record, (Measurement, BatterySweep)):
            if record.provenance.source_mode != SourceMode.REPLAY:
                return False
            value["provenance"]["source_mode"] = recording.header.source_mode.value
        actual[type(record)].append(value)
    return all(expected.values()) and expected == actual


def demonstrate(out: Path) -> dict:
    out.mkdir(parents=True, exist_ok=False)
    sessions = out / "sessions"; sessions.mkdir()
    profile = load_profile(ROOT / "profiles/simulation/camry-hybrid-2010-topology.sim.json")
    plan = load_plans(ROOT / "profiles/capture")["battery-thermal-investigation"]
    paths, windows, selected, replay_checks = {}, [], {}, []
    origin = datetime(2026, 1, 1, tzinfo=timezone.utc)
    event_store = EventStore(sessions)
    for number, (role, scenario) in enumerate((("comparison", "normal"), ("symptom", "block_deviation"))):
        sim = SimulationSession(profile, get_scenario(scenario), seed=1, session_id=f"ar07-{role}",
                                wall_origin=origin + timedelta(minutes=10 * number), rules=False)
        path = sessions / f"{sim.session_id}.jsonl"
        with SessionWriter(path, sim.header()) as writer:
            sim.sinks.append(writer.write)
            sim.start(); sim.apply_capture_plan(plan)
            sim.run_until(int(80e9)); sim.mark_event(f"{role.title()} battery event")
            sim.run_until(int(140e9)); sim.stop()
        paths[sim.session_id] = path
        evidence = event_evidence(path)
        selected[role] = next(e.window.event_id for e in evidence if e.window.trigger_kind == "manual")
        for event in evidence:
            event_store.save_event(event)
        windows.append(WindowSpec(session_id=sim.session_id, connection_epoch=1, start_ns=int(55e9),
                                  end_ns=int(105e9), role=role, label=f"{role.title()} context"))
        recording = read_session(path)
        replay = list(ReplaySession(recording, profile).timeline())
        replay_checks.append(replay_evidence_matches(recording, (r for _, r in replay)))
    hashes = {sid: hashlib.sha256(path.read_bytes()).hexdigest() for sid, path in paths.items()}
    manifest = derive_trip(list(paths.values())); write_sidecar(manifest, sessions / "derived")
    case = make_case(manifest, paths, windows, title="Synthetic battery comparison",
                     complaint="Investigate an invented block response under comparable recorded conditions.",
                     hypothesis="The simulator changes block behavior; this is not a vehicle diagnosis.",
                     next_test="Inspect support, relative residuals, thermal coverage and limitations.")
    case_path = CaseStore(sessions / "cases").save(case)
    original_case = case_path.read_bytes()
    for link in case_event_links(case, paths, selected):
        event_store.save_link(link)
    evidence = make_battery_case(case, paths)
    BatteryStore(sessions).save(case, evidence)
    archive = out / "backup.tar.gz"; create_backup(sessions, archive)
    restored = out / "restored"; restore_backup(archive, restored)
    restored_case = CaseStore(restored / "cases").read(case.case_id)
    restored_paths = {sid: restored / path.name for sid, path in paths.items()}
    reproduced = make_battery_case(restored_case, restored_paths)
    checks = {
        "replay_preserves_measurements_sweeps_and_events": all(replay_checks),
        "original_raw_unchanged": all(hashlib.sha256(p.read_bytes()).hexdigest() == hashes[sid] for sid, p in paths.items()),
        "existing_case_bytes_unchanged": case_path.read_bytes() == original_case,
        "condition_support_available": evidence.assessment.status == "comparable" and evidence.assessment.common_support_s >= 5,
        "invented_block_difference_visible": any(d.block == 9 and abs(d.difference_mv) > 1 for d in evidence.assessment.differences),
        "derived_result_reproducible": battery_digest(make_battery_case(case, paths)) == battery_digest(evidence),
        "restored_raw_matches": all(hashlib.sha256(p.read_bytes()).hexdigest() == hashes[sid] for sid, p in restored_paths.items()),
        "restored_case_matches": restored_case == case,
        "restored_battery_evidence_matches": BatteryStore(restored).read(restored_case) == [evidence],
        "restored_reanalysis_matches": reproduced == evidence,
        "restored_event_associations_match": EventStore(restored).links(case.case_id) == event_store.links(case.case_id),
        "health_claims_disabled": not evidence.health_claim_allowed and not evidence.comparison.health_claim_allowed
                                 and not evidence.symptom.health_claim_allowed and not evidence.assessment.health_claim_allowed,
    }
    result = {"format": "toyotascan.battery-demo", "source_kind": "synthetic", "health_claim_allowed": False,
              "case_id": case.case_id, "raw_sha256": hashes, "evidence_sha256": battery_digest(evidence),
              "checks": checks, "assessment": evidence.assessment.model_dump(mode="json"),
              "artifacts": {p.relative_to(out).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                            for p in sorted(out.rglob("*")) if p.is_file()}}
    (out / "result.json").write_text(json.dumps(result, indent=2) + "\n")
    if not all(checks.values()):
        raise RuntimeError(f"Battery demo failed: {checks}")
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    result = demonstrate(args.out)
    print(json.dumps({"result": str(args.out / "result.json"), "case_id": result["case_id"], "checks": result["checks"]}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
