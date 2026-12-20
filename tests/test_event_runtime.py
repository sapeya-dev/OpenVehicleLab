"""AR06 end-to-end evidence, replay and restoration controls (synthetic only)."""
import hashlib
import json

import pytest
from fastapi.testclient import TestClient

from toyotascan.api.app import create_app
from toyotascan.contracts import SessionEvent, load_profile
from toyotascan.evidence import derive_trip
from toyotascan.evidence.cases import CaseStore, WindowSpec, make_case
from toyotascan.evidence.events import EventStore, case_event_links, event_evidence, validate_case_link
from toyotascan.recording import SessionWriter, read_session
from toyotascan.recording.backup import create_backup, restore_backup
from toyotascan.recording.replay import ReplaySession
from toyotascan.session.capture import load_plans
from toyotascan.session.simulation import SimulationSession
from toyotascan.simulator import get_scenario

from .conftest import ROOT, SIM_PROFILE
from .test_api import H, TOKEN, wait_for


@pytest.fixture(scope="module")
def captured(tmp_path_factory):
    folder = tmp_path_factory.mktemp("captured")
    session = SimulationSession(load_profile(SIM_PROFILE), get_scenario("full_trip"),
                                session_id="captured-drive", rules=False)
    plan = load_plans(ROOT / "profiles/capture")["battery-thermal-investigation"]
    path = folder / "captured-drive.jsonl"
    with SessionWriter(path, session.header()) as writer:
        session.sinks.append(writer.write)
        session.start()
        session.apply_capture_plan(plan)
        for at, label in ((70, "Comparison event"), (145, "Before disconnect"), (295, "Before stop")):
            session.run_until(int(at * 1e9))
            session.mark_event(label)
        session.run_until(int(300e9))
        session.stop()
    return path, event_evidence(path)


def selections(events):
    comparison = next(e for e in events if e.window.label == "Comparison event")
    symptom = next(e for e in events if e.window.trigger_kind == "automatic")
    specs = [WindowSpec(session_id=e.window.session_id, connection_epoch=e.window.connection_epoch,
                        start_ns=int(a * 1e9), end_ns=int(b * 1e9), role=role, label=e.window.label)
             for e, role, a, b in ((comparison, "comparison", 50, 60), (symptom, "symptom", 250, 260))]
    return specs, {"comparison": comparison.window.event_id, "symptom": symptom.window.event_id}


def test_recorded_events_replay_exactly_without_new_acquisition(captured):
    path, events = captured
    assert len(events) == 4
    assert {e.window.trigger_kind for e in events} == {"manual", "automatic"}
    assert all(e.raw_integrity == "verified" and not e.health_claim_allowed for e in events)
    gap = next(e.window for e in events if e.window.label == "Before disconnect")
    assert gap.connection_epoch == 1 and gap.end_ns < 155e9
    assert "post_window_unavailable" in gap.issues
    before = path.read_bytes()
    rec = read_session(path)
    replay = ReplaySession(rec, load_profile(SIM_PROFILE))
    markers = [r for _, r in replay.timeline() if isinstance(r, SessionEvent) and r.kind == "event_window"]
    assert [json.loads(r.detail)["event_id"] for r in markers] == [e.window.event_id for e in events]
    assert not hasattr(replay, "transport") and path.read_bytes() == before
    assert all(e.raw_sha256 == hashlib.sha256(before).hexdigest() for e in events)


def test_case_links_preserve_existing_case_bytes_and_backup(captured, tmp_path):
    path, events = captured
    source = tmp_path / "source"; source.mkdir()
    raw = source / path.name; raw.write_bytes(path.read_bytes())
    specs, selected = selections(events)
    paths = {"captured-drive": raw}
    case = make_case(derive_trip([raw]), paths, specs, title="Event case", complaint="Synthetic comparison")
    store = CaseStore(source / "cases")
    saved = store.save(case); before = saved.read_bytes()
    links = case_event_links(case, paths, selected)
    with pytest.raises(ValueError, match="association differs"):
        validate_case_link(case, links[0].model_copy(update={"role": "symptom"}))
    with pytest.raises(ValueError, match="association differs"):
        validate_case_link(case, links[0].model_copy(update={
            "evidence": links[0].evidence.model_copy(update={"raw_sha256": "0" * 64})}))
    for link in links:
        EventStore(source).save_link(link)
    assert store.read(case.case_id) == case and saved.read_bytes() == before
    archive = tmp_path / "events.tar.gz"
    create_backup(source, archive)
    restored = tmp_path / "restored"
    restore_backup(archive, restored)
    assert EventStore(restored).links(case.case_id) == sorted(links, key=lambda x: str(EventStore(source).save_link(x)))
    assert CaseStore(restored / "cases").read(case.case_id) == case
    assert (restored / path.name).read_bytes() == path.read_bytes()
    assert event_evidence(restored / path.name) == events
    with pytest.raises(ValueError, match="not recorded"):
        case_event_links(case, paths, {"symptom": "event-" + "0" * 24})
    with pytest.raises(ValueError, match="subset"):
        case_event_links(case, paths, {"symptom": selected["comparison"]})


