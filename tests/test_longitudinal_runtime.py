"""AR10 end-to-end source binding, authenticated persistence and recovery controls."""
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
import shutil
import threading

import pytest
from fastapi.testclient import TestClient

from scripts.demo_drive_history import demonstrate, write_drive
from toyotascan.api.app import create_app
from toyotascan.evidence.longitudinal import accept_baseline
from toyotascan.evidence.longitudinal_records import AcceptedBaseline, HistoryPartition, HistorySelection
from toyotascan.evidence.longitudinal_store import HistoryStore, inspect_source, make_history_window, source_candidates, utc_ns
from toyotascan.recording.backup import create_backup, restore_backup

from .conftest import SIM_PROFILE
from .test_api import H, TOKEN

PREFIX = "/api/v1/drive-history"


@pytest.fixture(scope="module")
def demonstration(tmp_path_factory):
    out = tmp_path_factory.mktemp("history-demo") / "evidence"
    result = demonstrate(out)
    assert result["passed"] and len(result["checks"]) == 16
    return out, result


def installed(tmp_path, demonstration):
    out, result = demonstration
    folder = tmp_path / "sessions"
    shutil.copytree(out / "sessions", folder)
    return folder, result, HistoryStore(folder)


def app_at(folder):
    return create_app(SIM_PROFILE, folder, token=TOKEN, allowed_hosts=("testserver",))


def selection(window):
    return {"scope": window.report.scope.model_dump(mode="json"), "expected_sha256": window.report.source.sha256}


def test_history_api_requires_authentication_and_reopens_exact_evidence(tmp_path, demonstration):
    folder, result, store = installed(tmp_path, demonstration)
    originals = {p: p.read_bytes() for p in folder.glob("*.jsonl")}
    with TestClient(app_at(folder)) as client:
        for url in (PREFIX, PREFIX + "/catalogue", PREFIX + "/baselines/" + result["baseline_id"],
                    PREFIX + "/comparisons/" + result["comparison_id"]):
            assert client.get(url).status_code == 401
            assert client.get(url, headers=H).status_code == 200
        catalogue = client.get(PREFIX + "/catalogue", headers=H).json()
        assert len(catalogue["candidates"]) == 8 and not catalogue["excluded"]
        assert all(c["assigned_partition_id"] for c in catalogue["candidates"] if "other-vehicle" not in c["source"]["session_id"])
        saved = client.get(PREFIX + "/comparisons/" + result["comparison_id"], headers=H).json()
        assert saved == store.read_comparison(result["comparison_id"]).model_dump(mode="json")
        assert len(client.get(PREFIX, headers=H).json()["baselines"]) == 1
    with TestClient(app_at(folder)) as client:
        assert client.get(PREFIX + "/comparisons/" + result["comparison_id"], headers=H).json() == saved
    assert all(path.read_bytes() == data for path, data in originals.items())


def test_api_explicit_acceptance_and_source_hash_partition_guards(tmp_path, demonstration):
    folder, result, store = installed(tmp_path, demonstration)
    baseline = store.read_baseline(result["baseline_id"])
    refs = [selection(w) for w in baseline.references]
    request = {"partition_id": baseline.partition.partition_id, "references": refs, "title": "Reviewed again",
               "accepted_by": "Mechanic", "rationale": "Same observed reference", "observed_reference_acknowledged": True}
    with TestClient(app_at(folder)) as client:
        assert client.post(PREFIX + "/baselines", json=request).status_code == 401
        for change in ({"observed_reference_acknowledged": False}, {"accepted_by": "   "}, {"references": refs[:2]},
                       {"references": [refs[0], refs[0], refs[2]]}, {"unexpected": True}):
            assert client.post(PREFIX + "/baselines", json={**request, **change}, headers=H).status_code == 422
        changed = [{**refs[0], "expected_sha256": "f" * 64}, *refs[1:]]
        assert client.post(PREFIX + "/baselines", json={**request, "references": changed}, headers=H).status_code == 422
        accepted = client.post(PREFIX + "/baselines", json=request, headers=H)
        assert accepted.status_code == 201, accepted.text
        assert accepted.json()["accepted_by"] == "Mechanic"
        assert accepted.json()["reference_statement"].startswith("Observed reference only")
        run = store.read_comparison(result["comparison_id"])
        compare = {"partition_id": baseline.partition.partition_id, "targets": [selection(t.window) for t in run.targets],
                   "title": "Saved via API", "created_by": "Owner", "unchanged_configuration_acknowledged": True}
        url = PREFIX + "/baselines/" + baseline.baseline_id + "/comparisons"
        assert client.post(url, json=compare).status_code == 401
        bad_partition = next(p for p in store.partitions() if p != baseline.partition)
        for change in ({"partition_id": bad_partition.partition_id}, {"targets": [refs[0]]},
                       {"unchanged_configuration_acknowledged": False}):
            assert client.post(url, json={**compare, **change}, headers=H).status_code == 422
        created = client.post(url, json=compare, headers=H)
        assert created.status_code == 201, created.text
        assert created.json()["targets"] == run.model_dump(mode="json")["targets"]


