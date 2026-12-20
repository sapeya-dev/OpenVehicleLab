"""AR01–AR04: trips, configuration epochs, context and time-aware features.

Acceptance from docs/22-advanced-research-roadmap.md:
AR01 one trip spans files/reconnects without joining incompatible clocks or vehicles;
AR02 raw hashes, versions, coverage, uncertainty and exclusions required;
AR03 adaptive sampling and gaps do not produce misleading duration/energy; joins are
     epoch-aware with a declared alignment rule;
AR04 engine-off READY, unknown state and thermal/motion dimensions remain distinct.
"""

from __future__ import annotations

import hashlib
from datetime import datetime, timedelta, timezone

import pytest
from pydantic import ValidationError

from toyotascan.contracts import Measurement, Quality, load_profile
from toyotascan.contracts.measurement import Timestamps
from toyotascan.evidence import TripMixError, derive_trip, write_sidecar
from toyotascan.evidence import timeline as tl
from toyotascan.evidence.records import ConfigurationEpoch, FeatureResult, InputRef, Segment, Trip
from toyotascan.recording.session_file import SessionWriter
from toyotascan.session.simulation import SimulationSession
from toyotascan.simulator import get_scenario

from .conftest import SIM_PROFILE

PROFILE = load_profile(SIM_PROFILE)
ORIGIN = datetime(2026, 11, 1, 8, 0, tzinfo=timezone.utc)
SHA = "0" * 64


def record(tmp_path, scenario: str, *, duration: float | None = None, sid: str | None = None,
           origin: datetime = ORIGIN, header_patch=None):
    sc = get_scenario(scenario)
    sim = SimulationSession(PROFILE, sc, session_id=sid or f"sim-{scenario}", wall_origin=origin)
    header = sim.header()
    if header_patch:
        header = header_patch(header)
    path = tmp_path / f"{sid or scenario}.jsonl"
    with SessionWriter(path, header) as w:
        sim.run(duration or sc.default_duration_s, w)
    return path


def feature(manifest, fid: str) -> FeatureResult:
    return next(f for f in manifest.features if f.feature_id == fid)


@pytest.fixture(scope="module")
def full_trip(tmp_path_factory):
    path = record(tmp_path_factory.mktemp("trip"), "full_trip")
    return path, derive_trip([path])


# -- AR03 method controls on hand-built series ----------------------------------------

def m(t_s: float, value: float | None, deadline_ms: int = 2000, quality: Quality = Quality.VALID) -> Measurement:
    ts = Timestamps.model_construct(request_started_monotonic_ns=int(t_s * 1e9),
                                    response_completed_monotonic_ns=int(t_s * 1e9))
    return Measurement.model_construct(signal_id="x", value=value, quality=quality, freshness_deadline_ms=deadline_ms,
                                       timestamps=ts, sweep_id=None)


def seg(end_s: float, breaks=()) -> tl.SegmentData:
    return tl.SegmentData("s", 1, 0, int(end_s * 1e9), breaks=[int(b * 1e9) for b in breaks])


def test_m01_adaptive_sampling_does_not_change_the_mean():
    """Sparse samples while normal, dense samples during a short incident."""
    samples = [m(t, 70.0, 20_000) for t in range(0, 90, 10)] + [m(90 + i / 10, 100.0, 20_000) for i in range(100)]
    st = tl.Stats()
    st.add(tl.held(samples, seg(100)))
    count_mean = sum(s.value for s in samples) / len(samples)
    assert count_mean > 95  # what a naive average reports
    assert st.mean == pytest.approx(73.0, abs=1e-6)  # (70 x 90 s + 100 x 10 s) / 100 s
    assert st.eligible_s == pytest.approx(100.0)


def test_m04_gaps_are_never_bridged():
    """10 A observed for 25 s, then nothing for 75 s."""
    samples = [m(t, 10.0) for t in range(0, 25)]
    st = tl.Stats()
    st.add(tl.held(samples, seg(100)))
    assert st.eligible_s == pytest.approx(26.0)      # the last sample is held to its 2 s deadline, no further
    assert st.integral == pytest.approx(260.0)       # A·s; bridging the gap would claim 1000
    assert st.eligible_s / 100 == pytest.approx(0.26)


def test_hold_stops_at_a_break_and_at_invalid_samples():
    samples = [m(0, 5.0, 10_000), m(4, None, quality=Quality.MISSING), m(6, 7.0, 10_000)]
    pieces = tl.held(samples, seg(20, breaks=[8]))
    assert [(p.t0 / 1e9, p.t1 / 1e9, p.value) for p in pieces] == [(0, 4, 5.0), (6, 8, 7.0)]


