"""Synthetic ECUs and the direct (unframed) simulated transport.

The transport only accepts requests minted by :class:`RequestPolicy`, counts
every send, and has no path to real hardware. ``elm_emulator`` wraps the
same ECU network in ELM327-style text framing.
"""

from __future__ import annotations

import random
import struct

from toyotascan.contracts import ExchangeStatus
from toyotascan.contracts.profile import FUNCTIONAL
from toyotascan.diagnostics.transport import EcuReply, TransportCapabilities, TransportResult
from toyotascan.policy import ApprovedAdapterCommand, ApprovedRequest, PolicyDenied

from .model import VehicleModel, VehicleState, block_millivolts, encode_u8_offset40
from .scenarios import Scenario

# Simulator addressing. 7E0/7E8 is the standard ISO 15765-4 engine pair;
# 7E6/7EE is invented for the synthetic battery ECU.
ECU_ADDRESSES = {"SIM-ENGINE": ("7E0", "7E8"), "SIM-HV": ("7E6", "7EE")}
FUNCTIONAL_ID = "7DF"

_SUPPORTED = {0x00: (0x01, 0x05, 0x0C, 0x0D, 0x0F, 0x20), 0x20: (0x40,), 0x40: (0x42, 0x46)}
DEFAULT_CALIBRATION_IDS = {"SIM-ENGINE": "SIMCAL-ENG-0001", "SIM-HV": "SIMCAL-HV-0001"}
SYNTHETIC_VIN = "SYNTHVN0000000001"  # invented; not a real vehicle identifier
_DTC_KIND = {0x03: "stored", 0x07: "pending", 0x0A: "permanent"}


def encode_dtc(code: str) -> bytes:
    system = "PCBU".index(code[0])
    a = (system << 6) | (int(code[1]) << 4) | int(code[2], 16)
    return bytes([a, int(code[3:5], 16)])


def _bitmap(pids) -> bytes:
    bits = 0
    for p in pids:
        bits |= 1 << (31 - ((p - 1) % 32))
    return bits.to_bytes(4, "big")


class SyntheticEcuNetwork:
    """Answers requests from the current vehicle state.

    ``respond`` returns ``None`` when an ECU stays silent, and a negative
    response (0x7F, service, 0x11 serviceNotSupported) for unknown services
    addressed to it physically.
    """

    def __init__(self, scenario: Scenario, model: VehicleModel):
        self.scenario = scenario
        self.model = model

    def ecus_for(self, ecu_id: str) -> list[str]:
        return list(ECU_ADDRESSES) if ecu_id == FUNCTIONAL else [ecu_id]

    def respond(self, ecu: str, request: bytes, s: VehicleState, functional: bool) -> bytes | None:
        f = self.scenario.faults
        if not request:
            return None
        service = request[0]
        if service in _DTC_KIND and len(request) == 1:
            codes = f.dtcs.get(ecu, {}).get(_DTC_KIND[service], ())
            return bytes([service + 0x40, len(codes)]) + b"".join(encode_dtc(c) for c in codes)
        if service == 0x09 and len(request) == 2 and request[1] == 0x04:
            calid = f.calibration_ids.get(ecu, DEFAULT_CALIBRATION_IDS[ecu]).encode("ascii")[:16]
            return bytes([0x49, 0x04, 0x01]) + calid.ljust(16, b"\x00")
        if ecu == "SIM-ENGINE" and service == 0x09 and len(request) == 2 and request[1] == 0x02:
            return bytes([0x49, 0x02, 0x01]) + SYNTHETIC_VIN.encode("ascii")
        if ecu == "SIM-ENGINE" and service == 0x01 and len(request) == 2:
            pid = request[1]
            if pid == 0x01:
                stored = f.dtcs.get(ecu, {}).get("stored", ())
                a = (0x80 if stored else 0x00) | len(stored)
                return bytes([0x41, 0x01, a, 0x07, 0xE5, f.incomplete_monitors & 0xE5])
            if pid in _SUPPORTED:
                return bytes([0x41, pid]) + _bitmap(_SUPPORTED[pid])
            if pid == 0x05:
                return bytes([0x41, 0x05, encode_u8_offset40(s.coolant_c)])
            if pid == 0x0C:
                raw = max(0, min(0xFFFF, int(round(s.rpm * 4))))
                return bytes([0x41, 0x0C]) + raw.to_bytes(2, "big")
            if pid == 0x0D:
                return bytes([0x41, 0x0D, max(0, min(255, int(round(s.speed_kph))))])
            if pid == 0x0F:
                return bytes([0x41, 0x0F, encode_u8_offset40(self.scenario.conditions.ambient_c + 6.0)])
            if pid == 0x42:
                mv = 14100 if s.engine_on else 13800
                return bytes([0x41, 0x42]) + mv.to_bytes(2, "big")
            if pid == 0x46:
                return bytes([0x41, 0x46, encode_u8_offset40(self.scenario.conditions.ambient_c)])
            return None  # unsupported mode 01 PIDs are silent
        if ecu == "SIM-HV" and service == 0x22 and len(request) == 3:
            did = request[1:3]
            if did == b"\xFD\x01":
                volts = list(s.block_voltages)
                for block, (window, offset) in f.block_steps.items():
                    if window.contains(s.t_s):
                        volts[block - 1] += offset
                if f.swapped_blocks:
                    i, j = (x - 1 for x in f.swapped_blocks)
                    volts[i], volts[j] = volts[j], volts[i]
                count = f.declared_block_count or len(volts)
                volts = volts[:count] + [volts[-1]] * max(0, count - len(volts))
                items = [0xFFFF if n in f.missing_blocks else block_millivolts(v) for n, v in enumerate(volts, 1)]
                return bytes([0x62, 0xFD, 0x01, count]) + b"".join(i.to_bytes(2, "big") for i in items)
            if did == b"\xFD\x02":
                raw = list(s.battery_temps_c) + [s.intake_c]
                for name, (window, delta) in f.sensor_steps.items():
                    if window.contains(s.t_s):
                        idx = ("TB1", "TB2", "TB3", "TB4", "intake").index(name)
                        raw[idx] += delta
                temps = [encode_u8_offset40(t) for t in raw]
                return bytes([0x62, 0xFD, 0x02, *temps])
            if did == b"\xFD\x03":
                sign = -1 if f.reversed_current else 1
                current = max(-32767, min(32767, int(round(sign * s.current_a * 10))))
                soc = max(0, min(254, int(round(s.soc_pct * 2))))
                return bytes([0x62, 0xFD, 0x03]) + struct.pack(">h", current) + bytes([soc])
            if did == b"\xFD\x04":
                # Invented simulator-only READY observation, independent of RPM.
                # Vehicle-off windows are silent earlier in answer(), not reported as READY.
                return bytes([0x62, 0xFD, 0x04, 1])
            return bytes([0x7F, 0x22, 0x31])  # requestOutOfRange
        if functional:
            return None
        return bytes([0x7F, service, 0x11])


