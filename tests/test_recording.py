import gzip

import pytest
from pydantic import ValidationError

from toyotascan.contracts import BatterySweep, Measurement, SourceMode
from toyotascan.recording import (
    PrivacyInfo,
    SessionWriter,
    VehicleInfo,
    read_session,
    renormalize,
)
from toyotascan.recording.replay import ProfileMismatch
from toyotascan.session import SimulationSession, run_to_file
from toyotascan.simulator import get_scenario


@pytest.fixture
def recorded(profile, tmp_path):
    path = tmp_path / "s.jsonl.gz"
    run_to_file(profile, get_scenario("missing_block_15"), path, duration_s=15)
    return path


def test_round_trip_and_integrity(profile, recorded):
    rec = read_session(recorded)
    assert rec.integrity == "verified" and not rec.notes
    h = rec.header
    assert h.source_mode is SourceMode.SIMULATION and h.profile_hash == profile.profile_hash
    assert h.simulator.scenario == "missing_block_15" and h.simulator.seed == 1
    assert h.privacy.contains_vin is False and h.vehicle.vin is None
    assert rec.footer.records == 1 + len(rec.records)
    assert rec.of_type(BatterySweep) and rec.of_type(Measurement)


def test_identical_sessions_produce_identical_bytes(profile, tmp_path):
    for name in ("a", "b"):
        run_to_file(profile, get_scenario("normal"), tmp_path / f"{name}.jsonl.gz", duration_s=10)
    assert (tmp_path / "a.jsonl.gz").read_bytes() == (tmp_path / "b.jsonl.gz").read_bytes()


def test_existing_session_is_never_overwritten(profile, recorded):
    with pytest.raises(FileExistsError):
        run_to_file(profile, get_scenario("normal"), recorded, duration_s=1)


def test_renormalize_reproduces_recorded_values(profile, recorded):
    rec = read_session(recorded)
    again = renormalize(rec, profile, as_replay=False)
    assert [m for n in again for m in n.measurements] == rec.of_type(Measurement)
    assert [n.sweep for n in again if n.sweep] == rec.of_type(BatterySweep)


def test_replay_marks_source_and_keeps_synthetic_kind(profile, recorded):
    out = renormalize(read_session(recorded), profile)
    ms = [m for n in out for m in n.measurements]
    assert all(m.provenance.source_mode is SourceMode.REPLAY for m in ms)
    assert all(m.provenance.origin_mode is SourceMode.SIMULATION and m.kind.value == "synthetic" for m in ms)


def test_replay_refuses_a_different_profile(profile, profile_dict, recorded):
    from toyotascan.contracts import VehicleProfile

    profile_dict["profile_version"] = "9.9.9"
    with pytest.raises(ProfileMismatch):
        renormalize(read_session(recorded), VehicleProfile.model_validate(profile_dict))


def test_crash_without_footer_is_readable_but_unterminated(profile, tmp_path):
    path = tmp_path / "crash.jsonl"
    s = SimulationSession(profile, get_scenario("normal"))
    w = SessionWriter(path, s.header())
    s.run(5, w)
    w.abandon()
    with open(path, "ab") as fh:
        fh.write(b'{"record":"measurement","signal_id":"engine.co')  # torn final write
    rec = read_session(path)
    assert rec.integrity == "unterminated" and rec.records
    assert any("partial final line" in n for n in rec.notes)


def _lines(path):
    return gzip.decompress(path.read_bytes()).split(b"\n")


def test_tampering_is_detected(recorded, tmp_path):
    lines = _lines(recorded)
    i = next(i for i, l in enumerate(lines) if b'"record":"measurement"' in l and b'"value":' in l)
    lines[i] = lines[i].replace(b'"value":', b'"value":1', 1)  # e.g. 83.0 -> 183.0
    tampered = tmp_path / "t.jsonl"
    tampered.write_bytes(b"\n".join(lines))
    assert read_session(tampered).integrity == "hash_mismatch"


def test_corrupt_record_is_reported_not_fatal(recorded, tmp_path):
    lines = _lines(recorded)
    lines[3] = b'{"record":"measurement","quality":"stale"}'
    bad = tmp_path / "c.jsonl"
    bad.write_bytes(b"\n".join(lines))
    rec = read_session(bad)
    assert rec.integrity == "corrupt" and rec.records
    assert any("line 4" in n for n in rec.notes)


def test_header_privacy_must_match_content(profile):
    h = SimulationSession(profile, get_scenario("normal")).header()
    d = h.model_dump()
    d["vehicle"] = VehicleInfo(pseudonym="car", vin="SYNTHETICVIN00001", synthetic=True).model_dump()
    with pytest.raises(ValidationError, match="contains_vin"):
        type(h).model_validate(d)
    d["privacy"] = PrivacyInfo(contains_vin=True, redacted=True).model_dump()
    with pytest.raises(ValidationError, match="redacted"):
        type(h).model_validate(d)
