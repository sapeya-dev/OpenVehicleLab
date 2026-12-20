"""AR11 recorded-only evidence resolution and explicit configuration transitions."""
from __future__ import annotations

import hashlib
import re
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

from .cases import CaseStore
from .longitudinal_records import HistoryPartition
from .longitudinal_store import HistoryStore, inspect_source, no_links, source_candidates
from .maintenance_records import (
    EvidenceAvailability, EvidenceSelection, MaintenanceCatalogue, MaintenanceContext,
    MaintenanceEvidence, MaintenanceMutation, MaintenanceObservation, MaintenanceVehicle,
    MaintenanceView, TransitionAccept, TransitionImpact, TransitionPreview, TransitionRequest,
    canonical_utc, instant_ns,
)
from .trip import configuration_of


def now_utc():
    return canonical_utc(datetime.now(timezone.utc).isoformat())


def validate_transition_links(ledger, history):
    """Immutable group links are mandatory even when raw anchors are unavailable."""
    for entry in ledger.entries:
        if entry.transition is None:
            continue
        if read_transition_reservation(history, entry.transition.new_partition.partition_id) != entry.transition:
            raise ValueError("maintenance transition reservation is missing or differs")
        for partition in (entry.transition.from_partition, entry.transition.new_partition):
            if history.read_partition(partition.partition_id) != partition:
                raise ValueError("maintenance transition group differs from saved declaration")


def read_transition_reservation(history, partition_id):
    path = history._path("ht-" + partition_id.removeprefix("hp-"), "ht-")
    if not path.exists():
        return None
    preview = TransitionPreview.model_validate_json(path.read_bytes())
    if preview.new_partition.partition_id != partition_id:
        raise ValueError("transition reservation filename differs from preview group")
    return preview


def validate_transition_reservations(history):
    """Reservations may precede their partition after an interrupted publication."""
    from .maintenance import head_for, project
    from .maintenance_records import MaintenanceEntry
    from .maintenance_store import MaintenanceStore
    for path in history.directory.glob("ht-*.history.json"):
        preview = read_transition_reservation(history, "hp-" + path.name.removeprefix("ht-").removesuffix(".history.json"))
        try:
            source = history.read_partition(preview.from_partition.partition_id)
        except FileNotFoundError:
            raise ValueError("transition reservation source group is missing") from None
        if source != preview.from_partition:
            raise ValueError("transition reservation source group differs")
        target = history._path(preview.new_partition.partition_id, "hp-")
        if target.exists() and history.read_partition(preview.new_partition.partition_id) != preview.new_partition:
            raise ValueError("transition reservation target group differs")
        ledger = MaintenanceStore(history.directory.parent, history_store=history).read(preview.vehicle_ref)
        count = ledger.head.count if ledger.head.head_id == preview.request.expected_head_id else next(
            (i for i, entry in enumerate(ledger.entries) if entry.previous_head_id == preview.request.expected_head_id), None)
        if count is None:
            raise ValueError("transition reservation refers to a missing historical ledger head")
        prefix = ledger.entries[:count]
        # Validate the proposed operation against the exact historical state it
        # reviewed. Later edits may make it stale, never a dangling/fabricated link.
        proposed = MaintenanceEntry(vehicle_ref=preview.vehicle_ref, sequence=count + 1,
            previous_entry_id=prefix[-1].entry_id if prefix else None,
            previous_head_id=preview.request.expected_head_id, operation="transition", actor=preview.request.actor,
            recorded_utc=preview.created_utc, transition=preview, preserve_historical_results_acknowledged=True)
        project(head_for(preview.vehicle_ref, (*prefix, proposed)), (*prefix, proposed))


