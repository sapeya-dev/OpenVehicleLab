#!/usr/bin/env python3
"""Produce a repeatable synthetic AR06 drive, case, replay and restored backup.

Run with the repository's .venv Python. Refuses an existing output directory.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

from toyotascan.contracts import SessionEvent, load_profile
from toyotascan.evidence import derive_trip, write_sidecar
from toyotascan.evidence.cases import CaseStore, WindowSpec, make_case
from toyotascan.evidence.events import EventStore, case_event_links, event_evidence
from toyotascan.recording import SessionWriter, read_session
from toyotascan.recording.backup import create_backup, restore_backup
from toyotascan.recording.replay import ReplaySession
from toyotascan.session.capture import load_plans
from toyotascan.session.simulation import SimulationSession
from toyotascan.simulator import get_scenario

ROOT = Path(__file__).resolve().parents[1]


def demonstrate(out: Path) -> dict:
    out.mkdir(parents=True, exist_ok=False)
    sessions = out / "sessions"; sessions.mkdir()
    profile = load_profile(ROOT / "profiles/simulation/camry-hybrid-2010-topology.sim.json")
    plan = load_plans(ROOT / "profiles/capture")["battery-thermal-investigation"]
    session = SimulationSession(profile, get_scenario("full_trip"), seed=1,
                                session_id="ar06-synthetic-drive", rules=False)
    path = sessions / f"{session.session_id}.jsonl"
    with SessionWriter(path, session.header()) as writer:
        session.sinks.append(writer.write)
        session.start(); session.apply_capture_plan(plan)
        for at, label in ((70, "Comparison event"), (145, "Before disconnect"), (295, "Before stop")):
            session.run_until(int(at * 1e9)); session.mark_event(label)
        session.run_until(int(300e9)); session.stop()
    original = hashlib.sha256(path.read_bytes()).hexdigest()
    events = event_evidence(path)
    comparison = next(e for e in events if e.window.label == "Comparison event")
    symptom = next(e for e in events if e.window.trigger_kind == "automatic")
    windows = [WindowSpec(session_id=session.session_id, connection_epoch=e.window.connection_epoch,
                          start_ns=int(a * 1e9), end_ns=int(b * 1e9), role=role, label=e.window.label)
               for e, role, a, b in ((comparison, "comparison", 50, 60), (symptom, "symptom", 250, 260))]
    manifest = derive_trip([path]); write_sidecar(manifest, sessions / "derived")
    case = make_case(manifest, {session.session_id: path}, windows, title="Synthetic event investigation",
                     complaint="Compare the invented block spread with recorded reference context.",
                     hypothesis="The simulator injects a voltage deviation; this is not battery diagnosis.",
                     next_test="Review event coverage and the matched-current comparison.")
    CaseStore(sessions / "cases").save(case)
    links = case_event_links(case, {session.session_id: path},
                            {"comparison": comparison.window.event_id, "symptom": symptom.window.event_id})
    store = EventStore(sessions)
    for e in events:
        store.save_event(e)
    for link in links:
        store.save_link(link)
    replay_ids = [json.loads(r.detail)["event_id"] for _, r in ReplaySession(read_session(path), profile).timeline()
                  if isinstance(r, SessionEvent) and r.kind == "event_window"]
    archive = out / "backup.tar.gz"; create_backup(sessions, archive)
    restored = out / "restored"; restore_backup(archive, restored)
    checks = {
        "manual_events": sum(e.window.trigger_kind == "manual" for e in events) == 3,
        "automatic_events": sum(e.window.trigger_kind == "automatic" for e in events) == 1,
        "replay_event_ids_match": replay_ids == [e.window.event_id for e in events],
        "raw_unchanged": hashlib.sha256(path.read_bytes()).hexdigest() == original,
        "restored_raw_matches": hashlib.sha256((restored / path.name).read_bytes()).hexdigest() == original,
        "restored_events_match": event_evidence(restored / path.name) == events,
        "restored_case_matches": CaseStore(restored / "cases").read(case.case_id) == case,
        "restored_links_match": EventStore(restored).links(case.case_id) == store.links(case.case_id),
        "health_claims_disabled": all(not e.health_claim_allowed for e in events),
    }
    result = {"format": "toyotascan.event-demo", "source_kind": "synthetic", "health_claim_allowed": False,
              "raw_sha256": original, "case_id": case.case_id, "plan": plan.model_dump(mode="json"),
              "checks": checks, "events": [e.model_dump(mode="json") for e in events]}
    (out / "result.json").write_text(json.dumps(result, indent=2) + "\n")
    if not all(checks.values()):
        raise RuntimeError(f"Demo checks failed: {checks}")
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    result = demonstrate(args.out)
    print(json.dumps({"result": str(args.out / "result.json"), "case_id": result["case_id"],
                      "checks": result["checks"]}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
