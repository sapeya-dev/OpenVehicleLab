"""Regression tests for the G1/G2 gate review findings (docs/16-gate-reviews.md).

Each test reproduces a failure the independent review demonstrated, and now
expects the safe outcome.
"""

import dataclasses

import pytest

from toyotascan.contracts import (
    Exchange,
    ExchangeStatus,
    IdentityReport,
    Measurement,
    Quality,
    SourceMode,
)
from toyotascan.diagnostics.clock import VirtualClock
from toyotascan.diagnostics.elm import ElmTransport, parse_header_lines
from toyotascan.diagnostics.transport import EcuReply, TransportCapabilities, TransportResult
from toyotascan.policy import PolicyDenied, RequestPolicy
from toyotascan.recording import SessionWriter, read_session
from toyotascan.session import AcquisitionSession, SimulationSession
from toyotascan.simulator import SimulatedTransport, get_scenario
from toyotascan.simulator.elm_emulator import ElmEmulator, EmulatorStream


# -- finding 1: wrong responder ----------------------------------------------

class _WrongResponder:
    """Every physical request is answered by the hybrid ECU (7EE)."""

    capabilities = TransportCapabilities(identity="fake", framing="test")

    def __init__(self, clock):
        self.clock = clock

    def connect(self):
        return True

    def send_adapter_command(self, c):
        return "OK"

    def close(self):
        pass

    def execute(self, req):
        t = self.clock.now_ns()
        self.clock.advance(10_000_000)
        if req.payload_hex == "010C":
            body = bytes.fromhex("410C1AF8")
        elif req.payload_hex == "0904":
            body = bytes([0x49, 0x04, 0x01]) + b"SIMCAL-ENG-0001\x00"
        else:
            return TransportResult(ExchangeStatus.NO_DATA, t, self.clock.now_ns())
        return TransportResult(ExchangeStatus.OK, t, self.clock.now_ns(), (EcuReply("7EE", body),))


def test_reply_from_another_ecu_is_invalid_not_attributed(profile):
    clock = VirtualClock()
    s = AcquisitionSession(profile, _WrongResponder(clock), clock, mode=SourceMode.SIMULATION,
                           session_id="wrong-responder", record_all=False)
    recs = []
    s.sinks.append(recs.append)
    s.start()
    s.subscribe("v", ["engine.speed_rpm"])
    s.run_until(2_000_000_000)
    rpm = [r for r in recs if isinstance(r, Measurement) and r.signal_id == "engine.speed_rpm"]
    assert rpm and all(m.quality is Quality.INVALID and m.value is None for m in rpm)
    assert any("unexpected_responder: 7EE (expected 7E8)" in r for r in rpm[0].quality_reasons)
    ident = [r for r in recs if isinstance(r, IdentityReport) and r.ecu_id == "SIM-ENGINE"]
    assert ident and all(r.quality is Quality.INVALID for r in ident)


# -- finding 2: late adapter reply ----------------------------------------------

def _elm(profile, faults):
    clock = VirtualClock()
    sc = get_scenario("normal")
    sc = dataclasses.replace(sc, faults=dataclasses.replace(sc.faults, **faults))
    sim = SimulatedTransport(sc, 1, clock)
    emu = ElmEmulator(sim)
    t = ElmTransport(EmulatorStream(emu), clock)
    assert t.connect()
    policy = RequestPolicy(profile)
    for c in policy.initializers:
        t.send_adapter_command(c)
    return t, policy, sim, emu


def test_emulator_repeats_last_command_on_bare_cr(profile):
    _, _, sim, emu = _elm(profile, {})
    emu.handle("ATSH7E0")
    emu.handle("010C")
    before = len(sim.sent_requests)
    emu.handle("")
    assert len(sim.sent_requests) == before + 1 and sim.sent_requests[-1] == bytes.fromhex("010C")


