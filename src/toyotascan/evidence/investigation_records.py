"""AR12 immutable investigation contracts; all reasoning is operator-reported.

Legacy cases remain exact, separate artifacts. No plan or reported outcome in
these records authorizes execution or establishes health or repair causation.
"""
from __future__ import annotations

from typing import Annotated, Literal

from pydantic import Field, field_validator, model_validator

from .cases import DiagnosticCase
from .longitudinal_records import AbsoluteNs, Fingerprint, HistoryPartition, PartitionId, seal
from .maintenance_records import MaintenanceEntry, MaintenanceHead, Occurrence, canonical_utc
from .records import ConfigurationEpoch, _Rec

InvestigationId = Annotated[str, Field(pattern=r"^inv-[0-9a-f]{32}$")]
RevisionId = Annotated[str, Field(pattern=r"^ir-[0-9a-f]{64}$")]
HeadId = Annotated[str, Field(pattern=r"^ih-[0-9a-f]{64}$")]
PlanId = Annotated[str, Field(pattern=r"^ip-[0-9a-f]{64}$")]
LocalId = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_-]{0,47}$")]
EvidenceKind = Literal["recording", "case", "battery_case", "baseline", "comparison", "maintenance_entry"]
MAX_REVISIONS = 250


class _InvestigationRecord(_Rec):
    @field_validator("*", mode="after")
    @classmethod
    def _text(cls, value, info):
        if info.field_name in {"title", "question", "statement", "interpretation", "description", "expected_observations",
                               "summary", "actor", "reason", "reported_by", "label"} and not value.strip():
            raise ValueError("operator text must not be whitespace-only")
        if info.field_name == "recorded_utc":
            return canonical_utc(value)
        return value


class ArtifactSelection(_Rec):
    kind: EvidenceKind
    ref_id: str = Field(min_length=1, max_length=200)
    expected_sha256: Fingerprint


class EvidenceSpan(_Rec):
    session_id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,160}$")
    raw_sha256: Fingerprint
    connection_epoch: int = Field(ge=1)
    start_ns: int = Field(ge=0)
    end_ns: int = Field(gt=0)
    recording_start_utc_ns: AbsoluteNs
    recording_end_utc_ns: AbsoluteNs

    @model_validator(mode="after")
    def _range(self):
        if self.end_ns <= self.start_ns or int(self.recording_end_utc_ns) <= int(self.recording_start_utc_ns):
            raise ValueError("evidence span requires positive monotonic and recording intervals")
        if self.end_ns - self.start_ns > int(self.recording_end_utc_ns) - int(self.recording_start_utc_ns):
            raise ValueError("selected span exceeds the complete recording duration")
        return self


class ArtifactSnapshot(_InvestigationRecord):
    kind: EvidenceKind
    ref_id: str = Field(min_length=1, max_length=200)
    sha256: Fingerprint
    label: str = Field(min_length=1, max_length=200)
    vehicle_ref: str = Field(min_length=1, max_length=160)
    configuration: ConfigurationEpoch | None = None
    partition: HistoryPartition | None = None
    spans: tuple[EvidenceSpan, ...] = Field(default=(), max_length=50)
    dependencies: tuple[ArtifactSelection, ...] = Field(default=(), max_length=50)
    maintenance_entry: MaintenanceEntry | None = None
    source_kind: Literal["synthetic"] = "synthetic"
    scope_basis: Literal["recorded_configuration", "vehicle_reported_context"] = "recorded_configuration"

    @model_validator(mode="after")
    def _scope(self):
        if self.kind == "maintenance_entry":
            if (self.configuration is not None or self.partition is not None or self.spans
                    or self.scope_basis != "vehicle_reported_context" or self.maintenance_entry is None
                    or self.maintenance_entry.vehicle_ref != self.vehicle_ref
                    or self.maintenance_entry.entry_id != self.ref_id):
                raise ValueError("maintenance evidence is explicit vehicle-level reported context")
        elif (self.configuration is None or not self.configuration.synthetic
              or self.configuration.vehicle_ref != self.vehicle_ref or not self.spans
              or self.scope_basis != "recorded_configuration" or self.maintenance_entry is not None):
            raise ValueError("recorded evidence requires exact synthetic configuration and spans")
        if self.partition is not None and self.partition.configuration != self.configuration:
            raise ValueError("artifact group and configuration differ")
        keys = [(s.session_id, s.connection_epoch, s.start_ns, s.end_ns) for s in self.spans]
        if len(set(keys)) != len(keys):
            raise ValueError("artifact repeats an evidence span")
        by_session = {}
        for span in self.spans:
            identity = (span.raw_sha256, span.recording_start_utc_ns, span.recording_end_utc_ns)
            if span.session_id in by_session and by_session[span.session_id] != identity:
                raise ValueError("one recording cannot have conflicting raw hashes or complete bounds")
            by_session[span.session_id] = identity
        deps = [(d.kind, d.ref_id) for d in self.dependencies]
        if len(set(deps)) != len(deps):
            raise ValueError("artifact repeats a dependency")
        return self


