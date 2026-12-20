"""Offline AR08 controls with known timing and a real simulated link gap."""
import hashlib
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from toyotascan.api.app import create_app
from toyotascan.contracts import Measurement, Quality, SessionEvent
from toyotascan.evidence.engine import COOLANT, READY, RPM, investigate_engine
from toyotascan.evidence.engine_records import EngineScope
from toyotascan.evidence.timeline import split_segments
from toyotascan.recording import SessionWriter, read_session
from toyotascan.session import SimulationSession, run_to_file
from toyotascan.simulator import get_scenario
from .conftest import SIM_PROFILE
from .test_api import H, TOKEN

S = 10**9


@pytest.fixture
def bench(profile, tmp_path):
    sim = SimulationSession(profile, get_scenario("normal"), session_id="engine")
    records = []
    sim.sinks.append(records.append)
    sim.run(5)
    template = {r.signal_id: r for r in records if isinstance(r, Measurement)}
    event = next(r for r in records if isinstance(r, SessionEvent) and r.kind == "connected")

    def analyze(samples, start=0, end=10, opening=0, **updates):
        path = tmp_path / f"{len(list(tmp_path.iterdir()))}.jsonl"
        with SessionWriter(path, sim.header()) as out:
            out.write(event.model_copy(update={"monotonic_ns": int(opening*S)}))
            for signal, at, value, *ttl in samples:
                m = template[signal]
                t = int(at*S)
                out.write(m.model_copy(update=dict(
                    timestamps=m.timestamps.model_copy(update={
                        "request_started_monotonic_ns": t, "response_completed_monotonic_ns": t}),
                    freshness_deadline_ms=(ttl[0] if ttl else 10000), value=value,
                    quality=Quality.VALID if value is not None else Quality.INVALID,
                    quality_reasons=() if value is not None else ("test",), **updates)))
            out.write(event.model_copy(update={"kind": "epoch_closed", "monotonic_ns": 10*S}))
        scope = EngineScope(session_id="engine", connection_epoch=1, start_ns=int(start*S), end_ns=int(end*S))
        return investigate_engine(path, scope, hashlib.sha256(path.read_bytes()).hexdigest())
    return analyze


def test_weighted_rotation_threshold_and_adaptive_sampling(bench):
    samples = [(READY, 0, 1), (RPM, 0, 100), (COOLANT, 0, 20), (RPM, 2, 1100),
               (COOLANT, 3, 30), (RPM, 8, 99), (READY, 9, 0)]
    a = bench(samples)
    b = bench([*samples, (RPM, 1, 100), (RPM, 1.5, 100), (COOLANT, 1, 20)])
    for r in [a, b]:
        assert (r.rotating_ready_ns, r.stopped_ready_ns, r.not_ready_ns, r.unknown_ns) == (8*S, S, S, 0)
        assert r.mean_rotating_rpm == pytest.approx(850)
        assert r.mean_rotating_c == pytest.approx(26.25)
        assert r.coolant_change.last_ns == 3*S and r.coolant_rotating_ns == 8*S
        assert not r.health_claim_allowed and r.combustion == "unsupported" and r.calculated_load == "unavailable"


def test_no_borrowed_endpoints_or_samples_after_expiry(bench):
    samples = [(RPM, 0, 800), (READY, 0, 1, 5000), (COOLANT, 0, 5), (COOLANT, 2, 10),
               (COOLANT, 4, 20), (READY, 6, 1), (COOLANT, 7, 40)]
    a = bench(samples, 1, 4)
    assert a.coolant_change is None and a.coolant[0].start_ns == S
    assert a.coolant[-1].end_ns == 4*S and a.coolant[-1].value == 10
    b = bench(samples, 1, 10)
    assert b.unknown_ns == S and b.coolant_change.first_ns == 2*S
    assert b.coolant_change.last_ns == 4*S
    c = bench([(RPM, 0, 1000), (READY, 0, 1), (COOLANT, 0, 10),
               (COOLANT, 1, None), (COOLANT, 4, 40)])
    assert c.coolant_change is None and c.coolant_rotating_ns == 7*S


def test_rank_continuity_before_observation_distance_and_keep_earlier_tie(bench):
    for stop in [5, 4]:
        r = bench([(COOLANT, 0, 10), (READY, 0, 1), (RPM, 0.5, 500), (COOLANT, 1, 11),
                   (COOLANT, 3, 12), (RPM, stop+0.5, 0), (RPM, 6, 1000), (COOLANT, 6, 20), (COOLANT, 9, 21)])
        assert (r.coolant_change.first_ns, r.coolant_change.last_ns) == (S, 3*S)


def test_missing_ready_and_invalid_or_stale_rpm(bench):
    r = bench([(RPM, 0, 0), (COOLANT, 0, 40)])
    assert r.unknown_ns == 10*S and r.stopped_ready_ns == 0
    assert r.mean_rotating_rpm is r.mean_rotating_c is r.coolant_change is None
    r = bench([(RPM, 0, 300, 1000), (READY, 0, 1), (RPM, 2, 0), (RPM, 3, None)])
    assert r.unknown_ns == 8*S and r.stopped_ready_ns == r.rotating_ready_ns == S


@pytest.mark.parametrize("samples,options", [
    ([(RPM, 0, -1)], {}), ([(READY, 0, 2)], {}), ([(COOLANT, 1, 30)], {"unit": "F"}),
    ([(RPM, 1, 300), (RPM, 1, 500)], {}), ([(READY, 0, 1)], {"opening": 1}),
    ([(COOLANT, 1, 5)], {"start": 1, "end": 1}),
])
def test_bad_scope_timestamp_unit_or_domain(bench, samples, options):
    with pytest.raises(ValueError):
        bench(samples, **options)


def test_display_cutoff_does_not_truncate_statistics(bench):
    r = bench([(READY, 0, 1), *[(RPM, i/1000, 100) for i in range(2000)], (RPM, 2, 1100)])
    assert r.display_truncated and len(r.rpm) == 2000 and r.mean_rotating_rpm == pytest.approx(900)


def test_api_exact_source_and_reconnect(tmp_path: Path, profile):
    path = tmp_path / "trial.jsonl.gz"
    run_to_file(profile, get_scenario("disconnect"), path, framing="elm", duration_s=36)
    data = path.read_bytes()
    sha = hashlib.sha256(data).hexdigest()
    rec = read_session(path)
    sid = rec.header.session_id
    before, after = split_segments(sid, rec.records)
    url = f"/api/v1/sessions/{sid}/engine-investigation"
    scope = EngineScope(session_id=sid, connection_epoch=2, start_ns=after.start_ns, end_ns=after.end_ns)
    with pytest.raises(ValueError):
        investigate_engine(path, scope, None)
    args = dict(connection_epoch=2, start_ns=after.start_ns, end_ns=after.end_ns, expected_sha256=sha)
    with TestClient(create_app(SIM_PROFILE, tmp_path, token=TOKEN, allowed_hosts=("testserver",))) as c:
        assert c.get(url, params=args).status_code == 401
        response = c.get(url, headers=H, params=args)
        assert response.status_code == 200, response.text
        assert response.json()["scope"] == scope.model_dump()
        assert response.json()["raw_sha256"] == sha
        for bad in [dict(expected_sha256="a"*64), dict(start_ns=before.start_ns),
                    dict(connection_epoch=1), dict(end_ns=after.start_ns)]:
            assert c.get(url, headers=H, params={**args, **bad}).status_code == 422
        assert path.read_bytes() == data
        (tmp_path / "duplicate.jsonl.gz").write_bytes(data)
        assert c.get(url, headers=H, params=args).status_code == 409
