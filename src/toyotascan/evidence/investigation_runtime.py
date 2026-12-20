"""Recorded-only AR12 resolution, publication and separate current context."""
from __future__ import annotations

import hashlib
import re
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

from .battery_records import BatteryCaseEvidence, battery_digest
from .battery import investigate_battery
from .battery_store import BatteryStore, validate_battery_case
from .cases import CaseStore, DiagnosticCase, compare_windows, window_evidence
from .investigation_records import (
    ArtifactSelection, ArtifactSnapshot, EvidenceSpan, InvestigationCatalogue, InvestigationContent,
    InvestigationContext, InvestigationCreate, InvestigationEvidence, InvestigationEvidenceStatus,
    InvestigationIndex, InvestigationOrigin, InvestigationScope, InvestigationSummary,
    InvestigationUpdate, InvestigationView,
)
from .longitudinal_store import HistoryStore, inspect_source, no_links
from .longitudinal_records import HistoryWindow
from .maintenance import entry_bytes, head_for as maintenance_head_for, project as project_maintenance
from .maintenance_runtime import (
    history_window_warnings, now_utc, read_transition_reservation,
    validate_transition_links, validate_transition_reservations,
)
from .maintenance_store import MaintenanceStore
from .records import content_digest
from .timeline import split_segments
from .trip import configuration_of, derive_trip


def checkpoint_prefix(checkpoint, ledger):
    """Require an exact valid historical prefix; a rollback is never an append."""
    if checkpoint.vehicle_ref != ledger.head.vehicle_ref or checkpoint.count > ledger.head.count:
        raise ValueError("captured maintenance prefix is missing or the current ledger was rolled back")
    entries = ledger.entries[:checkpoint.count]
    prefix = project_maintenance(maintenance_head_for(checkpoint.vehicle_ref, entries), entries)
    if prefix.head != checkpoint:
        raise ValueError("current maintenance ledger diverges from the captured prefix")
    return prefix


