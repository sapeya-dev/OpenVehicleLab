"""AR11 owner-reported history. Evidence, not a diagnosis or causal model."""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone
from typing import Annotated, Literal

from pydantic import Field, field_validator, model_validator

from .longitudinal_records import (
    Fingerprint, HistoryCandidate, HistoryPartition, HistorySelection, PartitionId, seal,
)
from .records import _Rec

EntryId = Annotated[str, Field(pattern=r"^me-[0-9a-f]{64}$")]
HeadId = Annotated[str, Field(pattern=r"^mh-[0-9a-f]{64}$")]
VehicleRef = Annotated[str, Field(min_length=1, max_length=160)]
Text = Annotated[str, Field(min_length=1, max_length=2000)]
Actor = Annotated[str, Field(min_length=1, max_length=120)]
EvidenceKind = Literal["recording", "case", "baseline", "comparison"]
LIMITATIONS = (
    "Synthetic evidence only; owner/mechanic assertions are not independently verified.",
    "Occurrence time and entry time differ. Date-only and unknown occurrence do not establish an instant.",
    "A configuration transition is an explicit operator declaration, not proof of repair success or causation.",
    "Saved results retain their original evidence and numbers. Current history context is a separate view.",
    "A complete coherent rollback requires an independently retained head/checkpoint to detect.",
)


def instant_ns(value: str) -> int:
    """Strict aware ISO instant, preserving up to nine fractional digits."""
    m = re.fullmatch(r"(\d{4}-\d\d-\d\d)T(\d\d:\d\d:\d\d)(?:\.(\d{1,9}))?(Z|[+-]\d\d:\d\d)", value)
    if m is None:
        raise ValueError("instant requires an explicit timezone and at most nine fractional digits")
    suffix = m[4]
    if suffix != "Z" and (int(suffix[1:3]) > 23 or int(suffix[4:]) > 59):
        raise ValueError("invalid timezone offset")
    stamp = datetime.fromisoformat(m[1] + "T" + m[2] + ("+00:00" if suffix == "Z" else suffix))
    try:
        delta = stamp.astimezone(timezone.utc) - datetime(1970, 1, 1, tzinfo=timezone.utc)
    except OverflowError:
        raise ValueError("instant is outside the supported UTC calendar range") from None
    return (delta.days * 86400 + delta.seconds) * 10**9 + int((m[3] or "").ljust(9, "0"))


def canonical_utc(value: str) -> str:
    seconds, nanos = divmod(instant_ns(value), 10**9)
    stamp = datetime(1970, 1, 1, tzinfo=timezone.utc) + timedelta(seconds=seconds)
    fraction = (".%09d" % nanos).rstrip("0") if nanos else ""
    return stamp.isoformat(timespec="seconds").removesuffix("+00:00") + fraction + "Z"


class _MaintenanceRecord(_Rec):
    @field_validator("*", mode="after")
    @classmethod
    def _nonblank(cls, value, info):
        if isinstance(value, str) and info.field_name in {
            "vehicle_ref", "actor", "description", "reason", "rationale", "label", "unit", "name", "expected_change",
        } and not value.strip():
            raise ValueError(f"{info.field_name} must not be blank")
        if isinstance(value, str) and info.field_name in {"recorded_utc", "created_utc", "effective_at_utc", "latest_recorded_utc"}:
            return canonical_utc(value)
        return value


class Occurrence(_MaintenanceRecord):
    precision: Literal["unknown", "date", "instant"]
    date: str | None = None
    instant_utc: str | None = None

    @model_validator(mode="after")
    def _valid(self):
        if self.precision == "date":
            if self.date is None or self.instant_utc is not None or not re.fullmatch(r"\d{4}-\d\d-\d\d", self.date):
                raise ValueError("date occurrence requires only a calendar date")
            date.fromisoformat(self.date)
        elif self.precision == "instant":
            if self.date is not None or self.instant_utc is None:
                raise ValueError("instant occurrence requires only an aware instant")
            object.__setattr__(self, "instant_utc", canonical_utc(self.instant_utc))
        elif self.date is not None or self.instant_utc is not None:
            raise ValueError("unknown occurrence has no date or instant")
        return self


