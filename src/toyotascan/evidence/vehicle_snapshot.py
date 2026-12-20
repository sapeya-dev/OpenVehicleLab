"""Read a pinned, completed stationary WiCAN qualification capture. No transport."""
from datetime import datetime
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import stat

from pydantic import BaseModel, ConfigDict, Field

from toyotascan.diagnostics.obd import MODE01, parse_supported_pids

from .vehicle_records import RecordedVehicleSnapshot, VehicleReading

_PLAN = ("ATI", "AT@1", "ATRV", "ATDPN", "ATE0", "ATL0", "ATS0", "ATH1", "ATCAF1",
         "ATSH7DF", "ATCRA", "0100", "ATDPN", "ATDP", "010D", "010C", "0105", "010F")
_LIMIT = 65536


class _Event(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    time: str = Field(pattern=r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}[+-]\d\d:\d\d$")
    monotonic_ns: int = Field(ge=0, le=2**63 - 1)
    kind: str
    hex: str = Field(pattern=r"^([0-9a-f]{2})+$", max_length=8192)
    sha256: str


def _require(ok):
    if not ok:
        raise ValueError("inconsistent stationary capture")


def _unique(pairs):
    obj = dict(pairs)
    _require(len(obj) == len(pairs))
    return obj


def _pairs(data):
    """Reassemble TCP chunks within each exchange, preserving final receive time."""
    prior = start = None
    command = None
    pending = bytearray()
    for line in data.splitlines():
        event = _Event.model_validate(json.loads(line, object_pairs_hook=_unique))
        chunk = bytes.fromhex(event.hex)
        _require(sha256(chunk).hexdigest() == event.sha256)
        stamp = datetime.fromisoformat(event.time)
        if start is None:
            start = stamp, event.monotonic_ns
        elapsed = event.monotonic_ns - start[1]
        _require(stamp.utcoffset() == start[0].utcoffset() and elapsed <= 60_000_000_000)
        _require(abs((stamp - start[0]).total_seconds() - elapsed / 1e9) <= 0.1)
        if prior:
            _require(stamp >= prior[0] and event.monotonic_ns > prior[1])
        prior = stamp, event.monotonic_ns
        if event.kind == "tx":
            _require(command is None and chunk.endswith(b"\r"))
            command = chunk[:-1].decode("ascii")
        else:
            _require(event.kind == "rx" and command is not None)
            pending.extend(chunk)
            if b">" in pending:
                _require(pending.endswith(b"\r\r>") and pending.count(b">") == 1)
                yield command, pending[:-3].decode("ascii"), event.time
                pending.clear()
                command = None
    _require(command is None)


def _frames(reply, pid):
    frames = {}
    length = 6 if pid == 0 else MODE01[pid].decoder.required_length
    for line in reply.split("\r"):
        _require(re.fullmatch(r"7E[89A-F][A-F0-9]+", line))
        ecu = line[:3]
        frame = bytes.fromhex(line[3:])
        _require(ecu not in frames and len(frame) == length + 1 and frame[:3] == bytes((length, 65, pid)))
        frames[ecu] = frame[1:]
    _require(set(frames) == {"7E8", "7EA"})
    return dict(sorted(frames.items()))


def read_snapshot(path: Path, expected: str, sessions: Path) -> RecordedVehicleSnapshot:
    _require(path.is_absolute() and path.is_file() and not path.is_symlink()
             and not path.resolve().is_relative_to(sessions.resolve()))
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as f:
        info = os.fstat(f.fileno())
        _require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1)
        data = f.read(_LIMIT + 1)
    _require(len(data) <= _LIMIT and sha256(data).hexdigest() == expected)
    pairs = list(_pairs(data))
    _require(tuple(cmd for cmd, _, _ in pairs) == _PLAN)
    elm, voltage, support, readings = "", 0.0, {}, []
    for cmd, reply, at in pairs:
        if cmd == "ATI":
            _require(re.fullmatch(r"ELM327 v[0-9]{1,2}\.[0-9]{1,2}", reply))
            elm = reply
        elif cmd == "AT@1":
            _require(reply == "OBDII to RS232 Interpreter")
        elif cmd == "ATRV":
            _require(re.fullmatch(r"1[0-9]\.\d{1,3}V", reply))
            voltage = float(reply[:-1])
            _require(12 <= voltage <= 16)
        elif cmd == "ATDPN":
            _require(reply in ("6", "A6"))
        elif cmd == "ATDP":
            _require(re.fullmatch(r"(?:AUTO, *)?ISO 15765-4 *\(CAN 11/500\)", reply))
        elif cmd.startswith("AT"):
            _require(reply == "OK")
        elif cmd == "0100":
            support = {ecu: tuple(f"{n:02X}" for n in parse_supported_pids(b)[1])
                       for ecu, b in _frames(reply, 0).items()}
        else:
            pid = int(cmd[2:], 16)
            frames = _frames(reply, pid)
            _require(set(frames) == set(support) and all(cmd[2:] in pids for pids in support.values()))
            definition = MODE01[pid]
            d = definition.decoder
            values = {ecu: int.from_bytes(b[d.offset:], d.byte_order) * d.scale + d.add
                      for ecu, b in frames.items()}
            _require(all(d.plausible_min <= v <= d.plausible_max for v in values.values()))
            if pid == 13:
                _require(all(v == 0 for v in values.values()))
            readings.append(VehicleReading(pid=cmd[2:], received_at=at, unit=definition.unit, by_responder=values))
    return RecordedVehicleSnapshot(source="recorded_vehicle", live=False, raw_sha256=expected,
        captured_at=readings[0].received_at, elm=elm, protocol="ISO 15765-4 CAN 11-bit 500 kbit/s",
        voltage_v=voltage, supported_pids=support, readings=tuple(readings))
