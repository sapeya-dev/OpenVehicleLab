"""AR08 read-only synthetic engine evidence. All windows are half-open."""
from typing import Literal

from pydantic import Field, model_validator

from .records import ConfigurationEpoch, _Rec
from .workspace_records import WorkspaceInterval

DISPLAY_LIMIT = 2000


class EngineScope(_Rec):
    session_id: str = Field(min_length=1)
    connection_epoch: int = Field(ge=1)
    start_ns: int = Field(ge=0)
    end_ns: int = Field(gt=0)

    @model_validator(mode="after")
    def _ordered(self):
        if self.start_ns >= self.end_ns:
            raise ValueError("engine window must have positive duration")
        return self


class CoolantChange(_Rec):
    first_ns: int = Field(ge=0)
    last_ns: int = Field(gt=0)
    first_c: float
    last_c: float


class EngineInvestigation(_Rec):
    method: Literal["engine-operation-1"]
    scope: EngineScope
    raw_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    configuration: ConfigurationEpoch
    rotating_ready_ns: int = Field(ge=0)
    stopped_ready_ns: int = Field(ge=0)
    not_ready_ns: int = Field(ge=0)
    unknown_ns: int = Field(ge=0)
    mean_rotating_rpm: float | None
    coolant_rotating_ns: int = Field(ge=0)
    mean_rotating_c: float | None
    coolant_change: CoolantChange | None
    coolant: tuple[WorkspaceInterval, ...] = Field(max_length=DISPLAY_LIMIT)
    rpm: tuple[WorkspaceInterval, ...] = Field(max_length=DISPLAY_LIMIT)
    display_truncated: bool
    calculated_load: Literal["unavailable"]
    combustion: Literal["unsupported"]
    health_claim_allowed: Literal[False]

    @model_validator(mode="after")
    def _consistent(self):
        a, b = self.scope.start_ns, self.scope.end_ns
        if not self.configuration.synthetic or (
            self.rotating_ready_ns + self.stopped_ready_ns + self.not_ready_ns + self.unknown_ns != b - a
            or self.coolant_rotating_ns > self.rotating_ready_ns
            or bool(self.rotating_ready_ns) != (self.mean_rotating_rpm is not None)
            or bool(self.coolant_rotating_ns) != (self.mean_rotating_c is not None)
        ):
            raise ValueError("inconsistent engine coverage or source")
        c = self.coolant_change
        if c and not (a <= c.first_ns < c.last_ns < b and c.last_ns - c.first_ns <= self.coolant_rotating_ns):
            raise ValueError("coolant observations outside eligible time")
        for trace in (self.coolant, self.rpm):
            cursor = a
            for interval in trace:
                if not cursor <= interval.start_ns < interval.end_ns <= b:
                    raise ValueError("engine trace outside window or overlapping")
                cursor = interval.end_ns
        return self
