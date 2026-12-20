"""AR13 exact-selection projections using newly authored synthetic evidence."""
from __future__ import annotations

import hashlib
from datetime import datetime, timedelta, timezone
import shutil
import threading

import pytest
from fastapi.testclient import TestClient

from scripts.demo_drive_history import write_drive
from toyotascan.api.app import create_app
from toyotascan.contracts import Measurement, Provenance, SessionEvent, Timestamps
from toyotascan.evidence.battery_store import BatteryStore, make_battery_case
from toyotascan.evidence.cases import CaseStore, WindowSpec, make_case
from toyotascan.evidence.investigation_records import InvestigationCreate, InvestigationUpdate
from toyotascan.evidence.investigation_runtime import InvestigationRuntime
from toyotascan.evidence.longitudinal import accept_baseline, compare_history
from toyotascan.evidence.longitudinal_records import HistoryPartition
from toyotascan.evidence.longitudinal_store import make_history_window
from toyotascan.evidence.maintenance import entry_bytes
from toyotascan.evidence.maintenance_records import MaintenanceMutation
from toyotascan.evidence.maintenance_runtime import MaintenanceRuntime
from toyotascan.evidence.trip import derive_trip
from toyotascan.evidence.workspace import WorkspaceRuntime
from toyotascan.recording import SessionWriter
from toyotascan.session.simulation import SimulationSession
from toyotascan.simulator import get_scenario

from .conftest import SIM_PROFILE
from .test_api import H, TOKEN

STAMP = "2026-03-01T00:00:00Z"
VEHICLE = "workspace-controls"
NS = 1_000_000_000
PAYLOADS = ("legacy_case", "battery_case", "baseline", "comparison", "maintenance_entry")


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def choice(kind, identity, digest):
    return dict(kind=kind, ref_id=identity, expected_sha256=digest)


def draft(revision):
    data = revision.content.model_dump(mode="json")
    data["evidence"] = [dict(evidence_id=e.evidence_id, **choice(e.artifact.kind, e.artifact.ref_id, e.artifact.sha256))
                        for e in revision.content.evidence]
    return data


def new_revision(runtime, current):
    content = draft(current.ledger.revisions[-1])
    content["question"] = "A later question must not replace the pinned question"
    content["evidence"] = []
    return runtime.update(current.ledger.head.investigation_id, InvestigationUpdate(
        expected_head_id=current.ledger.head.head_id, expected_maintenance_head_id=current.context.current_head.head_id,
        actor="Reviewer", reason="Later saved reasoning", draft=content), recorded_utc=STAMP)