def test_recorded_event_and_case_api_reopen(captured, tmp_path):
    path, events = captured
    (tmp_path / path.name).write_bytes(path.read_bytes())
    specs, selected = selections(events)
    app = create_app(SIM_PROFILE, tmp_path, token=TOKEN, allowed_hosts=("testserver",))
    with TestClient(app) as client:
        url = "/api/v1/sessions/captured-drive/events"
        assert client.get(url).status_code == 401
        result = client.get(url, headers=H)
        assert result.status_code == 200, result.text
        assert result.json()["events"] == [e.model_dump(mode="json") for e in events]
        body = {"sessions": ["captured-drive"], "title": "Recorded event case", "complaint": "Synthetic test",
                "windows": [s.model_dump() for s in specs], "events": selected}
        result = client.post("/api/v1/cases", headers=H, json=body)
        assert result.status_code == 201, result.text
        cid = result.json()["case_id"]
        assert len(client.get(f"/api/v1/cases/{cid}/events", headers=H).json()["links"]) == 2
        assert client.post(url, headers=H, json={"label": "stopped"}).status_code == 409
    with TestClient(create_app(SIM_PROFILE, tmp_path, token=TOKEN, allowed_hosts=("testserver",))) as client:
        assert len(client.get(f"/api/v1/cases/{cid}/events", headers=H).json()["links"]) == 2


def test_live_mark_preconditions_and_stop_partial(tmp_path):
    app = create_app(SIM_PROFILE, tmp_path, token=TOKEN, allowed_hosts=("testserver",))
    with TestClient(app) as client:
        sid = client.post("/api/v1/sessions", headers=H, json={"scenario": "normal", "speed": 5}).json()["id"]
        wait_for(lambda: client.get("/api/v1/status", headers=H).json()["session"]["connected"])
        url = f"/api/v1/sessions/{sid}"
        assert client.post(url + "/events", headers=H, json={"label": "no plan"}).status_code == 422
        assert client.post(url + "/capture-plan", headers=H, json={"plan_id": "engine-warmup"}).status_code == 200
        assert client.get(url + "/capture-status", headers=H).json()["capture"]["plan_id"] == "engine-warmup"
        assert client.post("/api/v1/sessions/stale/events", headers=H, json={"label": "wrong session"}).status_code == 409
        result = client.post(url + "/events", headers=H, json={"label": "Early mark"})
        assert result.status_code == 201, result.text
        assert len(client.get(url + "/events", headers=H).json()["pending"]) == 1
        client.post(url + "/stop", headers=H)
        wait_for(lambda: client.get("/api/v1/status", headers=H).json()["session"]["state"] == "stopped")
        result = client.get(url + "/events", headers=H)
        assert result.status_code == 200, result.text
        event = result.json()["events"][0]
        assert event["raw_integrity"] == "verified" and event["window"]["status"] == "partial"
        assert {"pre_window_unavailable", "post_window_unavailable"} <= set(event["window"]["issues"])


def test_recovery_epoch_readback_uses_responsive_boundary(tmp_path):
    session = SimulationSession(load_profile(SIM_PROFILE), get_scenario("ignition_off"),
                                session_id="recovered", rules=False)
    plan = load_plans(ROOT / "profiles/capture")["engine-warmup"]
    path = tmp_path / "recovered.jsonl"
    with SessionWriter(path, session.header()) as writer:
        session.sinks.append(writer.write)
        session.start(); session.apply_capture_plan(plan)
        session.run_until(int(25e9))
        assert session.epoch_open
        session.mark_event("After recovery")
        session.run_until(int(27e9)); session.stop()
    events = event_evidence(path)
    assert events and events[0].window.status == "partial"