class InvestigationRuntime:
    def __init__(self, sessions_dir: Path, *, recording_path=None, history_store=None):
        from .investigation_store import InvestigationStore
        self.sessions_dir = Path(sessions_dir)
        self.history = history_store if history_store is not None else HistoryStore(self.sessions_dir)
        self.store = InvestigationStore(self.sessions_dir, history_store=self.history)
        self.maintenance = MaintenanceStore(self.sessions_dir, history_store=self.history)
        self.cases = CaseStore(self.sessions_dir / "cases")
        self.battery = BatteryStore(self.sessions_dir)
        self.recording_path = recording_path or self._recording_path

    def _recording_path(self, session_id):
        # Match the API's header identity, including operator-chosen filenames.
        # Read headers only; unrelated recordings are never derived or catalogued.
        from toyotascan.api.live import read_header
        if re.fullmatch(r"[a-zA-Z0-9_-]{1,160}", session_id) is None:
            raise ValueError("invalid recording identity")
        no_links(self.sessions_dir)
        matches = []
        for path in self.sessions_dir.glob("*.jsonl*"):
            if path.name.endswith((".jsonl", ".jsonl.gz")) and not path.is_symlink() and path.is_file():
                header = read_header(path)
                if header is not None and header.session_id == session_id:
                    matches.append(path)
        if len(matches) > 1:
            raise RuntimeError("multiple recordings claim this session identity; resolve the duplicate before analysis")
        if not matches:
            raise FileNotFoundError("recording is missing")
        return matches[0]

    @staticmethod
    def _bytes(path, expected):
        no_links(path)
        if not path.exists():
            raise FileNotFoundError(f"evidence is missing: {path.name}")
        data = MaintenanceStore._read_bytes(path)
        if hashlib.sha256(data).hexdigest() != expected:
            raise ValueError(f"evidence bytes changed: {path.name}")
        return data

    def _ledger(self, vehicle):
        validate_transition_reservations(self.history)
        ledger = self.maintenance.read(vehicle)
        validate_transition_links(ledger, self.history)
        return ledger

    def _source(self, session_id, expected, cache):
        key = (session_id, expected)
        if key not in cache:
            snapshot = inspect_source(self.recording_path(session_id), expected)
            if snapshot.recording.header.session_id != session_id:
                raise ValueError("recording identity differs from its requested ID")
            cache[key] = snapshot
        return cache[key]

    def _span(self, session_id, expected, epoch, start, end, cache):
        snapshot = self._source(session_id, expected, cache)
        segment = next((s for s in split_segments(session_id, snapshot.recording.records) if s.epoch == epoch), None)
        if segment is None or not segment.start_ns <= start < end <= segment.end_ns:
            raise ValueError("evidence must remain within one recorded connection epoch")
        return EvidenceSpan(session_id=session_id, raw_sha256=expected, connection_epoch=epoch,
            start_ns=start, end_ns=end, recording_start_utc_ns=str(snapshot.origin_ns + snapshot.start_ns),
            recording_end_utc_ns=str(snapshot.origin_ns + snapshot.end_ns))

    @staticmethod
    def _deduplicate(selections):
        result = {}
        for selection in selections:
            key = (selection.kind, selection.ref_id)
            if key in result and result[key] != selection:
                raise ValueError("one artifact has conflicting dependency hashes")
            result[key] = selection
        return tuple(result.values())

    def _battery_report(self, report, cache):
        # A content seal binds the reported numbers but does not prove their
        # derivation. Rebuild all summaries from exact raw bytes, preserving the
        # caller's legitimate display-prefix limit (which never limits analysis).
        limit = max(1, len(report.intervals), *(len(t.intervals) for t in report.traces))
        scope = report.scope
        key = ("battery-report", report.source.session_id, report.source.sha256,
               scope.connection_epoch, scope.start_ns, scope.end_ns, limit)
        if key not in cache:
            cache[key] = investigate_battery(self.recording_path(scope.session_id), scope,
                                             report.source.sha256, max_intervals=limit)
        if cache[key] != report:
            raise ValueError("battery analysis differs from its exact recorded source")

    def _history_window(self, window, cache):
        report = window.report
        snapshot = self._source(report.scope.session_id, report.source.sha256, cache)
        self._battery_report(report, cache)
        rebuilt = HistoryWindow(partition_id=window.partition_id, report=report,
            acquisition_fingerprint=snapshot.acquisition_fingerprint,
            recording_start_utc_ns=str(snapshot.origin_ns + snapshot.start_ns),
            recording_end_utc_ns=str(snapshot.origin_ns + snapshot.end_ns),
            scope_start_utc_ns=str(snapshot.origin_ns + report.scope.start_ns),
            scope_end_utc_ns=str(snapshot.origin_ns + report.scope.end_ns))
        if rebuilt != window:
            raise ValueError("history window provenance differs from its exact recording")

    def _case(self, identity, expected, cache):
        path = self.cases._path(identity)
        raw = self._bytes(path, expected)
        case = DiagnosticCase.model_validate_json(raw)
        if case.case_id != identity or "case-" + content_digest(case.model_copy(update={"case_id": "pending"}))[:24] != identity:
            raise ValueError("legacy case content identity differs")
        if case.source_kind != "synthetic":
            raise ValueError("investigations currently require synthetic legacy cases")
        spans, paths = [], {}
        for window in case.windows:
            spec = window.spec
            snapshot = self._source(spec.session_id, window.raw_sha256, cache)
            configuration = configuration_of(snapshot.recording)
            if (configuration.vehicle_ref, configuration.epoch_id) != (case.vehicle_ref, case.configuration_epoch_id):
                raise ValueError("legacy case source configuration differs")
            if window.window_id != "window-" + content_digest(window.model_copy(update={"window_id": "pending"}))[:24]:
                raise ValueError("legacy window content identity differs")
            spans.append(self._span(spec.session_id, window.raw_sha256, spec.connection_epoch, spec.start_ns, spec.end_ns, cache))
            paths[spec.session_id] = self.recording_path(spec.session_id)
        # Validate the selected numerical evidence from exact raw bytes, without
        # assuming that the original broader derivation had only these windows.
        manifest = derive_trip(list(paths.values()))
        for window in case.windows:
            rebuilt = window_evidence(manifest, paths[window.spec.session_id], window.spec)
            if (rebuilt.features, rebuilt.strata, rebuilt.exchange_seqs) != (window.features, window.strata, window.exchange_seqs):
                raise ValueError("legacy window evidence differs from its recorded sources")
        roles = {w.spec.role: w for w in case.windows}
        if set(roles) != {"symptom", "comparison"} or len(case.windows) != 2:
            raise ValueError("legacy case requires one symptom and one comparison window")
        a, b = roles["symptom"].spec, roles["comparison"].spec
        if (a.session_id == b.session_id and a.connection_epoch == b.connection_epoch
                and max(a.start_ns, b.start_ns) < min(a.end_ns, b.end_ns)):
            raise ValueError("legacy symptom and comparison windows must not overlap")
        if compare_windows(roles["symptom"], roles["comparison"]) != case.comparison:
            raise ValueError("legacy comparison differs from its windows")
        return case, configuration, tuple(spans)

    def resolve(self, selection: ArtifactSelection, vehicle_ref=None, *, ledger=None, cache=None):
        """Return a typed snapshot of exactly verified selected bytes, never a path."""
        selection = ArtifactSelection.model_validate(selection.model_dump())
        cache = {} if cache is None else cache
        kind, identity, expected = selection.kind, selection.ref_id, selection.expected_sha256
        with self.history._lock():
            partition, dependencies, maintenance_entry = None, (), None
            if kind == "recording":
                snapshot = self._source(identity, expected, cache)
                config = configuration_of(snapshot.recording)
                spans = tuple(self._span(identity, expected, seg.epoch, seg.start_ns, seg.end_ns, cache)
                              for seg in split_segments(identity, snapshot.recording.records) if seg.end_ns > seg.start_ns)
                label, vehicle = identity, config.vehicle_ref
            elif kind == "case":
                case, config, spans = self._case(identity, expected, cache)
                label, vehicle = case.title, case.vehicle_ref
            elif kind == "battery_case":
                if re.fullmatch(r"case-[0-9a-f]{24}\.[0-9a-f]{24}", identity) is None:
                    raise ValueError("invalid battery attachment identity")
                data = self._bytes(self.battery.directory / f"{identity}.battery-case.json", expected)
                model = BatteryCaseEvidence.model_validate_json(data)
                if identity != f"{model.case_id}.{battery_digest(model)[:24]}":
                    raise ValueError("battery attachment filename differs from its content")
                case_path = self.cases._path(model.case_id)
                case_sha = hashlib.sha256(MaintenanceStore._read_bytes(case_path)).hexdigest()
                case, config, spans = self._case(model.case_id, case_sha, cache)
                validate_battery_case(case, model)
                self._battery_report(model.comparison, cache)
                self._battery_report(model.symptom, cache)
                # The attachment's canonical case digest and file hash are
                # distinct. Preserve both via its own payload and this exact link.
                dependencies = (ArtifactSelection(kind="case", ref_id=case.case_id, expected_sha256=case_sha),)
                label, vehicle = f"Battery evidence: {case.title}"[:200], case.vehicle_ref
            elif kind in ("baseline", "comparison"):
                prefix = "hb-" if kind == "baseline" else "hc-"
                raw = self._bytes(self.history._path(identity, prefix), expected)
                model = self.history.read_baseline(identity) if kind == "baseline" else self.history.read_comparison(identity)
                if type(model).model_validate_json(raw) != model:
                    raise ValueError("history evidence changed while being resolved")
                baseline = model if kind == "baseline" else model.baseline
                windows = (*baseline.references, *((t.window for t in model.targets) if kind == "comparison" else ()))
                spans = tuple(self._span(w.report.scope.session_id, w.report.source.sha256,
                    w.report.scope.connection_epoch, w.report.scope.start_ns, w.report.scope.end_ns, cache) for w in windows)
                partition, config = baseline.partition, baseline.partition.configuration
                label, vehicle = model.title, config.vehicle_ref
                if kind == "comparison":
                    path = self.history._path(baseline.baseline_id, "hb-")
                    dependencies = (ArtifactSelection(kind="baseline", ref_id=baseline.baseline_id,
                        expected_sha256=hashlib.sha256(MaintenanceStore._read_bytes(path)).hexdigest()),)
                for window in windows:
                    self._history_window(window, cache)
                    snapshot = self._source(window.report.scope.session_id, window.report.source.sha256, cache)
                    if configuration_of(snapshot.recording) != config:
                        raise ValueError("history source configuration differs")
                    if (str(snapshot.origin_ns + snapshot.start_ns), str(snapshot.origin_ns + snapshot.end_ns)) != (
                            window.recording_start_utc_ns, window.recording_end_utc_ns):
                        raise ValueError("history complete-recording bounds differ")
            else:
                if re.fullmatch(r"me-[0-9a-f]{64}", identity) is None:
                    raise ValueError("invalid maintenance entry identity")
                ledgers = [ledger] if ledger is not None else [self._ledger(v) for v in (
                    (vehicle_ref,) if vehicle_ref is not None else self.maintenance.vehicles())]
                matches = [(l, e) for l in ledgers for e in l.entries if e.entry_id == identity]
                if len(matches) != 1:
                    raise FileNotFoundError("maintenance entry is unavailable or ambiguous")
                owner, maintenance_entry = matches[0]
                if hashlib.sha256(entry_bytes(maintenance_entry)).hexdigest() != expected:
                    raise ValueError("maintenance entry bytes changed")
                vehicle, config, spans = owner.head.vehicle_ref, None, ()
                observation = maintenance_entry.observation
                if observation is None and maintenance_entry.target_entry_id:
                    observation = next(e.observation for e in owner.entries if e.entry_id == maintenance_entry.target_entry_id)
                label = (f"Reported {maintenance_entry.operation}: " +
                         (observation.description if observation is not None else "configuration transition"))[:200]
                if observation is not None:
                    dependencies = tuple(ArtifactSelection(kind=e.kind, ref_id=e.ref_id, expected_sha256=e.sha256)
                                         for e in observation.evidence)
                if maintenance_entry.transition is not None:
                    anchor = maintenance_entry.transition.anchor
                    scope = anchor.scope
                    snapshot = self._source(scope.session_id, anchor.source.sha256, cache)
                    self._span(scope.session_id, anchor.source.sha256, scope.connection_epoch,
                               scope.start_ns, scope.end_ns, cache)
                    if snapshot.candidate(scope, None) != anchor:
                        raise ValueError("maintenance transition anchor differs from its exact recording")
                    dependencies = (*dependencies, ArtifactSelection(kind="recording", ref_id=anchor.scope.session_id,
                        expected_sha256=anchor.source.sha256))
            dependencies = self._deduplicate((*dependencies, *(ArtifactSelection(kind="recording", ref_id=s.session_id,
                expected_sha256=s.raw_sha256) for s in spans if kind != "recording")))
            if vehicle_ref is not None and vehicle_ref != vehicle:
                raise ValueError("evidence belongs to another vehicle")
            return ArtifactSnapshot(kind=kind, ref_id=identity, sha256=expected, label=label, vehicle_ref=vehicle,
                configuration=config, partition=partition, spans=spans, dependencies=dependencies,
                maintenance_entry=maintenance_entry,
                scope_basis="vehicle_reported_context" if kind == "maintenance_entry" else "recorded_configuration")

    def _compatible(self, artifact, scope, ledger, cache, *, assignments=True, seen=None):
        if artifact.vehicle_ref != scope.configuration.vehicle_ref:
            raise ValueError("evidence belongs to another vehicle")
        if artifact.configuration is not None and artifact.configuration != scope.configuration:
            raise ValueError("evidence belongs to another observed configuration")
        if artifact.partition is not None and artifact.partition != scope.partition:
            raise ValueError("evidence belongs to another declared history group")
        if artifact.maintenance_entry is not None:
            entry = artifact.maintenance_entry
            if entry.sequence > ledger.head.count or ledger.entries[entry.sequence - 1] != entry:
                raise ValueError("maintenance evidence is outside the reviewed checkpoint")
        if scope.partition is not None:
            if self.history.read_partition(scope.partition.partition_id) != scope.partition:
                raise ValueError("investigation group differs from its declared snapshot")
            reservation = read_transition_reservation(self.history, scope.partition.partition_id)
            if reservation is not None and not any(e.transition == reservation for e in ledger.entries):
                raise ValueError("investigation group has an unaccepted configuration transition")
        windows = []
        for span in artifact.spans:
            snapshot = self._source(span.session_id, span.raw_sha256, cache)
            if configuration_of(snapshot.recording) != scope.configuration:
                raise ValueError("evidence raw configuration differs")
            if assignments:
                assigned = self.history.assignment(snapshot.acquisition_fingerprint)
                if assigned is not None and (scope.partition is None or assigned != scope.partition.partition_id):
                    raise ValueError("evidence recording is assigned to another declared history group")
            windows.append(SimpleNamespace(recording_start_utc_ns=span.recording_start_utc_ns,
                recording_end_utc_ns=span.recording_end_utc_ns, report=SimpleNamespace(source=SimpleNamespace(session_id=span.session_id))))
        if windows:
            if scope.partition is None:
                if any(e.transition is not None for e in ledger.entries):
                    raise ValueError("a declared configuration era requires an explicit investigation group")
            else:
                warnings = history_window_warnings(ledger, scope.partition, windows)
                if warnings:
                    raise ValueError("configuration boundary: " + "; ".join(warnings))
        seen = set() if seen is None else seen
        key = (artifact.kind, artifact.ref_id)
        if key in seen:
            raise ValueError("cyclic artifact dependency")
        for dependency in artifact.dependencies:
            child = self.resolve(dependency, artifact.vehicle_ref, ledger=ledger, cache=cache)
            self._compatible(child, scope, ledger, cache, assignments=assignments, seen=seen | {key})

    @staticmethod
    def _selection(artifact):
        return ArtifactSelection(kind=artifact.kind, ref_id=artifact.ref_id, expected_sha256=artifact.sha256)

    def _content(self, draft, scope, ledger, *, previous=()):
        known = {item.evidence_id: item.artifact for revision in previous for item in revision.content.evidence}
        evidence, cache = [], {}
        for choice in draft.evidence:
            selection = ArtifactSelection(kind=choice.kind, ref_id=choice.ref_id, expected_sha256=choice.expected_sha256)
            if choice.evidence_id in known:
                artifact = known[choice.evidence_id]
                if self._selection(artifact) != selection:
                    raise ValueError("used evidence ID cannot be rebound; select the new artifact under a new ID")
                # Preserve the original snapshot, even if its current dependency
                # availability or declared-era interpretation has changed.
            else:
                artifact = self.resolve(selection, scope.configuration.vehicle_ref, ledger=ledger, cache=cache)
                self._compatible(artifact, scope, ledger, cache)
            evidence.append(InvestigationEvidence(evidence_id=choice.evidence_id, artifact=artifact))
        return InvestigationContent(**draft.model_dump(exclude={"evidence"}), evidence=tuple(evidence))

    def create(self, body: InvestigationCreate, *, recorded_utc=None):
        from .investigations import head_for
        body = InvestigationCreate.model_validate(body.model_dump())
        with self.history._lock():
            origin = self.resolve(body.origin)
            ledger = self._ledger(origin.vehicle_ref)
            if ledger.head.head_id != body.expected_maintenance_head_id:
                raise RuntimeError("maintenance head changed; reload before saving the investigation")
            partition = self.history.read_partition(body.partition_id) if body.partition_id else None
            scope = InvestigationScope(configuration=origin.configuration, partition=partition)
            self._compatible(origin, scope, ledger, {})
            content = self._content(body.draft, scope, ledger)
            identity = "inv-" + uuid4().hex
            self.store.append(identity, head_for(identity, ()).head_id, scope=scope, origin=origin,
                maintenance_checkpoint=ledger.head, content=content, actor=body.actor, reason=body.reason,
                recorded_utc=recorded_utc or now_utc())
            return self.view(identity)

    def update(self, identity: str, body: InvestigationUpdate, *, recorded_utc=None):
        body = InvestigationUpdate.model_validate(body.model_dump())
        with self.history._lock():
            saved = self.store.read(identity, body.expected_head_id)
            if not saved.revisions:
                raise FileNotFoundError("investigation has no committed revision")
            latest = saved.revisions[-1]
            ledger = self._ledger(latest.scope.configuration.vehicle_ref)
            if ledger.head.head_id != body.expected_maintenance_head_id:
                raise RuntimeError("maintenance head changed; reload before saving this revision")
            checkpoint_prefix(latest.maintenance_checkpoint, ledger)
            content = self._content(body.draft, latest.scope, ledger, previous=saved.revisions)
            self.store.append(identity, body.expected_head_id, scope=latest.scope, origin=latest.origin,
                maintenance_checkpoint=ledger.head, content=content, actor=body.actor, reason=body.reason,
                recorded_utc=recorded_utc or now_utc())
            return self.view(identity)

    def _context(self, revision):
        warnings, statuses = [], []
        ledger, current, blocked = None, None, None
        maintenance_status = "unavailable"
        try:
            ledger = self._ledger(revision.scope.configuration.vehicle_ref)
            current = ledger.head
            try:
                checkpoint_prefix(revision.maintenance_checkpoint, ledger)
            except ValueError as exc:
                maintenance_status, blocked = "invalid_prefix", str(exc)
            else:
                maintenance_status = "current" if current == revision.maintenance_checkpoint else "extended"
                if maintenance_status == "extended":
                    warnings.append("Maintenance history has changed since this revision; saved reasoning remains unchanged.")
        except (ValueError, OSError, RuntimeError) as exc:
            blocked = f"Current maintenance history cannot be verified: {exc}"
        if blocked:
            warnings.append(blocked)
        cache = {}
        for eid, artifact in (("$origin", revision.origin), *((e.evidence_id, e.artifact) for e in revision.content.evidence)):
            status, detail = "verified", "Exact linked content and recorded dependencies are currently verified."
            try:
                current_artifact = self.resolve(self._selection(artifact), artifact.vehicle_ref, ledger=ledger, cache=cache)
                if current_artifact != artifact:
                    raise ValueError("linked artifact metadata or dependencies changed")
                if ledger is None or blocked:
                    status, detail = "unavailable", "Current configuration context cannot be verified."
                else:
                    try:
                        self._compatible(artifact, revision.scope, ledger, cache)
                    except ValueError as exc:
                        status, detail = "incompatible", str(exc)
                    if status == "verified" and artifact.maintenance_entry is not None:
                        item = next((i for i in ledger.items if artifact.ref_id in i.revision_ids), None)
                        if item and item.status == "retracted":
                            status, detail = "retracted", "The reported observation was retracted; its historical link remains saved."
                        elif item and item.current_entry_id != artifact.ref_id:
                            status, detail = "superseded", "The reported observation was corrected; its historical link remains saved."
            except FileNotFoundError as exc:
                status, detail = "missing", str(exc)
            except RuntimeError as exc:
                status, detail = "unavailable", str(exc)
            except (ValueError, OSError) as exc:
                status, detail = "changed", str(exc)
            statuses.append(InvestigationEvidenceStatus(evidence_id=eid, status=status, detail=detail))
            if status != "verified":
                warnings.append(f"{artifact.label}: {detail}")
        return InvestigationContext(captured_head_id=revision.maintenance_checkpoint.head_id, current_head=current,
            maintenance_status=maintenance_status, evidence=tuple(statuses), warnings=tuple(dict.fromkeys(warnings)),
            save_blocked_reason=blocked)

    def view(self, identity: str, revision_id=None):
        with self.history._lock():
            ledger = self.store.read(identity)
            if not ledger.revisions:
                raise FileNotFoundError("investigation has no committed revision")
            selected = ledger.revisions[-1] if revision_id is None else next(
                (r for r in ledger.revisions if r.revision_id == revision_id), None)
            if selected is None:
                raise FileNotFoundError("no such investigation revision")
            return InvestigationView(ledger=ledger, selected_revision_id=selected.revision_id, context=self._context(selected))

    def index(self):
        items, excluded = [], {}
        with self.history._lock():
            try:
                identities = self.store.investigation_ids()
            except (ValueError, OSError) as exc:
                return InvestigationIndex(investigations=(), excluded={"investigation integrity": str(exc)})
            for identity in identities:
                try:
                    ledger = self.store.read(identity)
                    if not ledger.revisions:
                        continue
                    revision = ledger.revisions[-1]
                    items.append(InvestigationSummary(investigation_id=identity, head_id=ledger.head.head_id,
                        revision_id=revision.revision_id, revision_count=ledger.head.count, title=revision.content.title,
                        scope=revision.scope, status=revision.content.status, outcome=revision.content.outcome.disposition,
                        recorded_utc=revision.recorded_utc))
                except (ValueError, OSError) as exc:
                    excluded[identity] = str(exc)
        return InvestigationIndex(investigations=tuple(items), excluded=excluded)

    def catalogue(self):
        from toyotascan.api.live import read_header
        artifacts, origins, heads, excluded, cache = [], [], {}, {}, {}
        with self.history._lock():
            partitions = self.history.partitions()
            selections = []
            for kind, folder, pattern, suffix in (
                ("recording", self.sessions_dir, "*.jsonl*", ""),
                ("case", self.cases.directory, "*.case.json", ".case.json"),
                ("battery_case", self.battery.directory, "*.battery-case.json", ".battery-case.json"),
                ("baseline", self.history.directory, "hb-*.history.json", ".history.json"),
                ("comparison", self.history.directory, "hc-*.history.json", ".history.json"),
            ):
                for path in sorted(folder.glob(pattern)):
                    try:
                        if kind == "recording":
                            if not path.name.endswith((".jsonl", ".jsonl.gz")):
                                continue
                            no_links(path)
                            header = read_header(path)
                            if header is None or self.recording_path(header.session_id) != path:
                                raise ValueError("recording filename and identity differ")
                            identity = header.session_id
                        else:
                            identity = path.name.removesuffix(suffix)
                        data = MaintenanceStore._read_bytes(path)
                        selections.append(ArtifactSelection(kind=kind, ref_id=identity, expected_sha256=hashlib.sha256(data).hexdigest()))
                    except (ValueError, OSError, RuntimeError) as exc:
                        excluded[path.name] = str(exc)
            for selection in selections:
                try:
                    artifact = self.resolve(selection, cache=cache)
                    artifacts.append(artifact)
                    if artifact.vehicle_ref not in heads:
                        heads[artifact.vehicle_ref] = self._ledger(artifact.vehicle_ref).head
                    if artifact.kind == "case":
                        raw = self._bytes(self.cases._path(artifact.ref_id), artifact.sha256)
                        origins.append(InvestigationOrigin(artifact=artifact, legacy_case=DiagnosticCase.model_validate_json(raw)))
                except (ValueError, OSError, RuntimeError) as exc:
                    excluded[f"{selection.kind}:{selection.ref_id}"] = str(exc)
            for vehicle in self.maintenance.vehicles():
                try:
                    ledger = self._ledger(vehicle)
                    heads[vehicle] = ledger.head
                    for entry in ledger.entries:
                        artifacts.append(self.resolve(ArtifactSelection(kind="maintenance_entry", ref_id=entry.entry_id,
                            expected_sha256=hashlib.sha256(entry_bytes(entry)).hexdigest()), vehicle, ledger=ledger, cache=cache))
                except (ValueError, OSError, RuntimeError) as exc:
                    excluded[f"maintenance:{vehicle}"] = str(exc)
        return InvestigationCatalogue(origins=tuple(origins), evidence=tuple(artifacts), partitions=partitions,
            maintenance_heads=tuple(heads.values()), excluded=excluded)


def validate_investigation_graph(sessions_dir: Path, *, history_store=None):
    """Strict restorable graph check; use exact staged bytes before publication."""
    runtime = InvestigationRuntime(sessions_dir, history_store=history_store)
    with runtime.history._lock():
        cache = {}
        for identity in runtime.store.investigation_ids():
            ledger = runtime.store.read(identity)
            if not ledger.revisions:
                continue
            current = runtime._ledger(ledger.revisions[0].scope.configuration.vehicle_ref)
            introduced = set()
            for revision in ledger.revisions:
                prefix = checkpoint_prefix(revision.maintenance_checkpoint, current)
                for eid, artifact in (("$origin", revision.origin), *((e.evidence_id, e.artifact) for e in revision.content.evidence)):
                    resolved = runtime.resolve(runtime._selection(artifact), artifact.vehicle_ref, ledger=prefix, cache=cache)
                    if resolved != artifact:
                        raise ValueError("investigation artifact differs from its exact restorable dependency graph")
                    if eid not in introduced:
                        # Current assignments may have been made after this
                        # historical snapshot; current drift is a separate view.
                        runtime._compatible(artifact, revision.scope, prefix, cache, assignments=False)
                        introduced.add(eid)
        return runtime.store.committed_files()
