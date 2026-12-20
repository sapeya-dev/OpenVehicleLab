"""Vehicle profile contract with a small typed decoder model.

Profiles are reviewed, immutable data. Decoders are restricted to bounded
byte extraction, byte order, signedness, affine scaling and explicit
sentinels. There is no expression evaluation.

Offsets are relative to the start of the assembled response payload,
*including* the positive-response service byte (``offset_base``).
"""

from __future__ import annotations

import hashlib
import json
from typing import Annotated, Literal, Union

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .enums import Evidence, ProfileKind
from .measurement import HexBytes

MAX_PAYLOAD_BYTES = 4096
SignalId = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]*(\.[A-Za-z0-9_]+)+$")]


class Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class _NumericEncoding(Frozen):
    byte_order: Literal["big", "little"] = "big"
    signed: bool = False
    scale: float = 1.0
    add: float = 0.0
    sentinels: tuple[int, ...] = Field(
        default=(), description="Raw integer values that mean 'not available'"
    )
    plausible_min: float | None = None
    plausible_max: float | None = None

    @model_validator(mode="after")
    def _range(self):
        if (
            self.plausible_min is not None
            and self.plausible_max is not None
            and self.plausible_min > self.plausible_max
        ):
            raise ValueError("plausible_min exceeds plausible_max")
        if self.scale == 0:
            raise ValueError("scale must be non-zero")
        return self


class ScalarDecoder(_NumericEncoding):
    op: Literal["scalar"] = "scalar"
    offset: int = Field(ge=0, lt=MAX_PAYLOAD_BYTES)
    length: int = Field(ge=1, le=4)

    @model_validator(mode="after")
    def _bounds(self):
        if self.offset + self.length > MAX_PAYLOAD_BYTES:
            raise ValueError("scalar decoder exceeds maximum payload size")
        return self

    @property
    def required_length(self) -> int:
        return self.offset + self.length


class BlockArrayDecoder(_NumericEncoding):
    """A counted array of equally sized items, e.g. battery block voltages.

    The declared count byte is read from the payload and checked against the
    profile topology by the normalizer; the decoder never assumes it.
    """

    op: Literal["block_array"] = "block_array"
    count_offset: int = Field(ge=0, lt=MAX_PAYLOAD_BYTES)
    first_item_offset: int = Field(ge=0, lt=MAX_PAYLOAD_BYTES)
    item_length: int = Field(ge=1, le=4)
    topology_ref: Literal["battery.block_count"] = "battery.block_count"
    signal_id_template: str = Field(pattern=r"^[a-z][a-z0-9_.]*\{n:02d\}$")

    @model_validator(mode="after")
    def _layout(self):
        if self.first_item_offset <= self.count_offset:
            raise ValueError("items must follow the count byte")
        return self


Decoder = Annotated[Union[ScalarDecoder, BlockArrayDecoder], Field(discriminator="op")]


class SignalDefinition(Frozen):
    id: SignalId
    name: str
    system: Literal["engine", "hv_battery", "vehicle", "hybrid"]
    unit: str
    evidence: Evidence
    freshness_ms: int = Field(gt=0, description="Age after which the last value is stale")
    decoder: Decoder


CanId = Annotated[str, Field(pattern=r"^([0-9A-F]{3}|[0-9A-F]{8})$")]
FUNCTIONAL = "FUNCTIONAL"
"""Pseudo-ECU id for queries sent to the functional (broadcast) request address."""


class EcuRoute(Frozen):
    id: str = Field(pattern=r"^[A-Za-z0-9_-]+$")
    description: str
    request_id: CanId | None = Field(default=None, description="CAN request identifier (hex)")
    response_id: CanId | None = Field(default=None, description="CAN response identifier (hex)")

    @model_validator(mode="after")
    def _pair(self):
        if (self.request_id is None) != (self.response_id is None):
            raise ValueError("request_id and response_id must be given together")
        if self.id == FUNCTIONAL:
            raise ValueError(f"{FUNCTIONAL} is reserved")
        return self


QueryCodec = Literal[
    "signals", "obd_supported_pids", "obd_dtcs", "obd_monitor_status", "obd_calibration_ids", "obd_vin"
]


class QueryDefinition(Frozen):
    id: str = Field(pattern=r"^[a-z][a-z0-9_.]*$")
    ecu: str = Field(description=f"ECU route id, or {FUNCTIONAL} for the functional address")
    request_payload: HexBytes = Field(min_length=2)
    response_prefix: HexBytes = Field(min_length=2, description="Expected positive-response prefix")
    min_response_length: int = Field(ge=1, le=MAX_PAYLOAD_BYTES)
    schedule: Literal["periodic", "on_demand"] = "periodic"
    rate_hz: float | None = Field(default=None, gt=0, le=20, description="Maximum rate for periodic queries")
    priority: Literal["high", "normal", "low"] = "normal"
    codec: QueryCodec = "signals"
    signals: tuple[SignalDefinition, ...] = ()

    @model_validator(mode="after")
    def _consistent(self):
        prefix_len = len(self.response_prefix) // 2
        if self.min_response_length < prefix_len:
            raise ValueError("min_response_length shorter than response_prefix")
        if self.schedule == "periodic" and self.rate_hz is None:
            raise ValueError("periodic queries need rate_hz")
        if self.schedule == "on_demand" and self.rate_hz is not None:
            raise ValueError("on-demand queries have no rate")
        if self.codec == "signals":
            if not self.signals:
                raise ValueError("codec 'signals' needs at least one signal")
        elif self.signals or self.schedule != "on_demand":
            raise ValueError(f"codec {self.codec!r} is on-demand and defines no signals")
        for s in self.signals:
            if isinstance(s.decoder, ScalarDecoder) and s.decoder.required_length > self.min_response_length:
                raise ValueError(f"{s.id}: decoder reads past min_response_length")
        return self