def history_window_warnings(ledger, partition, windows):
    reasons = []
    transitions = [e.transition for e in ledger.entries if e.transition is not None]
    for window in windows:
        if not transitions:
            break
        expected_group = transitions[0].from_partition.partition_id
        for transition in transitions:
            if int(window.recording_start_utc_ns) >= instant_ns(transition.request.effective_at_utc):
                expected_group = transition.new_partition.partition_id
        if partition.partition_id != expected_group:
            reasons.append(f"recording {window.report.source.session_id} belongs to declared configuration era group {expected_group}")
    for entry in ledger.entries:
        preview = entry.transition
        if preview is None:
            continue
        boundary = instant_ns(preview.request.effective_at_utc)
        eras = set()
        for window in windows:
            start, end = int(window.recording_start_utc_ns), int(window.recording_end_utc_ns)
            if start < boundary < end:
                reasons.append(f"recording {window.report.source.session_id} straddles configuration boundary {entry.entry_id}")
            eras.add("before" if end <= boundary else "after" if start >= boundary else "crossing")
        if len(eras) > 1:
            reasons.append(f"recordings mix eras across configuration boundary {entry.entry_id}")
        if partition.partition_id == preview.from_partition.partition_id and any(
                int(w.recording_end_utc_ns) > boundary for w in windows):
            reasons.append(f"source group contains recordings after its declared end {entry.entry_id}")
        if partition.partition_id == preview.new_partition.partition_id and any(
                int(w.recording_start_utc_ns) < boundary for w in windows):
            reasons.append(f"new group contains recordings before its declared start {entry.entry_id}")
    return tuple(dict.fromkeys(reasons))


def guard_history_windows(history, partition, windows):
    """Called inside HistoryStore publication lock; historical reads stay unchanged."""
    from .maintenance_store import MaintenanceStore
    validate_transition_reservations(history)
    ledger = MaintenanceStore(history.directory.parent, history_store=history).read(partition.configuration.vehicle_ref)
    validate_transition_links(ledger, history)
    reservation = read_transition_reservation(history, partition.partition_id)
    if reservation is not None and not any(e.transition == reservation for e in ledger.entries):
        raise ValueError("configuration group has a pending transition; accept a reviewed transition before using it")
    reasons = history_window_warnings(ledger, partition, tuple(windows))
    if reasons:
        raise ValueError("maintenance configuration boundary: " + "; ".join(reasons))