@pytest.fixture(scope="module")
def authored(tmp_path_factory):
    folder = tmp_path_factory.mktemp("workspace-authored")
    recordings = [write_drive(folder, f"workspace-{i}", i, ((5, 5, 12), (5, 25, 32)), vehicle=VEHICLE)
                  for i in range(4)]
    first_path, first_selection = recordings[0]
    manifest = derive_trip([first_path])
    specs = [WindowSpec(session_id=first_selection.scope.session_id, connection_epoch=1, start_ns=start, end_ns=end,
        role=role, label=role) for start, end, role in ((0, 5 * NS, "comparison"), (5 * NS, 10 * NS, "symptom"))]
    case = make_case(manifest, {first_selection.scope.session_id: first_path}, specs,
        title="Synthetic workspace origin", complaint="Invented question", hypothesis="Conditions may differ")
    case_path = CaseStore(folder / "cases").save(case)
    battery = make_battery_case(case, {first_selection.scope.session_id: first_path})
    battery_path = BatteryStore(folder).save(case, battery)
    runtime = InvestigationRuntime(folder)
    partition = HistoryPartition(configuration=manifest.configuration, label="Synthetic unchanged group",
        declared_by="Reviewer", rationale="Explicit synthetic fixture", created_utc=STAMP)
    runtime.history.save_partition(partition)
    windows = tuple(make_history_window(path, scope, partition) for path, scope in recordings)
    baseline = accept_baseline(partition, windows[:3], title="Observed synthetic reference", accepted_by="Reviewer",
                               rationale="No certified battery health", accepted_utc=STAMP)
    baseline_path = runtime.history.save_baseline(baseline)
    comparison = compare_history(baseline, windows[3:], title="Synthetic context comparison",
                                 created_by="Reviewer", created_utc=STAMP)
    comparison_path = runtime.history.save_comparison(comparison)
    maintenance = MaintenanceRuntime(folder, history_store=runtime.history)
    genesis = maintenance.view(VEHICLE)
    note = maintenance.mutate(VEHICLE, MaintenanceMutation(expected_head_id=genesis.ledger.head.head_id,
        operation="create", actor="Reviewer", observation=dict(kind="inspection", occurred={"precision": "unknown"},
        description="Invented inspection", source="owner")), recorded_utc=STAMP)
    entry = note.ledger.entries[-1]
    selections = {
        "recording": choice("recording", first_selection.scope.session_id, first_selection.expected_sha256),
        "case": choice("case", case.case_id, sha(case_path)),
        "battery_case": choice("battery_case", battery_path.name.removesuffix(".battery-case.json"), sha(battery_path)),
        "baseline": choice("baseline", baseline.baseline_id, sha(baseline_path)),
        "comparison": choice("comparison", comparison.comparison_id, sha(comparison_path)),
        "maintenance_entry": choice("maintenance_entry", entry.entry_id, hashlib.sha256(entry_bytes(entry)).hexdigest()),
    }
    made = runtime.create(InvestigationCreate(origin=selections["case"], partition_id=partition.partition_id,
        expected_maintenance_head_id=note.ledger.head.head_id, actor="Reviewer", reason="Record a synthetic question",
        draft=dict(title="Exact workspace", question="What do these exact observations establish?",
                   evidence=[dict(evidence_id=kind, **selection) for kind, selection in selections.items()])), recorded_utc=STAMP)
    return folder, made, dict(legacy_case=case, battery_case=battery, baseline=baseline,
                             comparison=comparison, maintenance_entry=entry)


@pytest.fixture
def installed(tmp_path, authored):
    folder, made, models = authored
    shutil.copytree(folder, tmp_path, dirs_exist_ok=True)
    runtime = InvestigationRuntime(tmp_path)
    return runtime, made, models


@pytest.mark.parametrize("kind,field", [("recording", None), ("case", "legacy_case"), ("battery_case", "battery_case"),
                                       ("baseline", "baseline"), ("comparison", "comparison"),
                                       ("maintenance_entry", "maintenance_entry")])
def test_all_six_kinds_preserve_exact_payload_spans_and_files(installed, kind, field):
    runtime, made, models = installed
    files = {p: p.read_bytes() for p in runtime.sessions_dir.rglob("*") if p.is_file()}
    result = WorkspaceRuntime(runtime).view(made.ledger.head.investigation_id, made.selected_revision_id, kind)
    saved = next(e.artifact for e in made.ledger.revisions[0].content.evidence if e.evidence_id == kind)
    assert result.status == "verified" and result.artifact == saved
    assert result.investigation == made
    assert {name for name in PAYLOADS if getattr(result, name) is not None} == ({field} if field else set())
    if field:
        assert getattr(result, field) == models[field]
    assert tuple(d.span for d in result.drives) == saved.spans
    for drive in result.drives:
        assert len(drive.traces) == 8
        assert drive.traces[0].signal_id == "engine.speed_rpm" and drive.traces[0].intervals == ()
        current = next(t for t in drive.traces if t.signal_id == "hv_battery.current")
        assert current.unit == "A" and current.intervals
        assert all(drive.span.start_ns <= p.start_ns < p.end_ns <= drive.span.end_ns for p in current.intervals)
    assert all(path.read_bytes() == data for path, data in files.items())
    assert {p for p in runtime.sessions_dir.rglob("*") if p.is_file()} == set(files)