class IdentityCheck(Frozen):
    """Expected calibration ids for one ECU. A mismatch puts the session in
    generic mode: queries for that ECU that are not generic OBD are disabled."""

    query_id: str
    ecu: str
    expected: tuple[str, ...] = Field(min_length=1)


class BatteryTopology(Frozen):
    chemistry: str
    block_count: int = Field(gt=0, le=64)
    modules_per_block: int = Field(gt=0)
    thermal_targets: tuple[str, ...]
    intake_temperature: bool


class Topology(Frozen):
    battery: BatteryTopology | None = None


class VehicleIdentity(Frozen):
    make: str
    model: str
    model_year: int
    market: str
    synthetic: bool = Field(description="True when this identity describes no physical vehicle")


class SourceRecord(Frozen):
    id: str
    description: str
    license: str | None = None


class VehicleProfile(Frozen):
    schema_version: Literal["1"] = "1"
    profile_id: str = Field(pattern=r"^[a-z0-9_.-]+$")
    profile_version: str
    kind: ProfileKind
    runtime_eligible: bool = False
    live_enabled: bool = False
    identity: VehicleIdentity
    topology: Topology
    adapter_initializers: tuple[str, ...] = ()
    functional_request_id: CanId | None = Field(default=None, description="Functional (broadcast) request id")
    identity_checks: tuple[IdentityCheck, ...] = ()
    ecus: tuple[EcuRoute, ...] = Field(min_length=1)
    queries: tuple[QueryDefinition, ...] = Field(min_length=1)
    sources: tuple[SourceRecord, ...] = ()
    notes: str | None = None

    @model_validator(mode="after")
    def _rules(self) -> VehicleProfile:
        ecu_ids = {e.id for e in self.ecus}
        if len(ecu_ids) != len(self.ecus):
            raise ValueError("duplicate ECU id")
        query_ids = [q.id for q in self.queries]
        if len(set(query_ids)) != len(query_ids):
            raise ValueError("duplicate query id")
        signal_ids = [s.id for q in self.queries for s in q.signals]
        if len(set(signal_ids)) != len(signal_ids):
            raise ValueError("duplicate signal id")
        for q in self.queries:
            if q.ecu == FUNCTIONAL:
                if self.functional_request_id is None:
                    raise ValueError(f"query {q.id} is functional but the profile has no functional_request_id")
            elif q.ecu not in ecu_ids:
                raise ValueError(f"query {q.id} references unknown ECU {q.ecu}")
            for s in q.signals:
                if isinstance(s.decoder, BlockArrayDecoder):
                    if self.topology.battery is None:
                        raise ValueError(f"{s.id}: block array needs a battery topology")

        for chk in self.identity_checks:
            if chk.ecu not in ecu_ids:
                raise ValueError(f"identity check references unknown ECU {chk.ecu}")
            if self.query(chk.query_id).codec != "obd_calibration_ids":
                raise ValueError(f"identity check {chk.query_id} must use codec obd_calibration_ids")

        evidences = {s.evidence for q in self.queries for s in q.signals}
        if self.live_enabled and not self.runtime_eligible:
            raise ValueError("live_enabled requires runtime_eligible")
        if self.kind is ProfileKind.SIMULATION:
            if self.live_enabled or self.runtime_eligible:
                raise ValueError("a simulation profile can never be live or runtime eligible")
            if not self.identity.synthetic:
                raise ValueError("a simulation profile must use a synthetic identity")
            if evidences != {Evidence.SYNTHETIC}:
                raise ValueError("simulation profile signals must all be evidence=synthetic")
        else:
            if Evidence.SYNTHETIC in evidences:
                raise ValueError("synthetic evidence is only allowed in simulation profiles")
            if self.identity.synthetic:
                raise ValueError("a vehicle profile cannot use a synthetic identity")
        if self.kind is ProfileKind.RUNTIME and self.runtime_eligible:
            weak = evidences - {Evidence.CROSS_VALIDATED}
            if weak:
                raise ValueError(
                    "runtime-eligible profiles need cross_validated evidence for every signal; "
                    f"found {sorted(weak)}"
                )
        return self

    def canonical_json(self) -> str:
        return json.dumps(self.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))

    @property
    def profile_hash(self) -> str:
        return "sha256:" + hashlib.sha256(self.canonical_json().encode()).hexdigest()

    def query(self, query_id: str) -> QueryDefinition:
        for q in self.queries:
            if q.id == query_id:
                return q
        raise KeyError(query_id)

    def ecu(self, ecu_id: str) -> EcuRoute:
        for e in self.ecus:
            if e.id == ecu_id:
                return e
        raise KeyError(ecu_id)

    def signal(self, signal_id: str) -> SignalDefinition:
        for q in self.queries:
            for s in q.signals:
                if s.id == signal_id:
                    return s
        raise KeyError(signal_id)


def load_profile(path) -> VehicleProfile:
    from pathlib import Path

    return VehicleProfile.model_validate_json(Path(path).read_text(encoding="utf-8"))
