"""Bounded output of a recorded generic Mode 01 qualification check."""
from typing import Literal

from pydantic import Field

from .records import _Rec


class VehicleReading(_Rec):
    pid: Literal["0D", "0C", "05", "0F"]
    received_at: str
    unit: Literal["km/h", "rpm", "degC"]
    by_responder: dict[str, float]


class RecordedVehicleSnapshot(_Rec):
    source: Literal["recorded_vehicle"]
    live: Literal[False]
    raw_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    captured_at: str
    elm: str
    protocol: Literal["ISO 15765-4 CAN 11-bit 500 kbit/s"]
    voltage_v: float
    supported_pids: dict[str, tuple[str, ...]]
    readings: tuple[VehicleReading, ...] = Field(min_length=4, max_length=4)
