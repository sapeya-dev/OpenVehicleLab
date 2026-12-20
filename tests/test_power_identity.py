"""Coordinator power state, identity checks, recording failure, 29-bit routes."""

import pytest

from toyotascan.contracts import ExchangeStatus, MonitorStatusReport, IdentityReport
from toyotascan.policy import RequestPolicy
from toyotascan.recording import RecordingFailed

from .test_scenarios import Capture, run


def test_ignition_off_closes_epoch_and_reopens_when_vehicle_answers(profile):
    cap, summary = run(profile, "ignition_off", 60)
    off = cap.events("vehicle_unresponsive")
    on = cap.events("vehicle_responsive")
    assert len(off) == 1 and len(on) == 1
    assert 25 <= off[0].monotonic_ns / 1e9 < 30          # detected within a few seconds of key-off
    assert 40 <= on[0].monotonic_ns / 1e9 <= 46          # probe every 5 s finds it again
    assert on[0].epoch == off[0].epoch + 1
    closed = [e for e in cap.events("epoch_closed") if "unresponsive" in (e.detail or "")]
    assert closed, "epoch must close while the vehicle is off"
    # No valid value carries a timestamp from inside the off window.
    from toyotascan.contracts import Measurement, Quality
    for m in cap.of(Measurement):
        t = m.timestamps.response_completed_monotonic_ns / 1e9
        if 26 < t < 40:
            assert m.quality is not Quality.VALID
    # The adapter link stayed up: no reconnect cycle.
    assert not cap.events("disconnected")
    assert summary.exchange_status.get("no_data", 0) <= 12  # probing is low-rate


def test_identity_mismatch_disables_enhanced_reads_for_that_ecu(profile):
    cap, summary = run(profile, "unknown_calibration", 30)
    mm = cap.events("identity_mismatch")
    assert len(mm) == 1 and "SIM-HV" in mm[0].detail and "SIMCAL-HV-9999" in mm[0].detail
    assert [e.detail.split(":")[0] for e in cap.events("identity_checked")] == ["SIM-ENGINE"]
    hv = [m for m in cap.records if (getattr(m, "signal_id", None) or "").startswith("hv_battery")]
    assert hv == []                                       # no 22xx reads to the unknown ECU
    assert cap.signal("engine.coolant_temperature")      # generic engine data continues
    ids = cap.of(IdentityReport)
    assert {r.ecu_id for r in ids} == {"SIM-ENGINE", "SIM-HV"}


def test_identity_is_rechecked_after_reconnect(profile):
    cap, _ = run(profile, "disconnect", 60)
    assert len(cap.events("identity_checked")) == 4       # two ECUs x two epochs


def test_readiness_and_mil_from_mode01_pid01(profile):
    from toyotascan.session import SimulationSession
    from toyotascan.simulator import get_scenario

    for name, mil, incomplete in (("stored_dtcs", True, set()),
                                  ("readiness_incomplete", False, {"catalyst", "evaporative_system"})):
        cap = Capture()
        SimulationSession(profile, get_scenario(name)).run(10, cap, scans={2.0: ["obd.monitor_status"]})
        (r,) = cap.of(MonitorStatusReport)
        assert r.mil_on is mil
        assert {m.name for m in r.monitors if m.supported and m.complete is False} == incomplete


def test_recording_failure_stops_the_session_and_says_so(profile):
    from toyotascan.session import SimulationSession
    from toyotascan.simulator import get_scenario

    cap = Capture()
    s = SimulationSession(profile, get_scenario("normal"))
    calls = {"n": 0}

    def full_disk(rec):
        calls["n"] += 1
        if calls["n"] > 50:
            raise RecordingFailed("OSError: [Errno 28] No space left on device")

    s.sinks.extend([full_disk, cap.write])
    s.run(30)
    assert s.recording_error and "No space" in s.recording_error
    assert cap.events("recording_failed")
    stopped = cap.events("session_stopped")
    assert stopped and "recording failed" in stopped[-1].detail
    assert max(e.monotonic_ns for e in cap.events("session_stopped")) < 10e9


def test_writer_disk_full_never_claims_a_clean_footer(profile, tmp_path, monkeypatch):
    from toyotascan.recording import SessionWriter, read_session
    from toyotascan.session import SimulationSession
    from toyotascan.simulator import get_scenario

    path = tmp_path / "full.jsonl"
    sess = SimulationSession(profile, get_scenario("normal"))
    w = SessionWriter(path, sess.header())
    real = w._fh.write
    n = {"i": 0}

    def write(b):
        n["i"] += 1
        if n["i"] > 40:
            raise OSError(28, "No space left on device")
        return real(b)

    monkeypatch.setattr(w._fh, "write", write)
    sess.sinks.append(w.write)
    sess.run(20)
    with pytest.raises(RecordingFailed):
        w.close()
    assert read_session(path).integrity == "unterminated"


def test_29bit_routes_use_priority_and_extended_ids(profile_dict):
    from toyotascan.contracts import VehicleProfile

    d = profile_dict
    d["ecus"][0]["request_id"], d["ecus"][0]["response_id"] = "18DA10F1", "18DAF110"
    p = VehicleProfile.model_validate(d)
    q = p.query("engine.coolant")
    a = RequestPolicy(p).approve(q.id, q.ecu, bytes.fromhex(q.request_payload))
    assert [c.command for c in a.route] == ["ATCP18", "ATSHDA10F1", "ATCRA18DAF110"]


def test_write_requests_found_in_replay_data_are_never_sent(profile, tmp_path):
    """A session file is data: replay re-decodes it and never transmits."""
    from toyotascan.contracts import Exchange
    from toyotascan.recording import ReplaySession, read_session
    from toyotascan.session import run_to_file
    from toyotascan.simulator import get_scenario

    path = tmp_path / "s.jsonl"
    run_to_file(profile, get_scenario("normal"), path, duration_s=5)
    lines = path.read_text().splitlines()
    tampered = tmp_path / "t.jsonl"
    import json
    out = []
    for ln in lines:
        d = json.loads(ln)
        if d.get("record") == "exchange":
            d["request_payload"] = "2E0101FF"  # WriteDataByIdentifier
        out.append(json.dumps(d))
    tampered.write_text("\n".join(out) + "\n")
    rec = read_session(tampered)
    replay = ReplaySession(rec, profile)
    assert not hasattr(replay, "transport")
    got = []
    replay.run([got.append])
    assert any(isinstance(r, Exchange) for r in got)