class InvestigationScope(_Rec):
    configuration: ConfigurationEpoch
    partition: HistoryPartition | None = None

    @model_validator(mode="after")
    def _scope(self):
        if not self.configuration.synthetic:
            raise ValueError("investigations currently require synthetic configurations")
        if self.partition is not None and self.partition.configuration != self.configuration:
            raise ValueError("investigation group and configuration differ")
        return self


class EvidenceChoice(ArtifactSelection):
    evidence_id: LocalId


class InvestigationEvidence(_Rec):
    evidence_id: LocalId
    artifact: ArtifactSnapshot


class EvidenceInterpretation(_InvestigationRecord):
    evidence_id: LocalId
    stance: Literal["supporting", "contradicting", "neutral"]
    interpretation: str = Field(min_length=1, max_length=1500)


class InvestigationHypothesis(_InvestigationRecord):
    hypothesis_id: LocalId
    statement: str = Field(min_length=1, max_length=2000)
    disposition: Literal["open", "supported", "contradicted", "inconclusive", "withdrawn"] = "open"
    evidence: tuple[EvidenceInterpretation, ...] = Field(default=(), max_length=24)

    @model_validator(mode="after")
    def _links(self):
        ids = [e.evidence_id for e in self.evidence]
        if len(ids) != len(set(ids)):
            raise ValueError("one hypothesis may interpret an evidence item only once")
        if self.disposition == "supported" and not any(e.stance == "supporting" for e in self.evidence):
            raise ValueError("reported support requires an explicit supporting interpretation")
        if self.disposition == "contradicted" and not any(e.stance == "contradicting" for e in self.evidence):
            raise ValueError("reported contradiction requires an explicit contradicting interpretation")
        return self


class InvestigationPlan(_InvestigationRecord):
    plan_id: str = ""
    title: str = Field(min_length=1, max_length=160)
    description: str = Field(min_length=1, max_length=2500)
    expected_observations: str = Field(min_length=1, max_length=2000)
    hypothesis_ids: tuple[LocalId, ...] = Field(min_length=1, max_length=12)
    execution_allowed: Literal[False] = False

    @model_validator(mode="after")
    def _valid(self):
        if len(set(self.hypothesis_ids)) != len(self.hypothesis_ids):
            raise ValueError("test plan repeats a hypothesis")
        seal(self, "plan_id", "ip-")
        return self


class InvestigationTestResult(_InvestigationRecord):
    plan_id: PlanId
    result: Literal["reported_observation", "inconclusive", "not_performed"]
    summary: str = Field(min_length=1, max_length=2500)
    reported_by: str = Field(min_length=1, max_length=120)
    occurred: Occurrence
    evidence_ids: tuple[LocalId, ...] = Field(default=(), max_length=24)

    @model_validator(mode="after")
    def _valid(self):
        if len(set(self.evidence_ids)) != len(self.evidence_ids):
            raise ValueError("test result repeats evidence")
        if self.result == "reported_observation" and not self.evidence_ids:
            raise ValueError("a reported observation requires linked evidence; otherwise record an inconclusive result")
        return self


class InvestigationTest(_Rec):
    test_id: LocalId
    plan: InvestigationPlan
    status: Literal["planned", "reported", "cancelled"] = "planned"
    result: InvestigationTestResult | None = None

    @model_validator(mode="after")
    def _valid(self):
        if self.status == "planned":
            if self.result is not None:
                raise ValueError("a planned test cannot already have a result")
        elif self.result is None or self.result.plan_id != self.plan.plan_id:
            raise ValueError("reported/cancelled test requires a result bound to this exact plan")
        elif (self.status == "cancelled") != (self.result.result == "not_performed"):
            raise ValueError("cancelled means not performed; a reported result cannot mean not performed")
        return self


