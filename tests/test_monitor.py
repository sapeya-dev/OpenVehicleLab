"""Invented host-format fixtures. Never open a vehicle or real operator file."""
from datetime import datetime, timedelta, timezone
import gzip
import os

from fastapi.testclient import TestClient
import pytest

from toyotascan.api.app import create_app
from toyotascan.contracts import Exchange, SessionEvent, Timestamps
from toyotascan.evidence import monitor
from toyotascan.recording import AdapterInfo, PrivacyInfo, SessionHeader, SessionWriter, VehicleInfo

from .conftest import SIM_PROFILE
from .test_api import H, TOKEN

ORIGIN = datetime(2020, 1, 1, tzinfo=timezone.utc)


def stamp(ms):
    return (ORIGIN + timedelta(milliseconds=ms)).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def start(path):
    header = SessionHeader(session_id="private", source_mode="host_polling", created_utc=stamp(0),
                           wall_clock_origin_utc=stamp(0), profile_id=monitor.PROFILE,
                           profile_version="0.1.0", profile_hash=monitor.DIGEST, decoder_version="fixture",
                           adapter=AdapterInfo(kind="wican-pro-elm-tcp", identity="private"),
                           vehicle=VehicleInfo(pseudonym="private", synthetic=False),
                           privacy=PrivacyInfo(contains_vin=False))
    w = SessionWriter(path, header)
    w.write(event("connected"))
    return w


def event(kind, epoch=1, ms=0):
    return SessionEvent(kind=kind, epoch=epoch, monotonic_ns=ms * 10**6, wall_utc=stamp(ms), detail="private")


def exchange(ms=100, epoch=1, pid="0D", reply="410D00", **changes):
    q = {"0D": "vehicle.speed", "05": "engine.coolant", "0C": "engine.rpm", "0F": "engine.intake_air"}[pid]
    ex = Exchange(seq=ms, transaction=ms, epoch=epoch, query_id=q, ecu_id="engine", request_payload="01" + pid,
                  status="ok", response_payload=reply, responder_id="7E8", raw_adapter_text="private",
                  timestamps=Timestamps(request_started_monotonic_ns=ms * 10**6,
                                        response_completed_monotonic_ns=ms * 10**6, received_utc=stamp(ms),
                                        quality="host_receive"))
    return ex.model_copy(update=changes)


@pytest.fixture
def reader(tmp_path, monkeypatch):
    monkeypatch.setattr(monitor.time, "time", lambda: ORIGIN.timestamp() + 1)
    return monitor.FileMonitor(tmp_path, tmp_path / "simulation")


@pytest.mark.parametrize("suffix", [".jsonl", ".jsonl.gz"])
def test_writer_refresh_boundary_epoch_and_integrity(tmp_path, reader, suffix, monkeypatch):
    path = tmp_path / ("private" + suffix)
    assert reader.read().state == "waiting"
    w = start(path)
    w.write(exchange())
    w.flush()
    first = reader.read()
    assert first.state == "provisional" and first.traces[0].samples[0].value == 0
    assert "private" not in first.model_dump_json()
    monkeypatch.setattr(monitor.time, "time", lambda: ORIGIN.timestamp() + 2.100)
    assert reader.read().state == "stale"
    w.write(event("epoch_closed", ms=200))
    w.flush()
    assert reader.read().state == "disconnected"
    w.write(event("vehicle_responsive", 2, 300))
    w.write(exchange(400, 2, "0C", "410C0C81"))
    w.write(exchange(500, 2, "05", "41057E"))
    w.write(exchange(600, 2, "0F", "410F59"))
    w.write(exchange(700, 2, responder_id="7EA"))
    w.flush()
    assert [r.samples[-1].value for r in reader.read().traces] == [None, 800.25, 86, 49]
    assert len(reader.read().traces[0].samples) == 1
    w.write(event("epoch_closed", 2, 800))
    w.write(event("session_stopped", 2, 810))
    w.close()
    assert reader.read().state == "sealed"
    data = path.read_bytes()
    if suffix.endswith(".gz"):
        path.write_bytes(data[:-1])
        with pytest.raises(ValueError):
            reader.read()
        path.write_bytes(data + gzip.compress(b""))
    else:
        path.write_bytes(data.replace(b"41057E", b"41057F"))
    with pytest.raises(ValueError):
        reader.read()
    path.write_bytes(data)
    assert reader.read().state == "sealed"


def test_partial_errors_and_interruption(tmp_path, reader):
    path = tmp_path / "a.jsonl"
    w = start(path)
    w.write(exchange())
    w.write(exchange(200, reply="410D01FF"))
    w.write(exchange(300, pid="0C", reply="410CFFFF"))
    w.close(ended_cleanly=False)
    snap = reader.read()
    assert snap.state == "interrupted"
    assert all(t.samples[-1].value is None for t in snap.traces[:2])
    data = path.read_bytes()
    path.write_bytes(data[:data.index(b'410D01')])
    assert reader.read().traces[0].samples[-1].value == 0
    path.write_bytes(data + b"{")
    with pytest.raises(ValueError):
        reader.read()


