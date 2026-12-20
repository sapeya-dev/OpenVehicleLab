"""B09: local API, security checks and live stream."""

import asyncio
import time

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from toyotascan.api.app import create_app
from toyotascan.api.live import Client, bucketize

from .conftest import SIM_PROFILE

TOKEN = "test-token"
H = {"X-ToyotaScan-Token": TOKEN}


@pytest.fixture
def client(tmp_path):
    app = create_app(SIM_PROFILE, tmp_path, token=TOKEN, allowed_hosts=("testserver",))
    with TestClient(app) as c:
        yield c


def wait_for(fn, timeout=5.0):
    end = time.time() + timeout
    while time.time() < end:
        v = fn()
        if v:
            return v
        time.sleep(0.05)
    raise AssertionError("condition not met in time")


def test_token_is_required(client):
    assert client.get("/api/v1/status").status_code == 401
    assert client.get("/api/v1/status", headers={"X-ToyotaScan-Token": "wrong"}).status_code == 401
    assert client.get("/api/v1/status", headers={"Authorization": f"Bearer {TOKEN}"}).status_code == 200


def test_foreign_host_and_origin_are_refused(client):
    assert client.get("/api/v1/status", headers={**H, "Host": "evil.example"}).status_code == 403
    assert client.get("/api/v1/status", headers={**H, "Origin": "http://evil.example"}).status_code == 403


def test_websocket_requires_token(client):
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect("/api/v1/stream") as ws:
            ws.receive_json()


def test_catalog_and_capabilities(client):
    sigs = client.get("/api/v1/signals", headers=H).json()["signals"]
    ids = {s["id"] for s in sigs}
    assert {f"hv_battery.block_voltage.{n:02d}" for n in range(1, 18)} <= ids
    assert all(s["evidence"] == "synthetic" for s in sigs)
    caps = client.get("/api/v1/capabilities", headers=H).json()
    assert caps["live_vehicle_acquisition"] is False and caps["write_operations"] == []
    assert {"obd.dtc_stored", "obd.supported_pids_01_20"} <= {s["query_id"] for s in caps["scans"]}


def test_there_is_no_raw_request_route(client):
    for path in ("/api/v1/raw", "/api/v1/requests", "/api/v1/adapter"):
        assert client.post(path, json={"payload": "04"}, headers=H).status_code in (404, 405)
    r = client.post("/api/v1/scans", json={"queries": ["engine.coolant"]}, headers=H)
    assert r.status_code in (409, 422)


def test_simulation_lifecycle_scan_stream_and_samples(client):
    r = client.post("/api/v1/sessions", json={"scenario": "stored_dtcs", "speed": 25, "framing": "elm"}, headers=H)
    assert r.status_code == 201
    sid = r.json()["id"]
    assert client.post("/api/v1/sessions", json={"scenario": "normal"}, headers=H).status_code == 409

    with client.websocket_connect(f"/api/v1/stream?token={TOKEN}") as ws:
        assert ws.receive_json()["type"] == "hello"
        ws.send_json({"type": "subscribe", "signals": ["engine.coolant_temperature"]})
        wait_for(lambda: client.get("/api/v1/status", headers=H).json()["session"]["connected"])
        jobs = client.post("/api/v1/scans", json={"preset": "dtc"}, headers=H).json()["jobs"]
        assert len(jobs) == 3
        signals, dtcs, seqs = set(), {}, []
        end = time.time() + 3
        while time.time() < end and len(dtcs) < 6:
            msg = ws.receive_json()
            if msg["type"] != "batch":
                continue
            seqs.append(msg["seq"])
            for rec in msg["records"]:
                if rec["record"] == "m":
                    signals.add(rec["signal_id"])
                elif rec["record"] == "dtc_report":
                    dtcs[(rec["ecu_id"], rec["service"])] = rec["codes"]
        assert signals == {"engine.coolant_temperature"}  # filtered to the subscription
        assert dtcs[("SIM-ENGINE", "stored")] == ["P0128"] and dtcs[("SIM-HV", "permanent")] == ["P0A80"]
        assert seqs == sorted(seqs)
    job_state = client.get(f"/api/v1/scans/{jobs[0]['id']}", headers=H).json()["state"]
    assert job_state.startswith("completed")

    st = client.post(f"/api/v1/sessions/{sid}/stop", headers=H).json()
    assert st["state"] == "stopped"
    s = client.get(f"/api/v1/sessions/{sid}/samples", params={"signal": "hv_battery.block_voltage.01",
                                                              "max_points": 10}, headers=H).json()
    assert 1 <= len(s["buckets"]) <= 10 and sum(b["count"] for b in s["buckets"]) > 0
    recorded = client.get("/api/v1/sessions", headers=H).json()["recorded"]
    assert [r["id"] for r in recorded] == [sid]


def test_replay_session_and_file_samples(client):
    sid = client.post("/api/v1/sessions", json={"scenario": "missing_block_15", "speed": 50, "duration_s": 10},
                      headers=H).json()["id"]
    wait_for(lambda: client.get("/api/v1/status", headers=H).json()["session"]["state"] == "finished")
    r = client.post("/api/v1/sessions", json={"mode": "replay", "source_session": sid, "speed": 100}, headers=H)
    assert r.status_code == 201
    wait_for(lambda: client.get("/api/v1/status", headers=H).json()["session"]["state"] == "finished")
    s = client.get(f"/api/v1/sessions/{sid}/samples", params={"signal": "hv_battery.block_voltage.15"},
                   headers=H).json()
    assert sum(b["count"] for b in s["buckets"]) == 0 and sum(b["invalid"] for b in s["buckets"]) > 0
    assert client.post("/api/v1/scans", json={"preset": "dtc"}, headers=H).status_code == 409