def test_old_revision_local_link_and_origin_never_fall_forward(installed):
    runtime, old, _ = installed
    latest = new_revision(runtime, old)
    workspace = WorkspaceRuntime(runtime)
    pinned = workspace.view(old.ledger.head.investigation_id, old.selected_revision_id, "recording")
    assert pinned.investigation.selected_revision_id == old.selected_revision_id
    assert pinned.investigation.ledger.head == latest.ledger.head
    assert pinned.investigation.ledger.revisions[0] == old.ledger.revisions[0]
    assert workspace.view(old.ledger.head.investigation_id, old.selected_revision_id, "$origin").artifact == old.ledger.revisions[0].origin
    with pytest.raises(FileNotFoundError):
        workspace.view(old.ledger.head.investigation_id, latest.selected_revision_id, "recording")
    with pytest.raises(FileNotFoundError):
        workspace.view(old.ledger.head.investigation_id, None, "$origin")


@pytest.mark.parametrize("operation,status", [("missing", "missing"), ("changed", "changed")])
def test_source_failure_preserves_snapshot_and_suppresses_all_data(installed, operation, status):
    runtime, made, _ = installed
    path = runtime.sessions_dir / "workspace-0.jsonl"
    if operation == "missing":
        path.unlink()
    else:
        path.write_bytes(path.read_bytes() + b"\n")
    for eid in ("recording", "case", "battery_case", "baseline", "comparison", "$origin"):
        result = WorkspaceRuntime(runtime).view(made.ledger.head.investigation_id, made.selected_revision_id, eid)
        assert result.status == status
        assert result.drives == () and all(getattr(result, f) is None for f in PAYLOADS)
        assert result.investigation.ledger == made.ledger


def test_route_authentication_exact_tuple_and_unknown_links(installed):
    runtime, made, _ = installed
    prefix = f"/api/v1/investigations/{made.ledger.head.investigation_id}/revisions/{made.selected_revision_id}/workspace/"
    with TestClient(create_app(SIM_PROFILE, runtime.sessions_dir, token=TOKEN, allowed_hosts=("testserver",))) as client:
        assert client.get(prefix + "$origin").status_code == 401
        response = client.get(prefix + "$origin", headers=H)
        assert response.status_code == 200, response.text
        assert response.json()["artifact"] == made.ledger.revisions[0].origin.model_dump(mode="json")
        assert response.json()["investigation"]["selected_revision_id"] == made.selected_revision_id
        assert client.get(prefix + "absent", headers=H).status_code == 404
        assert client.get(prefix.replace(made.selected_revision_id, "ir-" + "0" * 64) + "$origin", headers=H).status_code == 404
        assert client.get(prefix.replace(made.ledger.head.investigation_id, "inv-" + "0" * 32) + "$origin", headers=H).status_code == 404


