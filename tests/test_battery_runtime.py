"""AR07 recorded APIs and immutable case attachments, all synthetic."""
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys

import pytest
from fastapi.testclient import TestClient

from toyotascan.api.app import create_app
from toyotascan.evidence import derive_trip
from toyotascan.evidence.battery_records import BatteryCaseEvidence, BatteryScope, battery_digest
from toyotascan.evidence.battery_store import BatteryStore, make_battery_case, validate_battery_case
from toyotascan.evidence.cases import CaseStore, make_case
from toyotascan.recording.backup import create_backup, restore_backup

from .conftest import ROOT, SIM_PROFILE
from .test_api import H, TOKEN
from .test_event_runtime import captured as captured, selections


@pytest.fixture(scope="module")
def battery_case(captured):
    path, events = captured
    specs, _ = selections(events)
    paths = {"captured-drive": path}
    case = make_case(derive_trip([path]), paths, specs, title="Battery attachment control",
                     complaint="Synthetic evidence only")
    return path, case, make_battery_case(case, paths)


def install(folder, fixture):
    source, case, evidence = fixture
    path = folder / source.name
    shutil.copyfile(source, path)
    case_path = CaseStore(folder / "cases").save(case)
    return path, case, evidence, case_path


def app_at(folder):
    return create_app(SIM_PROFILE, folder, token=TOKEN, allowed_hosts=("testserver",))