class MaintenanceQuantity(_MaintenanceRecord):
    basis: Literal["measured", "estimated", "unknown"]
    value: float | None = Field(strict=True)
    unit: str = Field(min_length=1, max_length=24)

    @model_validator(mode="after")
    def _valid(self):
        if (self.basis == "unknown") != (self.value is None):
            raise ValueError("unknown quantities require null; measured/estimated quantities require a finite value")
        return self


class NamedQuantity(_MaintenanceRecord):
    name: str = Field(min_length=1, max_length=80)
    quantity: MaintenanceQuantity


class EvidenceSelection(_MaintenanceRecord):
    kind: EvidenceKind
    ref_id: str = Field(min_length=1, max_length=160, pattern=r"^[a-zA-Z0-9_-]+$")
    expected_sha256: Fingerprint


class MaintenanceEvidence(_MaintenanceRecord):
    kind: EvidenceKind
    ref_id: str = Field(min_length=1, max_length=160, pattern=r"^[a-zA-Z0-9_-]+$")
    sha256: Fingerprint
    vehicle_ref: VehicleRef
    configuration_epoch_id: str
    label: str = Field(min_length=1, max_length=200)
    source_kind: Literal["synthetic"] = "synthetic"


class ObservationFields(_MaintenanceRecord):
    kind: Literal["observation", "maintenance", "repair", "replacement", "software_update", "recalibration", "inspection"]
    occurred: Occurrence
    odometer: MaintenanceQuantity | None = None
    components: tuple[str, ...] = Field(default=(), max_length=20)
    description: Text
    source: Literal["owner", "mechanic", "invoice", "import"]
    quantities: tuple[NamedQuantity, ...] = Field(default=(), max_length=12)
    expected_change: str | None = Field(default=None, min_length=1, max_length=500)
    configuration_effect: Literal["not_assessed", "reported_change", "no_change_reported"] = "not_assessed"

    @model_validator(mode="after")
    def _valid(self):
        if self.odometer is not None and (self.odometer.unit not in ("km", "mi") or
                self.odometer.value is not None and self.odometer.value < 0):
            raise ValueError("odometer must be nonnegative km or mi, or explicitly unknown")
        if any(not s.strip() or len(s) > 120 for s in self.components) or len(set(self.components)) != len(self.components):
            raise ValueError("components must be unique nonblank labels of at most 120 characters")
        if self.kind in ("repair", "replacement") and not self.components:
            raise ValueError("repair/replacement requires a component label")
        if len({q.name for q in self.quantities}) != len(self.quantities):
            raise ValueError("quantity names must be unique")
        evidence = getattr(self, "evidence", ())
        if len({(e.kind, e.ref_id) for e in evidence}) != len(evidence):
            raise ValueError("evidence links must be unique by kind and identity")
        return self


class ObservationInput(ObservationFields):
    evidence: tuple[EvidenceSelection, ...] = Field(default=(), max_length=20)


class MaintenanceObservation(ObservationFields):
    evidence: tuple[MaintenanceEvidence, ...] = Field(default=(), max_length=20)


class TransitionRequest(_MaintenanceRecord):
    expected_head_id: HeadId
    trigger_entry_id: EntryId
    from_partition_id: PartitionId
    after_anchor: HistorySelection
    effective_at_utc: str
    label: str = Field(min_length=1, max_length=120)
    rationale: Text
    actor: Actor


class TransitionImpact(_MaintenanceRecord):
    kind: Literal["baseline", "comparison", "recording", "assignment"]
    ref_id: str
    reason: Text


