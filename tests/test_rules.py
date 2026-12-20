"""B14: contextual rules and the assessment gate."""

import pytest
from pydantic import ValidationError

from toyotascan.analysis.rules import DEFAULT_RULES, RuleDef, RuleEngine, load_rules
from toyotascan.contracts import Finding, HealthAssessment
from toyotascan.recording import ReplaySession, read_session
from toyotascan.session import SimulationSession, run_to_file
from toyotascan.simulator import get_scenario

from .test_scenarios import Capture

RULES = load_rules(DEFAULT_RULES)


def findings(profile, name, duration=None, scans=None):
    cap = Capture()
    sc = get_scenario(name)
    SimulationSession(profile, sc).run(duration or sc.default_duration_s, cap, scans=scans)
    return [f for f in cap.of(Finding)]


def raised(fs, rule):
    return [f for f in fs if f.rule_id == rule and f.state == "raised"]


def test_normal_drive_raises_nothing(profile):
    assert findings(profile, "normal", 120) == []


@pytest.mark.parametrize("scenario,rule", [
    ("cold_start", "coolant.warming"),
    ("overheat", "coolant.high"),
    ("block_deviation", "battery.block_spread"),
    ("sensor_discontinuity", "battery.sensor_step"),
    ("reversed_current", "battery.current_soc_consistency"),
])
def test_each_fault_scenario_raises_its_rule(profile, scenario, rule):
    fs = findings(profile, scenario, 180 if scenario in ("cold_start", "overheat", "reversed_current") else None)
    assert raised(fs, rule), f"{rule} not raised in {scenario}"


def test_synthetic_findings_are_always_gated(profile):
    for name in ("block_deviation", "overheat", "stored_dtcs"):
        for f in findings(profile, name, 120, scans={3.0: ["obd.dtc_stored", "obd.monitor_status"]}):
            assert f.assessment is HealthAssessment.UNKNOWN
            if f.state in ("raised", "updated"):
                assert f.gate_reason and "synthetic" in f.gate_reason


def test_high_coolant_respects_persistence_and_hysteresis(profile):
    fs = findings(profile, "overheat", 180)
    (r,) = raised(fs, "coolant.high")
    assert r.value > 104 and r.t_ns - r.since_ns >= 10e9
    assert "rpm" in r.explanation and r.context["coolant"] is not None


def test_missing_block_never_feeds_spread(profile):
    # Block 15 missing: no complete sweep, so no spread conclusion at all.
    assert not raised(findings(profile, "missing_block_15"), "battery.block_spread")


def test_stale_input_turns_active_finding_unknown(profile):
    eng = RuleEngine(RULES, profile.profile_id)
    cap = Capture()
    s = SimulationSession(profile, get_scenario("cold_start"))
    s.run(15, cap)
    active = [f for f in cap.of(Finding) if f.rule_id == "coolant.warming"]
    assert active[0].state == "raised"
    from toyotascan.contracts import SessionEvent
    last = cap.of(SessionEvent)[-1]
    ev = last.model_copy(update={"kind": "signal_stale", "signal_id": "engine.coolant_temperature",
                                 "monotonic_ns": 16_000_000_000, "detail": "test"})
    for r in cap.records:
        if getattr(r, "kind", None) not in ("epoch_closed", "session_stopped"):
            eng.observe(r)
    out = eng.observe(ev)
    assert [f.state for f in out] == ["unknown"]
    assert out[0].assessment is HealthAssessment.UNKNOWN


def test_vehicle_reported_dtc_and_mil(profile):
    fs = findings(profile, "stored_dtcs", 20, scans={3.0: ["obd.dtc_stored", "obd.monitor_status"]})
    (d,) = raised(fs, "dtc.stored")
    assert d.basis == "vehicle_reported" and "P0128" in d.explanation
    (m,) = raised(fs, "mil.on")
    assert m.proposed is HealthAssessment.CRITICAL and m.assessment is HealthAssessment.UNKNOWN


def test_replay_reevaluates_rules_identically(profile, tmp_path):
    path = tmp_path / "s.jsonl.gz"
    run_to_file(profile, get_scenario("block_deviation"), path, duration_s=60)
    rec = read_session(path)
    recorded = [f.model_dump(exclude={"provenance"}) for f in rec.of_type(Finding)]
    got = []
    ReplaySession(rec, profile, rules=RuleEngine(RULES, profile.profile_id)).run([got.append])
    again = [f.model_dump(exclude={"provenance"}) for f in got if isinstance(f, Finding)]
    assert recorded and again == recorded


def test_rule_definitions_require_hysteresis():
    with pytest.raises(ValidationError):
        RuleDef(id="x.y", version="1", title="t", kind="threshold", basis="illustrative", source="s",
                signals=("a",), severity="advisory", raise_above=10, clear_below=12, explanation="e")


def test_illustrative_basis_can_never_carry_an_assessment():
    with pytest.raises(ValidationError):
        Finding(rule_id="x", rule_version="1", title="t", state="raised", proposed=HealthAssessment.ADVISORY,
                assessment=HealthAssessment.ADVISORY, basis="illustrative", explanation="e", since_ns=0, t_ns=0, epoch=1)


def test_rule_set_hash_is_stable():
    assert RULES.hash == load_rules(DEFAULT_RULES).hash and RULES.hash.startswith("sha256:")
