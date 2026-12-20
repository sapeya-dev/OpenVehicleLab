"""B07: generic OBD-II (SAE J1979 / ISO 15031-5) codecs.

The mode 01 table expresses the public standard scaling as typed
``ScalarDecoder`` definitions, so generic PIDs are decoded through the same
bounded decoder path as everything else. Supported-PID bitmaps and DTC
responses have dedicated parsers.

The tests check these against independently worked values, not against
values produced by this module.
"""

from __future__ import annotations

from dataclasses import dataclass

from toyotascan.contracts.profile import QueryDefinition, ScalarDecoder, SignalDefinition


@dataclass(frozen=True)
class GenericPid:
    pid: int
    signal_id: str
    name: str
    system: str
    unit: str
    decoder: ScalarDecoder


def _pid(pid: int, signal_id: str, name: str, system: str, unit: str, **dec) -> GenericPid:
    return GenericPid(pid, signal_id, name, system, unit, ScalarDecoder(**dec))


# Offsets are relative to the positive response: [0x41, PID, A, B, ...].
MODE01: dict[int, GenericPid] = {
    p.pid: p
    for p in (
        _pid(0x04, "engine.calculated_load", "Calculated engine load", "engine", "%",
             offset=2, length=1, scale=100 / 255, plausible_min=0, plausible_max=100),
        _pid(0x05, "engine.coolant_temperature", "Engine coolant temperature", "engine", "degC",
             offset=2, length=1, add=-40, plausible_min=-40, plausible_max=215),
        _pid(0x0B, "engine.intake_manifold_pressure", "Intake manifold absolute pressure", "engine", "kPa",
             offset=2, length=1, plausible_min=0, plausible_max=255),
        _pid(0x0C, "engine.speed_rpm", "Engine speed", "engine", "rpm",
             offset=2, length=2, scale=0.25, plausible_min=0, plausible_max=8000),
        _pid(0x0D, "vehicle.speed_kph", "Vehicle speed", "vehicle", "km/h",
             offset=2, length=1, plausible_min=0, plausible_max=255),
        _pid(0x0F, "engine.intake_air_temperature", "Intake air temperature", "engine", "degC",
             offset=2, length=1, add=-40, plausible_min=-40, plausible_max=215),
        _pid(0x10, "engine.maf_rate", "Mass air flow rate", "engine", "g/s",
             offset=2, length=2, scale=0.01, plausible_min=0, plausible_max=655.35),
        _pid(0x11, "engine.throttle_position", "Absolute throttle position", "engine", "%",
             offset=2, length=1, scale=100 / 255, plausible_min=0, plausible_max=100),
        _pid(0x1F, "engine.run_time", "Run time since engine start", "engine", "s",
             offset=2, length=2, plausible_min=0, plausible_max=65535),
        _pid(0x42, "vehicle.control_module_voltage", "Control module voltage", "vehicle", "V",
             offset=2, length=2, scale=0.001, plausible_min=0, plausible_max=65.535),
        _pid(0x46, "vehicle.ambient_air_temperature", "Ambient air temperature", "vehicle", "degC",
             offset=2, length=1, add=-40, plausible_min=-40, plausible_max=215),
    )
}


def generic_signal(pid: int, evidence: str, freshness_ms: int) -> SignalDefinition:
    g = MODE01[pid]
    return SignalDefinition(
        id=g.signal_id, name=g.name, system=g.system, unit=g.unit,  # type: ignore[arg-type]
        evidence=evidence, freshness_ms=freshness_ms, decoder=g.decoder,  # type: ignore[arg-type]
    )


def matches_standard(query: QueryDefinition) -> bool:
    """True when a profile's mode 01 query decodes exactly like the standard table."""
    payload = bytes.fromhex(query.request_payload)
    if len(payload) != 2 or payload[0] != 0x01 or payload[1] not in MODE01:
        return False
    g = MODE01[payload[1]]
    if query.response_prefix != f"41{payload[1]:02X}" or len(query.signals) != 1:
        return False
    s = query.signals[0]
    return s.id == g.signal_id and s.unit == g.unit and s.decoder == g.decoder


# -- supported PIDs ---------------------------------------------------------

def parse_supported_pids(payload: bytes) -> tuple[int, tuple[int, ...]]:
    """Parse ``41 <base> A B C D`` into (base, supported PIDs).

    Bit 7 of A is PID base+1; bit 0 of D is base+32 (which also announces
    whether the next range query is supported).
    """
    if len(payload) < 6 or payload[0] != 0x41 or payload[1] % 0x20 != 0:
        raise ValueError(f"not a supported-PID response: {payload.hex().upper()}")
    base = payload[1]
    bits = int.from_bytes(payload[2:6], "big")
    pids = tuple(base + i + 1 for i in range(32) if bits & (1 << (31 - i)))
    return base, pids


