"""Regressions for the independent AR05 review (ts-ar05-01)."""

from __future__ import annotations

import copy
import threading

import pytest
from fastapi.testclient import TestClient

from toyotascan.api.app import create_app
from toyotascan.api.live import Hub, LiveStore, RunningSession
from toyotascan.contracts import Exchange, ExchangeStatus, SessionEvent
from toyotascan.diagnostics.scheduler import Planned, QueryScheduler, Subscription
from toyotascan.recording import RecordingFailed, read_session
from toyotascan.session.capture import PlanRejected
from toyotascan.session.simulation import SimulationSession
from toyotascan.simulator import get_scenario

from .conftest import SIM_PROFILE
from .test_api import H, TOKEN, wait_for
from .test_capture_plans import PLANS, PROFILE, details, session


def test_repeated_plan_replacement_cannot_reset_send_cadence():
    s = session()
    exchanges = []
    s.sinks.append(lambda rec: exchanges.append(rec) if isinstance(rec, Exchange) else None)
    s.apply_capture_plan(PLANS["engine-warmup"])
    s.run_until(2_000_000_000)
    for _ in range(80):
        s.apply_capture_plan(PLANS["engine-warmup"])
        s.step()
    starts = [e.timestamps.request_started_monotonic_ns for e in exchanges if e.query_id == "engine.rpm"]
    assert len(starts) >= 3
    assert min(b - a for a, b in zip(starts, starts[1:])) >= 500_000_000


def test_rejected_replacement_preserves_every_scheduler_state_and_activation():
    s = session()
    s.apply_capture_plan(PLANS["engine-warmup"])
    s.run_until(3_000_000_000)
    s.scheduler.restrict(["hv_battery.blocks"])
    before = copy.deepcopy(vars(s.scheduler))
    activation = s.capture_activation
    events = list(s.events)
    with pytest.raises(PlanRejected, match="disabled"):
        s.apply_capture_plan(PLANS["battery-thermal-investigation"])
    assert vars(s.scheduler) == before
    assert s.capture_activation is activation and s.events == events


def test_rejected_boost_and_equivalent_plan_preserve_backoff():
    s = session()
    s.apply_capture_plan(PLANS["battery-thermal-investigation"])
    s.run_until(3_000_000_000)
    q = PROFILE.query("hv_battery.blocks")
    now = s.clock.now_ns()
    s.scheduler.complete(Planned(q, now), ExchangeStatus.TIMEOUT, now, now + 100_000_000)
    deadlines = {k: (v.due_ns, v.failures) for k, v in s.scheduler._states.items()}
    with pytest.raises(PlanRejected):
        s.boost_capture("blocks", 2, 10)
    s.apply_capture_plan(PLANS["battery-thermal-investigation"])
    assert {k: (v.due_ns, v.failures) for k, v in s.scheduler._states.items()} == deadlines


@pytest.mark.parametrize("bad", [0.0, -1.0, float("nan"), float("inf"), float("-inf")])
@pytest.mark.parametrize("field", ["rate", "duration"])
def test_nonfinite_or_nonpositive_boost_cannot_change_any_state(bad, field):
    s = session()
    s.apply_capture_plan(PLANS["battery-thermal-investigation"])
    before = copy.deepcopy(vars(s.scheduler))
    events = list(s.events)
    with pytest.raises(PlanRejected):
        s.boost_capture("blocks", bad if field == "rate" else 1.0, bad if field == "duration" else 10.0)
    assert vars(s.scheduler) == before and not s._boosts and s.events == events


def test_display_demand_cannot_consume_reserved_capture_minimums():
    s = session()
    s.scheduler.ceiling = 0.21
    s.apply_capture_plan(PLANS["battery-thermal-investigation"])
    s.subscribe("view", ["engine.speed_rpm"], 2)
    assert s.scheduler.planned_hz("hv_battery.thermal") >= 0.2
    assert s.scheduler.planned_hz("hv_battery.electrical") >= 0.8
    assert s.scheduler.planned_hz("hv_battery.blocks") >= 0.4
    assert s.scheduler.planned_occupancy <= 0.21 + 1e-12


def test_cost_drift_below_minimum_is_explicitly_degraded():
    s = session()
    s.apply_capture_plan(PLANS["battery-thermal-investigation"])
    s.run_until(2_000_000_000)
    q = PROFILE.query("hv_battery.electrical")
    now = s.clock.now_ns()
    s.scheduler.complete(Planned(q, now), ExchangeStatus.OK, now, now + 10_000_000_000)
    s.clock.advance(10_000_000_000)
    s.step()
    changes = details(s, "capture_plan_changed")
    assert any(c["state"] == "degraded" and any("planned" in x for x in c["shortfalls"]) for c in changes)
    assert s.scheduler.planned_occupancy <= s.scheduler.ceiling + 1e-12


