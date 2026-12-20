"""AR13 read-only navigation projections. Saved AR12 reasoning stays authoritative."""
from typing import Literal

from pydantic import Field, model_validator

from .battery_records import BatteryCaseEvidence, battery_digest
from .cases import DiagnosticCase
from .investigation_records import ArtifactSnapshot, EvidenceSpan, InvestigationView
from .longitudinal_records import AcceptedBaseline, HistoryComparison
from .maintenance_records import MaintenanceEntry
from .records import _Rec


class WorkspaceInterval(_Rec):
    start_ns: int = Field(ge=0)
    end_ns: int = Field(gt=0)
    value: float = Field(allow_inf_nan=False)

    @model_validator(mode="after")
    def _bounds(self):
        if self.end_ns <= self.start_ns:
            raise ValueError("workspace interval must have positive duration")
        return self


class WorkspaceTrace(_Rec):
    signal_id: str
    unit: str
    intervals: tuple[WorkspaceInterval, ...] = Field(max_length=2000)
    display_truncated: bool = False


class WorkspaceDrive(_Rec):
    span: EvidenceSpan
    traces: tuple[WorkspaceTrace, ...] = Field(max_length=8)

    @model_validator(mode="after")
    def _scope(self):
        if len({t.signal_id for t in self.traces}) != len(self.traces):
            raise ValueError("workspace trace channels must be distinct")
        for trace in self.traces:
            end = self.span.start_ns
            for interval in trace.intervals:
                if not end <= interval.start_ns < interval.end_ns <= self.span.end_ns:
                    raise ValueError("workspace trace intervals must be ordered, nonoverlapping and within the exact span")
                end = interval.end_ns
        return self


class WorkspaceEvidence(_Rec):
    investigation: InvestigationView
    evidence_id: str
    artifact: ArtifactSnapshot
    status: Literal["verified", "missing", "changed", "unavailable", "incompatible", "superseded", "retracted"]
    detail: str
    drives: tuple[WorkspaceDrive, ...] = ()
    legacy_case: DiagnosticCase | None = None
    battery_case: BatteryCaseEvidence | None = None
    baseline: AcceptedBaseline | None = None
    comparison: HistoryComparison | None = None
    maintenance_entry: MaintenanceEntry | None = None
    health_claim_allowed: Literal[False] = False
    execution_allowed: Literal[False] = False

    @model_validator(mode="after")
    def _binding(self):
        from .investigations import project
        ledger = self.investigation.ledger
        project(ledger.head, ledger.revisions)
        revision = next((r for r in ledger.revisions if r.revision_id == self.investigation.selected_revision_id), None)
        if revision is None:
            raise ValueError("workspace selected revision is absent")
        artifact = revision.origin if self.evidence_id == "$origin" else next(
            (e.artifact for e in revision.content.evidence if e.evidence_id == self.evidence_id), None)
        if artifact is None or artifact != self.artifact:
            raise ValueError("workspace artifact must match the exact selected revision link")
        context = self.investigation.context
        statuses = [s for s in context.evidence if s.evidence_id == self.evidence_id]
        if (context.captured_head_id != revision.maintenance_checkpoint.head_id or len(statuses) != 1
                or (statuses[0].status, statuses[0].detail) != (self.status, self.detail)):
            raise ValueError("workspace status must match the selected revision context")
        fields = {"case": "legacy_case", "battery_case": "battery_case", "baseline": "baseline",
                  "comparison": "comparison", "maintenance_entry": "maintenance_entry"}
        populated = {name for name in fields.values() if getattr(self, name) is not None}
        readable = self.status in {"verified", "superseded", "retracted"}
        expected = {fields[self.artifact.kind]} if readable and self.artifact.kind in fields else set()
        if populated != expected or (not readable and self.drives):
            raise ValueError("workspace payload must match kind and current availability")
        payload_id = None
        if self.legacy_case is not None:
            payload_id = self.legacy_case.case_id
        elif self.battery_case is not None:
            payload_id = f"{self.battery_case.case_id}.{battery_digest(self.battery_case)[:24]}"
        elif self.baseline is not None:
            payload_id = self.baseline.baseline_id
        elif self.comparison is not None:
            payload_id = self.comparison.comparison_id
        elif self.maintenance_entry is not None:
            payload_id = self.maintenance_entry.entry_id
            if self.maintenance_entry != self.artifact.maintenance_entry:
                raise ValueError("workspace maintenance payload differs from the captured entry")
        if payload_id is not None and payload_id != self.artifact.ref_id:
            raise ValueError("workspace payload identity differs from the exact artifact")
        if self.status in {"superseded", "retracted"} and self.artifact.kind != "maintenance_entry":
            raise ValueError("only maintenance assertions can be corrected or retracted")
        if readable and tuple(d.span for d in self.drives) != self.artifact.spans:
            raise ValueError("workspace drives must preserve every exact saved artifact span")
        return self
