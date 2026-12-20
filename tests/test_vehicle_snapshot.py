"""Invented stationary bytes only. Never read the operator's files."""
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json

from fastapi.testclient import TestClient
import pytest

from toyotascan.api.app import create_app
from toyotascan.evidence.vehicle_snapshot import read_snapshot
from .conftest import SIM_PROFILE
from .test_api import H, TOKEN


def synthetic(*, omit=False, speed=0, rpm=800, bitmap="081A0000", gap=False, split=False):
    def frame(payload):
        return f"7E8{payload}" + ("" if omit else f"\r7EA{payload}")

    exchanges = [
        ("ATI", "ELM327 v2.1"), ("AT@1", "OBDII to RS232 Interpreter"), ("ATRV", "13.9V"),
        ("ATDPN", "6"), *((cmd, "OK") for cmd in "ATE0 ATL0 ATS0 ATH1 ATCAF1 ATSH7DF ATCRA".split()),
        ("0100", frame("064100" + bitmap)), ("ATDPN", "6"), ("ATDP", "ISO 15765-4 (CAN 11/500)"),
        ("010D", frame(f"03410D{speed:02X}")), ("010C", frame(f"04410C{rpm * 4:04X}")),
        ("0105", "7E803410541\r7EA03410542" if not omit else "7E803410541"),
        ("010F", frame("03410F32")),
    ]
    lines = []

    def log(kind, payload):
        i = len(lines)
        time = datetime(2020, 1, 1, tzinfo=timezone.utc) + timedelta(milliseconds=100*i)
        lines.append(json.dumps(dict(time=time.isoformat(timespec="milliseconds"),
            monotonic_ns=100000000*i + (900000000 if gap and i == 3 else 0),
            kind=kind, hex=payload.hex(), sha256=sha256(payload).hexdigest())))

    for cmd, reply in exchanges:
        log("tx", (cmd + "\r").encode())
        log("rx", (reply + "\r\r" + ("" if split else ">")).encode())
        if split:
            log("rx", b">")
    return ("\n".join(lines) + "\n").encode()


def test_distinct_values_and_chunked_prompt(tmp_path):
    path = tmp_path / "raw.jsonl"
    path.write_bytes(data := synthetic(split=True))
    result = read_snapshot(path, sha256(data).hexdigest(), tmp_path / "sessions")
    assert not result.live and result.source == "recorded_vehicle"
    assert result.readings[2].by_responder == {"7EA": 26, "7E8": 25}
    assert result.readings[1].by_responder["7E8"] == 800
    assert result.supported_pids["7EA"] == ("05", "0C", "0D", "0F")
    assert path.read_bytes() == data


@pytest.mark.parametrize("data", [
    synthetic(omit=True), synthetic(speed=1), synthetic(rpm=8001), synthetic(bitmap="00000000"),
    synthetic(gap=True), synthetic()[:-14], synthetic() + synthetic(),
    synthetic().replace(b'"kind":', b'"kind":"rx","kind":', 1),
    synthetic().replace(b'"sha256": "', b'"sha256": "0', 1),
    synthetic().replace(b'"kind": "tx"', b'"kind": "rx"', 1),
    synthetic().replace(b"+00:00", b"-08:00", 1), b"x" * 65537,
])
def test_invalid_even_if_pinned(tmp_path, data):
    path = tmp_path / "raw.jsonl"
    path.write_bytes(data)
    with pytest.raises(ValueError):
        read_snapshot(path, sha256(data).hexdigest(), tmp_path / "sessions")


def test_isolated_source(tmp_path):
    directory = tmp_path / "sessions"
    directory.mkdir()
    original = directory / "capture.jsonl"
    original.write_bytes(data := synthetic())
    alias = tmp_path / "raw.jsonl"
    alias.symlink_to(original)
    hard = tmp_path / "hard"
    hard.hardlink_to(original)
    for path in (original, alias, hard):
        with pytest.raises(ValueError):
            read_snapshot(path, sha256(data).hexdigest(), directory)


def test_opt_in_api(monkeypatch, tmp_path):
    path, url = tmp_path / "raw.jsonl", "/api/v1/vehicle-readings"
    path.write_bytes(data := synthetic())
    key, digest = "TOYOTASCAN_VEHICLE_CAPTURE", "TOYOTASCAN_VEHICLE_SHA256"
    monkeypatch.delenv(key, raising=False)
    monkeypatch.delenv(digest, raising=False)

    def client():
        return TestClient(create_app(SIM_PROFILE, tmp_path / "sessions", token=TOKEN, allowed_hosts=("testserver",)))

    with client() as c:
        assert c.get(url, headers=H).status_code == 404
    monkeypatch.setenv(key, str(path))
    monkeypatch.setenv(digest, sha256(data).hexdigest())
    with client() as c:
        assert c.get(url).status_code == 401
        assert c.get(url + "?path=ignored", headers=H).status_code == 400
        assert c.post(url, headers=H).status_code == 405
        cap = c.get("/api/v1/capabilities", headers=H).json()
        assert cap["recorded_vehicle"] and not cap["live_vehicle_acquisition"]
        res = c.get(url, headers=H)
        assert res.status_code == 200 and res.headers["cache-control"] == "no-store"
        assert res.json()["raw_sha256"] == sha256(data).hexdigest()
        assert not list((tmp_path / "sessions").glob("*.jsonl*"))
        path.write_bytes(synthetic(rpm=801))
        for _ in range(2):
            bad = c.get(url, headers=H)
            assert bad.status_code == 409 and str(path) not in bad.text and "readings" not in bad.text
            path.unlink(missing_ok=True)
