"""AR12 authenticated local routes and legacy-byte preservation controls."""
import hashlib

import pytest
from fastapi.testclient import TestClient

from scripts.demo_investigation_case import draft_from, seed_sources
from toyotascan.api.app import create_app
from toyotascan.evidence.investigation_runtime import InvestigationRuntime

from .conftest import SIM_PROFILE
from .test_api import H, TOKEN

PREFIX = "/api/v1/investigations"


@pytest.fixture
def sources(tmp_path):
    cases, recordings, _ = seed_sources(tmp_path)
    runtime = InvestigationRuntime(tmp_path)
    catalogue = runtime.catalogue()
    origin = next(o for o in catalogue.origins if o.legacy_case.case_id == cases[0][0].case_id)
    selection = runtime._selection(origin.artifact).model_dump(mode="json")
    body = dict(origin=selection, expected_maintenance_head_id=catalogue.maintenance_heads[0].head_id,
        actor="Synthetic owner", reason="API control", draft=dict(title="API investigation", question="An invented question",
        evidence=[dict(evidence_id="original", **selection)]))
    return cases, recordings, body


def client_at(folder):
    return TestClient(create_app(SIM_PROFILE, folder, token=TOKEN, allowed_hosts=("testserver",)))


def test_authenticated_create_revision_reopen_and_two_head_conflicts(tmp_path, sources):
    cases, _, body = sources
    original = cases[0][1].read_bytes()
    with client_at(tmp_path) as client:
        for suffix in ("", "/catalogue"):
            assert client.get(PREFIX + suffix).status_code == 401
        assert client.post(PREFIX, json=body).status_code == 401
        made = client.post(PREFIX, headers=H, json=body)
        assert made.status_code == 201, made.text
        first = made.json()
        identity = first["ledger"]["head"]["investigation_id"]
        url = f"{PREFIX}/{identity}"
        draft = dict(body["draft"], question="A later question with unresolved uncertainty")
        change = dict(draft=draft, expected_head_id=first["ledger"]["head"]["head_id"],
            expected_maintenance_head_id=body["expected_maintenance_head_id"], actor="Synthetic mechanic", reason="Review")
        saved = client.post(url + "/revisions", headers=H, json=change)
        assert saved.status_code == 201, saved.text
        assert client.post(url + "/revisions", headers=H, json=change).status_code == 409
        change["expected_head_id"] = saved.json()["ledger"]["head"]["head_id"]
        change["expected_maintenance_head_id"] = "mh-" + "0" * 64
        assert client.post(url + "/revisions", headers=H, json=change).status_code == 409
        earlier = client.get(url + "/revisions/" + first["selected_revision_id"], headers=H)
        assert earlier.status_code == 200
        assert earlier.json()["ledger"]["revisions"][0] == first["ledger"]["revisions"][0]
        assert client.get(url + "/revisions/ir-" + "0" * 64, headers=H).status_code == 404
        assert client.get(PREFIX + "/inv-" + "0" * 32, headers=H).status_code == 404
    with client_at(tmp_path) as client:
        assert client.get(url, headers=H).json() == saved.json()
    assert cases[0][1].read_bytes() == original


def test_missing_origin_preserves_saved_reasoning_and_allows_inconclusive_revision(tmp_path, sources, monkeypatch):
    from toyotascan.evidence.investigation_records import InvestigationCreate, InvestigationUpdate
    cases, _, body = sources
    runtime = InvestigationRuntime(tmp_path)
    first = runtime.create(InvestigationCreate.model_validate(body))
    identity = first.ledger.head.investigation_id
    original = runtime.store.committed_files()
    cases[0][1].unlink()
    def no_catalogue():
        raise AssertionError("known investigation must not require a global raw scan")
    monkeypatch.setattr(runtime, "catalogue", no_catalogue)
    current = runtime.view(identity)
    assert current.ledger == first.ledger
    assert {e.evidence_id for e in current.context.evidence if e.status == "missing"} == {"$origin", "original"}
    data = draft_from(first.ledger.revisions[-1])
    data.update(status="closed", outcome=dict(disposition="inconclusive", summary="Original file is unavailable", evidence_ids=[]))
    later = runtime.update(identity, InvestigationUpdate(draft=data, expected_head_id=current.ledger.head.head_id,
        expected_maintenance_head_id=current.context.current_head.head_id, actor="Owner", reason="Record uncertainty"))
    assert later.ledger.head.count == 2
    assert all(runtime.store.committed_files()[n] == b for n, b in original.items() if ".head." not in n)


def test_changed_selected_bytes_rejected_without_partial_investigation(tmp_path, sources):
    cases, _, body = sources
    path = cases[0][1]
    path.write_bytes(path.read_bytes() + b"\n")
    assert hashlib.sha256(path.read_bytes()).hexdigest() != body["origin"]["expected_sha256"]
    with client_at(tmp_path) as client:
        result = client.post(PREFIX, headers=H, json=body)
        assert result.status_code == 422, result.text
    assert not (tmp_path / "investigations").exists()