class MaintenanceRuntime:
    def __init__(self, sessions_dir: Path, *, recording_path=None, history_store=None):
        from .maintenance_store import MaintenanceStore
        self.sessions_dir = Path(sessions_dir)
        self.history = history_store or HistoryStore(self.sessions_dir)
        self.store = MaintenanceStore(self.sessions_dir, history_store=self.history)
        self.cases = CaseStore(self.sessions_dir / "cases")
        self.recording_path = recording_path or self._recording_path

    def _recording_path(self, session_id):
        if not re.fullmatch(r"[a-zA-Z0-9_-]{1,160}", session_id):
            raise ValueError("invalid recording identity")
        paths = [self.sessions_dir / (session_id + suffix) for suffix in (".jsonl", ".jsonl.gz")]
        available = [p for p in paths if p.exists()]
        if len(available) != 1:
            raise FileNotFoundError("recording missing or ambiguous")
        no_links(available[0])
        return available[0]

    def resolve(self, selection: EvidenceSelection, vehicle_ref=None):
        """Validate the saved model and bind the exact bytes used for the link."""
        kind, identity = selection.kind, selection.ref_id
        with self.history._lock():
            if kind == "recording":
                snapshot = inspect_source(self.recording_path(identity), selection.expected_sha256)
                if snapshot.recording.header.session_id != identity:
                    raise ValueError("recording filename and identity differ")
                config = configuration_of(snapshot.recording)
                result = MaintenanceEvidence(kind=kind, ref_id=identity, sha256=snapshot.sha256,
                    vehicle_ref=config.vehicle_ref, configuration_epoch_id=config.epoch_id, label=identity)
            else:
                if kind == "case":
                    path = self.cases._path(identity)
                    no_links(path)
                    read = lambda: self.cases.read(identity)
                else:
                    prefix = "hb-" if kind == "baseline" else "hc-"
                    path = self.history._path(identity, prefix)
                    read = lambda: (self.history.read_baseline(identity) if kind == "baseline" else self.history.read_comparison(identity))
                raw = path.read_bytes()
                digest = hashlib.sha256(raw).hexdigest()
                if digest != selection.expected_sha256:
                    raise ValueError("linked evidence bytes changed")
                model = read()
                if type(model).model_validate_json(raw) != model:
                    raise ValueError("linked evidence changed during validation")
                if kind == "case":
                    if model.source_kind != "synthetic":
                        raise ValueError("maintenance evidence currently requires synthetic sources")
                    vehicle, epoch = model.vehicle_ref, model.configuration_epoch_id
                else:
                    partition = model.partition if kind == "baseline" else model.baseline.partition
                    vehicle, epoch = partition.configuration.vehicle_ref, partition.configuration.epoch_id
                result = MaintenanceEvidence(kind=kind, ref_id=identity, sha256=digest,
                    vehicle_ref=vehicle, configuration_epoch_id=epoch, label=model.title)
            if vehicle_ref is not None and result.vehicle_ref != vehicle_ref:
                raise ValueError("linked evidence belongs to another vehicle")
            return result

    def catalogue(self):
        from toyotascan.api.live import read_header
        with self.history._lock():
            validate_transition_reservations(self.history)
            partitions = self.history.partitions()
            vehicles = set(self.store.vehicles()) | {p.configuration.vehicle_ref for p in partitions}
            evidence, recordings, excluded = [], [], {}
            for path in sorted(self.sessions_dir.glob("*.jsonl*")):
                if not path.name.endswith((".jsonl", ".jsonl.gz")):
                    continue
                try:
                    no_links(path)
                    header = read_header(path)
                    if header is None:
                        raise ValueError("recording has no readable header")
                    bound_path = self.recording_path(header.session_id)
                    if bound_path != path:
                        raise ValueError("recording path differs from header identity")
                    candidates = source_candidates(path, self.history)
                    # Candidate construction already verifies one complete raw
                    # snapshot and binds every AR07 eligibility read to its hash.
                    # Reopening it twice here only repeated the same analysis.
                    candidate = candidates[0]
                    if candidate.source.session_id != header.session_id:
                        raise ValueError("recording identity changed during catalogue validation")
                    item = MaintenanceEvidence(kind="recording", ref_id=header.session_id,
                        sha256=candidate.source.sha256, vehicle_ref=candidate.configuration.vehicle_ref,
                        configuration_epoch_id=candidate.configuration.epoch_id, label=header.session_id)
                    recordings.extend(candidates)
                    evidence.append(item)
                    vehicles.add(item.vehicle_ref)
                except (ValueError, OSError, RuntimeError) as e:
                    excluded[path.name] = str(e)
            # Invalid saved derived evidence is disclosed, never an eligible link.
            for kind, folder, pattern, suffix in (
                ("case", self.cases.directory, "*.case.json", ".case.json"),
                ("baseline", self.history.directory, "hb-*.history.json", ".history.json"),
                ("comparison", self.history.directory, "hc-*.history.json", ".history.json"),
            ):
                for path in sorted(folder.glob(pattern)):
                    try:
                        no_links(path)
                        item = self.resolve(EvidenceSelection(kind=kind, ref_id=path.name.removesuffix(suffix),
                            expected_sha256=hashlib.sha256(path.read_bytes()).hexdigest()))
                        evidence.append(item)
                        vehicles.add(item.vehicle_ref)
                    except (ValueError, OSError, RuntimeError) as e:
                        excluded[path.name] = str(e)
            return MaintenanceCatalogue(vehicles=tuple(MaintenanceVehicle(vehicle_ref=v, label=v) for v in sorted(vehicles)),
                evidence=tuple(evidence), recordings=tuple(recordings), partitions=partitions, excluded=excluded)

    def _require_vehicle(self, vehicle_ref):
        # Identity lookup must not reanalyse every unrelated recording per edit.
        # Persisted metadata is verified on every access; selected evidence is
        # still resolved independently against its exact current byte hash.
        from toyotascan.api.live import read_header
        validate_transition_reservations(self.history)
        if vehicle_ref in self.store.vehicles():
            return
        if any(p.configuration.vehicle_ref == vehicle_ref for p in self.history.partitions()):
            return
        for path in sorted(self.cases.directory.glob("*.case.json")):
            try:
                no_links(path)
                case = self.cases.read(path.name.removesuffix(".case.json"))
                if case.vehicle_ref == vehicle_ref and case.source_kind == "synthetic":
                    return
            except (ValueError, OSError):
                continue
        for path in sorted(self.sessions_dir.glob("*.jsonl*")):
            if not path.name.endswith((".jsonl", ".jsonl.gz")):
                continue
            try:
                no_links(path)
                header = read_header(path)
                if header is None or header.vehicle.pseudonym != vehicle_ref or not header.vehicle.synthetic:
                    continue
                if self.recording_path(header.session_id) != path:
                    continue
                candidate = source_candidates(path, self.history)[0]
                if candidate.source.session_id == header.session_id and candidate.configuration.vehicle_ref == vehicle_ref:
                    return
            except (ValueError, OSError, RuntimeError):
                continue
        raise FileNotFoundError("unknown synthetic vehicle")

    def view(self, vehicle_ref):
        with self.history._lock():
            self._require_vehicle(vehicle_ref)
            ledger = self.store.read(vehicle_ref)
            validate_transition_links(ledger, self.history)
            availability, seen, warnings = [], set(), []
            for entry in ledger.entries:
                links = entry.observation.evidence if entry.observation else ()
                if entry.transition:
                    anchor = entry.transition.anchor
                    links = (*links, MaintenanceEvidence(kind="recording", ref_id=anchor.source.session_id,
                        sha256=anchor.source.sha256, vehicle_ref=anchor.configuration.vehicle_ref,
                        configuration_epoch_id=anchor.configuration.epoch_id, label=anchor.source.session_id))
                for evidence in links:
                    key = (evidence.kind, evidence.ref_id, evidence.sha256)
                    if key in seen:
                        continue
                    seen.add(key)
                    status, reason = "verified", None
                    try:
                        resolved = self.resolve(EvidenceSelection(kind=evidence.kind, ref_id=evidence.ref_id,
                            expected_sha256=evidence.sha256), vehicle_ref)
                        if resolved != evidence:
                            raise ValueError("linked evidence metadata differs")
                    except FileNotFoundError as e:
                        status, reason = "missing", str(e)
                    except ValueError as e:
                        status, reason = "changed", str(e)
                    except (OSError, RuntimeError) as e:
                        status, reason = "unavailable", str(e)
                    availability.append(EvidenceAvailability(evidence=evidence, status=status, reason=reason))
                    if status != "verified":
                        warnings.append(f"Linked {evidence.kind} {evidence.ref_id} is currently {status}: {reason}")
            active = {item.current_entry_id for item in ledger.items if item.status == "active"}
            for entry in ledger.entries:
                if entry.transition and entry.transition.request.trigger_entry_id not in active:
                    warnings.append(f"Transition {entry.entry_id} retains its accepted trigger revision, which was later corrected or retracted.")
            return MaintenanceView(ledger=ledger, evidence_availability=tuple(availability), warnings=tuple(warnings))

    def mutate(self, vehicle_ref, body: MaintenanceMutation, *, recorded_utc=None):
        body = MaintenanceMutation.model_validate_json(body.model_dump_json())
        with self.history._lock():
            self._require_vehicle(vehicle_ref)
            ledger = self.store.read(vehicle_ref, expected_head_id=body.expected_head_id)
            validate_transition_links(ledger, self.history)
            observation = None
            if body.observation is not None:
                links = tuple(self.resolve(e, vehicle_ref) for e in body.observation.evidence)
                if len({(e.kind, e.ref_id) for e in links}) != len(links):
                    raise ValueError("duplicate evidence link")
                observation = MaintenanceObservation(**body.observation.model_dump(exclude={"evidence"}), evidence=links)
            self.store.append(vehicle_ref, body.expected_head_id, operation=body.operation, actor=body.actor,
                recorded_utc=recorded_utc or now_utc(), observation=observation, target_entry_id=body.target_entry_id, reason=body.reason)
            return self.view(vehicle_ref)

    def preview(self, vehicle_ref, body: TransitionRequest, *, created_utc=None):
        body = TransitionRequest.model_validate_json(body.model_dump_json())
        with self.history._lock():
            self._require_vehicle(vehicle_ref)
            ledger = self.store.read(vehicle_ref, expected_head_id=body.expected_head_id)
            validate_transition_links(ledger, self.history)
            trigger = next((i for i in ledger.items if i.current_entry_id == body.trigger_entry_id and i.status == "active"), None)
            if ledger.head.count >= 2000:
                raise ValueError("maintenance ledger is limited to 2000 entries per vehicle")
            if trigger is None or trigger.observation.configuration_effect != "reported_change":
                raise ValueError("transition requires the active revision of a reported configuration change")
            previous = self.history.read_partition(body.from_partition_id)
            if previous.configuration.vehicle_ref != vehicle_ref:
                raise ValueError("transition source group belongs to another vehicle")
            reserved = read_transition_reservation(self.history, previous.partition_id)
            if reserved is not None and not any(e.transition == reserved for e in ledger.entries):
                raise ValueError("transition source group is still pending its own reviewed acceptance")
            boundary = instant_ns(body.effective_at_utc)
            transitions = [e.transition for e in ledger.entries if e.transition]
            if transitions and transitions[-1].new_partition.partition_id != body.from_partition_id:
                raise ValueError("transition must continue the current vehicle configuration chain")
            if any(t.from_partition.partition_id == body.from_partition_id for t in transitions):
                raise ValueError("source group already has an outgoing configuration transition")
            if any(t.new_partition.partition_id == body.from_partition_id and instant_ns(t.request.effective_at_utc) >= boundary for t in transitions):
                raise ValueError("transition boundary must follow the source group's start")
            # No retroactive rewiring of already declared vehicle eras.
            if any(instant_ns(t.request.effective_at_utc) >= boundary for t in transitions):
                raise ValueError("new transition boundary must follow existing vehicle boundaries")
            path = self.recording_path(body.after_anchor.scope.session_id)
            snapshot = inspect_source(path, body.after_anchor.expected_sha256)
            anchor = snapshot.candidate(body.after_anchor.scope, self.history.assignment(snapshot.acquisition_fingerprint))
            from .battery import investigate_battery
            investigate_battery(path, body.after_anchor.scope, snapshot.sha256, max_intervals=1)
            created = canonical_utc(created_utc or now_utc())
            partition = HistoryPartition(configuration=anchor.configuration, label=body.label,
                declared_by=body.actor, rationale=body.rationale, created_utc=created,
                maintenance_transition_required=True)
            pending = read_transition_reservation(self.history, partition.partition_id)
            if self.history._path(partition.partition_id, "hp-").exists() and pending is None:
                raise ValueError("transition requires a new group; an existing manual group cannot be adopted")
            impacts, warnings, located = [], [], set()
            proposal = TransitionPreview(vehicle_ref=vehicle_ref, request=body, from_partition=previous,
                new_partition=partition, anchor=anchor, created_utc=created)
            prospective = SimpleNamespace(entries=(*ledger.entries, SimpleNamespace(transition=proposal, entry_id="proposed transition")))
            for candidate in self.catalogue().recordings:
                located.add(candidate.acquisition_fingerprint)
                if candidate.configuration.vehicle_ref != vehicle_ref or candidate.assigned_partition_id is None:
                    continue
                assigned = self.history.read_partition(candidate.assigned_partition_id)
                window = SimpleNamespace(recording_start_utc_ns=candidate.recording_start_utc_ns,
                    recording_end_utc_ns=candidate.recording_end_utc_ns, report=SimpleNamespace(source=candidate.source))
                if history_window_warnings(prospective, assigned, (window,)):
                    impacts.append(TransitionImpact(kind="recording", ref_id=candidate.source.session_id,
                        reason="Previously assigned recording conflicts with declared configuration eras; its assignment is preserved."))
            index = self.history.index()
            for summary in index.baselines:
                baseline = self.history.read_baseline(summary.baseline_id)
                if baseline.partition.configuration.vehicle_ref == vehicle_ref and history_window_warnings(prospective, baseline.partition, baseline.references):
                    impacts.append(TransitionImpact(kind="baseline", ref_id=baseline.baseline_id,
                        reason="Accepted references conflict with declared configuration eras; original result is preserved."))
            for summary in index.comparisons:
                comparison = self.history.read_comparison(summary.comparison_id)
                if comparison.baseline.partition.configuration.vehicle_ref == vehicle_ref and history_window_warnings(
                    prospective, comparison.baseline.partition, (*comparison.baseline.references, *(t.window for t in comparison.targets))
                ):
                    impacts.append(TransitionImpact(kind="comparison", ref_id=comparison.comparison_id,
                        reason="Saved comparison conflicts with declared configuration eras; original result is preserved."))
            for path in sorted(self.history.directory.glob("ha-*.history.json")):
                fingerprint = path.name.removeprefix("ha-").removesuffix(".history.json")
                assigned_id = self.history.assignment(fingerprint)
                if assigned_id is not None and self.history.read_partition(assigned_id).configuration.vehicle_ref == vehicle_ref and fingerprint not in located:
                    impacts.append(TransitionImpact(kind="assignment", ref_id=fingerprint,
                        reason="Reserved source has no available raw time bounds; boundary relation is unknown and assignment is preserved."))
            if trigger.observation.occurred.precision != "instant":
                warnings.append("Occurrence is date-only or unknown; the precise boundary is a separate operator declaration.")
            if boundary < instant_ns(created):
                warnings.append("This is a backdated configuration declaration. Existing results and assignments remain unchanged.")
            warnings.append("Reported change and expected effects do not establish repair success, health or causation.")
            result = TransitionPreview(vehicle_ref=vehicle_ref, request=body, from_partition=previous,
                new_partition=partition, anchor=anchor, created_utc=created,
                impacts=tuple(sorted(impacts, key=lambda i: (i.kind, i.ref_id))), warnings=tuple(warnings))
            if pending is not None and pending != result:
                raise RuntimeError("pending transition reservation differs; review a new declaration")
            return result

    def accept(self, vehicle_ref, body: TransitionAccept, *, recorded_utc=None):
        body = TransitionAccept.model_validate_json(body.model_dump_json())
        with self.history._lock():
            expected = self.preview(vehicle_ref, body.preview.request, created_utc=body.preview.created_utc)
            if expected != body.preview:
                raise RuntimeError("transition preview is stale; review a new preview")
            self.history._write("ht-" + expected.new_partition.partition_id.removeprefix("hp-"),
                "ht-", expected.model_dump_json(indent=1))
            self.history.save_partition(expected.new_partition)
            self.store.append(vehicle_ref, expected.request.expected_head_id, operation="transition",
                actor=expected.request.actor, recorded_utc=recorded_utc or now_utc(), transition=expected)
            return self.view(vehicle_ref)

    def context(self, kind, ref_id):
        if kind not in ("baseline", "comparison"):
            raise ValueError("context requires a baseline or comparison")
        with self.history._lock():
            result = self.history.read_baseline(ref_id) if kind == "baseline" else self.history.read_comparison(ref_id)
            baseline = result if kind == "baseline" else result.baseline
            view = self.view(baseline.partition.configuration.vehicle_ref)
            windows = baseline.references if kind == "baseline" else (*baseline.references, *(t.window for t in result.targets))
            warnings = (*view.warnings, *history_window_warnings(view.ledger, baseline.partition, windows))
            return MaintenanceContext(vehicle_ref=view.ledger.head.vehicle_ref, result_id=ref_id,
                current_head_id=view.ledger.head.head_id, observations=view.ledger.items,
                transition_ids=view.ledger.transition_ids, warnings=warnings,
                status="review_required" if warnings else "context_available" if view.ledger.entries else "no_history")