def test_durable_partial_event_survives_unterminated_telemetry_gap(tmp_path):
    session = SimulationSession(load_profile(SIM_PROFILE), get_scenario("normal"),
                                session_id="crash-prefix", rules=False)
    plan = load_plans(ROOT / "profiles/capture")["engine-warmup"]
    path = tmp_path / "original.jsonl"
    with SessionWriter(path, session.header()) as writer:
        session.sinks.append(writer.write)
        session.start(); session.apply_capture_plan(plan)
        session.run_until(int(5e9)); session.mark_event("Before silent interval")
        session.clock.advance(int(61e9))
        session._event("signal_stale", signal_id="engine.coolant_temperature")
    # A crash may leave this exact durable body without a footer or stop event.
    prefix = tmp_path / "prefix.jsonl"
    prefix.write_bytes(b"\n".join(path.read_bytes().splitlines()[:-1]) + b"\n")
    events = event_evidence(prefix)
    assert len(events) == 1 and events[0].raw_integrity == "unterminated"
    assert events[0].window.status == "partial"
    assert all(s.coverage < .2 for s in events[0].window.signals)


def test_backup_preflights_conflicts_and_symlinks(captured, tmp_path):
    from toyotascan.recording.backup import BackupError
    path, events = captured
    source = tmp_path / "source"; source.mkdir()
    (source / path.name).write_bytes(path.read_bytes())
    EventStore(source).save_event(events[0])
    archive = tmp_path / "backup.tar.gz"; create_backup(source, archive)
    conflict = tmp_path / "conflict"; conflict.mkdir()
    (conflict / path.name).write_bytes(b"unrelated evidence")
    with pytest.raises(BackupError, match="differs"):
        restore_backup(archive, conflict)
    assert not (conflict / "events").exists()
    destination = tmp_path / "symlinked"; destination.mkdir()
    outside = tmp_path / "outside"; outside.mkdir()
    (destination / "events").symlink_to(outside, target_is_directory=True)
    with pytest.raises(BackupError, match="symlink"):
        restore_backup(archive, destination)
    assert list(outside.iterdir()) == [] and not (destination / path.name).exists()


def test_backup_hashes_the_exact_snapshot_it_archives(tmp_path, monkeypatch):
    from toyotascan.recording import backup
    source = tmp_path / "source"; source.mkdir()
    raw = source / "source.jsonl"; raw.write_bytes(b"captured bytes\n")
    original_add = backup._add
    def mutate_after_snapshot(tar, name, data):
        raw.write_bytes(b"later source revision\n")
        original_add(tar, name, data)
    monkeypatch.setattr(backup, "_add", mutate_after_snapshot)
    archive = tmp_path / "snapshot.tar.gz"
    manifest = create_backup(source, archive)
    restored = tmp_path / "restored"; restore_backup(archive, restored)
    assert (restored / raw.name).read_bytes() == b"captured bytes\n"
    assert manifest["files"]["sessions/source.jsonl"] == hashlib.sha256(b"captured bytes\n").hexdigest()


@pytest.mark.parametrize("bookmarks", [b"[42]", json.dumps([{"session_id": "s", "label": "x", "t_ns": 2**63}]).encode()])
def test_malformed_bookmarks_fail_before_restore_writes(tmp_path, bookmarks):
    import tarfile
    from toyotascan.recording.backup import BackupError, _add, FORMAT
    archive = tmp_path / "bad.tar.gz"
    raw = b"raw bytes"
    manifest = {"format": FORMAT, "format_version": 1,
                "files": {"sessions/raw.jsonl": hashlib.sha256(raw).hexdigest()},
                "bookmarks_sha256": hashlib.sha256(bookmarks).hexdigest()}
    with tarfile.open(archive, "w:gz") as tar:
        _add(tar, "manifest.json", json.dumps(manifest).encode())
        _add(tar, "bookmarks.json", bookmarks)
        _add(tar, "sessions/raw.jsonl", raw)
    destination = tmp_path / "destination"
    with pytest.raises(BackupError, match="bookmark fields"):
        restore_backup(archive, destination)
    assert not destination.exists()


def test_alias_backup_members_cannot_collapse_distinct_evidence(tmp_path):
    import tarfile
    from toyotascan.recording.backup import BackupError, _add, FORMAT
    archive = tmp_path / "aliased.tar.gz"
    entries = {"sessions/raw.jsonl": b"first", "sessions//raw.jsonl": b"second"}
    manifest = {"format": FORMAT, "format_version": 1,
                "files": {p: hashlib.sha256(data).hexdigest() for p, data in entries.items()},
                "bookmarks_sha256": hashlib.sha256(b"[]").hexdigest()}
    with tarfile.open(archive, "w:gz") as tar:
        _add(tar, "manifest.json", json.dumps(manifest).encode())
        _add(tar, "bookmarks.json", b"[]")
        for name, data in entries.items():
            _add(tar, name, data)
    with pytest.raises(BackupError, match="unsafe"):
        restore_backup(archive, tmp_path / "restored")
    assert not (tmp_path / "restored").exists()
