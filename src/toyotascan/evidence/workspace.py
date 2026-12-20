"""Read-only AR13 projections of one exact saved investigation evidence link."""
from __future__ import annotations

from toyotascan.contracts import Quality

from .battery_records import BatteryCaseEvidence
from .cases import DiagnosticCase
from .investigation_runtime import InvestigationRuntime, checkpoint_prefix
from .longitudinal_records import AcceptedBaseline, HistoryComparison
from .timeline import held, restrict, split_segments
from .workspace_records import WorkspaceDrive, WorkspaceEvidence, WorkspaceInterval, WorkspaceTrace

# Deliberately a fixed display selection, not a new diagnostic method. Empty
# traces disclose unavailable channels; the full battery/history payload remains
# authoritative for its own coverage, temperature channels and limitations.
SIGNALS = (
    ("engine.speed_rpm", "rpm"),
    ("engine.coolant_temperature", "degC"),
    ("vehicle.speed_kph", "km/h"),
    ("hv_battery.current", "A"),
    ("hv_battery.soc", "%"),
    ("hv_battery.intake_temperature", "degC"),
    ("hv_battery.temperature.TB1", "degC"),
    ("hv_battery.temperature.TB2", "degC"),
)
DISPLAY_LIMIT = 2000
READABLE = frozenset({"verified", "superseded", "retracted"})


class WorkspaceRuntime:
    def __init__(self, runtime: InvestigationRuntime):
        self.runtime = runtime

    @staticmethod
    def _selected(view, evidence_id):
        revision = next(r for r in view.ledger.revisions if r.revision_id == view.selected_revision_id)
        artifact = revision.origin if evidence_id == "$origin" else next(
            (e.artifact for e in revision.content.evidence if e.evidence_id == evidence_id), None)
        if artifact is None:
            raise FileNotFoundError("no such evidence link in this investigation revision")
        status = next(s for s in view.context.evidence if s.evidence_id == evidence_id)
        return revision, artifact, status

    def _payload(self, artifact):
        runtime = self.runtime
        if artifact.kind == "recording":
            return {}
        if artifact.kind == "maintenance_entry":
            return {"maintenance_entry": artifact.maintenance_entry}
        field, model, path = {
            "case": ("legacy_case", DiagnosticCase, runtime.cases.directory / f"{artifact.ref_id}.case.json"),
            "battery_case": ("battery_case", BatteryCaseEvidence,
                             runtime.battery.directory / f"{artifact.ref_id}.battery-case.json"),
            "baseline": ("baseline", AcceptedBaseline, runtime.history.directory / f"{artifact.ref_id}.history.json"),
            "comparison": ("comparison", HistoryComparison, runtime.history.directory / f"{artifact.ref_id}.history.json"),
        }[artifact.kind]
        # resolve/_compatible already checked the complete graph and numerical
        # provenance. Parse the same exact byte hash, never a current replacement.
        return {field: model.model_validate_json(runtime._bytes(path, artifact.sha256))}

    def _drives(self, artifact, cache):
        drives, segments = [], {}
        for span in artifact.spans:
            key = (span.session_id, span.raw_sha256)
            if key not in segments:
                snapshot = self.runtime._source(*key, cache)
                segments[key] = {s.epoch: s for s in split_segments(span.session_id, snapshot.recording.records)}
            segment = segments[key].get(span.connection_epoch)
            if segment is None or not segment.start_ns <= span.start_ns < span.end_ns <= segment.end_ns:
                raise ValueError("workspace span is outside its exact recorded connection epoch")
            traces = []
            for signal, unit in SIGNALS:
                # Retain the timestamp of an ineligible unit so it terminates an
                # earlier valid hold. Do not relabel or convert the recorded value.
                samples = [m if m.unit == unit else m.model_copy(update={
                    "quality": Quality.INVALID, "quality_reasons": (*m.quality_reasons, "workspace unit differs"),
                }) for m in segment.samples.get(signal, ())]
                pieces = restrict(held(samples, segment), [(span.start_ns, span.end_ns)])
                traces.append(WorkspaceTrace(signal_id=signal, unit=unit,
                    intervals=tuple(WorkspaceInterval(start_ns=p.t0, end_ns=p.t1, value=p.value)
                                    for p in pieces[:DISPLAY_LIMIT]), display_truncated=len(pieces) > DISPLAY_LIMIT))
            drives.append(WorkspaceDrive(span=span, traces=tuple(traces)))
        return tuple(drives)

    def _raced(self, identity, revision_id, evidence_id):
        # Cooperating publishers hold this same lock. An external filesystem
        # change can still invalidate a second exact read; expose absence instead
        # of returning a mixture of validated metadata and unvalidated payload.
        view = self.runtime.view(identity, revision_id)
        _, artifact, status = self._selected(view, evidence_id)
        if status.status in READABLE:
            status = status.model_copy(update={"status": "unavailable",
                "detail": "Evidence changed while workspace data was being resolved; refresh this exact selection."})
            context = view.context.model_copy(update={
                "evidence": tuple(status if s.evidence_id == evidence_id else s for s in view.context.evidence),
                "warnings": (*view.context.warnings, status.detail),
            })
            view = view.model_copy(update={"context": context})
        return WorkspaceEvidence(investigation=view, evidence_id=evidence_id, artifact=artifact,
                                 status=status.status, detail=status.detail)

    def view(self, identity: str, revision_id: str, evidence_id: str) -> WorkspaceEvidence:
        # Unlike investigation entry navigation, drill-down never means latest.
        if not revision_id:
            raise FileNotFoundError("workspace requires an exact investigation revision")
        runtime = self.runtime
        with runtime.history._lock():
            view = runtime.view(identity, revision_id)
            revision, artifact, status = self._selected(view, evidence_id)
            if status.status not in READABLE:
                return WorkspaceEvidence(investigation=view, evidence_id=evidence_id, artifact=artifact,
                                         status=status.status, detail=status.detail)
            try:
                ledger = runtime._ledger(revision.scope.configuration.vehicle_ref)
                checkpoint_prefix(revision.maintenance_checkpoint, ledger)
                cache = {}
                current = runtime.resolve(runtime._selection(artifact), artifact.vehicle_ref, ledger=ledger, cache=cache)
                if current != artifact:
                    raise ValueError("workspace artifact metadata or dependencies changed")
                runtime._compatible(artifact, revision.scope, ledger, cache)
                payload = self._payload(artifact)
                drives = self._drives(artifact, cache)
            except (ValueError, OSError, RuntimeError):
                return self._raced(identity, revision_id, evidence_id)
            return WorkspaceEvidence(investigation=view, evidence_id=evidence_id, artifact=artifact,
                                     status=status.status, detail=status.detail, drives=drives, **payload)