def trace_fixture(folder, profile, samples, epochs, windows, *, separate_origin=False):
    """Write explicitly timed engine observations; expected intervals are authored in each test."""
    origin = datetime(2026, 1, 1, tzinfo=timezone.utc)
    session = SimulationSession(profile, get_scenario("normal"), session_id="trace-source", wall_origin=origin, rules=False)
    header = session.header()
    path = folder / "trace-source.jsonl"
    records = []
    for epoch, start, end in epochs:
        for kind, stamp in (("connected", start), ("epoch_closed", end)):
            records.append((stamp, 0, SessionEvent(kind=kind, epoch=epoch, monotonic_ns=stamp,
                wall_utc=(origin + timedelta(seconds=stamp / NS)).isoformat())))
    for epoch, stamp, value, unit, quality, deadline in samples:
        provenance = Provenance(session_id=header.session_id, source_mode="simulation", origin_mode="simulation",
            epoch=epoch, profile_id=header.profile_id, profile_hash=header.profile_hash, decoder_version=header.decoder_version)
        records.append((stamp, 1, Measurement(signal_id="engine.speed_rpm", value=value, unit=unit, kind="synthetic",
            quality=quality, quality_reasons=() if quality == "valid" else ("authored missing sample",), evidence="synthetic",
            ecu_id="engine", query_id="trace-control", freshness_deadline_ms=deadline, provenance=provenance,
            timestamps=Timestamps(request_started_monotonic_ns=stamp, response_completed_monotonic_ns=stamp,
                received_utc=(origin + timedelta(seconds=stamp / NS)).isoformat(), quality="synthetic_virtual_clock"))))
    with SessionWriter(path, header) as writer:
        for _, _, record in sorted(records, key=lambda row: row[:2]):
            writer.write(record)
    origin_path, origin_id = path, header.session_id
    if separate_origin:
        # AR12 rightly rejects wrong units in derived legacy cases. A separately
        # selected raw recording can still disclose its ineligible trace samples.
        origin_path, selected = write_drive(folder, "valid-trace-origin", 0, ((2, 5, 12), (2, 25, 32)),
                                            vehicle=header.vehicle.pseudonym)
        origin_id = selected.scope.session_id
    manifest = derive_trip([origin_path])
    specs = [WindowSpec(session_id=origin_id, connection_epoch=epoch, start_ns=start, end_ns=end,
        role=role, label=role) for (epoch, start, end), role in zip(windows, ("comparison", "symptom"), strict=True)]
    case = make_case(manifest, {origin_id: origin_path}, specs, title="Timed synthetic origin",
                     complaint="Explicit timing control", hypothesis="No vehicle claim")
    case_path = CaseStore(folder / "cases").save(case)
    runtime = InvestigationRuntime(folder)
    ledger = runtime.maintenance.read(header.vehicle.pseudonym)
    made = runtime.create(InvestigationCreate(origin=choice("case", case.case_id, sha(case_path)),
        expected_maintenance_head_id=ledger.head.head_id, actor="Reviewer", reason="Timed synthetic control",
        draft=dict(title="Timed workspace", question="What was eligible in this exact window?",
            evidence=[dict(evidence_id="recording", **choice("recording", header.session_id, sha(path)))])), recorded_utc=STAMP)
    return runtime, made


def intervals(result, drive=0, signal="engine.speed_rpm"):
    trace = next(t for t in result.drives[drive].traces if t.signal_id == signal)
    return [(p.start_ns, p.end_ns, p.value) for p in trace.intervals]