class InvestigationOutcome(_InvestigationRecord):
    disposition: Literal["unresolved", "inconclusive", "reported_conclusion"] = "unresolved"
    summary: str = Field(default="Unresolved; no diagnosis or repair success established.", min_length=1, max_length=3000)
    evidence_ids: tuple[LocalId, ...] = Field(default=(), max_length=24)

    @model_validator(mode="after")
    def _valid(self):
        if len(set(self.evidence_ids)) != len(self.evidence_ids):
            raise ValueError("outcome repeats evidence")
        if self.disposition == "reported_conclusion" and not self.evidence_ids:
            raise ValueError("a reported conclusion requires explicit evidence references")
        return self


class _InvestigationContent(_InvestigationRecord):
    title: str = Field(min_length=1, max_length=160)
    question: str = Field(min_length=1, max_length=3000)
    status: Literal["open", "closed"] = "open"
    hypotheses: tuple[InvestigationHypothesis, ...] = Field(default=(), max_length=12)
    tests: tuple[InvestigationTest, ...] = Field(default=(), max_length=12)
    outcome: InvestigationOutcome = Field(default_factory=InvestigationOutcome)
    unresolved_questions: tuple[Annotated[str, Field(min_length=1, max_length=1000)], ...] = Field(default=(), max_length=12)

    @model_validator(mode="after")
    def _references(self):
        evidence = getattr(self, "evidence", ())
        eids, hids, tids = ([x.evidence_id for x in evidence], [x.hypothesis_id for x in self.hypotheses],
                           [x.test_id for x in self.tests])
        if any(len(ids) != len(set(ids)) for ids in (eids, hids, tids)):
            raise ValueError("evidence, hypothesis and test IDs must be unique within their collection")
        for hypothesis in self.hypotheses:
            if any(e.evidence_id not in eids for e in hypothesis.evidence):
                raise ValueError("hypothesis refers to evidence absent from this revision")
        for test in self.tests:
            if any(h not in hids for h in test.plan.hypothesis_ids):
                raise ValueError("test plan refers to a hypothesis absent from this revision")
            if test.result and any(e not in eids for e in test.result.evidence_ids):
                raise ValueError("test result refers to evidence absent from this revision")
        if any(e not in eids for e in self.outcome.evidence_ids):
            raise ValueError("outcome refers to evidence absent from this revision")
        if any(not q.strip() for q in self.unresolved_questions):
            raise ValueError("unresolved questions must not be whitespace-only")
        if self.status == "closed" and self.outcome.disposition == "unresolved":
            raise ValueError("close with an explicit inconclusive outcome or reported conclusion")
        return self


class InvestigationDraft(_InvestigationContent):
    evidence: tuple[EvidenceChoice, ...] = Field(default=(), max_length=24)


class InvestigationContent(_InvestigationContent):
    evidence: tuple[InvestigationEvidence, ...] = Field(default=(), max_length=24)

    @model_validator(mode="after")
    def _distinct(self):
        keys = [(e.artifact.kind, e.artifact.ref_id) for e in self.evidence]
        if len(keys) != len(set(keys)):
            raise ValueError("duplicate artifacts are not independent evidence")
        return self


class InvestigationRevision(_InvestigationRecord):
    format: Literal["toyotascan.investigation-revision"] = "toyotascan.investigation-revision"
    format_version: Literal[1] = 1
    revision_id: str = ""
    investigation_id: InvestigationId
    sequence: int = Field(ge=1, le=MAX_REVISIONS)
    previous_revision_id: RevisionId | None
    previous_head_id: HeadId
    scope: InvestigationScope
    origin: ArtifactSnapshot
    maintenance_checkpoint: MaintenanceHead
    content: InvestigationContent
    actor: str = Field(min_length=1, max_length=120)
    reason: str = Field(min_length=1, max_length=2000)
    recorded_utc: str
    health_claim_allowed: Literal[False] = False
    causal_claim_allowed: Literal[False] = False
    execution_allowed: Literal[False] = False

    @model_validator(mode="after")
    def _valid(self):
        if self.origin.kind != "case" or self.origin.configuration != self.scope.configuration:
            raise ValueError("investigation origin must be a legacy case in its exact configuration")
        if self.maintenance_checkpoint.vehicle_ref != self.scope.configuration.vehicle_ref:
            raise ValueError("maintenance checkpoint belongs to another vehicle")
        for artifact in (self.origin, *(e.artifact for e in self.content.evidence)):
            if artifact.vehicle_ref != self.scope.configuration.vehicle_ref:
                raise ValueError("investigation evidence belongs to another vehicle")
            if artifact.configuration is not None and artifact.configuration != self.scope.configuration:
                raise ValueError("investigation evidence belongs to another configuration")
            if artifact.partition is not None and artifact.partition != self.scope.partition:
                raise ValueError("investigation evidence belongs to another declared history group")
        seal(self, "revision_id", "ir-")
        return self


