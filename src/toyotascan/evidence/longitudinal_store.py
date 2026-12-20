"""Recorded-only history snapshots and immutable, process-serialized sidecars."""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
import fcntl
from functools import wraps
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
import threading

from toyotascan.contracts import Finding, SessionEvent
from toyotascan.recording.session_file import SessionRecording

from .battery import investigate_battery
from .battery_records import BatteryScope
from .longitudinal_records import (
    AcceptedBaseline, HistoryBaselineSummary, HistoryCandidate, HistoryComparison,
    HistoryComparisonSummary, HistoryIndex, HistoryPartition, HistorySelection, HistoryWindow,
)
from .records import RawRef
from .timeline import split_segments
from .trip import configuration_of, read_evidence

LIMITATIONS = (
    "Synthetic recordings only; no battery-health, capacity, remaining-life or causation claims.",
    "Manual configuration groups and source clocks are operator evidence, not independently verified.",
    "Distinct recordings are recording-level replication, not proof of independent physical experiments.",
)
_EVENTS = frozenset({"session_started", "connected", "disconnected", "epoch_closed",
                     "vehicle_unresponsive", "vehicle_responsive", "session_stopped"})


def utc_ns(value: str) -> int:
    """Parse aware ISO UTC offsets without float or microsecond truncation."""
    match = re.fullmatch(r"(\d{4}-\d\d-\d\d[T ]\d\d:\d\d:\d\d)(?:\.(\d{1,9}))?(Z|[+-]\d\d:\d\d)", value)
    if not match:
        raise ValueError("acquisition origin requires an aware ISO timestamp with at most nanosecond precision")
    base = datetime.fromisoformat(match[1] + match[3].replace("Z", "+00:00"))
    delta = base.astimezone(timezone.utc) - datetime(1970, 1, 1, tzinfo=timezone.utc)
    result = (delta.days * 86400 + delta.seconds) * 1_000_000_000 + int((match[2] or "").ljust(9, "0"))
    if result < 0:
        raise ValueError("history acquisition timestamps must be after the Unix epoch")
    return result


def no_links(path: Path) -> None:
    if any(p.is_symlink() for p in (path, *path.parents)):
        raise ValueError("history evidence path must not contain symlinks")


def acquisition_fingerprint(rec: SessionRecording) -> str:
    """Canonical acquisition identity, excluding relabeling and user annotations.

    Preserve original timing and payloads. This is not a detector of falsified
    acquisition data/clocks. Session labels, simulator labels and bookmarks do
    not create new recordings. Sweep labels are replaced while retaining links.
    """
    rows, sweeps = [], {}
    for record in rec.records:
        if isinstance(record, Finding):
            continue
        if isinstance(record, SessionEvent):
            if record.kind not in _EVENTS:
                continue
            rows.append({"record": "event", "kind": record.kind, "epoch": record.epoch,
                         "monotonic_ns": record.monotonic_ns})
            continue
        row = record.model_dump(mode="json")
        if "provenance" in row:
            row["provenance"].pop("session_id", None)
        if row.get("sweep_id") is not None:
            name = row["sweep_id"]
            row["sweep_id"] = sweeps.setdefault(name, len(sweeps))
        rows.append(row)
    payload = {"fingerprint_method": "acquisition-1", "origin_utc_ns": str(utc_ns(rec.header.wall_clock_origin_utc)),
               "configuration": configuration_of(rec).model_dump(mode="json"), "records": rows}
    return hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()


