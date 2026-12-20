"""Command line entry point.

    toyotascan scenarios
    toyotascan simulate --scenario normal [--framing elm] [--scan-at 5] --out sessions/normal.jsonl.gz
    toyotascan inspect sessions/normal.jsonl.gz
    toyotascan serve [--port 8765]            # local API + live stream (loopback only)
    toyotascan emulator [--port 35000]        # ELM-style TCP emulator over the simulator
    toyotascan report sessions/a.jsonl.gz --out report.html [--compare sessions/b.jsonl.gz]
    toyotascan export sessions/a.jsonl.gz --format csv|json --out a.csv [--no-redact]
    toyotascan redact sessions/a.jsonl.gz --out shared/a-redacted.jsonl.gz
    toyotascan backup --sessions sessions --out backup.tar.gz
    toyotascan restore backup.tar.gz --sessions restored/
    toyotascan export-schemas schemas/
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

from toyotascan.resources import SIMULATION_PROFILE as DEFAULT_PROFILE  # noqa: E402


def _cmd_scenarios(_: argparse.Namespace) -> int:
    from toyotascan.simulator import SCENARIOS

    for s in SCENARIOS.values():
        print(f"{s.name:<20} {s.default_duration_s:>5.0f}s  {s.description}")
    return 0


def _cmd_simulate(a: argparse.Namespace) -> int:
    from toyotascan.contracts import load_profile
    from toyotascan.session import run_to_file
    from toyotascan.simulator import get_scenario

    profile = load_profile(a.profile)
    scenario = get_scenario(a.scenario)
    out = Path(a.out or f"sessions/sim-{scenario.name}-seed{a.seed}.jsonl.gz")
    scans = None
    if a.scan_at is not None:
        scans = {a.scan_at: [q.id for q in profile.queries if q.schedule == "on_demand"]}
    summary = run_to_file(profile, scenario, out, duration_s=a.duration, seed=a.seed, framing=a.framing, scans=scans)
    print(f"wrote {out}")
    print(json.dumps({k: v for k, v in vars(summary).items() if k != "first_last"}, indent=2))
    return 0


def _cmd_inspect(a: argparse.Namespace) -> int:
    from toyotascan.contracts import BatterySweep, DtcReport, Exchange, Measurement, SessionEvent
    from toyotascan.recording import read_session
    from toyotascan.recording.verify import verify_adapter_text

    rec = read_session(a.path)
    h = rec.header
    print(f"session   {h.session_id}  mode={h.source_mode}  profile={h.profile_id} {h.profile_hash[:19]}")
    if h.simulator:
        print(f"simulator {h.simulator.scenario} seed={h.simulator.seed} {h.simulator.version}")
    print(f"privacy   vin={'present' if h.privacy.contains_vin else 'none'} redacted={h.privacy.redacted}")
    print(f"integrity {rec.integrity}" + (f"  ({'; '.join(rec.notes)})" if rec.notes else ""))
    counts = Counter(type(r).__name__ for r in rec.records)
    print("records   " + ", ".join(f"{k}={v}" for k, v in sorted(counts.items())))
    ex_status = Counter(r.status.value for r in rec.of_type(Exchange))
    print("exchanges " + ", ".join(f"{k}={v}" for k, v in sorted(ex_status.items())))
    quality = Counter(r.quality.value for r in rec.of_type(Measurement))
    print("quality   " + ", ".join(f"{k}={v}" for k, v in sorted(quality.items())))
    sweeps = rec.of_type(BatterySweep)
    if sweeps:
        print(f"sweeps    complete {sum(s.complete for s in sweeps)}/{len(sweeps)}")
    for d in rec.of_type(DtcReport):
        codes = ", ".join(d.codes) if d.codes else ("none reported" if d.quality.value == "valid" else d.quality.value)
        print(f"dtc       {d.ecu_id:<11} {d.service:<9} {codes}")
    events = Counter(r.kind for r in rec.of_type(SessionEvent))
    print("events    " + ", ".join(f"{k}={v}" for k, v in sorted(events.items())))
    raw = [e for e in rec.of_type(Exchange) if e.raw_adapter_text is not None]
    mismatches = verify_adapter_text(rec) if raw else []
    if raw:
        print(f"raw text  {len(raw)} exchanges carry adapter text; {len(mismatches)} re-parse mismatch(es)")
        for m in mismatches[:5]:
            print(f"          {m}")
    return 0 if rec.integrity == "verified" and not mismatches else 1


def _cmd_serve(a: argparse.Namespace) -> int:
    from toyotascan.api.app import serve

    serve(a.profile, a.sessions, host=a.host, port=a.port, allow_origin=tuple(a.allow_origin))
    return 0


def _cmd_emulator(a: argparse.Namespace) -> int:
    from toyotascan.diagnostics.clock import MonotonicClock
    from toyotascan.simulator import SimulatedTransport, get_scenario
    from toyotascan.simulator.elm_emulator import ElmEmulator, ElmEmulatorServer

    if a.host not in ("127.0.0.1", "localhost", "::1"):
        print("error: the emulator binds to loopback only", file=sys.stderr)
        return 2
    sim = SimulatedTransport(get_scenario(a.scenario), a.seed, MonotonicClock())
    sim.connected = True
    server = ElmEmulatorServer(ElmEmulator(sim, seed=a.seed), a.host, a.port)
    print(f"ELM-style emulator ({a.scenario}) on {a.host}:{server.server_address[1]}; Ctrl+C to stop")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


def _write_new(path: str, data: str | bytes) -> None:
    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "xb") as fh:  # never overwrite
        fh.write(data.encode("utf-8") if isinstance(data, str) else data)
    print(f"wrote {out}")


def _cmd_report(a: argparse.Namespace) -> int:
    from toyotascan.analysis.report import render_report
    from toyotascan.analysis.rules import DEFAULT_RULES, load_rules
    from toyotascan.analysis.summary import compare, summarize
    from toyotascan.recording import read_session

    rec = read_session(a.path)
    cond = ("abs_current_below", a.abs_current_below) if a.abs_current_below else None
    rules = load_rules(DEFAULT_RULES)
    cmp = compare(rec, read_session(a.compare), condition=cond) if a.compare else None
    _write_new(a.out, render_report(summarize(rec, condition=cond), comparison=cmp,
                                    rule_set=(rules.rule_set_id, rules.version, rules.hash)))
    return 0


def _cmd_export(a: argparse.Namespace) -> int:
    from toyotascan.recording import read_session
    from toyotascan.recording.export import export_csv, export_json

    rec = read_session(a.path)
    if a.no_redact and rec.contains_vin:
        print("warning: exporting WITHOUT redaction; the output contains the VIN", file=sys.stderr)
    data = export_csv(rec, not a.no_redact) if a.format == "csv" else export_json(rec, not a.no_redact)
    _write_new(a.out, data)
    return 0


def _cmd_redact(a: argparse.Namespace) -> int:
    from toyotascan.recording.export import write_redacted

    out = write_redacted(a.path, a.out, tuple(a.identifier))
    print(f"wrote {out} (identifiers removed and verified absent)")
    return 0


def _cmd_trip(a: argparse.Namespace) -> int:
    from toyotascan.evidence import derive_trip, write_sidecar

    man = derive_trip(a.paths)
    t = man.trip
    print(f"{t.trip_id}: {len(t.segments)} segment(s), {t.observed_s:.1f} s observed, {len(t.missing)} gap(s), "
          f"{man.source_kind} data")
    for g in t.missing:
        print(f"  gap {g.reason}: {g.wall_start_utc} -> {g.wall_end_utc}")
    for f in man.features:
        if f.feature_id.startswith("context.time:"):
            continue
        val = f"{f.value:g} {f.unit}" if f.value is not None else f"unknown ({f.absence_reason})"
        print(f"  {f.feature_id}: {val}  [coverage {f.coverage:.0%}]")
    if a.out:
        print(f"wrote {write_sidecar(man, a.out)}")
    return 0


def _cmd_battery_pack(a: argparse.Namespace) -> int:
    from toyotascan.evidence.battery import investigate_battery
    from toyotascan.evidence.battery_records import BatteryScope
    from toyotascan.evidence.timeline import split_segments
    from toyotascan.evidence.trip import read_evidence

    path = Path(a.path)
    rec, sha = read_evidence(path)
    segment = next((s for s in split_segments(rec.header.session_id, rec.records) if s.epoch == a.epoch), None)
    if segment is None:
        raise ValueError("no such connection epoch")
    if (a.start_ns is None) != (a.end_ns is None):
        raise ValueError("specify both scope bounds or neither")
    scope = BatteryScope(session_id=rec.header.session_id, connection_epoch=a.epoch,
                         start_ns=segment.start_ns if a.start_ns is None else a.start_ns,
                         end_ns=segment.end_ns if a.end_ns is None else a.end_ns)
    result = investigate_battery(path, scope, sha)
    data = result.model_dump_json(indent=2)
    if a.out:
        with Path(a.out).open("x", encoding="utf-8") as stream:
            stream.write(data + "\n")
        print(f"wrote {a.out}")
    else:
        print(data)
    return 0


def _cmd_backup(a: argparse.Namespace) -> int:
    from toyotascan.recording.backup import create_backup

    manifest = create_backup(Path(a.sessions), Path(a.out))
    print(f"wrote {a.out}: {len(manifest['files'])} file(s)")
    return 0


def _cmd_restore(a: argparse.Namespace) -> int:
    from toyotascan.recording.backup import restore_backup

    restored = restore_backup(Path(a.archive), Path(a.sessions))
    print(f"restored {len(restored)} file(s) into {a.sessions} (existing files were not overwritten)")
    return 0


def _cmd_export_schemas(a: argparse.Namespace) -> int:
    from toyotascan.api.live import StreamMeasurement
    from toyotascan.contracts import (
        BatterySweep,
        DtcReport,
        Exchange,
        Finding,
        IdentityReport,
        Measurement,
        MonitorStatusReport,
        SessionEvent,
        SupportedPidReport,
        VehicleProfile,
    )
    from toyotascan.evidence import DerivationManifest
    from toyotascan.evidence.cases import DiagnosticCase
    from toyotascan.evidence.events import EventEvidence, CaseEventLink
    from toyotascan.evidence.battery_records import BatteryInvestigation, BatteryCaseEvidence
    from toyotascan.evidence.longitudinal_records import (
        AcceptedBaseline, HistoryComparison, HistoryCatalogue, HistoryIndex,
        HistoryPartitionRequest, HistoryBaselineRequest, HistoryComparisonRequest,
    )
    from toyotascan.evidence.maintenance_records import (
        MaintenanceCatalogue, MaintenanceView, MaintenanceMutation, MaintenanceContext,
        TransitionRequest, TransitionPreview, TransitionAccept,
    )
    from toyotascan.evidence.investigation_records import (
        InvestigationCatalogue, InvestigationIndex, InvestigationView, InvestigationCreate, InvestigationUpdate,
    )
    from toyotascan.session.events import EventWindow
    from toyotascan.evidence.workspace_records import WorkspaceEvidence
    from toyotascan.evidence.engine_records import EngineInvestigation
    from toyotascan.evidence.monitor_records import VehicleMonitor
    from toyotascan.evidence.vehicle_records import RecordedVehicleSnapshot
    from toyotascan.session.capture import CapturePlan
    from toyotascan.recording import SessionFooter, SessionHeader

    out = Path(a.directory)
    out.mkdir(parents=True, exist_ok=True)
    models = {
        "workspace-evidence": WorkspaceEvidence,
        "engine-investigation": EngineInvestigation,
        "recorded-vehicle": RecordedVehicleSnapshot,
        "vehicle-monitor": VehicleMonitor,
        "vehicle-profile": VehicleProfile,
        "derived-trip": DerivationManifest,
        "diagnostic-case": DiagnosticCase,
        "event-window": EventWindow,
        "event-evidence": EventEvidence,
        "case-event-link": CaseEventLink,
        "battery-investigation": BatteryInvestigation,
        "battery-case-evidence": BatteryCaseEvidence,
        "history-baseline": AcceptedBaseline,
        "history-comparison": HistoryComparison,
        "history-catalogue": HistoryCatalogue,
        "history-index": HistoryIndex,
        "history-partition-request": HistoryPartitionRequest,
        "history-baseline-request": HistoryBaselineRequest,
        "history-comparison-request": HistoryComparisonRequest,
        "maintenance-catalogue": MaintenanceCatalogue,
        "maintenance-view": MaintenanceView,
        "maintenance-mutation": MaintenanceMutation,
        "maintenance-context": MaintenanceContext,
        "maintenance-transition-request": TransitionRequest,
        "maintenance-transition-preview": TransitionPreview,
        "maintenance-transition-accept": TransitionAccept,
        "investigation-catalogue": InvestigationCatalogue,
        "investigation-index": InvestigationIndex,
        "investigation-view": InvestigationView,
        "investigation-create": InvestigationCreate,
        "investigation-update": InvestigationUpdate,
        "capture-plan": CapturePlan,
        "measurement": Measurement,
        "exchange": Exchange,
        "battery-sweep": BatterySweep,
        "session-event": SessionEvent,
        "session-header": SessionHeader,
        "session-footer": SessionFooter,
        "dtc-report": DtcReport,
        "supported-pid-report": SupportedPidReport,
        "stream-measurement": StreamMeasurement,
        "identity-report": IdentityReport,
        "monitor-status-report": MonitorStatusReport,
        "finding": Finding,
    }
    for name, model in models.items():
        path = out / f"{name}.schema.json"
        path.write_text(json.dumps(model.model_json_schema(), indent=2, sort_keys=True) + "\n", encoding="utf-8")
        print(f"wrote {path}")
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="toyotascan", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("scenarios", help="list simulator scenarios").set_defaults(fn=_cmd_scenarios)
    s = sub.add_parser("simulate", help="run a deterministic simulation and record it")
    s.add_argument("--scenario", default="normal")
    s.add_argument("--duration", type=float, default=None, help="seconds of virtual time")
    s.add_argument("--seed", type=int, default=1)
    s.add_argument("--profile", default=str(DEFAULT_PROFILE))
    s.add_argument("--out", default=None, help="session file (.jsonl or .jsonl.gz); never overwritten")
    s.add_argument("--framing", choices=("direct", "elm"), default="direct", help="elm: go through the ELM emulator")
    s.add_argument("--scan-at", type=float, default=None, help="request every on-demand scan at this time (s)")
    s.set_defaults(fn=_cmd_simulate)
    v = sub.add_parser("serve", help="run the local API and live stream (loopback only)")
    v.add_argument("--host", default="127.0.0.1")
    v.add_argument("--port", type=int, default=8765)
    v.add_argument("--profile", default=str(DEFAULT_PROFILE))
    v.add_argument("--sessions", default="sessions")
    v.add_argument("--allow-origin", action="append", default=[], help="extra allowed Origin, e.g. a Vite dev server")
    v.set_defaults(fn=_cmd_serve)
    m = sub.add_parser("emulator", help="serve the ELM-style emulator over TCP (loopback only)")
    m.add_argument("--host", default="127.0.0.1")
    m.add_argument("--port", type=int, default=35000)
    m.add_argument("--scenario", default="normal")
    m.add_argument("--seed", type=int, default=1)
    m.set_defaults(fn=_cmd_emulator)
    i = sub.add_parser("inspect", help="summarize and verify a session file")
    i.add_argument("path")
    i.set_defaults(fn=_cmd_inspect)
    r = sub.add_parser("report", help="write a printable HTML report for a session")
    r.add_argument("path")
    r.add_argument("--out", required=True)
    r.add_argument("--compare", default=None, help="second session to compare against")
    r.add_argument("--abs-current-below", type=float, default=None, help="only samples with |current| below (A)")
    r.set_defaults(fn=_cmd_report)
    x = sub.add_parser("export", help="export a session as CSV or JSON (redacted by default)")
    x.add_argument("path")
    x.add_argument("--format", choices=("csv", "json"), default="csv")
    x.add_argument("--out", required=True)
    x.add_argument("--no-redact", action="store_true", help="keep identifiers (private use only)")
    x.set_defaults(fn=_cmd_export)
    d = sub.add_parser("redact", help="write a redacted copy of a session file")
    d.add_argument("path")
    d.add_argument("--out", required=True)
    d.add_argument("--identifier", action="append", default=[], help="extra identifier to remove")
    d.set_defaults(fn=_cmd_redact)
    tp = sub.add_parser("trip", help="derive a trip (context, coverage, time-aware features) from session files")
    tp.add_argument("paths", nargs="+")
    tp.add_argument("--out", help="directory for the derived sidecar (raw files are never modified)")
    tp.set_defaults(fn=_cmd_trip)
    bp = sub.add_parser("battery-pack", help="derive a synthetic battery investigation from one recorded epoch")
    bp.add_argument("path")
    bp.add_argument("--epoch", type=int, default=1)
    bp.add_argument("--start-ns", type=int)
    bp.add_argument("--end-ns", type=int)
    bp.add_argument("--out", help="new JSON file; never overwrites an existing file")
    bp.set_defaults(fn=_cmd_battery_pack)
    b = sub.add_parser("backup", help="archive session files and bookmarks with a checksum manifest")
    b.add_argument("--sessions", default="sessions")
    b.add_argument("--out", required=True)
    b.set_defaults(fn=_cmd_backup)
    rs = sub.add_parser("restore", help="restore a backup archive (verifies checksums, never overwrites)")
    rs.add_argument("archive")
    rs.add_argument("--sessions", default="sessions")
    rs.set_defaults(fn=_cmd_restore)
    e = sub.add_parser("export-schemas", help="write JSON Schemas for the contracts")
    e.add_argument("directory")
    e.set_defaults(fn=_cmd_export_schemas)
    args = p.parse_args(argv)
    try:
        return args.fn(args)
    except (KeyError, FileExistsError, ValueError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