def test_join_uses_no_future_samples():
    current = tl.held([m(t, 10.0) for t in range(0, 10)], seg(10))
    voltage = tl.held([m(5, 200.0, 10_000)], seg(10))
    joint = tl.intersect(current, voltage, lambda i, v: i * v)
    assert joint[0].t0 == 5_000_000_000  # nothing before the first voltage sample
    assert sum(p.seconds for p in joint) == pytest.approx(5.0)


# -- AR01/AR03/AR04 on the full synthetic trip ------------------------------------------

def test_full_trip_keeps_the_link_drop_as_a_gap_and_a_new_epoch(full_trip):
    _, man = full_trip
    t = man.trip
    assert [s.connection_epoch for s in t.segments] == [1, 2]
    gaps = [g for g in t.missing if g.reason == "link_down"]
    assert len(gaps) == 1
    d = datetime.fromisoformat(gaps[0].wall_end_utc.replace("Z", "+00:00")) - \
        datetime.fromisoformat(gaps[0].wall_start_utc.replace("Z", "+00:00"))
    assert 9 <= d.total_seconds() <= 20
    # No context interval claims the unobserved time: contexts live inside segments only.
    for c in man.contexts:
        s = next(s for s in t.segments if s.connection_epoch == c.connection_epoch)
        assert s.start_ns <= c.start_ns < c.end_ns <= s.end_ns


def test_full_trip_features_report_coverage_and_exclusions(full_trip):
    _, man = full_trip
    mean = feature(man, "mean:engine.coolant_temperature")
    assert mean.value is not None and mean.coverage < 1.0
    assert any(e.reason == "link_down" and e.seconds > 9 for e in mean.exclusions)
    assert all(i.sha256 == man.raw[0].sha256 for i in mean.inputs)
    charge, discharge = feature(man, "battery.charge_throughput"), feature(man, "battery.discharge_throughput")
    assert charge.value > 0 and discharge.value > 0  # kept apart, not netted
    energy = feature(man, "battery.energy_out")
    assert energy.alignment == tl.ALIGNMENT_RULE and energy.value > 0
    assert "total-trip throughput and capacity are unknown" in charge.uncertainty
    assert all(f.health_claim is False for f in man.features)


def test_full_trip_context_dimensions_use_explicit_synthetic_ready(full_trip):
    _, man = full_trip
    dims = {c.dimension for c in man.contexts}
    assert dims == {"thermal", "motion", "engine_rotation", "battery_flow", "vehicle_power", "ecu_response"}
    assert any(c.state == "ready" and c.inputs == ("hybrid.ready",) for c in man.contexts)
    assert {c.state for c in man.contexts if c.dimension == "thermal"} >= {"cold", "warming"}
    ev = feature(man, "context.engine_stopped_while_moving")
    assert ev.value > 0 and ev.events >= 1
    assert feature(man, "context.engine_stopped_ready").value > 0
    assert feature(man, "trip.cold_start").value == 1.0


def test_derivation_is_reproducible_and_leaves_raw_files_untouched(full_trip, tmp_path):
    path, man = full_trip
    before = hashlib.sha256(path.read_bytes()).hexdigest()
    again = derive_trip([path])
    assert again.digest() == man.digest()
    out = write_sidecar(man, tmp_path / "derived")
    assert out.name.endswith(".derived.json") and out.parent != path.parent
    assert hashlib.sha256(path.read_bytes()).hexdigest() == before == man.raw[0].sha256


def test_vehicle_silence_is_a_gap_not_a_state(tmp_path):
    """Silence closes the epoch (D17): the silent time is missing, labelled as such, and no
    context interval claims it."""
    man = derive_trip([record(tmp_path, "ignition_off", duration=60)])
    silent = [g for g in man.trip.missing if g.reason == "vehicle_unresponsive"]
    assert len(silent) == 1 and not any(g.reason == "link_down" for g in man.trip.missing)
    assert [s.connection_epoch for s in man.trip.segments] == [1, 2]
    first, second = man.trip.segments
    for c in man.contexts:
        s = first if c.connection_epoch == 1 else second
        assert s.start_ns <= c.start_ns < c.end_ns <= s.end_ns
    obs = feature(man, "trip.observed_time")
    assert any(e.reason == "vehicle_unresponsive" and e.seconds > 10 for e in obs.exclusions)


def test_cold_start_needs_more_than_one_low_reading(tmp_path):
    """A warm start (coolant 70 °C) is not a cold start; neither is one low reading."""
    assert feature(derive_trip([record(tmp_path, "normal")]), "trip.cold_start").value == 0.0


# -- AR01 trips across files, and refusal to mix ---------------------------------------