def test_late_reply_never_pairs_with_a_later_request(profile):
    t, policy, sim, _ = _elm(profile, {"elm_late_reply_every_nth": 1, "elm_late_reply_delay_s": 2.4})
    rpm = policy.approve("engine.rpm", "SIM-ENGINE", bytes.fromhex("010C"))
    speed = policy.approve("vehicle.speed", "SIM-ENGINE", bytes.fromhex("010D"))
    first = t.execute(rpm)
    assert first.status is ExchangeStatus.TIMEOUT
    # From here on deliver replies on time again.
    sim.scenario = dataclasses.replace(sim.scenario, faults=dataclasses.replace(sim.scenario.faults,
                                                                                  elm_late_reply_every_nth=None))
    nxt = t.execute(speed)
    assert nxt.status is ExchangeStatus.OK and nxt.replies[0].payload[:2] == bytes.fromhex("410D")
    again = t.execute(rpm)
    assert again.status is ExchangeStatus.OK and again.replies[0].payload[:2] == bytes.fromhex("410C")
    assert any("410C" in d.replace(" ", "") for d in t.discarded), t.discarded
    # The sync never re-sent a vehicle request: one request per execute.
    assert [r.hex().upper() for r in sim.sent_requests[-3:]] == ["010C", "010D", "010C"]


def test_session_with_late_replies_keeps_values_honest(profile):
    sc = get_scenario("normal")
    sc = dataclasses.replace(sc, faults=dataclasses.replace(sc.faults, elm_late_reply_every_nth=13))
    s = SimulationSession(profile, sc, framing="elm")
    recs = []
    s.sinks.append(recs.append)
    s.run(30)
    exchanges = {r.seq: r for r in recs if isinstance(r, Exchange)}
    assert any(e.status is ExchangeStatus.TIMEOUT for e in exchanges.values())
    for m in (r for r in recs if isinstance(r, Measurement) and r.quality is Quality.VALID):
        ex = exchanges[m.exchange_seq]
        q = profile.query(m.query_id)
        assert ex.response_payload.startswith(q.response_prefix)
    # Every vehicle request on the wire is accounted for by a recorded exchange.
    assert len(s.simulated.sent_requests) == len({e.transaction for e in exchanges.values()})


# -- findings 3 and 4: integrity verdicts ------------------------------------

def _recording(profile, path):
    sim = SimulationSession(profile, get_scenario("normal"))
    with SessionWriter(path, sim.header()) as w:
        sim.run(2, w)
    return path.read_bytes()


def test_records_after_footer_are_not_verified(profile, tmp_path):
    data = _recording(profile, tmp_path / "a.jsonl")
    line = next(ln for ln in data.splitlines(keepends=True) if b'"record":"exchange"' in ln)
    (tmp_path / "b.jsonl").write_bytes(data + line)
    rec = read_session(tmp_path / "b.jsonl")
    assert rec.integrity != "verified" and "records found after footer" in rec.notes
    (tmp_path / "c.jsonl").write_bytes(data + b'{"record":"exch')
    assert read_session(tmp_path / "c.jsonl").integrity != "verified"
    assert read_session(tmp_path / "a.jsonl").integrity == "verified"


def test_footer_after_an_error_is_not_a_clean_end(profile, tmp_path):
    sim = SimulationSession(profile, get_scenario("normal"))
    with pytest.raises(KeyboardInterrupt):
        with SessionWriter(tmp_path / "e.jsonl", sim.header()) as w:
            sim.run(1, w)
            raise KeyboardInterrupt
    rec = read_session(tmp_path / "e.jsonl")
    assert rec.footer is not None and rec.footer.ended_cleanly is False
    assert rec.integrity == "unterminated"
    assert any("KeyboardInterrupt" in n for n in rec.notes)


# -- finding 5: approvals cannot be altered ----------------------------------

def test_replaced_request_cannot_carry_a_non_read_payload(profile):
    pol = RequestPolicy(profile)
    ok = pol.approve("engine.rpm", "SIM-ENGINE", bytes.fromhex("010C"))
    with pytest.raises(PolicyDenied):
        dataclasses.replace(ok, payload=b"\x04")  # clear DTCs
    with pytest.raises(PolicyDenied):
        dataclasses.replace(ok, route=("ATSH7E0",))
    with pytest.raises(PolicyDenied):
        dataclasses.replace(ok.route[0], command="ATMA")  # monitor-all is not reviewed


