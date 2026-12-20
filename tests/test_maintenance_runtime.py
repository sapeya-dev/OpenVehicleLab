"""AR11 authenticated API controls; every recording and service assertion is invented."""
import hashlib
import shutil

import pytest
from fastapi.testclient import TestClient

from scripts.demo_drive_history import write_drive
from scripts.demo_maintenance_history import demonstrate
from toyotascan.api.app import create_app
from toyotascan.evidence.longitudinal_records import HistoryPartition
from toyotascan.evidence.longitudinal_store import HistoryStore, inspect_source
from toyotascan.evidence.maintenance_runtime import MaintenanceRuntime
from toyotascan.evidence.trip import configuration_of

from .conftest import SIM_PROFILE
from .test_api import H, TOKEN

PREFIX = "/api/v1/maintenance"


def setup_vehicle(folder):
    path, before = write_drive(folder, "maintenance-api-before", 0, ((5, 5, 10), (5, 25, 30)), vehicle="maintenance-api-vehicle")
    _, after = write_drive(folder, "maintenance-api-after", 40, ((5, 5, 12), (5, 25, 32)), vehicle="maintenance-api-vehicle")
    store = HistoryStore(folder)
    group = HistoryPartition(configuration=configuration_of(inspect_source(path).recording), label="Before",
        declared_by="API control", rationale="Synthetic declared original group", created_utc="2026-03-01T00:00:00Z")
    store.save_partition(group)
    return group, before, after


def app_at(folder):
    return create_app(SIM_PROFILE, folder, token=TOKEN, allowed_hosts=("testserver",))


def observation(before):
    return {"kind": "repair", "occurred": {"precision": "date", "date": "2026-02-01"},
        "description": "Invented service assertion", "source": "mechanic", "components": ["synthetic pack"],
        "configuration_effect": "reported_change", "odometer": {"basis": "unknown", "value": None, "unit": "mi"},
        "evidence": [{"kind": "recording", "ref_id": before.scope.session_id, "expected_sha256": before.expected_sha256}]}


def test_authenticated_mutation_stale_head_and_immutable_audit(tmp_path):
    group, before, _ = setup_vehicle(tmp_path)
    vehicle = group.configuration.vehicle_ref
    url = PREFIX + "/vehicles/" + vehicle
    with TestClient(app_at(tmp_path)) as client:
        assert client.get(PREFIX + "/catalogue").status_code == 401
        assert client.get(url).status_code == 401
        assert client.get(PREFIX + "/vehicles/absent", headers=H).status_code == 404
        initial = client.get(url, headers=H).json()
        body = {"expected_head_id": initial["ledger"]["head"]["head_id"], "operation": "create", "actor": "Owner",
            "observation": observation(before)}
        assert client.post(url + "/entries", json=body).status_code == 401
        made = client.post(url + "/entries", json=body, headers=H)
        assert made.status_code == 201, made.text
        saved = made.json()
        assert saved["evidence_availability"][0]["status"] == "verified"
        assert client.post(url + "/entries", json=body, headers=H).status_code == 409
        entry = saved["ledger"]["entries"][0]
        retract = {"expected_head_id": saved["ledger"]["head"]["head_id"], "operation": "retract", "actor": "Mechanic",
            "target_entry_id": entry["entry_id"], "reason": "Later corrected report"}
        result = client.post(url + "/entries", json=retract, headers=H)
        assert result.status_code == 201, result.text
        assert result.json()["ledger"]["entries"][0] == entry
        assert result.json()["ledger"]["items"][0]["status"] == "retracted"
    with TestClient(app_at(tmp_path)) as client:
        assert client.get(url, headers=H).json() == result.json()


def test_preview_requires_ack_and_stale_preview_does_not_publish_group(tmp_path):
    group, before, after = setup_vehicle(tmp_path)
    vehicle = group.configuration.vehicle_ref
    url = PREFIX + "/vehicles/" + vehicle
    with TestClient(app_at(tmp_path)) as client:
        initial = client.get(url, headers=H).json()
        made = client.post(url + "/entries", headers=H, json={"expected_head_id": initial["ledger"]["head"]["head_id"],
            "operation": "create", "actor": "Owner", "observation": observation(before)}).json()
        request = {"expected_head_id": made["ledger"]["head"]["head_id"], "trigger_entry_id": made["ledger"]["entries"][0]["entry_id"],
            "from_partition_id": group.partition_id, "after_anchor": after.model_dump(mode="json"),
            "effective_at_utc": "2026-02-01T00:00:00Z", "label": "After", "rationale": "Explicit declaration", "actor": "Owner"}
        preview = client.post(url + "/transitions/preview", headers=H, json=request)
        assert preview.status_code == 200, preview.text
        body = {"preview": preview.json(), "preserve_historical_results_acknowledged": False}
        assert client.post(url + "/transitions", headers=H, json=body).status_code == 422
        body["preserve_historical_results_acknowledged"] = True
        stale = client.post(url + "/entries", headers=H, json={"expected_head_id": made["ledger"]["head"]["head_id"],
            "operation": "create", "actor": "Owner", "observation": observation(before)})
        assert stale.status_code == 201
        assert client.post(url + "/transitions", headers=H, json=body).status_code == 409
        assert len(HistoryStore(tmp_path).partitions()) == 1
        request["expected_head_id"] = stale.json()["ledger"]["head"]["head_id"]
        fresh = client.post(url + "/transitions/preview", headers=H, json=request)
        accepted = client.post(url + "/transitions", headers=H, json={"preview": fresh.json(), "preserve_historical_results_acknowledged": True})
        assert accepted.status_code == 201, accepted.text
        assert accepted.json()["ledger"]["entries"][-1]["preserve_historical_results_acknowledged"] is True


