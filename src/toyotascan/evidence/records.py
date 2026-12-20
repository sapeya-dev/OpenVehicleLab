"""Trip, configuration-epoch, context and feature-result contracts (AR01, AR02).

These are *derived* records. They reference raw session files by hash and never
modify them (docs/21-advanced-architecture.md, "Persistence and migration").
The contracts validate identity, timing and coverage consistency; the derivation
builder constructs missing intervals from the recording:

* a trip never mixes vehicles or configuration epochs, and its segments are
  ordered by wall-clock start; monotonic times are only compared inside one
  segment (one session and one connection epoch);
* time between segments is an explicit missing interval, never assumed
  continuity;
* a feature result carries its method version, its raw inputs with hashes, its
  time coverage and exclusions, and either a value or the reason it has none.
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

MANIFEST_FORMAT = "toyotascan.derived"
MANIFEST_VERSION = 2


def utc_stamp(value: str) -> str:
    """Canonical aware UTC: string ordering is valid only after normalization."""
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if dt.utcoffset() is None:
        raise ValueError("wall-clock timestamps require an explicit timezone")
    return dt.astimezone(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")


def content_digest(value: BaseModel) -> str:
    return hashlib.sha256(json.dumps(value.model_dump(mode="json"), sort_keys=True,
                                    separators=(",", ":"), allow_nan=False).encode()).hexdigest()


class _Rec(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)


# -- AR01: configuration epochs, trips and segments ---------------------------------

class ConfigurationEpoch(_Rec):
    """One vehicle configuration a baseline may be reused within.

    A change of profile, decoder or reported calibration starts a new epoch, so
    history from before a change is never silently compared with after it.
    """

    epoch_id: str
    vehicle_ref: str = Field(description="Pseudonymous local vehicle identity; never VIN text")
    synthetic: bool
    profile_id: str
    profile_hash: str
    decoder_version: str
    calibrations: tuple[str, ...] = Field(default=(), description="Sorted 'ECU=calibration id' pairs that were observed")
    source: Literal["session_header", "manual"] = "session_header"

    @staticmethod
    def make_id(vehicle_ref: str, profile_hash: str, decoder_version: str, calibrations: tuple[str, ...]) -> str:
        key = json.dumps([vehicle_ref, profile_hash, decoder_version, sorted(calibrations)])
        return "cfg-" + hashlib.sha256(key.encode()).hexdigest()[:16]

    @model_validator(mode="after")
    def _id_matches(self) -> ConfigurationEpoch:
        if self.epoch_id != self.make_id(self.vehicle_ref, self.profile_hash, self.decoder_version, self.calibrations):
            raise ValueError("epoch_id must be derived from the configuration it names")
        if tuple(sorted(self.calibrations)) != self.calibrations:
            raise ValueError("calibrations must be sorted")
        return self


class RawRef(_Rec):
    """A raw session file this derivation read."""

    session_id: str
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$", description="SHA-256 of the file bytes as stored")
    integrity: Literal["verified", "unterminated", "hash_mismatch", "corrupt"]
    source_mode: str
    profile_hash: str
    decoder_version: str


class Segment(_Rec):
    """One continuous observation: one session file, one connection epoch.

    ``start_ns``/``end_ns`` are that session's monotonic clock and are only
    meaningful inside this segment.
    """

    session_id: str
    connection_epoch: int = Field(ge=1)
    start_ns: int = Field(ge=0)
    end_ns: int = Field(ge=0)
    wall_start_utc: str
    wall_end_utc: str
    observed_s: float = Field(default=0, ge=0, description="Union of intervals with at least one fresh valid signal")

    _utc = field_validator("wall_start_utc", "wall_end_utc")(utc_stamp)

    @model_validator(mode="after")
    def _ordered(self) -> Segment:
        if self.end_ns < self.start_ns:
            raise ValueError("segment ends before it starts")
        if self.wall_end_utc < self.wall_start_utc:
            raise ValueError("segment wall time ends before it starts")
        if self.observed_s > self.duration_s + 1e-6:
            raise ValueError("observed time exceeds segment duration")
        return self

    @property
    def duration_s(self) -> float:
        return (self.end_ns - self.start_ns) / 1e9


MissingReason = Literal[
    "link_down",            # adapter disconnected inside a session
    "vehicle_unresponsive",  # link up, vehicle silent (ignition off or asleep)
    "between_sessions",      # no recording at all
    "unterminated_file",     # the file ended without a footer
    "no_fresh_inputs",       # inside a connected epoch, but no eligible signal
]


class MissingInterval(_Rec):
    """Time inside a trip that was not observed. Bounds are wall-clock UTC
    because a gap usually spans two monotonic clocks."""

    reason: MissingReason
    wall_start_utc: str
    wall_end_utc: str
    session_id: str | None = None
    detail: str | None = None

    _utc = field_validator("wall_start_utc", "wall_end_utc")(utc_stamp)

    @model_validator(mode="after")
    def _ordered(self) -> MissingInterval:
        if self.wall_end_utc < self.wall_start_utc:
            raise ValueError("missing interval ends before it starts")
        return self


class Trip(_Rec):
    trip_id: str
    vehicle_ref: str
    configuration_epoch_id: str
    wall_start_utc: str
    wall_end_utc: str
    segments: tuple[Segment, ...] = Field(min_length=1)
    missing: tuple[MissingInterval, ...] = ()
    completion: Literal["complete", "ended_unterminated"]
    notes: tuple[str, ...] = ()

    _utc = field_validator("wall_start_utc", "wall_end_utc")(utc_stamp)

    @model_validator(mode="after")
    def _ordered_segments(self) -> Trip:
        if self.wall_end_utc < self.wall_start_utc:
            raise ValueError("trip ends before it starts")
        keys = [(s.wall_start_utc, s.session_id, s.connection_epoch) for s in self.segments]
        if keys != sorted(keys):
            raise ValueError("segments must be ordered by wall-clock start")
        if len(set((s.session_id, s.connection_epoch) for s in self.segments)) != len(self.segments):
            raise ValueError("a session's connection epoch appears twice")
        for a, b in zip(self.segments, self.segments[1:]):
            if b.wall_start_utc < a.wall_end_utc:
                raise ValueError("segments overlap; a shared clock mapping must be established first")
        if self.segments[0].wall_start_utc < self.wall_start_utc or self.segments[-1].wall_end_utc > self.wall_end_utc:
            raise ValueError("segment falls outside the recorded trip bounds")
        for gap in self.missing:
            if gap.wall_start_utc < self.wall_start_utc or gap.wall_end_utc > self.wall_end_utc:
                raise ValueError("missing interval falls outside the trip")
        return self

    @property
    def observed_s(self) -> float:
        return sum(s.observed_s for s in self.segments)


# -- AR04: context intervals ---------------------------------------------------------

ContextDimension = Literal["thermal", "motion", "engine_rotation", "battery_flow", "vehicle_power", "ecu_response"]


class ContextInterval(_Rec):
    """One state of one context dimension over a bounded time in one segment.

    Dimensions are independent: the classifier never forces a combined label.
    ``unknown`` means the prerequisites were missing, stale or conflicting.
    """

    dimension: ContextDimension
    state: str
    session_id: str
    connection_epoch: int = Field(ge=1)
    start_ns: int = Field(ge=0)
    end_ns: int = Field(ge=0)
    inputs: tuple[str, ...]
    classifier_version: str
    basis: str

    @model_validator(mode="after")
    def _ordered(self) -> ContextInterval:
        if self.end_ns <= self.start_ns:
            raise ValueError("a context interval must have positive length")
        return self

    @property
    def duration_s(self) -> float:
        return (self.end_ns - self.start_ns) / 1e9


# -- AR02: feature results and their evidence ----------------------------------------

class InputRef(_Rec):
    session_id: str
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    signal_id: str


class Exclusion(_Rec):
    reason: str
    seconds: float = Field(ge=0)


class FeatureResult(_Rec):
    """A reproducible number (or a reasoned absence) over a declared scope."""

    feature_id: str
    method: str
    method_version: str
    unit: str
    value: float | None
    absence_reason: str | None = None
    scope: str = Field(description="What the number covers, e.g. 'trip', 'segment <id>/<epoch>', or a context filter")
    inputs: tuple[InputRef, ...] = Field(min_length=1)
    scope_s: float = Field(ge=0, description="Recorded time in scope")
    eligible_s: float = Field(ge=0, description="Time the inputs were valid and fresh enough to use")
    coverage: float = Field(ge=0, le=1)
    events: int | None = Field(default=None, ge=0, description="Independent episodes, where the method counts them")
    samples: int = Field(ge=0)
    interpolation: Literal["hold_until_deadline", "none"]
    alignment: str | None = Field(default=None, description="Join rule when the method combines signals")
    uncertainty: str
    exclusions: tuple[Exclusion, ...] = ()
    health_claim: Literal[False] = False

    @model_validator(mode="after")
    def _value_or_reason(self) -> FeatureResult:
        if (self.value is None) == (self.absence_reason is None):
            raise ValueError("a feature result has either a value or an absence reason, not both or neither")
        if self.eligible_s > self.scope_s + 1e-6:
            raise ValueError("eligible time cannot exceed the time in scope")
        expected = 0.0 if self.scope_s == 0 else self.eligible_s / self.scope_s
        if abs(self.coverage - min(1.0, expected)) > 1e-6:
            raise ValueError("coverage must equal eligible_s / scope_s")
        return self


class DerivationManifest(_Rec):
    """A derived sidecar: everything needed to reproduce and audit the result."""

    format: Literal["toyotascan.derived"] = MANIFEST_FORMAT
    format_version: Literal[2] = MANIFEST_VERSION
    software_version: str
    method_versions: dict[str, str]
    raw: tuple[RawRef, ...] = Field(min_length=1)
    configuration: ConfigurationEpoch
    trip: Trip
    contexts: tuple[ContextInterval, ...]
    features: tuple[FeatureResult, ...]
    source_kind: Literal["synthetic", "vehicle"]
    health_claim_allowed: Literal[False] = False

    @model_validator(mode="after")
    def _consistent(self) -> DerivationManifest:
        raw_ids = {r.session_id for r in self.raw}
        if len(raw_ids) != len(self.raw):
            raise ValueError("duplicate raw session identity")
        if {s.session_id for s in self.trip.segments} - raw_ids:
            raise ValueError("every segment must come from a listed raw file")
        hashes = {r.session_id: r.sha256 for r in self.raw}
        for f in self.features:
            for i in f.inputs:
                if hashes.get(i.session_id) != i.sha256:
                    raise ValueError(f"feature {f.feature_id} references an input not in the raw list")
        if self.trip.configuration_epoch_id != self.configuration.epoch_id:
            raise ValueError("trip and manifest name different configuration epochs")
        if self.trip.vehicle_ref != self.configuration.vehicle_ref:
            raise ValueError("trip and configuration name different vehicles")
        if (self.source_kind == "synthetic") != self.configuration.synthetic:
            raise ValueError("source kind and configuration disagree")
        if any(r.profile_hash != self.configuration.profile_hash or
               r.decoder_version != self.configuration.decoder_version for r in self.raw):
            raise ValueError("raw files disagree with configuration")
        segments = {(s.session_id, s.connection_epoch): s for s in self.trip.segments}
        previous: dict[tuple, int] = {}
        for c in self.contexts:
            seg = segments.get((c.session_id, c.connection_epoch))
            if seg is None or not seg.start_ns <= c.start_ns < c.end_ns <= seg.end_ns:
                raise ValueError("context outside its session/epoch segment")
            key = (c.session_id, c.connection_epoch, c.dimension)
            if c.start_ns < previous.get(key, c.start_ns):
                raise ValueError("overlapping or unordered context intervals")
            previous[key] = c.end_ns
            if c.classifier_version != self.method_versions.get("context"):
                raise ValueError("context classifier version not in manifest")
        if any(f.method_version != self.method_versions.get("features") for f in self.features):
            raise ValueError("feature method version not in manifest")
        if len({f.feature_id for f in self.features}) != len(self.features):
            raise ValueError("duplicate feature identity")
        return self

    def digest(self) -> str:
        """Stable content hash, used to show a derivation is reproducible."""
        return content_digest(self)
