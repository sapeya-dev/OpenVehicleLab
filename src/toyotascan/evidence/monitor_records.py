"""Minimal public projection of a local qualification file."""
from typing import Literal

from pydantic import Field

from .records import _Rec


class MonitorSample(_Rec):
    at_ms: int = Field(ge=0)
    value: float | None


class MonitorTrace(_Rec):
    pid: Literal["0D", "0C", "05", "0F"]
    freshness_ms: int = Field(gt=0)
    samples: tuple[MonitorSample, ...] = Field(max_length=180)


class VehicleMonitor(_Rec):
    source: Literal["external_recording"] = "external_recording"
    state: Literal["waiting", "provisional", "stale", "disconnected", "sealed", "interrupted"]
    started_utc: str | None = None
    epoch: int = Field(default=0, ge=0)
    end_ms: int = Field(default=0, ge=0)
    elapsed_ms: int = Field(default=0, ge=0)
    traces: tuple[MonitorTrace, ...] = Field(default=(), max_length=4)