def next_range_supported(base: int, pids: tuple[int, ...]) -> bool:
    return (base + 0x20) in pids


# -- DTCs -----------------------------------------------------------------

_DTC_SYSTEM = "PCBU"
DTC_SERVICES = {0x03: "stored", 0x07: "pending", 0x0A: "permanent"}


def decode_dtc(two: bytes) -> str:
    """Decode a 2-byte DTC, e.g. ``01 33`` -> ``P0133``, ``C1 23`` -> ``U0123``."""
    if len(two) != 2:
        raise ValueError("DTC needs 2 bytes")
    a, b = two
    return f"{_DTC_SYSTEM[a >> 6]}{(a >> 4) & 0x3}{a & 0xF:X}{b:02X}"


@dataclass(frozen=True)
class DtcParse:
    kind: str
    codes: tuple[str, ...]
    declared_count: int | None
    problem: str | None = None


def parse_dtc_response(payload: bytes) -> DtcParse:
    """Parse a CAN (ISO 15765-4) mode 03/07/0A response.

    Layout: ``<service+0x40> <count> (<A> <B>){count}``. ``00 00`` pairs are
    padding and are ignored.
    """
    if not payload or payload[0] - 0x40 not in DTC_SERVICES:
        raise ValueError(f"not a DTC response: {payload.hex().upper()}")
    kind = DTC_SERVICES[payload[0] - 0x40]
    if len(payload) < 2:
        return DtcParse(kind, (), None, "missing DTC count")
    count = payload[1]
    body = payload[2:]
    if len(body) % 2:
        return DtcParse(kind, (), count, "odd DTC byte count")
    codes = tuple(decode_dtc(body[i:i + 2]) for i in range(0, len(body), 2) if body[i:i + 2] != b"\x00\x00")
    problem = None
    if len(codes) != count:
        problem = f"declared {count} DTCs, decoded {len(codes)}"
    return DtcParse(kind, codes, count, problem)


# -- mode 01 PID 01: monitor status ---------------------------------------

_CONTINUOUS = ("misfire", "fuel_system", "components")
_SPARK = ("catalyst", "heated_catalyst", "evaporative_system", "secondary_air", "ac_refrigerant",
          "oxygen_sensor", "oxygen_sensor_heater", "egr_vvt")
_COMPRESSION = ("nmhc_catalyst", "nox_scr", "reserved_2", "boost_pressure", "reserved_4",
                "exhaust_gas_sensor", "pm_filter", "egr_vvt")


@dataclass(frozen=True)
class MonitorStatus:
    mil_on: bool
    dtc_count: int
    ignition: str
    monitors: tuple[tuple[str, bool, bool | None], ...]  # (name, supported, complete)


def parse_monitor_status(payload: bytes) -> MonitorStatus:
    """Parse ``41 01 A B C D`` (SAE J1979). In B/D a set "incomplete" bit
    means the monitor has *not* completed."""
    if len(payload) < 6 or payload[0] != 0x41 or payload[1] != 0x01:
        raise ValueError(f"not a monitor status response: {payload.hex().upper()}")
    a, b, c, d = payload[2:6]
    compression = bool(b & 0x08)
    monitors = []
    for i, name in enumerate(_CONTINUOUS):
        supported = bool(b & (1 << i))
        monitors.append((name, supported, (not b & (1 << (i + 4))) if supported else None))
    for i, name in enumerate(_COMPRESSION if compression else _SPARK):
        if name.startswith("reserved"):
            continue
        supported = bool(c & (1 << i))
        monitors.append((name, supported, (not d & (1 << i)) if supported else None))
    return MonitorStatus(bool(a & 0x80), a & 0x7F, "compression" if compression else "spark", tuple(monitors))


# -- mode 09: identification -------------------------------------------------

def _ascii(chunk: bytes) -> str:
    return chunk.rstrip(b"\x00").decode("ascii", errors="replace").strip()


def parse_calibration_ids(payload: bytes) -> tuple[str, ...]:
    """``49 04 <count> <16 bytes per CALID>`` (ISO 15765-4 layout)."""
    if len(payload) < 3 or payload[0] != 0x49 or payload[1] != 0x04:
        raise ValueError(f"not a calibration id response: {payload.hex().upper()}")
    count, body = payload[2], payload[3:]
    if len(body) != 16 * count:
        raise ValueError(f"declared {count} calibration ids, payload has {len(body)} bytes")
    return tuple(_ascii(body[i:i + 16]) for i in range(0, len(body), 16))


def parse_vin(payload: bytes) -> str:
    """``49 02 01 <17 ASCII>``."""
    if len(payload) != 20 or payload[0] != 0x49 or payload[1] != 0x02 or payload[2] != 0x01:
        raise ValueError("not a 17-character VIN response")
    vin = payload[3:].decode("ascii", errors="replace")
    if not vin.isalnum():
        raise ValueError("VIN contains non-alphanumeric characters")
    return vin
