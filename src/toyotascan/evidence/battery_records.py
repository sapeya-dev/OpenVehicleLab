"""AR07 versioned offline battery evidence shared by analysis, API and UI.

No result in this contract authorizes a vehicle operation or a health verdict.
Intervals are half-open and belong to one source and connection epoch. Display
limits never limit the original observations used for numerical summaries.
"""
from __future__ import annotations

from typing import Literal

from pydantic import Field, model_validator

from .records import ConfigurationEpoch, RawRef, _Rec, content_digest

BATTERY_METHOD = "battery-investigation-1"
Direction = Literal["charge", "discharge", "rest"]


class BatteryScope(_Rec):
    session_id: str
    connection_epoch: int = Field(ge=1)
    start_ns: int = Field(ge=0)
    end_ns: int = Field(ge=0)

    @model_validator(mode="after")
    def _bounds(self):
        if self.end_ns <= self.start_ns:
            raise ValueError("battery scope must have positive duration")
        return self

    @property
    def duration_s(self) -> float:
        return (self.end_ns - self.start_ns) / 1e9


class BatteryCoverage(_Rec):
    scope_s: float = Field(gt=0)
    eligible_s: float = Field(ge=0)
    fraction: float = Field(ge=0, le=1)

    @model_validator(mode="after")
    def _coverage(self):
        if self.eligible_s > self.scope_s + 1e-8 or abs(self.fraction - self.eligible_s / self.scope_s) > 1e-7:
            raise ValueError("coverage must use the full requested duration")
        return self


class BatteryInterval(_Rec):
    start_ns: int = Field(ge=0)
    end_ns: int = Field(ge=0)
    sweep_id: str
    voltages_v: tuple[float, ...]
    residuals_mv: tuple[float, ...]

    @model_validator(mode="after")
    def _interval(self):
        if self.end_ns <= self.start_ns or len(self.voltages_v) != len(self.residuals_mv):
            raise ValueError("invalid battery interval")
        return self


class BatteryTraceInterval(_Rec):
    start_ns: int = Field(ge=0)
    end_ns: int = Field(ge=0)
    value: float

    @model_validator(mode="after")
    def _bounds(self):
        if self.end_ns <= self.start_ns:
            raise ValueError("trace interval must have positive duration")
        return self


class BatteryTrace(_Rec):
    signal_id: str
    unit: str
    intervals: tuple[BatteryTraceInterval, ...]
    display_truncated: bool = False


class BatteryResidual(_Rec):
    block: int = Field(ge=1)
    direction: Direction
    current_band: str
    coverage: BatteryCoverage
    mean_mv: float | None
    min_mv: float | None
    max_mv: float | None
    absence_reason: str | None = None


class BatterySlope(_Rec):
    block: int = Field(ge=1)
    direction: Literal["charge", "discharge"]
    soc_band: str
    temperature_band: str
    coverage: BatteryCoverage
    current_range_a: float = Field(ge=0)
    slope_mv_per_a: float | None
    fit_rmse_mv: float | None
    absence_reason: str | None = None
    interpretation: str = "Derived relative load response; not internal resistance or a health estimate."


class BatteryThermal(_Rec):
    metric: Literal["temperature_spread", "battery_minus_intake"]
    unit: Literal["degC"] = "degC"
    coverage: BatteryCoverage
    mean: float | None
    minimum: float | None
    maximum: float | None
    absence_reason: str | None = None


class BatteryStratum(_Rec):
    direction: Direction
    current_band: str
    soc_band: str
    temperature_band: str
    eligible_s: float = Field(gt=0)
    residual_mean_mv: tuple[float, ...]


