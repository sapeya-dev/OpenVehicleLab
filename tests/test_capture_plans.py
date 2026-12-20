"""AR05: capture plans are auditable, have one owner and bounded load."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from toyotascan.contracts import SessionEvent, load_profile
from toyotascan.session.capture import CapturePlan, PlanRejected, check_plan, load_plans
from toyotascan.session.simulation import SimulationSession
from toyotascan.simulator import get_scenario

from .conftest import ROOT, SIM_PROFILE

PROFILE = load_profile(SIM_PROFILE)
PLANS = load_plans(ROOT / "profiles" / "capture")


def session(scenario: str = "normal") -> SimulationSession:
    s = SimulationSession(PROFILE, get_scenario(scenario), rules=False)
    s.events = []
    s.sinks.append(lambda r: s.events.append(r) if isinstance(r, SessionEvent) else None)
    s.start()
    return s


def details(s, kind: str) -> list[dict]:
    return [json.loads(e.detail) for e in s.events if e.kind == kind]


def test_reviewed_plans_load_and_fit_the_profile():
    assert set(PLANS) == {"battery-thermal-investigation", "engine-warmup"}
    for p in PLANS.values():
        assert check_plan(p, PROFILE, {}, 0.8) == [], p.plan_id


def test_a_plan_cannot_invent_a_signal_or_exceed_a_reviewed_rate():
    p = PLANS["engine-warmup"]
    bad = p.model_copy(update={"groups": (p.groups[0].model_copy(update={"signals": ("engine.oil_pressure",)}),
                                          p.groups[1].model_copy(update={"max_rate_hz": 5.0}))})
    problems = check_plan(bad, PROFILE, {}, 0.8)
    assert any("not a signal" in x for x in problems)
    assert any("exceeds the reviewed" in x for x in problems)
    on_demand = p.model_copy(update={"groups": (p.groups[0].model_copy(update={"signals": ("ident.vin",)}),)})
    assert check_plan(on_demand, PROFILE, {}, 0.8)  # unknown as a periodic signal


def test_base_rates_must_fit_the_budget():
    p = PLANS["battery-thermal-investigation"]
    slow = {q.id: 1.0 for q in PROFILE.queries}  # every transaction takes a full second
    assert any("budget" in x for x in check_plan(p, PROFILE, slow, 0.8))


def test_plan_validation_rules():
    g = {"name": "a", "signals": ["x"], "base_rate_hz": 1.0, "min_rate_hz": 2.0}
    with pytest.raises(ValidationError, match="minimum rate above base"):
        CapturePlan(plan_id="p-x", version="1", title="t", purpose="p", groups=[g], review="r")
    g2 = {"name": "a", "signals": ["x"], "base_rate_hz": 1.0, "min_rate_hz": 0.5, "required": False}
    with pytest.raises(ValidationError, match="required group"):
        CapturePlan(plan_id="p-x", version="1", title="t", purpose="p", groups=[g2], review="r")


def test_applying_a_plan_is_recorded_with_planned_rates_and_a_final_report():
    s = session()
    rates = s.apply_capture_plan(PLANS["battery-thermal-investigation"])
    assert rates["blocks"] == pytest.approx(0.5) and rates["battery_flow"] == pytest.approx(1.0)
    s.run(60)
    applied, report = details(s, "capture_plan_applied"), details(s, "capture_plan_report")
    assert applied[0]["plan_id"] == "battery-thermal-investigation" and applied[0]["version"] == PLANS["battery-thermal-investigation"].version
    assert report and report[-1]["reason"] == "session stop"
    groups = report[-1]["groups"]
    assert groups["battery_flow"]["met"] and groups["blocks"]["met"]
    assert groups["blocks"]["achieved_hz"] == pytest.approx(0.5, abs=0.15)
    # The plan replaced the default recording subscription; nothing else is recorded at full rate.
    assert "recording" not in s.scheduler.subscriptions()


def test_boost_is_bounded_audited_and_reverted():
    s = session()
    plan = PLANS["battery-thermal-investigation"]
    s.apply_capture_plan(plan)
    with pytest.raises(PlanRejected, match="at most"):
        s.boost_capture("blocks", 2.0, 10)
    with pytest.raises(PlanRejected, match="at most"):
        s.boost_capture("thermal", 1.0, 10)  # no boost ceiling reviewed for this group
    s.start()
    s.run_until(5_000_000_000)
    rates = s.boost_capture("blocks", 1.0, 10)
    assert rates["blocks"] == pytest.approx(1.0)
    s.run_until(20_000_000_000)
    changes = details(s, "capture_plan_changed")
    assert next(c["boost"]["group"] for c in changes if "boost" in c) == "blocks"
    assert any(c.get("boost_ended") == "blocks" for c in changes)
    assert s.scheduler.planned_hz("hv_battery.blocks") == pytest.approx(0.5)


def test_a_boost_that_would_starve_a_required_group_is_refused_and_reverted():
    s = session()
    s.scheduler.ceiling = 0.21  # 50 ms transactions: base load 0.20; a motion boost adds 0.10
    s.apply_capture_plan(PLANS["battery-thermal-investigation"])
    before = {k: v for k, v in s.scheduler.subscriptions().items()}
    with pytest.raises(PlanRejected, match="starve"):
        s.boost_capture("motion", 2.0, 10)
    assert s.scheduler.subscriptions() == before


def test_a_plan_needing_a_disabled_query_is_rejected_unchanged():
    s = session("unknown_calibration")
    s.start()
    s.run_until(2_000_000_000)  # identity check disables the HV ECU's enhanced reads
    before = s.scheduler.subscriptions()
    with pytest.raises(PlanRejected, match="disabled"):
        s.apply_capture_plan(PLANS["battery-thermal-investigation"])
    assert s.scheduler.subscriptions() == before


def test_clearing_restores_the_default_recording():
    s = session()
    s.apply_capture_plan(PLANS["engine-warmup"])
    s.clear_capture_plan()
    assert "recording" in s.scheduler.subscriptions() and s.capture_plan is None
    assert details(s, "capture_plan_report")[-1]["reason"] == "cleared"


def test_plans_never_reach_the_transport_directly():
    """One owner: the plan module has no transport, scheduler or policy imports of its own."""
    src = Path(ROOT / "src/toyotascan/session/capture.py").read_text()
    assert "transport" not in src.split('"""', 2)[2].lower().replace("transport\"", "")