@dataclass(frozen=True)
class SourceSnapshot:
    recording: SessionRecording
    sha256: str
    acquisition_fingerprint: str
    origin_ns: int
    start_ns: int
    end_ns: int

    def candidate(self, scope: BatteryScope, assigned_partition_id: str | None = None) -> HistoryCandidate:
        h = self.recording.header
        return HistoryCandidate(source=RawRef(session_id=h.session_id, sha256=self.sha256,
                                              integrity=self.recording.integrity, source_mode=h.source_mode,
                                              profile_hash=h.profile_hash, decoder_version=h.decoder_version),
                                configuration=configuration_of(self.recording),
                                acquisition_fingerprint=self.acquisition_fingerprint,
                                recording_start_utc_ns=str(self.origin_ns + self.start_ns),
                                recording_end_utc_ns=str(self.origin_ns + self.end_ns),
                                scope_start_utc_ns=str(self.origin_ns + scope.start_ns),
                                scope_end_utc_ns=str(self.origin_ns + scope.end_ns), scope=scope,
                                assigned_partition_id=assigned_partition_id)


def inspect_source(path: Path, expected_sha256: str | None = None) -> SourceSnapshot:
    no_links(path)
    rec, sha = read_evidence(path, expected_sha256)
    if rec.integrity != "verified" or not rec.footer or not rec.footer.ended_cleanly:
        raise ValueError("history requires a complete verified, cleanly ended recording")
    if rec.header.source_mode != "simulation" or not rec.header.vehicle.synthetic:
        raise ValueError("history currently supports explicitly synthetic recordings only")
    times = []
    for record in rec.records:
        stamps = getattr(record, "timestamps", None)
        if stamps:
            times.extend((stamps.request_started_monotonic_ns, stamps.response_completed_monotonic_ns))
        elif isinstance(record, SessionEvent):
            times.append(record.monotonic_ns)
    if not times or min(times) >= max(times):
        raise ValueError("recording has no positive acquisition interval")
    return SourceSnapshot(rec, sha, acquisition_fingerprint(rec), utc_ns(rec.header.wall_clock_origin_utc),
                          min(times), max(times))


def make_history_window(path: Path, selection: HistorySelection, partition: HistoryPartition) -> HistoryWindow:
    snapshot = inspect_source(path, selection.expected_sha256)
    if configuration_of(snapshot.recording) != partition.configuration:
        raise ValueError("source vehicle/configuration differs from the declared manual partition")
    # The second reader is bound to exactly the first snapshot's byte hash.
    report = investigate_battery(path, selection.scope, snapshot.sha256, max_intervals=200)
    return HistoryWindow(partition_id=partition.partition_id, report=report,
                         acquisition_fingerprint=snapshot.acquisition_fingerprint,
                         recording_start_utc_ns=str(snapshot.origin_ns + snapshot.start_ns),
                         recording_end_utc_ns=str(snapshot.origin_ns + snapshot.end_ns),
                         scope_start_utc_ns=str(snapshot.origin_ns + selection.scope.start_ns),
                         scope_end_utc_ns=str(snapshot.origin_ns + selection.scope.end_ns))


def source_candidates(path: Path, store: HistoryStore) -> list[HistoryCandidate]:
    snapshot = inspect_source(path)
    assignment = store.assignment(snapshot.acquisition_fingerprint)
    candidates = []
    for segment in split_segments(snapshot.recording.header.session_id, snapshot.recording.records):
        if segment.end_ns <= segment.start_ns:
            continue
        scope = BatteryScope(session_id=snapshot.recording.header.session_id, connection_epoch=segment.epoch,
                             start_ns=segment.start_ns, end_ns=segment.end_ns)
        # Catalogue eligibility uses the same AR07 source validation, without
        # imposing baseline support thresholds before the operator selects it.
        investigate_battery(path, scope, snapshot.sha256, max_intervals=1)
        candidates.append(snapshot.candidate(scope, assignment))
    if not candidates:
        raise ValueError("recording has no selectable connection epoch")
    return candidates


def _serialized(method):
    @wraps(method)
    def call(self, *args, **kwargs):
        with self._lock():
            return method(self, *args, **kwargs)
    return call