def test_unknown_or_unsafe_session_ids_are_404(client):
    for sid in ("nope", "..%2F..%2Fetc%2Fpasswd"):
        r = client.get(f"/api/v1/sessions/{sid}/samples", params={"signal": "engine.coolant_temperature"}, headers=H)
        assert r.status_code == 404


def test_slow_client_loses_oldest_batches_and_is_told():
    async def go():
        c = Client("c")
        for i in range(c.queue.maxsize + 5):
            c.offer({"type": "batch", "seq": i, "records": []})
        return [c.next_message_nowait() for _ in range(c.queue.qsize())]

    msgs = asyncio.run(go())
    assert msgs[0]["seq"] == 5 and msgs[0]["dropped_batches"] == 5
    assert "dropped_batches" not in msgs[1]


def test_bucketize_keeps_gaps_explicit():
    pts = [(0, 1.0, "valid"), (5, 3.0, "valid"), (25, None, "missing"), (35, 2.0, "valid")]
    b = bucketize(pts, 0, 40, 4)
    assert [x["count"] for x in b] == [2, 0, 0, 1]
    assert (b[0]["min"], b[0]["max"], b[0]["last"]) == (1.0, 3.0, 3.0)
    assert (b[1]["min"], b[2]["invalid"]) == (None, 1)


def test_serve_refuses_non_loopback():
    from toyotascan.api.app import serve

    with pytest.raises(SystemExit):
        serve(SIM_PROFILE, "sessions", host="0.0.0.0")


def test_b16_endpoints_bookmarks_export_report_compare(client):
    ids = []
    for sc in ("normal", "block_deviation"):
        sid = client.post("/api/v1/sessions", json={"scenario": sc, "speed": 100, "duration_s": 20},
                          headers=H).json()["id"]
        wait_for(lambda: client.get("/api/v1/status", headers=H).json()["session"]["state"] == "finished")
        ids.append(sid)
    a, b = ids
    live = client.get("/api/v1/live", headers=H).json()
    assert live["session_id"] == b and "engine.coolant_temperature" in live["latest"]
    bm = client.post(f"/api/v1/sessions/{a}/bookmarks", json={"t_ns": 1_000_000_000, "label": "start"}, headers=H)
    assert bm.status_code == 201
    assert client.get(f"/api/v1/sessions/{a}/bookmarks", headers=H).json()["bookmarks"][0]["label"] == "start"
    assert client.post("/api/v1/sessions/nope/bookmarks", json={"t_ns": 1, "label": "x"}, headers=H).status_code == 404
    summary = client.get(f"/api/v1/sessions/{b}/summary", headers=H).json()
    assert summary["source_mode"] == "simulation"
    r = client.get(f"/api/v1/sessions/{a}/report", params={"compare_to": b}, headers=H)
    assert r.status_code == 200 and "SIMULATION" in r.text and "start" in r.text
    assert "default-src 'none'" in r.headers["content-security-policy"]
    csv_ = client.get(f"/api/v1/sessions/{a}/export", params={"format": "csv"}, headers=H)
    assert csv_.status_code == 200 and csv_.text.startswith("t_s,")
    sess = client.get(f"/api/v1/sessions/{a}/export", params={"format": "session"}, headers=H)
    assert sess.status_code == 200 and b'"redacted":true' in sess.content
    cmp = client.get("/api/v1/compare", params={"a": a, "b": b, "abs_current_below": 10}, headers=H).json()
    assert cmp["a"] == a and cmp["rows"]
    bid = bm.json()["id"]
    assert client.delete(f"/api/v1/sessions/{a}/bookmarks/{bid}", headers=H).status_code == 204


def test_ui_is_served_with_token_and_csp(client):
    r = client.get("/")
    assert r.status_code in (200, 503)
    if r.status_code == 200:
        assert f'<meta name="toyotascan-token" content="{TOKEN}">' in r.text
        csp = r.headers["content-security-policy"]
        assert "script-src 'self'" in csp and "frame-ancestors 'none'" in csp
        asset = next(part.split('"')[0] for part in r.text.split('src="./')[1:])
        a = client.get("/" + asset)
        assert a.status_code == 200 and a.headers["content-type"].startswith("text/javascript")
        assert "immutable" in a.headers["cache-control"]  # hashed names never change
        assert a.headers.get("content-encoding") == "gzip"  # test client sends Accept-Encoding: gzip
    assert client.get("/", headers={"Host": "evil.example"}).status_code == 403
    assert client.get("/assets/..%2F..%2Fapi%2Fapp.py").status_code == 404
    assert client.get("/assets/index.html").status_code == 404


def test_ui_page_without_build_explains_itself(tmp_path):
    from fastapi import FastAPI
    from toyotascan.api.app import _mount_ui

    app = FastAPI()
    _mount_ui(app, "t", web_dir=tmp_path)
    with TestClient(app) as c:
        r = c.get("/")
    assert r.status_code == 503 and "npm --prefix apps/web run build" in r.text


def test_rules_endpoint(client):
    rs = client.get("/api/v1/rules", headers=H).json()
    assert rs["rule_set_id"] == "demonstration" and rs["hash"].startswith("sha256:")
    assert all(r["basis"] in ("illustrative", "vehicle_reported") for r in rs["rules"])