class TransitionPreview(_MaintenanceRecord):
    format: Literal["toyotascan.maintenance-transition"] = "toyotascan.maintenance-transition"
    format_version: Literal[1] = 1
    preview_id: str = ""
    vehicle_ref: VehicleRef
    request: TransitionRequest
    from_partition: HistoryPartition
    new_partition: HistoryPartition
    anchor: HistoryCandidate
    created_utc: str
    impacts: tuple[TransitionImpact, ...] = ()
    warnings: tuple[str, ...] = ()

    @model_validator(mode="after")
    def _valid(self):
        if any(c.vehicle_ref != self.vehicle_ref for c in (
            self.from_partition.configuration, self.new_partition.configuration, self.anchor.configuration,
        )):
            raise ValueError("transition vehicle identity differs")
        if self.from_partition.partition_id != self.request.from_partition_id:
            raise ValueError("transition source group differs")
        if self.from_partition.partition_id == self.new_partition.partition_id:
            raise ValueError("transition requires a new group")
        if self.new_partition.configuration != self.anchor.configuration:
            raise ValueError("new group configuration differs from anchor")
        if self.new_partition.maintenance_transition_required is not True:
            raise ValueError("new group must retain its maintenance transition origin")
        if self.anchor.scope != self.request.after_anchor.scope or self.anchor.source.sha256 != self.request.after_anchor.expected_sha256:
            raise ValueError("transition anchor differs from request")
        if self.anchor.source.session_id != self.anchor.scope.session_id or self.anchor.source.integrity != "verified":
            raise ValueError("transition anchor source identity or integrity differs")
        if (self.new_partition.label != self.request.label or self.new_partition.declared_by != self.request.actor
                or self.new_partition.rationale != self.request.rationale
                or instant_ns(self.new_partition.created_utc) != instant_ns(self.created_utc)):
            raise ValueError("new group metadata differs from reviewed request")
        if self.new_partition.partition_id == self.from_partition.partition_id:
            raise ValueError("new group must differ from source group")
        if int(self.anchor.recording_start_utc_ns) < instant_ns(self.request.effective_at_utc):
            raise ValueError("new-group anchor starts before the declared boundary")
        if self.anchor.assigned_partition_id is not None:
            raise ValueError("transition requires an unassigned anchor")
        seal(self, "preview_id", "mt-")
        return self


class TransitionAccept(_MaintenanceRecord):
    preview: TransitionPreview
    preserve_historical_results_acknowledged: Literal[True]


class MaintenanceEntry(_MaintenanceRecord):
    format: Literal["toyotascan.maintenance-entry"] = "toyotascan.maintenance-entry"
    format_version: Literal[1] = 1
    entry_id: str = ""
    vehicle_ref: VehicleRef
    sequence: int = Field(ge=1, le=2000)
    previous_entry_id: EntryId | None
    previous_head_id: HeadId
    recorded_utc: str
    actor: Actor
    operation: Literal["create", "correct", "retract", "transition"]
    observation: MaintenanceObservation | None = None
    target_entry_id: EntryId | None = None
    reason: str | None = Field(default=None, min_length=1, max_length=2000)
    transition: TransitionPreview | None = None
    preserve_historical_results_acknowledged: Literal[True] | None = None

    @model_validator(mode="after")
    def _valid(self):
        if (self.sequence == 1) != (self.previous_entry_id is None):
            raise ValueError("first-entry link disagrees with sequence")
        if self.operation == "transition":
            if self.preserve_historical_results_acknowledged is not True:
                raise ValueError("transition must retain explicit acknowledgement of preserved historical results")
            if self.transition is None or self.observation is not None or self.target_entry_id is not None or self.reason is not None:
                raise ValueError("transition entry requires only a reviewed transition")
            if self.transition.vehicle_ref != self.vehicle_ref or self.transition.request.expected_head_id != self.previous_head_id or self.transition.request.actor != self.actor:
                raise ValueError("transition identity, actor or expected head differs")
        else:
            if self.preserve_historical_results_acknowledged is not None:
                raise ValueError("only accepted transitions contain preservation acknowledgement")
            if self.transition is not None:
                raise ValueError("only transition entries contain transitions")
            if (self.operation in ("create", "correct")) != (self.observation is not None):
                raise ValueError("create/correct require a complete observation; retract has none")
            if (self.operation in ("correct", "retract")) != (self.target_entry_id is not None):
                raise ValueError("correction/retraction requires the exact current entry")
            if self.operation in ("correct", "retract") and self.reason is None:
                raise ValueError("correction/retraction requires a reason")
            if self.observation is not None and any(e.vehicle_ref != self.vehicle_ref for e in self.observation.evidence):
                raise ValueError("linked evidence belongs to another vehicle")
        seal(self, "entry_id", "me-")
        return self


