"""Vertical slice: synthetic coolant trace and 17-block battery sweep through
the normalization contract, plus the required failure scenarios."""

import pytest

from toyotascan.contracts import BatterySweep, Exchange, Measurement, Quality, SessionEvent
from toyotascan.session import SimulationSession
from toyotascan.simulator import SCENARIOS, get_scenario

THERMAL = {f"hv_battery.temperature.TB{i}" for i in range(1, 5)} | {"hv_battery.intake_temperature"}
BLOCKS = {f"hv_battery.block_voltage.{n:02d}" for n in range(1, 18)}


class Capture:
    def __init__(self):
        self.records = []

    def write(self, r):
        self.records.append(r)

    def of(self, cls):
        return [r for r in self.records if isinstance(r, cls)]

    def signal(self, sid):
        return [m for m in self.of(Measurement) if m.signal_id == sid]

    def events(self, kind):
        return [e for e in self.of(SessionEvent) if e.kind == kind]


def run(profile, name, duration=None, seed=1):
    cap = Capture()
    sc = get_scenario(name)
    session = SimulationSession(profile, sc, seed=seed)
    summary = session.run(duration or sc.default_duration_s, cap)  # type: ignore[arg-type]
    return cap, summary


@pytest.mark.parametrize("name", list(SCENARIOS))
def test_every_scenario_produces_contract_valid_synthetic_output(profile, name):
    cap, summary = run(profile, name, duration=30)
    assert summary.exchanges > 0
    for m in cap.of(Measurement):
        assert m.kind.value == "synthetic" and m.evidence.value == "synthetic"
        assert m.health.value == "unknown"


def test_cold_start_coolant_trace_rises(profile):
    cap, _ = run(profile, "cold_start")
    trace = [m.value for m in cap.signal("engine.coolant_temperature")]
    assert len(trace) >= 170
    assert trace[0] < 5 and max(trace) > 50
    # warms steadily while the engine runs for warm-up (first 90 s) ...
    chunks = [sum(trace[i:i + 30]) / 30 for i in range(0, 90, 30)]
    assert chunks == sorted(chunks)
    # ... and stays far above the cold start once the hybrid shuts the engine off
    assert min(trace[90:]) > 40


def test_normal_battery_sweep_is_complete_with_all_thermal_targets(profile):
    cap, summary = run(profile, "normal")
    sweeps = cap.of(BatterySweep)
    assert sweeps and all(s.complete and s.received_blocks == 17 for s in sweeps)
    seen = {m.signal_id for m in cap.of(Measurement) if m.quality is Quality.VALID}
    assert BLOCKS <= seen and THERMAL <= seen
    assert {"hv_battery.current", "hv_battery.soc"} <= seen
    # every block measurement belongs to a sweep
    assert all(m.sweep_id for m in cap.of(Measurement) if m.signal_id in BLOCKS)
    assert not summary.events.get("signal_stale")


def test_missing_block_15_makes_every_sweep_incomplete(profile):
    cap, _ = run(profile, "missing_block_15")
    sweeps = cap.of(BatterySweep)
    assert sweeps and all(not s.complete for s in sweeps)
    assert all(s.quality is Quality.INCOMPLETE and s.missing_positions == (15,) and s.received_blocks == 16
               for s in sweeps)
    b15 = cap.signal("hv_battery.block_voltage.15")
    assert b15 and all(m.quality is Quality.MISSING and m.value is None for m in b15)
    assert all(m.quality is Quality.VALID for m in cap.signal("hv_battery.block_voltage.14"))


def test_wrong_topology_is_never_a_complete_pack(profile):
    cap, _ = run(profile, "wrong_topology_14")
    sweeps = cap.of(BatterySweep)
    assert sweeps and all(s.quality is Quality.INVALID and s.declared_blocks == 14 for s in sweeps)
    assert all(s.quality_reasons[0].startswith("topology_mismatch") for s in sweeps)
    assert not any(m.signal_id in BLOCKS for m in cap.of(Measurement))


def test_stale_thermal_marks_exactly_the_thermal_signals_stale(profile):
    cap, _ = run(profile, "stale_thermal")
    stale = cap.events("signal_stale")
    assert {e.signal_id for e in stale} == THERMAL
    assert all(e.monotonic_ns > 20e9 for e in stale)
    assert not cap.events("signal_recovered")
    late = [m for m in cap.signal("hv_battery.temperature.TB3") if m.timestamps.request_started_monotonic_ns > 20e9]
    assert late and all(m.quality is Quality.MISSING for m in late)


def test_disconnect_closes_epoch_and_reconnects_with_new_epoch(profile):
    cap, summary = run(profile, "disconnect")
    assert summary.epochs == 2
    disc = cap.events("disconnected")
    assert len(disc) == 1
    stale = [e for e in cap.events("signal_stale") if e.detail == "source disconnected"]
    tracked = {m.signal_id for m in cap.of(Measurement) if m.quality is Quality.VALID}
    assert {e.signal_id for e in stale} == tracked
    after = [m for m in cap.of(Measurement) if m.timestamps.request_started_monotonic_ns > 26e9]
    assert after and all(m.provenance.epoch == 2 for m in after)
    assert {e.signal_id for e in cap.events("signal_recovered")} == tracked
    # no measurements were produced inside the outage window
    assert not [m for m in cap.of(Measurement) if 20.1e9 < m.timestamps.request_started_monotonic_ns < 26e9]


def test_truncated_reply_never_yields_valid_blocks_from_that_frame(profile):
    cap, _ = run(profile, "truncated_reply")
    bad = [s for s in cap.of(BatterySweep) if not s.complete]
    truncated = [e for e in cap.of(Exchange) if e.status.value == "truncated"]
    assert len(bad) == len(truncated) >= 10
    bad_ids = {s.sweep_id for s in bad}
    assert all(m.quality is not Quality.VALID for m in cap.of(Measurement) if m.sweep_id in bad_ids)


def test_block_deviation_is_visible_under_load(profile):
    cap, _ = run(profile, "block_deviation")
    by_sweep = {}
    for m in cap.of(Measurement):
        if m.signal_id in BLOCKS:
            by_sweep.setdefault(m.sweep_id, {})[m.signal_id] = m.value
    deviations = []
    for v in by_sweep.values():
        others = sorted(x for k, x in v.items() if k != "hv_battery.block_voltage.09")
        deviations.append(v["hv_battery.block_voltage.09"] - others[len(others) // 2])
    assert sum(deviations) / len(deviations) < -0.03
    lowest = [min(v, key=v.get) for v in by_sweep.values()]
    assert lowest.count("hv_battery.block_voltage.09") / len(lowest) > 0.5


def test_runs_are_deterministic_and_seed_dependent(profile):
    a, _ = run(profile, "normal", duration=20, seed=7)
    b, _ = run(profile, "normal", duration=20, seed=7)
    c, _ = run(profile, "normal", duration=20, seed=8)
    dump = lambda cap: [r.model_dump_json() for r in cap.records]
    assert dump(a) == dump(b)
    assert dump(a) != dump(c)