class InvestigationRevisionRef(_Rec):
    revision_id: RevisionId
    sha256: Fingerprint


class InvestigationHead(_Rec):
    format: Literal["toyotascan.investigation-head"] = "toyotascan.investigation-head"
    format_version: Literal[1] = 1
    head_id: str = ""
    investigation_id: InvestigationId
    count: int = Field(ge=0, le=MAX_REVISIONS)
    tail_revision_id: RevisionId | None
    revisions: tuple[InvestigationRevisionRef, ...] = Field(max_length=MAX_REVISIONS)

    @model_validator(mode="after")
    def _valid(self):
        if self.count != len(self.revisions) or self.tail_revision_id != (self.revisions[-1].revision_id if self.revisions else None):
            raise ValueError("investigation head must bind its complete revision list and tip")
        if len({r.revision_id for r in self.revisions}) != len(self.revisions):
            raise ValueError("investigation head repeats a revision")
        seal(self, "head_id", "ih-")
        return self


class InvestigationLedger(_Rec):
    head: InvestigationHead
    revisions: tuple[InvestigationRevision, ...] = Field(max_length=MAX_REVISIONS)


class InvestigationCreate(_InvestigationRecord):
    origin: ArtifactSelection
    partition_id: PartitionId | None = None
    expected_maintenance_head_id: str = Field(pattern=r"^mh-[0-9a-f]{64}$")
    actor: str = Field(min_length=1, max_length=120)
    reason: str = Field(min_length=1, max_length=2000)
    draft: InvestigationDraft

    @model_validator(mode="after")
    def _origin(self):
        if self.origin.kind != "case":
            raise ValueError("start an investigation from a saved legacy case")
        return self


class InvestigationUpdate(_InvestigationRecord):
    expected_head_id: HeadId
    expected_maintenance_head_id: str = Field(pattern=r"^mh-[0-9a-f]{64}$")
    actor: str = Field(min_length=1, max_length=120)
    reason: str = Field(min_length=1, max_length=2000)
    draft: InvestigationDraft


class InvestigationEvidenceStatus(_Rec):
    evidence_id: str
    status: Literal["verified", "missing", "changed", "unavailable", "incompatible", "superseded", "retracted"]
    detail: str


class InvestigationContext(_Rec):
    captured_head_id: str
    current_head: MaintenanceHead | None
    maintenance_status: Literal["current", "extended", "unavailable", "invalid_prefix"]
    evidence: tuple[InvestigationEvidenceStatus, ...]
    warnings: tuple[str, ...] = ()
    save_blocked_reason: str | None = None


class InvestigationView(_Rec):
    ledger: InvestigationLedger
    selected_revision_id: RevisionId
    context: InvestigationContext


class InvestigationSummary(_Rec):
    investigation_id: InvestigationId
    head_id: HeadId
    revision_id: RevisionId
    revision_count: int
    title: str
    scope: InvestigationScope
    status: Literal["open", "closed"]
    outcome: Literal["unresolved", "inconclusive", "reported_conclusion"]
    recorded_utc: str


class InvestigationIndex(_Rec):
    investigations: tuple[InvestigationSummary, ...]
    excluded: dict[str, str] = Field(default_factory=dict)


class InvestigationOrigin(_Rec):
    artifact: ArtifactSnapshot
    legacy_case: DiagnosticCase


class InvestigationCatalogue(_Rec):
    origins: tuple[InvestigationOrigin, ...]
    evidence: tuple[ArtifactSnapshot, ...]
    partitions: tuple[HistoryPartition, ...]
    maintenance_heads: tuple[MaintenanceHead, ...]
    excluded: dict[str, str] = Field(default_factory=dict)
    limitations: tuple[str, ...] = (
        "Synthetic recorded evidence only; all hypotheses, interpretations and outcomes are operator-reported.",
        "Planned tests are records and cannot execute vehicle, agent or shell actions.",
        "Vehicle-level maintenance observations do not establish an observed configuration or a repair effect.",
    )