class MaintenanceEntryRef(_MaintenanceRecord):
    entry_id: EntryId
    sha256: Fingerprint


class MaintenanceHead(_MaintenanceRecord):
    format: Literal["toyotascan.maintenance-head"] = "toyotascan.maintenance-head"
    format_version: Literal[1] = 1
    head_id: str = ""
    vehicle_ref: VehicleRef
    entries: tuple[MaintenanceEntryRef, ...] = Field(default=(), max_length=2000)
    count: int = Field(ge=0, le=2000)
    tail_entry_id: EntryId | None

    @model_validator(mode="after")
    def _valid(self):
        if self.count != len(self.entries) or self.tail_entry_id != (self.entries[-1].entry_id if self.entries else None):
            raise ValueError("head count/tail differs from complete entry list")
        if len({e.entry_id for e in self.entries}) != len(self.entries):
            raise ValueError("duplicate ledger entry")
        seal(self, "head_id", "mh-")
        return self


class MaintenanceItem(_MaintenanceRecord):
    root_entry_id: EntryId
    current_entry_id: EntryId
    observation: MaintenanceObservation
    status: Literal["active", "retracted"]
    revision_ids: tuple[EntryId, ...]
    latest_recorded_utc: str
    last_actor: Actor
    transition_entry_ids: tuple[EntryId, ...] = ()


class MaintenanceLedger(_MaintenanceRecord):
    head: MaintenanceHead
    entries: tuple[MaintenanceEntry, ...]
    items: tuple[MaintenanceItem, ...]
    transition_ids: tuple[EntryId, ...]
    limitations: tuple[str, ...] = LIMITATIONS


class MaintenanceMutation(_MaintenanceRecord):
    expected_head_id: HeadId
    operation: Literal["create", "correct", "retract"]
    actor: Actor
    observation: ObservationInput | None = None
    target_entry_id: EntryId | None = None
    reason: str | None = Field(default=None, min_length=1, max_length=2000)

    @model_validator(mode="after")
    def _valid(self):
        if (self.operation in ("create", "correct")) != (self.observation is not None):
            raise ValueError("create/correct require a complete observation; retract has none")
        if (self.operation != "create") != (self.target_entry_id is not None):
            raise ValueError("correction/retraction requires the exact current entry")
        if self.operation != "create" and self.reason is None:
            raise ValueError("correction/retraction requires a reason")
        return self


class EvidenceAvailability(_MaintenanceRecord):
    evidence: MaintenanceEvidence
    status: Literal["verified", "missing", "changed", "unavailable"]
    reason: str | None = None


class MaintenanceView(_MaintenanceRecord):
    ledger: MaintenanceLedger
    evidence_availability: tuple[EvidenceAvailability, ...] = ()
    warnings: tuple[str, ...] = ()


class MaintenanceVehicle(_MaintenanceRecord):
    vehicle_ref: VehicleRef
    label: str
    source_kind: Literal["synthetic"] = "synthetic"


class MaintenanceCatalogue(_MaintenanceRecord):
    vehicles: tuple[MaintenanceVehicle, ...]
    evidence: tuple[MaintenanceEvidence, ...]
    recordings: tuple[HistoryCandidate, ...]
    partitions: tuple[HistoryPartition, ...]
    excluded: dict[str, str]
    limitations: tuple[str, ...] = LIMITATIONS


class MaintenanceContext(_MaintenanceRecord):
    vehicle_ref: VehicleRef
    result_id: str
    current_head_id: HeadId
    status: Literal["no_history", "context_available", "review_required"]
    observations: tuple[MaintenanceItem, ...]
    transition_ids: tuple[EntryId, ...]
    warnings: tuple[str, ...]
    historical_result_preserved: Literal[True] = True
    limitations: tuple[str, ...] = LIMITATIONS
