"""Normalized measurement, exchange and battery-sweep contracts."""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .enums import (
    Evidence,
    ExchangeStatus,
    HealthAssessment,
    MeasurementKind,
    Quality,
    SourceMode,
    TimestampQuality,
)

HexBytes = Annotated[str, Field(pattern=r"^([0-9A-F]{2})*$")]
"""Upper-case hex with no separators, e.g. ``"4105A0"``."""


class Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class Timestamps(Frozen):
    request_started_monotonic_ns: int = Field(ge=0)
    response_completed_monotonic_ns: int = Field(ge=0)
    received_utc: str
    source_sample_time: str | None = None
    quality: TimestampQuality
    uncertainty_ms: float | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def _ordered(self) -> Timestamps:
        if self.response_completed_monotonic_ns < self.request_started_monotonic_ns:
            raise ValueError("response completed before request started")
        return self


class Provenance(Frozen):
    """Where a value came from and which definitions produced it."""

    session_id: str
    source_mode: SourceMode
    origin_mode: SourceMode = Field(
        description="Mode that acquired the raw exchanges; differs from source_mode only in replay"
    )
    epoch: int = Field(ge=1, description="Connection epoch; a reconnect starts a new one")
    profile_id: str
    profile_hash: str
    decoder_version: str
    adapter: str | None = None

    @model_validator(mode="after")
    def _origin(self) -> Provenance:
        if self.origin_mode is SourceMode.REPLAY:
            raise ValueError("origin_mode is the acquiring mode and cannot be replay")
        if self.source_mode is not SourceMode.REPLAY and self.origin_mode is not self.source_mode:
            raise ValueError("origin_mode must equal source_mode outside replay")
        return self


class Exchange(Frozen):
    """One diagnostic transaction as seen at the transport boundary.

    ``response_payload`` is the assembled diagnostic payload (service byte
    onward). Adapter framing such as the ELM ``>`` prompt is not payload.
    """

    record: Literal["exchange"] = "exchange"
    seq: int = Field(ge=0)
    epoch: int = Field(ge=1)
    query_id: str
    ecu_id: str
    request_payload: HexBytes
    status: ExchangeStatus
    response_payload: HexBytes | None = None
    responder_id: str | None = None
    detail: str | None = None
    transaction: int | None = Field(
        default=None, ge=0, description="Shared by every reply to one request (multi-ECU answers)"
    )
    raw_adapter_text: str | None = Field(
        default=None, description="Adapter text between command and prompt, when the transport is text framed"
    )
    timestamps: Timestamps

    @model_validator(mode="after")
    def _payload_matches_status(self) -> Exchange:
        has_payload = self.response_payload is not None
        if self.status in (ExchangeStatus.OK, ExchangeStatus.NEGATIVE_RESPONSE):
            if not has_payload:
                raise ValueError(f"status {self.status} requires a response payload")
        elif self.status is ExchangeStatus.TRUNCATED:
            pass  # a truncated reply may have lost everything (e.g. BUFFER FULL)
        elif has_payload:
            raise ValueError(f"status {self.status} must not carry a response payload")
        return self


class Measurement(Frozen):
    """One normalized value, or its explicit absence."""

    record: Literal["measurement"] = "measurement"
    signal_id: str
    value: float | None
    unit: str
    kind: MeasurementKind
    quality: Quality
    quality_reasons: tuple[str, ...] = ()
    evidence: Evidence
    health: HealthAssessment = HealthAssessment.UNKNOWN
    ecu_id: str
    query_id: str
    exchange_seq: int | None = Field(default=None, ge=0, description="Raw exchange reference")
    sweep_id: str | None = None
    freshness_deadline_ms: int | None = Field(default=None, gt=0)
    timestamps: Timestamps
    provenance: Provenance

    @model_validator(mode="after")
    def _contract_rules(self) -> Measurement:
        if self.quality is Quality.VALID and self.value is None:
            raise ValueError("a valid measurement must carry a value")
        if self.quality is not Quality.VALID and not self.quality_reasons:
            raise ValueError("a non-valid measurement must state why")
        simulated = self.provenance.origin_mode is SourceMode.SIMULATION
        if simulated and self.kind is not MeasurementKind.SYNTHETIC:
            raise ValueError("simulation output must be kind=synthetic")
        if self.kind is MeasurementKind.SYNTHETIC and self.evidence is not Evidence.SYNTHETIC:
            raise ValueError("synthetic values can never carry vehicle evidence")
        if self.evidence is Evidence.SYNTHETIC and self.kind is not MeasurementKind.SYNTHETIC:
            raise ValueError("synthetic evidence is reserved for synthetic values")
        if self.evidence in (Evidence.SYNTHETIC, Evidence.CANDIDATE, Evidence.OBSERVED):
            if self.health is not HealthAssessment.UNKNOWN:
                raise ValueError(f"evidence {self.evidence} cannot support a health assessment")
        if self.quality is not Quality.VALID and self.health is not HealthAssessment.UNKNOWN:
            raise ValueError("health requires a valid measurement")
        return self