def test_battery_api_guards_recorded_source_bounds_and_snapshot(battery_case, tmp_path):
    path, case, _, _ = install(tmp_path, battery_case)
    url = "/api/v1/sessions/captured-drive/battery-investigation"
    with TestClient(app_at(tmp_path)) as client:
        assert client.get(url, params={"connection_epoch": 1}).status_code == 401
        args = {"connection_epoch": 1, "start_ns": int(50e9), "end_ns": int(60e9),
                "expected_sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
        response = client.get(url, params=args, headers=H)
        assert response.status_code == 200, response.text
        report = response.json()
        assert report["source"]["sha256"] == args["expected_sha256"]
        assert report["scope"]["connection_epoch"] == 1 and report["voltage_coverage"]["scope_s"] == 10
        assert report["block_ids"] == list(range(1, 18)) and not report["health_claim_allowed"]
        for change in ({"expected_sha256": "f" * 64}, {"connection_epoch": 9},
                       {"end_ns": int(180e9)}, {"start_ns": int(60e9)}, {"max_intervals": 0}):
            assert client.get(url, params={**args, **change}, headers=H).status_code == 422
        assert client.get(url, params={"connection_epoch": 1, "start_ns": 0}, headers=H).status_code == 422
        assert client.get(url, params={"connection_epoch": 1}, headers=H).status_code == 200
        assert client.get(url.replace("captured-drive", "missing"), params=args, headers=H).status_code == 404
        live = client.post("/api/v1/sessions", headers=H,
                           json={"mode": "simulation", "scenario": "normal", "speed": 1, "record": True}).json()
        assert client.get(f"/api/v1/sessions/{live['id']}/battery-investigation", params={"connection_epoch": 1}, headers=H).status_code == 409


def test_case_attachment_is_idempotent_and_reopens_without_changing_originals(battery_case, tmp_path):
    path, case, expected, case_path = install(tmp_path, battery_case)
    originals = path.read_bytes(), case_path.read_bytes()
    url = f"/api/v1/cases/{case.case_id}/battery-investigation"
    with TestClient(app_at(tmp_path)) as client:
        assert client.post(url, json={}).status_code == 401
        assert client.get(url, headers=H).json() == {"analyses": []}
        assert client.post(url, headers=H, json={"scope": {}}).status_code == 422
        first = client.post(url, headers=H, json={})
        assert first.status_code == 201, first.text
        assert first.json() == expected.model_dump(mode="json")
        assert client.post(url, headers=H, json={}).json() == first.json()
    with TestClient(app_at(tmp_path)) as reopened:
        assert reopened.get(url, headers=H).json() == {"analyses": [expected.model_dump(mode="json")]}
    assert len(list((tmp_path / "case-battery").glob("*.json"))) == 1
    assert originals == (path.read_bytes(), case_path.read_bytes())


def test_saved_case_rejects_changed_raw_when_recomputing_battery(battery_case, tmp_path):
    path, case, _, _ = install(tmp_path, battery_case)
    # Whitespace after the footer preserves the parsed recording but changes
    # the exact snapshot named by the saved case.
    path.write_bytes(path.read_bytes() + b"\n")
    with TestClient(app_at(tmp_path)) as client:
        response = client.post(f"/api/v1/cases/{case.case_id}/battery-investigation", json={}, headers=H)
        assert response.status_code == 422 and "changed" in response.text
    assert not (tmp_path / "case-battery").exists()


def test_battery_association_rejects_role_bounds_and_content_tampering(battery_case, tmp_path):
    _, case, evidence, _ = install(tmp_path, battery_case)
    scope = evidence.comparison.scope
    wrong = evidence.model_copy(update={"comparison": evidence.comparison.model_copy(update={
        "scope": BatteryScope(**{**scope.model_dump(), "end_ns": scope.end_ns - 1})})})
    with pytest.raises(ValueError, match="bounds"):
        validate_battery_case(case, wrong)
    store = BatteryStore(tmp_path)
    path = store.save(case, evidence)
    content = json.loads(path.read_text()); content["comparison"]["limitations"] = ["modified"]
    path.write_text(json.dumps(content))
    with pytest.raises(ValueError, match="digest"):
        store.read(case)


def test_battery_restore_retains_exact_case_evidence_and_reanalysis(battery_case, tmp_path):
    source = tmp_path / "source"; source.mkdir()
    path, case, evidence, _ = install(source, battery_case)
    BatteryStore(source).save(case, evidence)
    archive = tmp_path / "backup.tar.gz"; create_backup(source, archive)
    restored = tmp_path / "restored"; restore_backup(archive, restored)
    assert BatteryStore(restored).read(case) == [evidence]
    assert make_battery_case(case, {"captured-drive": restored / path.name}) == evidence
    target = next((restored / "case-battery").glob("*.json"))
    target.write_text("conflicting battery evidence")
    with pytest.raises(ValueError, match="existing destination differs"):
        restore_backup(archive, restored)
    assert target.read_text() == "conflicting battery evidence"


def test_battery_store_refuses_symlinked_evidence_directory(battery_case, tmp_path):
    _, case, evidence = battery_case
    outside = tmp_path / "outside"; outside.mkdir()
    sessions = tmp_path / "sessions"; sessions.mkdir()
    (sessions / "case-battery").symlink_to(outside, target_is_directory=True)
    with pytest.raises(ValueError, match="symlink"):
        BatteryStore(sessions).save(case, evidence)
    assert not list(outside.iterdir())


def test_battery_cli_writes_fresh_evidence_and_refuses_overwrite(battery_case, tmp_path):
    path, _, _ = battery_case
    out = tmp_path / "battery.json"
    command = [sys.executable, "-m", "toyotascan.cli", "battery-pack", str(path),
               "--epoch", "1", "--start-ns", str(int(50e9)), "--end-ns", str(int(60e9)), "--out", str(out)]
    first = subprocess.run(command, cwd=ROOT, capture_output=True, text=True)
    assert first.returncode == 0, first.stderr
    before = out.read_bytes()
    assert json.loads(before)["scope"]["end_ns"] == int(60e9)
    assert subprocess.run(command, cwd=ROOT, capture_output=True, text=True).returncode != 0
    assert out.read_bytes() == before


def test_battery_attachment_serialization_is_digest_stable(battery_case):
    _, _, evidence = battery_case
    recovered = BatteryCaseEvidence.model_validate_json(evidence.model_dump_json())
    assert battery_digest(recovered) == battery_digest(evidence)