def test_identity_restriction_after_activation_is_reported():
    s = session("unknown_calibration")
    s.apply_capture_plan(PLANS["battery-thermal-investigation"])
    s.run_until(3_000_000_000)
    state = s.capture_status()
    assert state["state"] == "degraded"
    assert any("disabled" in reason for reason in state["shortfalls"])
    assert any(any("disabled" in r for r in c["shortfalls"]) for c in details(s, "capture_plan_changed"))


def test_report_excludes_prior_traffic_and_retains_earlier_gaps():
    s = session()
    s.run_until(20_000_000_000)
    s.apply_capture_plan(PLANS["engine-warmup"])
    immediate = s.capture_report()
    assert all(g["valid_hz"] == g["attempt_hz"] == 0 and not g["met"] for g in immediate.values())
    s.run_until(30_000_000_000)
    s.clock.advance(20_000_000_000)
    s.run_until(80_000_000_000)  # the gap is no longer in the scheduler's rolling window
    report = s.capture_report()
    thermal = report["thermal"]
    assert not thermal["met"]
    assert all(v["max_gap_ns"] >= 20_000_000_000 and v["gap_count"] > 0 for v in thermal["signals"].values())
    event = details(s, "capture_plan_report")[-1]
    assert event["start_ns"] == 20_000_000_000
    assert event["end_ns"] == s.clock.now_ns()
    assert event["duration_s"] >= 60


def test_valid_observations_are_distinct_from_successful_query_attempts():
    s = session("missing_block_15")
    s.apply_capture_plan(PLANS["battery-thermal-investigation"])
    s.run_until(30_000_000_000)
    block = s.capture_report()["blocks"]
    assert block["attempt_hz"] >= 0.4 and block["valid_hz"] == 0
    assert not block["met"]
    missing = block["signals"]["hv_battery.block_voltage.15"]
    assert missing["missing_observations"] > 0 and missing["valid_observations"] == 0


def test_replacement_clear_and_reconnect_retain_activation_boundaries():
    s = session("disconnect")
    s.apply_capture_plan(PLANS["engine-warmup"])
    first = s.capture_activation.activation_id
    s.run_until(40_000_000_000)
    s.apply_capture_plan(PLANS["battery-thermal-investigation"])
    second = s.capture_activation.activation_id
    outgoing = details(s, "capture_plan_report")[-1]
    assert outgoing["activation_id"] == first and outgoing["reason"] == "replaced" and outgoing["final"]
    assert {b["epoch"] for b in outgoing["epoch_boundaries"]} >= {1, 2}
    assert any(b["kind"] == "epoch_closed" for b in outgoing["epoch_boundaries"])
    assert first != second and s.capture_activation.start_ns == outgoing["end_ns"]
    s.clear_capture_plan()
    assert details(s, "capture_plan_report")[-1]["activation_id"] == second
    assert details(s, "capture_plan_changed")[-1]["cleared"]
    assert s.capture_plan is None and s.capture_activation is None


def test_allocation_never_exceeds_a_tiny_cap_or_exhausted_budget():
    q = PROFILE.query("engine.coolant").model_copy(update={"rate_hz": 0.01})
    profile = PROFILE.model_copy(update={"queries": tuple(q if x.id == q.id else x for x in PROFILE.queries)})
    scheduler = QueryScheduler(profile, occupancy_ceiling=0.001, initial_tx_ms=100)
    scheduler.subscribe("small", ["engine.coolant_temperature"], rate_hz=0.01)
    scheduler.subscribe("optional", ["engine.intake_air_temperature"], rate_hz=0.5)
    assert scheduler.planned_hz(q.id) == pytest.approx(0.01)
    assert scheduler.planned_hz("engine.intake_air") == 0
    assert scheduler.planned_occupancy <= scheduler.ceiling + 1e-12
    scheduler.ceiling = 0
    scheduler.subscribe("small", ["engine.coolant_temperature"], rate_hz=0.01)
    assert scheduler.next(0) is None