class BatterySweep(Frozen):
    """One battery block-voltage sweep and its completeness verdict.

    A sweep is ``complete`` only when every expected block position was
    received with a valid value; anything else must not be presented as a
    complete-pack reading.
    """

    record: Literal["battery_sweep"] = "battery_sweep"
    sweep_id: str
    exchange_seq: int | None = Field(default=None, ge=0)
    expected_blocks: int = Field(gt=0)
    declared_blocks: int | None = Field(default=None, ge=0)
    received_blocks: int = Field(ge=0)
    missing_positions: tuple[int, ...] = ()
    complete: bool
    span_ms: float = Field(ge=0)
    source_atomicity: Literal["single_response", "multi_response", "synthetic_scenario"]
    quality: Quality
    quality_reasons: tuple[str, ...] = ()
    health: HealthAssessment = HealthAssessment.UNKNOWN
    timestamps: Timestamps
    provenance: Provenance

    @model_validator(mode="after")
    def _completeness(self) -> BatterySweep:
        if self.complete:
            if self.received_blocks != self.expected_blocks or self.missing_positions:
                raise ValueError("a complete sweep must contain every expected block")
            if self.quality is not Quality.VALID:
                raise ValueError("a complete sweep must be valid")
        elif self.quality is Quality.VALID:
            raise ValueError("an incomplete sweep cannot be valid")
        if self.quality is not Quality.VALID and not self.quality_reasons:
            raise ValueError("a non-valid sweep must state why")
        if not self.complete and self.health is not HealthAssessment.UNKNOWN:
            raise ValueError("no pack assessment from an incomplete sweep")
        return self


class SessionEvent(Frozen):
    """Connection, epoch and quality-transition events."""

    record: Literal["event"] = "event"
    kind: Literal[
        "session_started",
        "connected",
        "disconnected",
        "connect_attempt",
        "epoch_closed",
        "signal_stale",
        "signal_recovered",
        "policy_denied",
        "scan_requested",
        "scan_completed",
        "vehicle_unresponsive",
        "vehicle_responsive",
        "identity_checked",
        "identity_mismatch",
        "recording_failed",
        "bookmark",
        "session_stopped",
        "capture_plan_applied",
        "capture_plan_changed",
        "capture_plan_report",
        "event_window",
    ]
    epoch: int = Field(ge=0)
    monotonic_ns: int = Field(ge=0)
    wall_utc: str
    signal_id: str | None = None
    detail: str | None = None


class DtcReport(Frozen):
    """One responder's answer to a DTC read (mode 03/07/0A).

    No reply is not the same as "no codes": a missing reply is reported with
    quality ``missing`` and no codes; an explicit zero-count reply is valid.
    """

    record: Literal["dtc_report"] = "dtc_report"
    query_id: str
    exchange_seq: int | None = Field(default=None, ge=0)
    service: Literal["stored", "pending", "permanent"]
    ecu_id: str
    responder_id: str | None = None
    codes: tuple[str, ...] = ()
    declared_count: int | None = None
    quality: Quality
    quality_reasons: tuple[str, ...] = ()
    timestamps: Timestamps
    provenance: Provenance

    @model_validator(mode="after")
    def _rules(self) -> DtcReport:
        if self.quality is not Quality.VALID:
            if not self.quality_reasons:
                raise ValueError("a non-valid DTC report must state why")
            if self.codes:
                raise ValueError("codes may only be reported from a valid reply")
        return self