# -- finding 6: interrupted multi-frame ------------------------------------------

def test_single_frame_interrupting_multi_frame_is_truncation():
    p = parse_header_lines(["7E8 10 14 62 FD 01 11 22 33", "7E8 21 44 55 66 77 88 99 AA", "7E8 03 41 0C 10"])
    assert p.status is ExchangeStatus.TRUNCATED
    assert any(r.truncated and len(r.payload) == 13 for r in p.replies)


def test_first_frame_restarting_a_message_is_truncation():
    p = parse_header_lines(["7E8 10 08 41 0C 10 20 30 40", "7E8 10 08 41 0C 1A F8 00 00", "7E8 21 00 00"])
    assert p.status is ExchangeStatus.TRUNCATED
    assert any("interrupted" in x for x in p.problems)


# -- re-check findings A and B ----------------------------------------------------

class _ScriptedStream:
    """Answers each CR-terminated write with the next scripted chunk(s)."""

    def __init__(self, script):
        self.script, self.out, self.writes = list(script), bytearray(), []

    def open(self):
        pass

    def close(self):
        pass

    def write(self, data):
        self.writes.append(data)
        if data.endswith(b"\r") and self.script:
            self.out += self.script.pop(0)

    def read(self, timeout_s):
        data, self.out = bytes(self.out), bytearray()
        return data


def test_connect_does_not_learn_a_late_error_frame_as_identity():
    stream = _ScriptedStream([b"7E8 03 41 0D 00 <DATA ERROR\r\r>ELM327 v1.5\r\r>"])
    t = ElmTransport(stream, VirtualClock())
    assert t.connect() and t.identity == "ELM327 v1.5"


def test_nul_padding_between_commands_does_not_force_a_resync(profile):
    pol = RequestPolicy(profile)
    req = pol.approve("engine.rpm", "SIM-ENGINE", bytes.fromhex("010C"))
    reply = b"7E8 04 41 0C 1A F8\r\r>\x00"
    stream = _ScriptedStream([b"ELM327 v1.5\r\r>", b"OK\r\r>", b"OK\r\r>"] + [reply] * 4)
    t = ElmTransport(stream, VirtualClock())
    assert t.connect()
    t.settings.headers = True  # connect() resets settings
    for _ in range(4):
        assert t.execute(req).status is ExchangeStatus.OK
    assert sum(w.endswith(b"ATI\r") for w in stream.writes) == 1  # only the connect sync


def test_elm_fault_scenarios_default_to_elm_framing():
    from toyotascan.api.live import scenario_needs_elm

    assert scenario_needs_elm(get_scenario("elm_adversarial"))
    assert not scenario_needs_elm(get_scenario("normal"))
    assert not scenario_needs_elm(get_scenario("truncated_reply"))


def test_flush_never_labels_old_records_with_the_new_session(tmp_path):
    """Rubric finding: records still pending from a session that just ended were shipped
    under the next session's id, so its charts showed a point from the old clock."""
    import asyncio

    from toyotascan.api.live import Hub
    from toyotascan.contracts import load_profile

    from .conftest import SIM_PROFILE

    async def go():
        hub = Hub(load_profile(SIM_PROFILE), tmp_path)
        c = hub.add_client()
        hub.pending.extend([("old", {"record": "event", "kind": "session_stopped", "monotonic_ns": 21_200_000_000}),
                            ("new", {"record": "m", "signal_id": "hv_battery.current", "t_ns": 300_000_000})])
        hub.flush()
        return [c.next_message_nowait() for _ in range(c.queue.qsize())]

    msgs = asyncio.run(go())
    assert [(m["session_id"], len(m["records"])) for m in msgs] == [("old", 1), ("new", 1)]
    assert msgs[0]["seq"] < msgs[1]["seq"]
