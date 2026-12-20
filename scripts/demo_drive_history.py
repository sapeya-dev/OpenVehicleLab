#!/usr/bin/env python3
"""Deterministic synthetic multi-drive history with hand-calculated mix controls."""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path

from toyotascan.contracts import BatterySweep, Measurement, SessionEvent, load_profile
from toyotascan.contracts.measurement import Provenance, Timestamps
from toyotascan.evidence.battery_records import BatteryScope
from toyotascan.evidence.longitudinal_records import HistoryPartition, HistorySelection
from toyotascan.evidence.longitudinal_store import HistoryStore, inspect_source, make_history_window
from toyotascan.recording import SessionWriter
from toyotascan.recording.backup import create_backup, restore_backup
from toyotascan.session.simulation import SimulationSession
from toyotascan.simulator import get_scenario

ROOT = Path(__file__).resolve().parents[1]
NS = 1_000_000_000
STAMP = "2026-02-01T00:00:00Z"


def write_drive(folder: Path, name: str, day: int, periods: tuple[tuple[int, float, float], ...],
                *, vehicle: str | None = None) -> tuple[Path, HistorySelection]:
    """Invented block-9 residuals in two current cells; no vehicle measurements."""
    profile = load_profile(ROOT / "profiles/simulation/camry-hybrid-2010-topology.sim.json")
    origin = datetime(2026, 1, 1, tzinfo=timezone.utc) + timedelta(days=day)
    sim = SimulationSession(profile, get_scenario("normal"), seed=day, session_id=name, wall_origin=origin, rules=False)
    header = sim.header()
    if vehicle is not None:
        header = header.model_copy(update={"vehicle": header.vehicle.model_copy(update={"pseudonym": vehicle})})
    provenance = Provenance(session_id=name, source_mode="simulation", origin_mode="simulation", epoch=1,
                            profile_id=header.profile_id, profile_hash=header.profile_hash, decoder_version=header.decoder_version)
    path = folder / f"{name}.jsonl"
    elapsed = 0
    with SessionWriter(path, header) as writer:
        writer.write(SessionEvent(kind="connected", epoch=1, monotonic_ns=0, wall_utc=origin.isoformat()))
        for seconds, current, residual in periods:
            for _ in range(seconds):
                stamps = Timestamps(request_started_monotonic_ns=elapsed * NS, response_completed_monotonic_ns=elapsed * NS,
                                    received_utc=(origin + timedelta(seconds=elapsed)).isoformat(), quality="synthetic_virtual_clock")
                sweep_id = f"{name}-sweep-{elapsed}"
                writer.write(BatterySweep(sweep_id=sweep_id, exchange_seq=elapsed, expected_blocks=17, declared_blocks=17,
                                          received_blocks=17, complete=True, span_ms=0, source_atomicity="synthetic_scenario",
                                          quality="valid", timestamps=stamps, provenance=provenance))
                values = {f"hv_battery.block_voltage.{block:02d}": (16 + (residual / 1000 if block == 9 else 0), "V")
                          for block in range(1, 18)}
                values.update({"hv_battery.current": (current, "A"), "hv_battery.soc": (55, "%"),
                               "hv_battery.intake_temperature": (20, "degC"),
                               **{f"hv_battery.temperature.TB{i}": (32, "degC") for i in range(1, 5)}})
                for signal, (value, unit) in values.items():
                    block_signal = signal.startswith("hv_battery.block_voltage.")
                    writer.write(Measurement(signal_id=signal, value=value, unit=unit, kind="synthetic", quality="valid",
                                             evidence="synthetic", ecu_id="battery", query_id="history-synthetic-control",
                                             exchange_seq=elapsed if block_signal else None,
                                             sweep_id=sweep_id if block_signal else None, freshness_deadline_ms=1000,
                                             timestamps=stamps, provenance=provenance))
                elapsed += 1
        writer.write(SessionEvent(kind="session_stopped", epoch=1, monotonic_ns=elapsed * NS,
                                  wall_utc=(origin + timedelta(seconds=elapsed)).isoformat()))
    return path, HistorySelection(scope=BatteryScope(session_id=name, connection_epoch=1, start_ns=0, end_ns=elapsed * NS),
                                  expected_sha256=hashlib.sha256(path.read_bytes()).hexdigest())