class SupportedPidReport(Frozen):
    """Supported mode 01 PIDs announced by one responder for one range."""

    record: Literal["supported_pids"] = "supported_pids"
    query_id: str
    exchange_seq: int | None = Field(default=None, ge=0)
    ecu_id: str
    responder_id: str | None = None
    base: int = Field(ge=0, le=0xE0)
    pids: tuple[int, ...] = ()
    quality: Quality
    quality_reasons: tuple[str, ...] = ()
    timestamps: Timestamps
    provenance: Provenance

    @model_validator(mode="after")
    def _rules(self) -> SupportedPidReport:
        if self.quality is not Quality.VALID and (self.pids or not self.quality_reasons):
            raise ValueError("a non-valid PID report carries no PIDs and must state why")
        return self


class IdentityReport(Frozen):
    """Identification read from one responder (mode 09 calibration ids or VIN).

    VIN values are private: sessions that contain one say so, and exports
    redact it.
    """

    record: Literal["identity_report"] = "identity_report"
    query_id: str
    exchange_seq: int | None = Field(default=None, ge=0)
    kind: Literal["calibration_id", "vin"]
    ecu_id: str
    responder_id: str | None = None
    values: tuple[str, ...] = ()
    quality: Quality
    quality_reasons: tuple[str, ...] = ()
    timestamps: Timestamps
    provenance: Provenance

    @model_validator(mode="after")
    def _rules(self) -> IdentityReport:
        if self.quality is not Quality.VALID and (self.values or not self.quality_reasons):
            raise ValueError("a non-valid identity report carries no values and must state why")
        return self


class Monitor(Frozen):
    name: str
    supported: bool
    complete: bool | None = Field(description="None when the monitor is not supported")


class MonitorStatusReport(Frozen):
    """Mode 01 PID 01: MIL, stored-DTC count and readiness monitors."""

    record: Literal["monitor_status"] = "monitor_status"
    query_id: str
    exchange_seq: int | None = Field(default=None, ge=0)
    ecu_id: str
    responder_id: str | None = None
    mil_on: bool | None = None
    dtc_count: int | None = None
    ignition: Literal["spark", "compression"] | None = None
    monitors: tuple[Monitor, ...] = ()
    quality: Quality
    quality_reasons: tuple[str, ...] = ()
    timestamps: Timestamps
    provenance: Provenance

    @model_validator(mode="after")
    def _rules(self) -> MonitorStatusReport:
        if self.quality is not Quality.VALID and (self.monitors or not self.quality_reasons):
            raise ValueError("a non-valid monitor report carries no monitors and must state why")
        return self


class Finding(Frozen):
    """Output of one health rule at one moment.

    ``proposed`` is what the rule computed. ``assessment`` is what the
    product may state: it stays ``unknown`` unless every input is
    cross-validated vehicle data and the rule basis is not illustrative.
    """

    record: Literal["finding"] = "finding"
    rule_id: str
    rule_version: str
    title: str
    state: Literal["raised", "updated", "cleared", "unknown"]
    proposed: HealthAssessment
    assessment: HealthAssessment
    basis: Literal["illustrative", "oem", "observed", "user", "vehicle_reported"]
    gate_reason: str | None = None
    signals: tuple[str, ...]
    value: float | None = None
    unit: str | None = None
    threshold: float | None = None
    explanation: str
    context: dict[str, float | str | None] = Field(default_factory=dict)
    since_ns: int = Field(ge=0)
    t_ns: int = Field(ge=0)
    epoch: int = Field(ge=0)

    @model_validator(mode="after")
    def _gate(self) -> Finding:
        if self.basis == "illustrative" and self.assessment is not HealthAssessment.UNKNOWN:
            raise ValueError("illustrative rules cannot produce a health assessment")
        if self.assessment is HealthAssessment.UNKNOWN and self.proposed is not HealthAssessment.UNKNOWN \
                and not self.gate_reason:
            raise ValueError("a gated finding must say why its assessment is unknown")
        return self