class BatteryInvestigation(_Rec):
    format: Literal["toyotascan.battery-investigation"] = "toyotascan.battery-investigation"
    format_version: Literal[1] = 1
    method_version: Literal["battery-investigation-1"] = BATTERY_METHOD
    source: RawRef
    configuration: ConfigurationEpoch
    scope: BatteryScope
    block_ids: tuple[int, ...]
    voltage_coverage: BatteryCoverage
    sweeps_total: int = Field(ge=0)
    sweeps_used: int = Field(ge=0)
    excluded_sweeps: dict[str, int]
    intervals: tuple[BatteryInterval, ...]
    traces: tuple[BatteryTrace, ...]
    display_truncated: bool = False
    residuals: tuple[BatteryResidual, ...]
    slopes: tuple[BatterySlope, ...]
    thermal: tuple[BatteryThermal, ...]
    strata: tuple[BatteryStratum, ...]
    limitations: tuple[str, ...]
    health_claim_allowed: Literal[False] = False

    @model_validator(mode="after")
    def _consistent(self):
        if self.source.session_id != self.scope.session_id:
            raise ValueError("battery scope and source differ")
        if (self.source.profile_hash, self.source.decoder_version) != (self.configuration.profile_hash, self.configuration.decoder_version):
            raise ValueError("battery source and configuration differ")
        if self.source.source_mode != "simulation" or not self.configuration.synthetic:
            raise ValueError("this battery method supports synthetic evidence only")
        if len(set(self.block_ids)) != len(self.block_ids) or any(b < 1 for b in self.block_ids):
            raise ValueError("battery block identities must be unique positive positions")
        if self.sweeps_used > self.sweeps_total or any(v < 0 for v in self.excluded_sweeps.values()):
            raise ValueError("invalid battery sweep accounting")
        if abs(self.voltage_coverage.scope_s - self.scope.duration_s) > 1e-8:
            raise ValueError("battery coverage scope differs from requested interval")
        for value in (*self.residuals, *self.slopes, *self.thermal):
            if abs(value.coverage.scope_s - self.scope.duration_s) > 1e-8:
                raise ValueError("metric coverage differs from requested interval")
        if any(value.block not in self.block_ids for value in (*self.residuals, *self.slopes)):
            raise ValueError("summary names an unsupported block")
        if len({t.signal_id for t in self.traces}) != len(self.traces):
            raise ValueError("duplicate trace identity")
        keys = [(s.direction, s.current_band, s.soc_band, s.temperature_band) for s in self.strata]
        if len(set(keys)) != len(keys) or sum(s.eligible_s for s in self.strata) > self.scope.duration_s + 1e-7:
            raise ValueError("comparison strata duplicate or exceed scope")
        for intervals in [self.intervals, *(t.intervals for t in self.traces)]:
            end = self.scope.start_ns
            for interval in intervals:
                if not self.scope.start_ns <= interval.start_ns < interval.end_ns <= self.scope.end_ns or interval.start_ns < end:
                    raise ValueError("display intervals overlap or cross the requested scope")
                end = interval.end_ns
        if any(len(i.voltages_v) != len(self.block_ids) for i in self.intervals):
            raise ValueError("display interval block count differs")
        if any(len(s.residual_mean_mv) != len(self.block_ids) for s in self.strata):
            raise ValueError("comparison stratum block count differs")
        return self


class BatteryBlockDifference(_Rec):
    block: int = Field(ge=1)
    comparison_mean_mv: float
    symptom_mean_mv: float
    difference_mv: float


class BatteryComparison(_Rec):
    status: Literal["comparable", "insufficient_support"]
    common_support_s: float = Field(ge=0)
    comparison_fraction: float = Field(ge=0, le=1)
    symptom_fraction: float = Field(ge=0, le=1)
    matched_strata: int = Field(ge=0)
    differences: tuple[BatteryBlockDifference, ...]
    reasons: tuple[str, ...]
    method: str = "Shared direction/current/SOC/temperature bands weighted by the smaller eligible duration."
    health_claim_allowed: Literal[False] = False

    @model_validator(mode="after")
    def _abstain(self):
        if self.status == "insufficient_support" and (self.differences or not self.reasons):
            raise ValueError("insufficient support requires a reason and no comparative values")
        return self


class BatteryCaseEvidence(_Rec):
    format: Literal["toyotascan.battery-case"] = "toyotascan.battery-case"
    format_version: Literal[1] = 1
    case_id: str = Field(pattern=r"^case-[a-f0-9]{24}$")
    case_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    comparison_window_id: str
    symptom_window_id: str
    comparison: BatteryInvestigation
    symptom: BatteryInvestigation
    assessment: BatteryComparison
    health_claim_allowed: Literal[False] = False


def battery_digest(value: _Rec) -> str:
    return content_digest(value)