class HistoryStore:
    def __init__(self, sessions_dir: Path):
        self.directory = Path(sessions_dir) / "drive-history"
        self._thread_lock = threading.RLock()
        self._local = threading.local()

    @contextmanager
    def _lock(self):
        with self._thread_lock:
            if getattr(self._local, "held", False):
                yield
                return
            no_links(self.directory)
            self.directory.mkdir(parents=True, exist_ok=True)
            lock = self.directory / ".write.lock"
            no_links(lock)
            fd = os.open(lock, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
            try:
                fcntl.flock(fd, fcntl.LOCK_EX)
                self._local.held = True
                yield
            finally:
                self._local.held = False
                fcntl.flock(fd, fcntl.LOCK_UN)
                os.close(fd)

    def _path(self, identity: str, prefix: str) -> Path:
        if not isinstance(identity, str) or not re.fullmatch(re.escape(prefix) + r"[0-9a-f]{64}", identity):
            raise ValueError("invalid history identity")
        path = self.directory / f"{identity}.history.json"
        no_links(path)
        return path

    def _write(self, identity: str, prefix: str, data: str) -> Path:
        path = self._path(identity, prefix)
        if path.exists():
            if path.read_text() != data:
                raise ValueError("existing immutable history evidence differs")
            return path
        # Atomic exclusive publication: readers never observe a partial JSON.
        fd, name = tempfile.mkstemp(prefix=".staging-", dir=self.directory)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
            os.link(name, path)
            directory_fd = os.open(self.directory, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(directory_fd)
            finally:
                os.close(directory_fd)
        finally:
            Path(name).unlink(missing_ok=True)
        return path

    def save_partition(self, partition: HistoryPartition) -> Path:
        partition = HistoryPartition.model_validate_json(partition.model_dump_json())
        with self._lock():
            return self._write(partition.partition_id, "hp-", partition.model_dump_json(indent=1))

    @_serialized
    def read_partition(self, identity: str) -> HistoryPartition:
        result = HistoryPartition.model_validate_json(self._path(identity, "hp-").read_bytes())
        if result.partition_id != identity:
            raise ValueError("partition filename differs from its evidence digest")
        if result.maintenance_transition_required:
            from .maintenance_runtime import read_transition_reservation
            reservation = read_transition_reservation(self, identity)
            if reservation is None or reservation.new_partition != result:
                raise ValueError("transition group is missing its exact immutable reservation")
        return result

    @_serialized
    def partitions(self) -> tuple[HistoryPartition, ...]:
        no_links(self.directory)
        return tuple(self.read_partition(p.name.removesuffix(".history.json"))
                     for p in sorted(self.directory.glob("hp-*.history.json")))

    @_serialized
    def assignment(self, fingerprint: str) -> str | None:
        path = self._path("ha-" + fingerprint, "ha-")
        if not path.exists():
            return None
        value = json.loads(path.read_bytes())
        if (not isinstance(value, dict) or set(value) != {"format", "acquisition_fingerprint", "partition_id"}
                or value["format"] != "toyotascan.history-assignment-1"
                or value["acquisition_fingerprint"] != fingerprint):
            raise ValueError("invalid acquisition partition assignment")
        return self.read_partition(value["partition_id"]).partition_id

    def _check_assignments(self, windows, *, require: bool) -> list[tuple[str, str]]:
        new = []
        for window in windows:
            assigned = self.assignment(window.acquisition_fingerprint)
            if assigned is not None and assigned != window.partition_id:
                raise ValueError("recording already belongs to another immutable manual partition")
            if assigned is None:
                if require:
                    raise ValueError("saved history is missing its immutable source assignment")
                new.append((window.acquisition_fingerprint, window.partition_id))
        return new

    def _assign(self, assignments):
        # All conflicts are preflighted under the same process-safe lock. A
        # crash can leave a conservative assignment reservation, never a visible
        # accepted baseline/run with missing assignments. Reservations remain.
        for fingerprint, partition_id in assignments:
            data = json.dumps({"format": "toyotascan.history-assignment-1",
                               "acquisition_fingerprint": fingerprint, "partition_id": partition_id}, sort_keys=True)
            self._write("ha-" + fingerprint, "ha-", data)

    def save_baseline(self, baseline: AcceptedBaseline) -> Path:
        from .longitudinal import revalidate_baseline
        from .maintenance_runtime import guard_history_windows
        revalidate_baseline(baseline)
        with self._lock():
            guard_history_windows(self, baseline.partition, baseline.references)
            if self.read_partition(baseline.partition.partition_id) != baseline.partition:
                raise ValueError("baseline partition differs from its saved declaration")
            assignments = self._check_assignments(baseline.references, require=False)
            path = self._path(baseline.baseline_id, "hb-")
            data = baseline.model_dump_json(indent=1)
            if path.exists() and path.read_text() != data:
                raise ValueError("existing immutable baseline differs")
            self._assign(assignments)
            return self._write(baseline.baseline_id, "hb-", data)

    @_serialized
    def read_baseline(self, identity: str) -> AcceptedBaseline:
        from .longitudinal import revalidate_baseline
        result = AcceptedBaseline.model_validate_json(self._path(identity, "hb-").read_bytes())
        if result.baseline_id != identity or self.read_partition(result.partition.partition_id) != result.partition:
            raise ValueError("baseline filename or partition differs from its evidence digest")
        revalidate_baseline(result)
        self._check_assignments(result.references, require=True)
        return result

    def _validate_comparison(self, comparison: HistoryComparison):
        from .longitudinal import compare_history
        baseline = self.read_baseline(comparison.baseline.baseline_id)
        if baseline != comparison.baseline:
            raise ValueError("comparison references a different saved baseline")
        expected = compare_history(baseline, tuple(t.window for t in comparison.targets), title=comparison.title,
                                   created_by=comparison.created_by, created_utc=comparison.created_utc)
        if expected != comparison:
            raise ValueError("comparison output differs from its immutable method inputs")

    def save_comparison(self, comparison: HistoryComparison) -> Path:
        from .maintenance_runtime import guard_history_windows
        with self._lock():
            self._validate_comparison(comparison)
            guard_history_windows(self, comparison.baseline.partition,
                (*comparison.baseline.references, *(t.window for t in comparison.targets)))
            assignments = self._check_assignments((t.window for t in comparison.targets), require=False)
            path = self._path(comparison.comparison_id, "hc-")
            data = comparison.model_dump_json(indent=1)
            if path.exists() and path.read_text() != data:
                raise ValueError("existing immutable comparison differs")
            self._assign(assignments)
            return self._write(comparison.comparison_id, "hc-", data)

    @_serialized
    def read_comparison(self, identity: str) -> HistoryComparison:
        result = HistoryComparison.model_validate_json(self._path(identity, "hc-").read_bytes())
        if result.comparison_id != identity:
            raise ValueError("comparison filename differs from its evidence digest")
        self._validate_comparison(result)
        self._check_assignments((t.window for t in result.targets), require=True)
        return result

    @_serialized
    def index(self) -> HistoryIndex:
        no_links(self.directory)
        baselines = [self.read_baseline(p.name.removesuffix(".history.json"))
                     for p in sorted(self.directory.glob("hb-*.history.json"))]
        comparisons = [self.read_comparison(p.name.removesuffix(".history.json"))
                       for p in sorted(self.directory.glob("hc-*.history.json"))]
        return HistoryIndex(
            baselines=tuple(HistoryBaselineSummary(baseline_id=b.baseline_id, title=b.title,
                            partition_id=b.partition.partition_id, vehicle_ref=b.partition.configuration.vehicle_ref,
                            accepted_utc=b.accepted_utc, reference_count=len(b.references)) for b in baselines),
            comparisons=tuple(HistoryComparisonSummary(comparison_id=c.comparison_id, baseline_id=c.baseline.baseline_id,
                              title=c.title, created_utc=c.created_utc, target_count=len(c.targets),
                              abstaining_count=sum(bool(t.absence_reasons) for t in c.targets)) for c in comparisons))