def test_trace_half_open_clipping_missing_units_deadlines_and_epochs(tmp_path, profile):
    runtime, made = trace_fixture(tmp_path, profile, [
        (1, 0, 1200, "rpm", "valid", 2000),
        (1, NS, None, "rpm", "missing", 2000),
        (1, 2 * NS, 900, "rpm", "invalid", 2000),
        (1, 3 * NS, 1800, "rpm", "valid", 500),
        (2, 5 * NS, 2600, "rpm", "valid", 2000),
    ], [(1, 0, 4 * NS), (2, 5 * NS, 7 * NS)],
        [(1, NS // 2, NS * 5 // 2), (1, NS * 13 // 4, 4 * NS)])
    workspace = WorkspaceRuntime(runtime)
    full = workspace.view(made.ledger.head.investigation_id, made.selected_revision_id, "recording")
    assert full.status == "verified"
    assert intervals(full) == [(0, NS, 1200), (3 * NS, NS * 7 // 2, 1800)]
    assert intervals(full, 1) == [(5 * NS, 7 * NS, 2600)]
    assert [d.span.connection_epoch for d in full.drives] == [1, 2]
    windowed = workspace.view(made.ledger.head.investigation_id, made.selected_revision_id, "$origin")
    assert intervals(windowed) == [(NS // 2, NS, 1200)]
    assert intervals(windowed, 1) == [(NS * 13 // 4, NS * 7 // 2, 1800)]
    assert all(not t.display_truncated for d in windowed.drives for t in d.traces)


def test_wrong_unit_observation_terminates_the_preceding_hold(tmp_path, profile):
    runtime, made = trace_fixture(tmp_path, profile, [
        (1, 0, 1000, "rpm", "valid", 4000),
        (1, NS, 2000, "rad/s", "valid", 4000),
        (1, 3 * NS, 3000, "rpm", "valid", 4000),
    ], [(1, 0, 4 * NS)], [(1, 0, 2 * NS), (1, 2 * NS, 4 * NS)], separate_origin=True)
    result = WorkspaceRuntime(runtime).view(made.ledger.head.investigation_id, made.selected_revision_id, "recording")
    assert intervals(result) == [(0, NS, 1000), (3 * NS, 4 * NS, 3000)]
    assert result.drives[0].traces[0].unit == "rpm"


@pytest.mark.parametrize("count,truncated", [(2000, False), (2001, True)])
def test_display_cap_is_an_explicit_prefix_and_never_changes_exact_scope(tmp_path, profile, count, truncated):
    step = 1_000_000
    runtime, made = trace_fixture(tmp_path, profile,
        [(1, i * step, 1000 + i, "rpm", "valid", 1) for i in range(count)],
        [(1, 0, count * step)], [(1, 0, 1000 * step), (1, 1000 * step, count * step)])
    result = WorkspaceRuntime(runtime).view(made.ledger.head.investigation_id, made.selected_revision_id, "recording")
    trace = result.drives[0].traces[0]
    assert len(trace.intervals) == 2000 and trace.display_truncated is truncated
    assert intervals(result)[-1] == (1999 * step, 2000 * step, 2999)
    assert result.drives[0].span.end_ns == count * step
    assert all(not t.display_truncated for t in result.drives[0].traces[1:])


@pytest.mark.parametrize("retract", [False, True])
def test_maintenance_correction_and_retraction_keep_exact_historical_payload(installed, retract):
    runtime, made, models = installed
    maintenance = MaintenanceRuntime(runtime.sessions_dir, history_store=runtime.history)
    ledger = maintenance.store.read(VEHICLE)
    corrected = maintenance.mutate(VEHICLE, MaintenanceMutation(expected_head_id=ledger.head.head_id,
        operation="correct", target_entry_id=models["maintenance_entry"].entry_id, reason="Correct reported context",
        actor="Mechanic", observation=dict(kind="inspection", occurred={"precision": "unknown"},
        description="Different reported inspection", source="mechanic")), recorded_utc=STAMP)
    if retract:
        maintenance.mutate(VEHICLE, MaintenanceMutation(expected_head_id=corrected.ledger.head.head_id,
            operation="retract", target_entry_id=corrected.ledger.entries[-1].entry_id, reason="Disputed report",
            actor="Owner"), recorded_utc=STAMP)
    result = WorkspaceRuntime(runtime).view(made.ledger.head.investigation_id, made.selected_revision_id, "maintenance_entry")
    assert result.status == ("retracted" if retract else "superseded")
    assert result.maintenance_entry == models["maintenance_entry"]
    assert result.investigation.context.maintenance_status == "extended"
    assert result.drives == () and result.investigation.ledger == made.ledger


def test_incompatible_assignment_hides_recorded_payload_without_changing_history(installed):
    runtime, made, _ = installed
    partition = made.ledger.revisions[0].scope.partition
    other = HistoryPartition(configuration=partition.configuration, label="Another explicitly declared group",
        declared_by="Reviewer", rationale="Cross-group isolation control", created_utc=STAMP)
    runtime.history.save_partition(other)
    original = runtime.history.assignment
    # Isolate the read boundary without rewriting an immutable assignment fixture.
    runtime.history.assignment = lambda fingerprint: other.partition_id if original(fingerprint) else None
    result = WorkspaceRuntime(runtime).view(made.ledger.head.investigation_id, made.selected_revision_id, "recording")
    assert result.status == "incompatible"
    assert result.baseline is None and result.drives == ()
    assert result.investigation.ledger == made.ledger


@pytest.mark.parametrize("failure", ["missing", "changed"])
def test_file_change_between_context_and_payload_returns_consistent_saved_absence(installed, monkeypatch, failure):
    runtime, made, _ = installed
    original = runtime.view
    calls = 0
    def changed_after_view(*args):
        nonlocal calls
        view = original(*args)
        calls += 1
        if calls == 1:
            path = runtime.sessions_dir / "workspace-0.jsonl"
            if failure == "missing":
                path.unlink()
            else:
                path.write_bytes(path.read_bytes() + b"\n")
        return view
    monkeypatch.setattr(runtime, "view", changed_after_view)
    result = WorkspaceRuntime(runtime).view(made.ledger.head.investigation_id, made.selected_revision_id, "battery_case")
    assert calls == 2 and result.status == failure
    context = next(s for s in result.investigation.context.evidence if s.evidence_id == "battery_case")
    assert (result.status, result.detail) == (context.status, context.detail)
    assert all(getattr(result, field) is None for field in PAYLOADS) and result.drives == ()
    assert result.investigation.ledger == made.ledger


def test_transient_projection_failure_never_reuses_a_verified_payload(installed, monkeypatch):
    runtime, made, _ = installed
    workspace = WorkspaceRuntime(runtime)
    def unavailable(_):
        raise FileNotFoundError("selected bytes disappeared between reads")
    monkeypatch.setattr(workspace, "_payload", unavailable)
    result = workspace.view(made.ledger.head.investigation_id, made.selected_revision_id, "case")
    assert result.status == "unavailable" and result.legacy_case is None and result.drives == ()
    context = next(s for s in result.investigation.context.evidence if s.evidence_id == "case")
    assert (context.status, context.detail) == (result.status, result.detail)
    assert result.investigation.ledger == made.ledger


def test_full_projection_serializes_with_same_store_revision_publication(installed, monkeypatch):
    runtime, made, _ = installed
    workspace = WorkspaceRuntime(runtime)
    entered, release, writer_done = threading.Event(), threading.Event(), threading.Event()
    results, errors = {}, []
    original = workspace._payload
    def paused(artifact):
        entered.set()
        assert release.wait(5)
        return original(artifact)
    monkeypatch.setattr(workspace, "_payload", paused)
    def read():
        try:
            results["read"] = workspace.view(made.ledger.head.investigation_id, made.selected_revision_id, "case")
        except BaseException as exc:
            errors.append(exc)
    def publish():
        try:
            results["write"] = new_revision(runtime, made)
            writer_done.set()
        except BaseException as exc:
            errors.append(exc)
    reader = threading.Thread(target=read)
    writer = threading.Thread(target=publish)
    reader.start()
    try:
        assert entered.wait(5)
        writer.start()
        assert not writer_done.wait(0.05)
    finally:
        release.set()
        reader.join(5)
        if writer.ident is not None:
            writer.join(5)
    assert not reader.is_alive() and not writer.is_alive() and not errors
    assert results["read"].investigation.ledger == made.ledger
    assert results["write"].ledger.head.count == 2
    assert runtime.history is runtime.store.history_store is runtime.maintenance.history_store


def test_direct_selection_does_not_depend_on_catalogue_or_index(installed, monkeypatch):
    runtime, made, _ = installed
    def unavailable():
        raise AssertionError("selected workspace must not call global discovery")
    monkeypatch.setattr(runtime, "catalogue", unavailable)
    monkeypatch.setattr(runtime, "index", unavailable)
    result = WorkspaceRuntime(runtime).view(made.ledger.head.investigation_id, made.selected_revision_id, "$origin")
    assert result.status == "verified" and result.legacy_case is not None