def test_partition_declaration_does_not_assign_and_current_sources_are_excluded(tmp_path):
    path, selected = write_drive(tmp_path, "new-source", 0, ((5, 5, 10), (5, 25, 30)))
    body = {"anchor": selected.model_dump(mode="json"), "label": "Unchanged", "declared_by": "Owner", "rationale": "Test declaration"}
    with TestClient(app_at(tmp_path)) as client:
        assert client.post(PREFIX + "/partitions", json=body).status_code == 401
        made = client.post(PREFIX + "/partitions", json=body, headers=H)
        assert made.status_code == 201, made.text
        assert HistoryStore(tmp_path).assignment(inspect_source(path).acquisition_fingerprint) is None
        live = client.post("/api/v1/sessions", headers=H,
                           json={"mode": "simulation", "scenario": "normal", "speed": 1, "record": True}).json()
        live_anchor = {**body, "anchor": {**body["anchor"], "scope": {**body["anchor"]["scope"], "session_id": live["id"]}}}
        assert client.post(PREFIX + "/partitions", json=live_anchor, headers=H).status_code == 409
        catalogue = client.get(PREFIX + "/catalogue", headers=H).json()
        assert len(catalogue["candidates"]) == 1
        assert any("still running" in reason for reason in catalogue["excluded"].values())
        missing = {**body, "anchor": {**body["anchor"], "scope": {**body["anchor"]["scope"], "session_id": "absent"}}}
        assert client.post(PREFIX + "/partitions", json=missing, headers=H).status_code == 404


def test_catalogue_preserves_good_candidates_and_discloses_bad_sources(tmp_path):
    write_drive(tmp_path, "good", 0, ((5, 5, 10), (5, 25, 30)))
    (tmp_path / "corrupt.jsonl").write_text("not a recording\n")
    path, _ = write_drive(tmp_path, "incomplete", 1, ((5, 5, 10), (5, 25, 30)))
    path.write_bytes(b"\n".join(path.read_bytes().splitlines()[:-1]) + b"\n")
    with TestClient(app_at(tmp_path)) as client:
        response = client.get(PREFIX + "/catalogue", headers=H)
        assert response.status_code == 200, response.text
        assert [c["source"]["session_id"] for c in response.json()["candidates"]] == ["good"]
        assert set(response.json()["excluded"]) == {"corrupt.jsonl", "incomplete.jsonl"}


def test_history_rejects_the_source_of_an_active_replay(tmp_path):
    _, selected = write_drive(tmp_path, "replay-source", 0, ((5, 5, 10), (5, 25, 30)))
    with TestClient(app_at(tmp_path)) as client:
        replay = client.post("/api/v1/sessions", headers=H,
                             json={"mode": "replay", "source_session": "replay-source", "speed": 0.1})
        assert replay.status_code == 201, replay.text
        body = {"anchor": selected.model_dump(mode="json"), "label": "Replay control", "declared_by": "Test", "rationale": "Test"}
        denied = client.post(PREFIX + "/partitions", json=body, headers=H)
        assert denied.status_code == 409 and "being replayed" in denied.text
        catalogue = client.get(PREFIX + "/catalogue", headers=H).json()
        assert not catalogue["candidates"] and any("being replayed" in reason for reason in catalogue["excluded"].values())