class SimulatedTransport:
    """In-memory transport over :class:`SyntheticEcuNetwork` (assembled payloads)."""

    capabilities = TransportCapabilities(identity="simulated-transport/0.2", framing="assembled-payload")
    adapter_identity = capabilities.identity

    def __init__(self, scenario: Scenario, seed: int, clock):
        self.scenario = scenario
        self.clock = clock
        self.model = VehicleModel(scenario.conditions, seed)
        self.network = SyntheticEcuNetwork(scenario, self.model)
        self._rng = random.Random(seed ^ 0x5EED)
        self._counts: dict[str, int] = {}
        self.sent_requests: list[bytes] = []
        self.sent_adapter_commands: list[str] = []
        self.connected = False

    def link_down(self, t_ns: int) -> bool:
        return any(w.contains(t_ns / 1e9) for w in self.scenario.faults.disconnects)

    def connect(self) -> bool:
        self.connected = not self.link_down(self.clock.now_ns())
        return self.connected

    def close(self) -> None:
        self.connected = False

    def send_adapter_command(self, cmd: ApprovedAdapterCommand) -> str:
        if not isinstance(cmd, ApprovedAdapterCommand):
            raise PolicyDenied("transport accepts only approved adapter commands", subject=repr(cmd))
        self.sent_adapter_commands.append(cmd.command)
        return "OK"

    def latency_ns(self, payload: bytes) -> int:
        base_ms = 55.0 if payload[:1] == b"\x22" else 30.0
        return int((base_ms + self._rng.uniform(0, 20.0)) * 1e6)

    def answer(self, ecu_id: str, request: bytes, t_ns: int, duration_ns: int):
        """Shared by the direct transport and the ELM emulator.

        Returns (status, replies, extra_ns, detail).
        """
        f = self.scenario.faults
        key = request.hex().upper()
        state = self.model.advance_to((t_ns + duration_ns / 2) / 1e9)
        window = f.no_data_requests.get(key)
        if any(w.contains(t_ns / 1e9) for w in f.vehicle_off) or (window and window.contains(t_ns / 1e9)):
            return ExchangeStatus.NO_DATA, (), 50_000_000, "NO DATA"
        functional = ecu_id == FUNCTIONAL
        replies = []
        for ecu in self.network.ecus_for(ecu_id):
            payload = self.network.respond(ecu, request, state, functional)
            if payload is not None:
                replies.append(EcuReply(ECU_ADDRESSES[ecu][1], payload))
        if not replies:
            return ExchangeStatus.NO_DATA, (), 50_000_000, "NO DATA"
        n = self._counts.get(key, 0) + 1
        self._counts[key] = n
        every = f.truncate_every_nth.get(key)
        if every and n % every == 0:
            r = replies[0]
            replies[0] = EcuReply(r.responder_id, r.payload[:-5], truncated=True)
            return ExchangeStatus.TRUNCATED, tuple(replies), 0, "multi-frame reply cut short"
        if len(replies) == 1 and replies[0].payload[:1] == b"\x7F":
            return ExchangeStatus.NEGATIVE_RESPONSE, tuple(replies), 0, None
        return ExchangeStatus.OK, tuple(replies), 0, None

    def execute(self, req: ApprovedRequest) -> TransportResult:
        if not isinstance(req, ApprovedRequest):
            raise PolicyDenied("transport accepts only approved requests", subject=repr(req))
        started = self.clock.now_ns()
        if not self.connected or self.link_down(started):
            self.connected = False
            self.clock.advance(5_000_000)
            return TransportResult(ExchangeStatus.DISCONNECTED, started, self.clock.now_ns(), detail="link down")
        self.sent_requests.append(req.payload)
        duration = self.latency_ns(req.payload)
        status, replies, extra, detail = self.answer(req.ecu_id, req.payload, started, duration)
        self.clock.advance(duration + extra)
        return TransportResult(status, started, self.clock.now_ns(), replies, detail=detail)