def test_scans_are_charged_to_actual_occupancy_and_cannot_erase_required_priority():
    scheduler = QueryScheduler(PROFILE, occupancy_ceiling=0.5)
    scheduler.request(["obd.dtc_stored"] * 10)
    now = 0
    for _ in range(10):
        p = scheduler.next(now)
        started = max(now, p.due_ns)
        scheduler.complete(p, ExchangeStatus.OK, started, started + 100_000_000)
        now = started + 100_000_000
    stats = scheduler.stats(2_000_000_000)
    assert stats.measured_occupancy == pytest.approx(0.5)
    assert next(q for q in stats.queries if q.query_id == "obd.dtc_stored").transactions == 10
    assert now == 1_900_000_000
    subs = {"required": Subscription("required", frozenset({"engine.speed_rpm"}), "record", 1.0)}
    scheduler.replace_subscriptions(subs, minimum_hz={"engine.rpm": 0.5})
    scheduler.request(["obd.dtc_stored"])
    assert scheduler.next(now).query.id == "engine.rpm"


@pytest.mark.parametrize("rate_hz", [0.01, 0.02, 0.05])
@pytest.mark.parametrize("max_backoff_s", [1.0, 30.0])
@pytest.mark.parametrize("failure", [ExchangeStatus.NO_DATA, ExchangeStatus.TIMEOUT])
def test_repeated_failures_never_retry_faster_than_slow_profile_caps(rate_hz, max_backoff_s, failure):
    q = PROFILE.query("engine.coolant").model_copy(update={"rate_hz": rate_hz})
    profile = PROFILE.model_copy(update={"queries": tuple(q if x.id == q.id else x for x in PROFILE.queries)})
    scheduler = QueryScheduler(profile, max_backoff_s=max_backoff_s)
    scheduler.subscribe("slow", ["engine.coolant_temperature"])
    period_ns = round(1e9 / rate_hz)
    now = 0
    for _ in range(20):  # also exercise the exponential backoff saturation
        planned = scheduler.next(now)
        started = max(now, planned.due_ns)
        completed = started + 100_000_000
        scheduler.complete(planned, failure, started, completed)
        retry = scheduler.next(completed)
        assert retry.due_ns >= completed + period_ns
        now = completed


def test_slow_retry_deadline_and_scan_occupancy_cooldown_both_survive():
    q = PROFILE.query("engine.coolant").model_copy(update={"rate_hz": 0.05})
    profile = PROFILE.model_copy(update={"queries": tuple(q if x.id == q.id else x for x in PROFILE.queries)})
    scheduler = QueryScheduler(profile, occupancy_ceiling=0.5, max_backoff_s=1)
    scheduler.subscribe("slow", ["engine.coolant_temperature"])
    first = scheduler.next(0)
    scheduler.complete(first, ExchangeStatus.NO_DATA, 0, 100_000_000)
    retry_due = scheduler.next(100_000_000).due_ns
    assert retry_due >= 20_100_000_000
    scheduler.request(["obd.dtc_stored"])
    scan = scheduler.next(100_000_000)
    scheduler.complete(scan, ExchangeStatus.OK, scan.due_ns, scan.due_ns + 30_000_000_000)
    retry = scheduler.next(scan.due_ns + 30_000_000_000)
    assert retry.query.id == q.id
    assert retry.due_ns >= max(retry_due, scan.due_ns + 60_000_000_000)


def test_coordinator_rejects_unstarted_and_stopped_mutations():
    s = SimulationSession(PROFILE, get_scenario("normal"), rules=False)
    with pytest.raises(RuntimeError):
        s.apply_capture_plan(PLANS["engine-warmup"])
    s.start()
    s.apply_capture_plan(PLANS["engine-warmup"])
    s.stop()
    before = copy.deepcopy(vars(s.scheduler))
    for change in (lambda: s.apply_capture_plan(PLANS["engine-warmup"]),
                   lambda: s.boost_capture("operation", 2, 10), s.clear_capture_plan):
        with pytest.raises(RuntimeError):
            change()
    assert vars(s.scheduler) == before


def test_capture_audit_write_failure_stops_without_another_send():
    s = session()
    s.apply_capture_plan(PLANS["engine-warmup"])
    s.run_until(2_000_000_000)
    sent = len(s.simulated.sent_requests)

    def fail_change(rec):
        if isinstance(rec, SessionEvent) and rec.kind == "capture_plan_changed":
            raise RecordingFailed("injected full disk")

    s.sinks.append(fail_change)
    with pytest.raises(RuntimeError, match="non-stopped"):
        s.boost_capture("operation", 2, 10)
    assert s.stopped and s.recording_error == "injected full disk"
    assert not s.step() and len(s.simulated.sent_requests) == sent
    assert any(e.kind == "recording_failed" for e in s.events)