@pytest.mark.parametrize("change", [
    {"occurred": {"precision": "instant", "instant_utc": "2026-01-01T12:00:00"}},
    {"occurred": {"precision": "instant", "instant_utc": "9999-12-31T23:59:59-23:59"}},
    {"odometer": {"basis": "unknown", "value": 1, "unit": "mi"}},
    {"odometer": {"basis": "estimated", "value": -1, "unit": "km"}},
    {"odometer": {"basis": "measured", "value": True, "unit": "km"}},
])
def test_invalid_report_fields_are_validation_errors_not_mutations(tmp_path, change):
    group, before, _ = setup_vehicle(tmp_path)
    url = PREFIX + "/vehicles/" + group.configuration.vehicle_ref
    with TestClient(app_at(tmp_path)) as client:
        original = client.get(url, headers=H).json()
        response = client.post(url + "/entries", headers=H, json={"expected_head_id": original["ledger"]["head"]["head_id"],
            "operation": "create", "actor": "Owner", "observation": {**observation(before), **change}})
        assert response.status_code == 422, response.text
        assert client.get(url, headers=H).json() == original


def test_changed_raw_link_cannot_append_but_saved_link_is_disclosed(tmp_path):
    group, before, _ = setup_vehicle(tmp_path)
    url = PREFIX + "/vehicles/" + group.configuration.vehicle_ref
    path = tmp_path / (before.scope.session_id + ".jsonl")
    with TestClient(app_at(tmp_path)) as client:
        head = client.get(url, headers=H).json()["ledger"]["head"]["head_id"]
        body = {"expected_head_id": head, "operation": "create", "actor": "Owner", "observation": observation(before)}
        saved = client.post(url + "/entries", headers=H, json=body).json()
        path.write_bytes(path.read_bytes() + b"\n")
        body["expected_head_id"] = saved["ledger"]["head"]["head_id"]
        assert client.post(url + "/entries", headers=H, json=body).status_code == 422
        reopened = client.get(url, headers=H).json()
        assert reopened["ledger"] == saved["ledger"]
        assert reopened["evidence_availability"][0]["status"] == "changed"


def test_known_vehicle_edit_does_not_require_global_raw_catalogue(tmp_path, monkeypatch):
    from toyotascan.evidence.maintenance_records import MaintenanceMutation
    group, before, _ = setup_vehicle(tmp_path)
    runtime = MaintenanceRuntime(tmp_path)
    vehicle = group.configuration.vehicle_ref
    def unexpected_catalogue():
        raise AssertionError("known-vehicle lookup must not scan unrelated recording evidence")
    monkeypatch.setattr(runtime, "catalogue", unexpected_catalogue)
    initial = runtime.view(vehicle)
    body = MaintenanceMutation(expected_head_id=initial.ledger.head.head_id, operation="create", actor="Owner",
        observation=observation(before))
    made = runtime.mutate(vehicle, body)
    assert made.ledger.head.count == 1
    assert made.evidence_availability[0].status == "verified"
    path = tmp_path / (before.scope.session_id + ".jsonl")
    path.unlink()
    assert runtime.view(vehicle).evidence_availability[0].status == "missing"
    with pytest.raises(FileNotFoundError):
        runtime.mutate(vehicle, body.model_copy(update={"expected_head_id": made.ledger.head.head_id}))
    assert runtime.view(vehicle).ledger == made.ledger


@pytest.fixture(scope="module")
def maintenance_demonstration(tmp_path_factory):
    out = tmp_path_factory.mktemp("maintenance-runtime-demo") / "demo"
    result = demonstrate(out)
    assert result["passed"] and len(result["checks"]) == 16
    return out, result


def test_demo_http_context_preserves_old_result_and_link_bytes(tmp_path, maintenance_demonstration):
    out, result = maintenance_demonstration
    folder = tmp_path / "sessions"
    shutil.copytree(out / "sessions", folder)
    old = result["original_comparison_id"]
    runtime = MaintenanceRuntime(folder)
    expected = runtime.history.read_comparison(old).model_dump(mode="json")
    path = folder / "drive-history" / (old + ".history.json")
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    with TestClient(app_at(folder)) as client:
        assert client.get(PREFIX + "/context", params={"kind": "comparison", "ref_id": old}).status_code == 401
        response = client.get(PREFIX + "/context", headers=H, params={"kind": "comparison", "ref_id": old})
        assert response.status_code == 200, response.text
        assert response.json()["status"] == "review_required"
        assert client.get("/api/v1/drive-history/comparisons/" + old, headers=H).json() == expected
    assert hashlib.sha256(path.read_bytes()).hexdigest() == digest