def test_one_trip_spans_two_files_without_joining_their_clocks(tmp_path):
    a = record(tmp_path, "normal", duration=40, sid="sim-part-a")
    b = record(tmp_path, "normal", duration=40, sid="sim-part-b", origin=ORIGIN + timedelta(seconds=100))
    man = derive_trip([b, a])  # order given does not matter
    assert [s.session_id for s in man.trip.segments] == ["sim-part-a", "sim-part-b"]
    between = [g for g in man.trip.missing if g.reason == "between_sessions"]
    assert len(between) == 1 and between[0].wall_start_utc < between[0].wall_end_utc
    # Each segment keeps its own clock: both start near zero.
    assert all(s.start_ns < 2e9 for s in man.trip.segments)
    obs = feature(man, "trip.observed_time")
    assert obs.coverage < 0.6  # ~80 s observed in a ~140 s trip


def test_files_from_different_configurations_are_not_joined(tmp_path):
    a = record(tmp_path, "normal", duration=20, sid="sim-cfg-a")
    b = record(tmp_path, "unknown_calibration", duration=20, sid="sim-cfg-b", origin=ORIGIN + timedelta(minutes=5))
    with pytest.raises(TripMixError, match="configuration"):
        derive_trip([a, b])


def test_files_from_different_vehicles_are_not_joined(tmp_path):
    a = record(tmp_path, "normal", duration=20, sid="sim-veh-a")
    other = lambda h: h.model_copy(update={"vehicle": h.vehicle.model_copy(update={"pseudonym": "another-car"})})
    b = record(tmp_path, "normal", duration=20, sid="sim-veh-b", origin=ORIGIN + timedelta(minutes=5), header_patch=other)
    with pytest.raises(TripMixError, match="vehicles"):
        derive_trip([a, b])


# -- AR02 contract invariants ------------------------------------------------------------

def base_feature(**kw) -> dict:
    d = dict(feature_id="f", method="m", method_version="1", unit="s", value=1.0, scope="trip",
             inputs=(InputRef(session_id="s", sha256=SHA, signal_id="x"),), scope_s=10.0, eligible_s=5.0,
             coverage=0.5, samples=1, interpolation="none", uncertainty="u")
    d.update(kw)
    return d


def test_feature_result_needs_a_value_or_a_reason_and_honest_coverage():
    FeatureResult(**base_feature())
    with pytest.raises(ValidationError):
        FeatureResult(**base_feature(value=None))
    with pytest.raises(ValidationError):
        FeatureResult(**base_feature(absence_reason="x"))
    with pytest.raises(ValidationError):
        FeatureResult(**base_feature(coverage=0.9))
    with pytest.raises(ValidationError):
        FeatureResult(**base_feature(inputs=()))
    with pytest.raises(ValidationError):
        FeatureResult(**base_feature(health_claim=True))


def test_trip_and_configuration_invariants():
    s1 = Segment(session_id="a", connection_epoch=1, start_ns=0, end_ns=1, wall_start_utc="2026-01-01T00:00:00Z",
                 wall_end_utc="2026-01-01T00:00:01Z")
    s2 = s1.model_copy(update={"session_id": "b", "wall_start_utc": "2025-12-31T00:00:00Z"})
    with pytest.raises(ValidationError, match="ordered"):
        Trip(trip_id="t", vehicle_ref="v", configuration_epoch_id="c", segments=(s1, s2), completion="complete",
             wall_start_utc=s1.wall_start_utc, wall_end_utc=s1.wall_end_utc)
    with pytest.raises(ValidationError):
        ConfigurationEpoch(epoch_id="cfg-made-up", vehicle_ref="v", synthetic=True, profile_id="p",
                           profile_hash="h", decoder_version="d")


def test_trips_endpoint_derives_and_saves_a_sidecar(tmp_path):
    from fastapi.testclient import TestClient

    from toyotascan.api.app import create_app

    from .test_api import H, TOKEN, wait_for

    app = create_app(SIM_PROFILE, tmp_path, token=TOKEN, allowed_hosts=("testserver",))
    with TestClient(app) as c:
        sid = c.post("/api/v1/sessions", json={"scenario": "disconnect", "speed": 100, "duration_s": 40},
                     headers=H).json()["id"]
        wait_for(lambda: c.get("/api/v1/status", headers=H).json()["session"]["state"] == "finished", 20)
        r = c.get("/api/v1/trips", params={"sessions": sid, "save": True}, headers=H)
        assert r.status_code == 200
        man = r.json()
        assert man["source_kind"] == "synthetic" and man["health_claim_allowed"] is False
        assert any(g["reason"] == "link_down" for g in man["trip"]["missing"])
        assert len(list((tmp_path / "derived").glob(f"{man['trip']['trip_id']}.*.derived.json"))) == 1
        assert c.get("/api/v1/trips", params={"sessions": "nope"}, headers=H).status_code == 404
        assert c.get("/api/v1/trips", params={"sessions": sid}).status_code == 401