def demonstrate(out: Path) -> dict:
    from toyotascan.evidence.longitudinal import accept_baseline, compare_history
    out.mkdir(parents=True, exist_ok=False)
    sessions = out / "sessions"; sessions.mkdir()
    references = [write_drive(sessions, f"history-reference-{i + 1}", i, ((5, 5, 10 + offset), (5, 25, 30 + offset)))
                  for i, offset in enumerate((-2, 0, 2))]
    targets = [write_drive(sessions, "history-low-load-mix", 3, ((9, 5, 10), (1, 25, 30))),
               write_drive(sessions, "history-high-load-mix", 4, ((1, 5, 10), (9, 25, 30))),
               write_drive(sessions, "history-observed-shift", 5, ((5, 5, 18), (5, 25, 38))),
               write_drive(sessions, "history-missing-cell", 6, ((10, 5, 10),))]
    incompatible = write_drive(sessions, "history-other-vehicle", 7, ((5, 5, 10), (5, 25, 30)), vehicle="different-synthetic-vehicle")
    from toyotascan.evidence.trip import configuration_of
    partition = HistoryPartition(configuration=configuration_of(inspect_source(references[0][0]).recording),
                                 label="Synthetic unchanged pack", declared_by="Reproducible demo",
                                 rationale="Invented configuration for method controls only", created_utc=STAMP)
    store = HistoryStore(sessions); store.save_partition(partition)
    refs = tuple(make_history_window(p, s, partition) for p, s in references)
    baseline = accept_baseline(partition, refs, title="Three synthetic reference drives", accepted_by="Reproducible demo",
                               rationale="Observed invented reference; no certified health", accepted_utc=STAMP)
    store.save_baseline(baseline)
    windows = tuple(make_history_window(p, s, partition) for p, s in targets)
    comparison = compare_history(baseline, windows, title="Driving mix and missing-condition controls",
                                 created_by="Reproducible demo", created_utc=STAMP)
    store.save_comparison(comparison)
    reference_block = next(b for b in baseline.blocks if b.block == 9)
    rows = [next(b for b in target.blocks if b.block == 9) for target in comparison.targets]
    close = lambda a, b: a is not None and abs(a - b) < 1e-8
    rejected_config = rejected_partition = rejected_self = False
    try:
        make_history_window(*incompatible, partition)
    except ValueError:
        rejected_config = True
    other = HistoryPartition(configuration=partition.configuration, label="After declared change", declared_by="Demo",
                             rationale="Control: assigning old references again must fail", created_utc=STAMP)
    store.save_partition(other)
    try:
        other_refs = tuple(make_history_window(p, s, other) for p, s in references)
        store.save_baseline(accept_baseline(other, other_refs, title="Invalid reassignment", accepted_by="Demo",
                                           rationale="Must be rejected", accepted_utc=STAMP))
    except ValueError:
        rejected_partition = True
    try:
        compare_history(baseline, (refs[0],), title="Invalid self comparison", created_by="Demo", created_utc=STAMP)
    except ValueError:
        rejected_self = True
    reordered = compare_history(baseline, tuple(reversed(windows)), title=comparison.title,
                                 created_by=comparison.created_by, created_utc=comparison.created_utc)
    subset = compare_history(baseline, windows[:2], title="First two targets", created_by="Demo", created_utc=STAMP)
    archive = out / "backup.tar.gz"; create_backup(sessions, archive)
    restored = out / "restored"; restore_backup(archive, restored)
    restored_store = HistoryStore(restored)
    reproduced_baseline = accept_baseline(partition, tuple(make_history_window(restored / p.name, s, partition) for p, s in references),
                                          title=baseline.title, accepted_by=baseline.accepted_by,
                                          rationale=baseline.rationale, accepted_utc=baseline.accepted_utc)
    reproduced = compare_history(reproduced_baseline, tuple(make_history_window(restored / p.name, s, partition) for p, s in targets),
                                  title=comparison.title, created_by=comparison.created_by, created_utc=comparison.created_utc)
    checks = {
        "three_distinct_reference_recordings": len(baseline.references) == 3,
        "reference_center_20_mv": close(reference_block.center_mv, 20),
        "recording_variability_2_mv": close(reference_block.sample_sd_mv, 2),
        "frozen_equal_two_cell_weights": len(baseline.cells) == 2 and all(c.weight == 0.5 for c in baseline.cells),
        "driving_mix_changes_unmatched_only": close(rows[0].unmatched_delta_mv, -8) and close(rows[1].unmatched_delta_mv, 8)
                                             and close(rows[0].matched_delta_mv, 0) and close(rows[1].matched_delta_mv, 0),
        "observed_shift_retained_without_health_claim": close(rows[2].matched_delta_mv, 8) and not comparison.health_claim_allowed,
        "missing_cell_abstains_without_reweighting": rows[3].matched_delta_mv is None and bool(comparison.targets[3].absence_reasons),
        "coverage_uses_full_requested_scope": comparison.targets[3].support.scope_s == 10,
        "incompatible_vehicle_rejected": rejected_config,
        "immutable_partition_reassignment_rejected": rejected_partition,
        "reference_as_target_rejected": rejected_self,
        "target_reordering_preserves_complete_evidence": reordered == comparison,
        "adding_targets_preserves_prior_values": subset.targets == comparison.targets[:2],
        "raw_sources_unchanged": all(hashlib.sha256(p.read_bytes()).hexdigest() == s.expected_sha256 for p, s in [*references, *targets, incompatible]),
        "backup_restores_exact_history": restored_store.read_baseline(baseline.baseline_id) == baseline
                                         and restored_store.read_comparison(comparison.comparison_id) == comparison,
        "restored_raw_reproduces_complete_evidence": reproduced_baseline == baseline and reproduced == comparison,
    }
    (out / "baseline.json").write_text(baseline.model_dump_json(indent=1) + "\n")
    (out / "comparison.json").write_text(comparison.model_dump_json(indent=1) + "\n")
    (out / "controls.json").write_text(json.dumps({"block": 9, "reference_center_mv": 20, "reference_sample_sd_mv": 2,
                                                  "expected_matched_delta_mv": [0, 0, 8, None],
                                                  "actual": [row.model_dump(mode="json") for row in rows]}, indent=1) + "\n")
    result = {"format": "toyotascan.drive-history-demo", "format_version": 1, "source_kind": "synthetic",
              "method_version": baseline.policy.method_version, "baseline_id": baseline.baseline_id,
              "comparison_id": comparison.comparison_id, "checks": checks, "passed": all(checks.values()),
              "health_claim_allowed": False,
              "raw_sha256": {s.scope.session_id: s.expected_sha256 for _, s in [*references, *targets, incompatible]},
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