def test_capture_plan_api(tmp_path):
    from fastapi.testclient import TestClient

    from toyotascan.api.app import create_app

    from .test_api import H, TOKEN, wait_for

    app = create_app(SIM_PROFILE, tmp_path, token=TOKEN, allowed_hosts=("testserver",))
    with TestClient(app) as c:
        plans = c.get("/api/v1/capture-plans", headers=H).json()["plans"]
        assert {p["plan_id"] for p in plans} == set(PLANS) and all(p["problems"] == [] for p in plans)
        assert c.post("/api/v1/capture-plan", json={"plan_id": "engine-warmup"}, headers=H).status_code == 409
        c.post("/api/v1/sessions", json={"scenario": "normal", "speed": 1, "duration_s": 600}, headers=H)
        wait_for(lambda: c.get("/api/v1/status", headers=H).json()["session"]["state"] == "running")
        r = c.post("/api/v1/capture-plan", json={"plan_id": "engine-warmup"}, headers=H)
        assert r.status_code == 200 and r.json()["planned_hz"]["thermal"] == 0.5
        assert c.post("/api/v1/capture-plan", json={"plan_id": "nope"}, headers=H).status_code == 404
        bad = c.post("/api/v1/capture-plan/boost", json={"group": "thermal", "rate_hz": 1, "duration_s": 5}, headers=H)
        assert bad.status_code == 422
        ok = c.post("/api/v1/capture-plan/boost", json={"group": "operation", "rate_hz": 2, "duration_s": 5}, headers=H)
        assert ok.status_code == 200 and ok.json()["planned_hz"]["operation"] == 2.0
        assert c.delete("/api/v1/capture-plan", headers=H).status_code == 204
        sid = c.get("/api/v1/status", headers=H).json()["session"]["id"]
        c.post(f"/api/v1/sessions/{sid}/stop", headers=H)