def test_waiting_api_operation_rechecks_session_identity_and_stop(tmp_path):
    hub = Hub(PROFILE, tmp_path)
    s = session()
    rs = RunningSession(s.session_id, "simulation", None, LiveStore(), {}, "2026-01-01T00:00:00Z",
                        state="running", session=s)
    hub.current = rs
    original_lock = s._lock
    waiting = threading.Event()
    outcomes = []

    class ObservedLock:
        def __enter__(self):
            waiting.set()
            original_lock.acquire()
            return self

        def __exit__(self, *_):
            original_lock.release()

    s._lock = ObservedLock()

    def operation():
        try:
            with hub.acquisition_operation(rs.id) as acquired:
                acquired.apply_capture_plan(PLANS["engine-warmup"])
        except RuntimeError as exc:
            outcomes.append(str(exc))

    for changed in ("stop", "instance"):
        waiting.clear()
        rs.stop_requested.clear()
        hub.current = rs
        with original_lock:
            worker = threading.Thread(target=operation)
            worker.start()
            assert waiting.wait(2)
            if changed == "stop":
                rs.stop_requested.set()
            else:
                hub.current = None
        worker.join(2)
        assert not worker.is_alive()
    assert len(outcomes) == 2 and s.capture_plan is None


def test_session_scoped_api_and_startup_guard(tmp_path):
    app = create_app(SIM_PROFILE, tmp_path, token=TOKEN, allowed_hosts=("testserver",))
    hub = app.state.hub
    with TestClient(app) as client:
        sid = client.post("/api/v1/sessions", headers=H,
                          json={"scenario": "normal", "duration_s": 600}).json()["id"]
        wait_for(lambda: hub.current.state == "running")
        route = f"/api/v1/sessions/{sid}/capture-plan"
        assert client.post(route.replace(sid, "wrong-session"), headers=H,
                           json={"plan_id": "engine-warmup"}).status_code == 409
        applied = client.post(route, headers=H, json={"plan_id": "engine-warmup"})
        assert applied.status_code == 200 and applied.json()["session_id"] == sid
        assert client.post(route + "/boost", headers=H,
                           json={"group": "operation", "rate_hz": 2, "duration_s": 2}).status_code == 200
        assert client.delete(route, headers=H).status_code == 204
        assert client.post("/api/v1/capture-plan", headers=H,
                           json={"plan_id": "engine-warmup"}).status_code == 200
        client.post(f"/api/v1/sessions/{sid}/stop", headers=H)
        assert client.post(route, headers=H, json={"plan_id": "engine-warmup"}).status_code == 409
    recording = read_session(hub.current.path)
    assert recording.integrity == "verified"


def test_starting_session_cannot_accept_an_unaudited_plan(tmp_path, monkeypatch):
    from toyotascan.api import live

    opened, release = threading.Event(), threading.Event()
    writer_class = live.SessionWriter

    def delayed_writer(*args, **kwargs):
        opened.set()
        assert release.wait(3)
        return writer_class(*args, **kwargs)

    monkeypatch.setattr(live, "SessionWriter", delayed_writer)
    hub = Hub(PROFILE, tmp_path)
    rs = hub.start_simulation("normal", duration_s=1, speed=100)
    try:
        assert opened.wait(2)
        with pytest.raises(RuntimeError, match="ready"):
            with hub.acquisition_operation(rs.id):
                pytest.fail("starting session was accepted")
    finally:
        release.set()
        hub.stop(rs.id)


def test_terminal_state_is_published_after_the_writer_closes(tmp_path, monkeypatch):
    from toyotascan.api import live

    closing, release = threading.Event(), threading.Event()
    original_close = live.SessionWriter.close

    def delayed_close(writer, *args, **kwargs):
        closing.set()
        assert release.wait(3)
        return original_close(writer, *args, **kwargs)

    monkeypatch.setattr(live.SessionWriter, "close", delayed_close)
    hub = Hub(PROFILE, tmp_path)
    rs = hub.start_simulation("normal", duration_s=0.2, speed=100)
    try:
        assert closing.wait(2)
        assert rs.state == "stopping" and rs.active
        with pytest.raises(RuntimeError, match="running"):
            hub.start_simulation("normal", record=False)
        with pytest.raises(RuntimeError, match="running"):
            hub.recording(rs.id)
    finally:
        release.set()
        rs.thread.join(3)
    assert not rs.thread.is_alive() and rs.state == "finished"
    assert read_session(rs.path).integrity == "verified"
