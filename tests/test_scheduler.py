"""B06: central scheduler."""

import pytest

from toyotascan.contracts import ExchangeStatus
from toyotascan.diagnostics.scheduler import QueryScheduler


def drive(s, query_id, status=ExchangeStatus.OK, now=0, tx_ms=40):
    p = s.next(now)
    assert p.query.id == query_id
    s.complete(p, status, now, now + int(tx_ms * 1e6))
    return p


def test_duplicate_subscriptions_merge_into_one_query(profile):
    s = QueryScheduler(profile)
    s.subscribe("a", ["engine.coolant_temperature"], rate_hz=0.5)
    s.subscribe("b", ["engine.coolant_temperature"], rate_hz=0.8)
    assert set(s._active) == {"engine.coolant"}
    assert s._active["engine.coolant"].planned_hz == pytest.approx(0.8)


def test_rate_is_capped_by_profile(profile):
    s = QueryScheduler(profile)
    s.subscribe("a", ["engine.coolant_temperature"], rate_hz=10)
    assert s._active["engine.coolant"].planned_hz == pytest.approx(1.0)


def test_closing_a_view_never_drops_recorded_channels(profile):
    s = QueryScheduler(profile, initial_tx_ms=10)
    s.subscribe_recording()
    before = set(s._active)
    s.subscribe("view", ["hv_battery.block_voltage.03"])
    s.unsubscribe("view")
    assert set(s._active) == before and "hv_battery.blocks" in before


def test_block_signals_map_to_one_sweep_query(profile):
    s = QueryScheduler(profile)
    s.subscribe("v", [f"hv_battery.block_voltage.{n:02d}" for n in range(1, 18)])
    assert set(s._active) == {"hv_battery.blocks"}


def test_on_demand_jobs_run_before_periodic(profile):
    s = QueryScheduler(profile)
    s.subscribe_recording()
    (job,) = s.request(["obd.dtc_stored"])
    p = s.next(0)
    assert p.job_id == job and p.query.id == "obd.dtc_stored"
    s.complete(p, ExchangeStatus.OK, 0, 1)
    assert s.next(0).job_id is None


def test_priority_wins_among_due_queries(profile):
    s = QueryScheduler(profile, initial_tx_ms=10)
    s.subscribe_recording()
    assert s.next(0).query.priority == "high"


def test_occupancy_budget_slows_low_priority_first(profile):
    s = QueryScheduler(profile, initial_tx_ms=150)
    s.subscribe_recording()
    high = s._active["hv_battery.blocks"].planned_hz
    low = s._active["hv_battery.thermal"].planned_hz
    assert high == pytest.approx(1.0)
    assert low < 0.5
    assert s.planned_occupancy <= s.ceiling + 0.05


def test_display_only_query_slows_before_recorded_one(profile):
    s = QueryScheduler(profile, initial_tx_ms=150)
    s.subscribe("rec", ["engine.speed_rpm"], purpose="record")
    s.subscribe("view", ["engine.intake_air_temperature", "vehicle.speed_kph", "engine.coolant_temperature",
                         "hv_battery.soc"])
    assert s._active["engine.rpm"].planned_hz == pytest.approx(2.0)
    assert s._active["vehicle.speed"].planned_hz < 2.0


def test_failures_back_off_exponentially_and_recover(profile):
    s = QueryScheduler(profile, max_backoff_s=8)
    s.subscribe("v", ["engine.coolant_temperature"])
    now, gaps = 0, []
    for _ in range(5):
        p = s.next(now)
        now = max(now, p.due_ns)
        s.complete(p, ExchangeStatus.NO_DATA, now, now + 1)
        gaps.append(s._states["engine.coolant"].due_ns - now)
    assert gaps[:3] == sorted(gaps[:3]) and gaps[0] < gaps[2]
    assert max(gaps) <= 8e9 + 1
    assert s.stats(now).degraded
    p = s.next(now)
    now = p.due_ns
    s.complete(p, ExchangeStatus.OK, now, now + 1)
    assert s._states["engine.coolant"].failures == 0 and not s.stats(now).degraded


def test_no_burst_catch_up_after_a_stall(profile):
    s = QueryScheduler(profile)
    s.subscribe("v", ["engine.coolant_temperature"])
    p = s.next(0)
    s.complete(p, ExchangeStatus.OK, 10_000_000_000, 10_040_000_000)  # stalled 10 s
    assert s._states["engine.coolant"].due_ns >= 10_040_000_000


def test_invalid_subscriptions_are_refused(profile):
    s = QueryScheduler(profile)
    with pytest.raises(KeyError):
        s.subscribe("v", ["engine.not_a_signal"])
    with pytest.raises(ValueError):
        s.request(["engine.coolant"])


def test_measured_rates_in_a_session(profile):
    from toyotascan.session import SimulationSession
    from toyotascan.simulator import get_scenario

    s = SimulationSession(profile, get_scenario("normal"))
    s.run(30)
    stats = {q.query_id: q for q in s.scheduler.stats(s.clock.now_ns()).queries}
    assert stats["hv_battery.blocks"].achieved_hz == pytest.approx(1.0, abs=0.15)
    assert stats["engine.rpm"].achieved_hz == pytest.approx(2.0, abs=0.2)
    assert s.scheduler.stats(s.clock.now_ns()).measured_occupancy < 0.6