@pytest.mark.parametrize("change", [
    lambda b: b.replace(b'"synthetic":false', b'"synthetic":true'),
    lambda b: b.replace(b'host_receive', b'synthetic_virtual_clock'),
    lambda b: b.replace(b'00.100Z', b'00.110Z'),
    lambda b: b.replace(monitor.DIGEST.encode(), b"other"),
    lambda b: b.replace(b'"epoch":1', b'"epoch":2'),
    lambda b: b.replace(b'"seq":100', b'"seq":10,"seq":100'),
    lambda b: b + b'null\n', lambda b: b + b.splitlines(keepends=True)[-1],
])
def test_reject_open_corrupt(tmp_path, reader, change):
    path = tmp_path / "a.jsonl"
    w = start(path)
    w.write(exchange())
    w.abandon()
    path.write_bytes(change(path.read_bytes()))
    with pytest.raises(ValueError):
        reader.read()


def test_bounds_and_isolation(tmp_path, reader):
    path = tmp_path / "a.jsonl.gz"
    path.write_bytes(gzip.compress(b"0" * (monitor._LIMIT + 1)))
    with pytest.raises(ValueError):
        reader.read()
    path.write_bytes(b"")
    second = tmp_path / "b.jsonl"
    os.link(path, second)
    with pytest.raises(ValueError):
        reader.read()
    second.unlink()
    second.symlink_to(path)
    with pytest.raises(ValueError):
        reader.read()
    with pytest.raises(ValueError):
        monitor.FileMonitor(tmp_path / "simulation", tmp_path / "simulation").read()


def test_viewer_api(tmp_path, monkeypatch):
    url = "/api/v1/vehicle-monitor"
    folder = tmp_path / "private"
    key = "TOYOTASCAN_MONITOR_DIR"

    def client():
        return TestClient(create_app(SIM_PROFILE, tmp_path / "sessions", token=TOKEN, allowed_hosts=("testserver",)))

    monkeypatch.delenv(key, raising=False)
    with client() as c:
        assert c.get(url, headers=H).status_code == 404
    monkeypatch.setenv(key, str(folder))
    with client() as c:
        assert c.get(url).status_code == 401
        assert c.get(url + "?path=x", headers=H).status_code == 400
        assert c.post(url, headers=H).status_code == 405
        cap = c.get("/api/v1/capabilities", headers=H).json()
        assert cap["vehicle_monitor"] and not cap["live_vehicle_acquisition"]
        assert c.get(url, headers=H).json()["state"] == "waiting" and not folder.exists()
        path = folder / "a.jsonl"
        w = start(path)
        w.write(exchange())
        w.close()
        before = path.read_bytes()
        response = c.get(url, headers=H)
        assert response.json()["state"] == "sealed" and response.headers["cache-control"] == "no-store"
        assert "private" not in response.text and path.read_bytes() == before
        (folder / "z.jsonl").write_bytes(b"invalid\n")
        bad = c.get(url, headers=H)
        assert bad.status_code == 409 and "private" not in bad.text


@pytest.mark.parametrize("other_first", [True, False])
def test_multiple_ecus_and_detail(tmp_path, reader, other_first):
    w = start(tmp_path / "a.jsonl")
    ids = ("7EA", "7E8") if other_first else ("7E8", "7EA")
    for i, ecu in enumerate(ids):
        if i:
            w.write(event("signal_recovered", ms=101))
        w.write(exchange(seq=100 + i, responder_id=ecu, reply="410D01" if ecu == "7E8" else "410D02"))
    w.write(exchange(200, detail="CAN ERROR"))
    w.close()
    assert [s.value for s in reader.read().traces[0].samples] == [1, None]


@pytest.mark.parametrize("fault", ["open", "close", "across", "duplicate", "clock"])
def test_epoch_bounds(tmp_path, reader, fault):
    w = start(tmp_path / "a.jsonl")
    w.write(event("epoch_closed", ms=50))
    w.write(event("connected", 2, 500))
    ex = exchange(100 if fault == "open" else 600, 2)
    if fault == "across":
        ex = ex.model_copy(update={"timestamps": ex.timestamps.model_copy(update={"request_started_monotonic_ns": 0})})
    w.write(ex)
    if fault == "duplicate":
        w.write(ex.model_copy(update={"seq": 601}))
    closing = event("epoch_closed", 2, 501 if fault == "close" else 700)
    if fault == "clock":
        closing = closing.model_copy(update={"wall_utc": stamp(1000)})
    w.write(closing)
    w.close()
    with pytest.raises(ValueError):
        reader.read()
