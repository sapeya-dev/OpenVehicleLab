"""Create the original synthetic trip and paired-window case in a NEW folder.

Run from the repository root:
    .venv/bin/python scripts/demo_drive_case.py output/previews/drive-slice-demo
    .venv/bin/toyotascan serve --sessions output/previews/drive-slice-demo

No hardware access. Existing folders and recordings are never overwritten.
"""
from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path

from toyotascan.evidence import derive_trip, write_sidecar
from toyotascan.evidence.cases import CaseStore, WindowSpec, make_case
from toyotascan.contracts import load_profile
from toyotascan.recording import SessionWriter
from toyotascan.session.simulation import SimulationSession
from toyotascan.simulator import get_scenario


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, help="New destination directory")
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    profile = load_profile(root / "profiles/simulation/camry-hybrid-2010-topology.sim.json")
    args.directory.mkdir(parents=True, exist_ok=False)
    sid = "sim-full-trip-case-demo"
    sim = SimulationSession(profile, get_scenario("full_trip"), seed=1, session_id=sid,
                            wall_origin=datetime(2026, 11, 1, 8, tzinfo=timezone.utc))
    raw = args.directory / f"{sid}.jsonl.gz"
    with SessionWriter(raw, sim.header()) as writer:
        sim.run(300, writer)
    man = derive_trip([raw])
    derived = write_sidecar(man, args.directory / "derived")
    windows = [
        WindowSpec(session_id=sid, connection_epoch=1, start_ns=35_000_000_000,
                   end_ns=45_000_000_000, role="comparison", label="Normal synthetic comparison"),
        WindowSpec(session_id=sid, connection_epoch=2, start_ns=275_000_000_000,
                   end_ns=285_000_000_000, role="symptom", label="Invented block-9 deviation"),
    ]
    case = make_case(man, {sid: raw}, windows, title="Synthetic whole-drive battery investigation",
                     complaint="Compare the invented battery deviation under similar current.",
                     hypothesis="The simulator introduces a voltage offset late in the trip.",
                     next_test="Review another eligible window; no vehicle procedure is executed.")
    saved = CaseStore(args.directory / "cases").save(case)
    print(json.dumps({"raw": str(raw), "derived": str(derived), "case": str(saved),
                      "matched_spread_difference_v": case.comparison.matched_delta_v,
                      "health_claim_allowed": case.health_claim_allowed}, indent=2))


if __name__ == "__main__":
    main()