def test_source_scope_hash_and_nanosecond_origins(tmp_path, demonstration):
    folder, result, store = installed(tmp_path, demonstration)
    baseline = store.read_baseline(result["baseline_id"])
    w = baseline.references[0]
    p = folder / f"{w.report.source.session_id}.jsonl"
    picked = HistorySelection(**selection(w))
    assert make_history_window(p, picked, baseline.partition) == w
    p.write_bytes(p.read_bytes() + b"\n")
    with pytest.raises(ValueError, match="changed"):
        make_history_window(p, picked, baseline.partition)
    assert utc_ns("2026-01-01T00:00:00.000000001Z") - utc_ns("2026-01-01T00:00:00Z") == 1
    assert utc_ns("2026-01-01T00:00:00.123456789Z") == utc_ns("2025-12-31T14:00:00.123456789-10:00")
    for bad in ("2026-01-01T00:00:00", "2026-01-01T00:00:00.1234567891Z"):
        with pytest.raises(ValueError):
            utc_ns(bad)


def test_store_rejects_payload_tampering_resealed_results_and_missing_assignments(tmp_path, demonstration):
    folder, result, store = installed(tmp_path, demonstration)
    baseline = store.read_baseline(result["baseline_id"])
    path = store.directory / f"{baseline.baseline_id}.history.json"
    original = path.read_bytes()
    content = json.loads(original); content["blocks"][8]["center_mv"] += 1
    path.write_text(json.dumps(content))
    with pytest.raises(ValueError, match="payload"):
        store.read_baseline(baseline.baseline_id)
    content["baseline_id"] = ""
    forged = AcceptedBaseline.model_validate(content)
    forged_path = store.directory / f"{forged.baseline_id}.history.json"
    forged_path.write_text(forged.model_dump_json())
    with pytest.raises(ValueError):
        store.read_baseline(forged.baseline_id)
    path.write_bytes(original)
    assignment = store.directory / f"ha-{baseline.references[0].acquisition_fingerprint}.history.json"
    assignment.unlink()
    with pytest.raises(ValueError, match="missing.*assignment"):
        store.read_baseline(baseline.baseline_id)


def test_racing_partition_assignments_have_one_winner(tmp_path, demonstration):
    out, result = demonstration
    source = HistoryStore(out / "sessions").read_baseline(result["baseline_id"])
    for p in (out / "sessions").glob("*.jsonl"):
        shutil.copyfile(p, tmp_path / p.name)
    store = HistoryStore(tmp_path)
    proposals = []
    for name in ("group-a", "group-b"):
        partition = HistoryPartition(configuration=source.partition.configuration, label=name, declared_by="Test",
                                     rationale="Race control", created_utc=source.accepted_utc)
        store.save_partition(partition)
        refs = tuple(make_history_window(tmp_path / f"{w.report.source.session_id}.jsonl", HistorySelection(**selection(w)), partition)
                     for w in source.references)
        proposals.append(accept_baseline(partition, refs, title=name, accepted_by="Test", rationale="Race", accepted_utc=source.accepted_utc))
    barrier = threading.Barrier(2)

    def save(baseline):
        barrier.wait(timeout=5)
        try:
            store.save_baseline(baseline)
            return baseline
        except ValueError:
            return None
    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(save, proposals))
    winner, = [r for r in outcomes if r is not None]
    assert len(store.index().baselines) == 1
    assert all(store.assignment(w.acquisition_fingerprint) == winner.partition.partition_id for w in winner.references)


def test_backup_reopens_exact_results_and_refuses_conflicting_destinations(tmp_path, demonstration):
    folder, result, store = installed(tmp_path, demonstration)
    archive = tmp_path / "backup.tar.gz"
    create_backup(folder, archive)
    target = tmp_path / "restored"; restore_backup(archive, target)
    assert HistoryStore(target).read_comparison(result["comparison_id"]) == store.read_comparison(result["comparison_id"])
    conflict = target / "drive-history" / f"{result['baseline_id']}.history.json"
    conflict.write_text("conflict")
    before = {p: p.read_bytes() for p in target.rglob("*") if p.is_file()}
    with pytest.raises(ValueError, match="existing destination differs"):
        restore_backup(archive, target)
    assert all(p.read_bytes() == data for p, data in before.items())


def test_symlinked_sources_and_history_are_rejected(tmp_path, demonstration):
    out, result = demonstration
    p = next((out / "sessions").glob("*.jsonl"))
    linked = tmp_path / "source.jsonl"; linked.symlink_to(p)
    with pytest.raises(ValueError, match="symlink"):
        inspect_source(linked)
    (tmp_path / "drive-history").symlink_to(out / "sessions" / "drive-history", target_is_directory=True)
    with pytest.raises(ValueError, match="symlink"):
        HistoryStore(tmp_path).read_baseline(result["baseline_id"])
