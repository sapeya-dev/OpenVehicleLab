"""B08: replay."""

import subprocess
import sys

import pytest

from toyotascan.contracts import BatterySweep, DtcReport, Measurement, SessionEvent, SourceMode
from toyotascan.recording import ProfileMismatch, ReplaySession, read_session
from toyotascan.session import run_to_file
from toyotascan.simulator import get_scenario

DERIVED = (Measurement, BatterySweep, DtcReport)


@pytest.fixture
def recording(profile, tmp_path):
    path = tmp_path / "r.jsonl.gz"
    run_to_file(profile, get_scenario("disconnect"), path, duration_s=35, framing="elm",
                scans={5.0: ["obd.dtc_stored"]})
    return read_session(path)


def test_replay_reproduces_derived_records_and_events(profile, recording):
    out = []
    ReplaySession(recording, profile).run([out.append])
    replayed = [r for r in out if isinstance(r, DERIVED)]
    original = [r for r in recording.records if isinstance(r, DERIVED)]
    assert len(replayed) == len(original)
    for a, b in zip(replayed, original):
        assert a.provenance.source_mode is SourceMode.REPLAY
        assert a.provenance.origin_mode is SourceMode.SIMULATION
        assert a.model_copy(update={"provenance": b.provenance}) == b
    assert [e for e in out if isinstance(e, SessionEvent)] == recording.of_type(SessionEvent)


def test_replay_keeps_epochs_and_gaps(profile, recording):
    out = []
    ReplaySession(recording, profile).run([out.append])
    epochs = {m.provenance.epoch for m in out if isinstance(m, Measurement)}
    assert epochs == {1, 2}
    times = [m.timestamps.request_started_monotonic_ns for m in out if isinstance(m, Measurement)]
    assert not [t for t in times if 20.1e9 < t < 26e9]


def test_replay_is_deterministic(profile, recording):
    a, b = [], []
    ReplaySession(recording, profile).run([a.append])
    ReplaySession(recording, profile).run([b.append])
    assert a == b


def test_replay_refuses_another_profile(profile, profile_dict, recording):
    from toyotascan.contracts import VehicleProfile

    profile_dict["profile_version"] = "9.9.9"
    with pytest.raises(ProfileMismatch):
        ReplaySession(recording, VehicleProfile.model_validate(profile_dict))


def test_replay_cannot_reach_a_transport(profile, recording):
    session = ReplaySession(recording, profile)
    assert not hasattr(session, "transport")
    code = (
        "import sys, toyotascan.recording.replay;"
        "bad=[m for m in sys.modules if m.startswith(('toyotascan.simulator','toyotascan.session',"
        "'toyotascan.diagnostics.elm','toyotascan.diagnostics.transport'))];"
        "print(bad); sys.exit(1 if bad else 0)"
    )
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr


def test_paced_replay_respects_recorded_time(profile, recording):
    from toyotascan.diagnostics.clock import VirtualClock

    clock = VirtualClock()
    seen = []
    ReplaySession(recording, profile).run([lambda r: seen.append(clock.now_ns())], clock=clock)
    assert seen == sorted(seen) and seen[-1] > 30e9
