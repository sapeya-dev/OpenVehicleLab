"""Head-published maintenance ledger sharing AR10's process/thread transaction lock.

An immutable entry becomes committed only when the durable head names it.
Unreferenced entries from interrupted publication are retained but never folded,
catalogued as observations, or included in committed backup snapshots.
"""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
import re
import stat
import tempfile

from .longitudinal_store import HistoryStore, no_links
from .maintenance import _canonical, entry_bytes, head_for, project
from .maintenance_records import MaintenanceEntry, MaintenanceHead

_HEAD = re.compile(r"mv-([0-9a-f]{64})\.head\.maintenance\.json")
_ENTRY = re.compile(r"mv-([0-9a-f]{64})\.(me-[0-9a-f]{64})\.maintenance\.json")
_HEAD_ID = re.compile(r"mh-[0-9a-f]{64}")


class MaintenanceStore:
    def __init__(self, sessions_dir: Path, *, history_store: HistoryStore | None = None):
        no_links(Path(sessions_dir))
        self.sessions_dir = Path(os.path.abspath(sessions_dir))
        self.directory = self.sessions_dir / "maintenance"
        self.history_store = history_store if history_store is not None else HistoryStore(self.sessions_dir)
        if (not isinstance(self.history_store, HistoryStore) or
                Path(os.path.abspath(self.history_store.directory)) != self.sessions_dir / "drive-history"):
            raise ValueError("maintenance must share the HistoryStore for this exact sessions directory")

    @staticmethod
    def _vehicle_hash(vehicle_ref: str) -> str:
        # Constructing genesis validates the complete pseudonym; paths use only
        # its digest, never user-controlled path syntax or lossy normalization.
        head_for(vehicle_ref, ())
        return hashlib.sha256(vehicle_ref.encode("utf-8")).hexdigest()

    def _head_path(self, vehicle_ref: str) -> Path:
        return self.directory / f"mv-{self._vehicle_hash(vehicle_ref)}.head.maintenance.json"

    def _entry_path(self, vehicle_ref: str, entry_id: str) -> Path:
        if not isinstance(entry_id, str) or re.fullmatch(r"me-[0-9a-f]{64}", entry_id) is None:
            raise ValueError("invalid maintenance entry identity")
        return self.directory / f"mv-{self._vehicle_hash(vehicle_ref)}.{entry_id}.maintenance.json"

    def _check_directory(self):
        no_links(self.directory)
        if self.directory.exists() and not self.directory.is_dir():
            raise ValueError("maintenance evidence directory is not a directory")

    @staticmethod
    def _read_bytes(path: Path) -> bytes:
        no_links(path)
        try:
            fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            with os.fdopen(fd, "rb") as stream:
                if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
                    raise ValueError("maintenance evidence must be a regular file")
                return stream.read()
        except OSError as exc:
            raise ValueError(f"cannot read committed maintenance evidence: {path.name}") from exc

    @staticmethod
    def _check_expected(head, expected_head_id):
        if expected_head_id is None:
            return
        if not isinstance(expected_head_id, str) or _HEAD_ID.fullmatch(expected_head_id) is None:
            raise ValueError("invalid expected maintenance head identity")
        if expected_head_id != head.head_id:
            raise RuntimeError("maintenance head changed; reload the current ledger before retrying")

    def _snapshot(self, vehicle_ref, *, head_data=None):
        self._check_directory()
        head_path = self._head_path(vehicle_ref)
        no_links(head_path)
        if head_data is None and not head_path.exists():
            if any(self.directory.glob(f"mv-{self._vehicle_hash(vehicle_ref)}.*.maintenance.json")):
                raise ValueError("maintenance entry files exist without their committed head")
            genesis = head_for(vehicle_ref, ())
            return project(genesis, ()), {}
        data = self._read_bytes(head_path) if head_data is None else head_data
        head = MaintenanceHead.model_validate_json(data)
        if head.vehicle_ref != vehicle_ref or data != _canonical(head):
            raise ValueError("maintenance head vehicle or canonical persisted bytes differ")
        snapshot = {head_path.name: data}
        entries = []
        for ref in head.entries:
            path = self._entry_path(vehicle_ref, ref.entry_id)
            data = self._read_bytes(path)
            if hashlib.sha256(data).hexdigest() != ref.sha256:
                raise ValueError("maintenance entry bytes differ from the committed head hash")
            entry = MaintenanceEntry.model_validate_json(data)
            if entry.entry_id != ref.entry_id or data != entry_bytes(entry):
                raise ValueError("maintenance entry filename or canonical persisted bytes differ")
            entries.append(entry)
            snapshot[path.name] = data
        return project(head, entries), snapshot

    def read(self, vehicle_ref: str, expected_head_id: str | None = None):
        with self.history_store._lock():
            ledger, _ = self._snapshot(vehicle_ref)
            self._check_expected(ledger.head, expected_head_id)
            return ledger

    def _inventory(self):
        self._check_directory()
        heads, owners = {}, set()
        for path in sorted(self.directory.glob("*.maintenance.json")):
            no_links(path)
            head, entry = _HEAD.fullmatch(path.name), _ENTRY.fullmatch(path.name)
            if head:
                heads[head[1]] = path
            elif entry:
                owners.add(entry[1])
            else:
                raise ValueError("unrecognized maintenance evidence filename")
        if owners - heads.keys():
            raise ValueError("maintenance entry files exist without their committed head")
        return heads

    def _all_snapshots(self):
        result = []
        for vehicle_hash, path in self._inventory().items():
            data = self._read_bytes(path)
            head = MaintenanceHead.model_validate_json(data)
            if vehicle_hash != self._vehicle_hash(head.vehicle_ref):
                raise ValueError("maintenance head filename differs from vehicle identity")
            result.append(self._snapshot(head.vehicle_ref, head_data=data))
        return result

    def vehicles(self) -> tuple[str, ...]:
        with self.history_store._lock():
            return tuple(sorted(ledger.head.vehicle_ref for ledger, _ in self._all_snapshots()))

    def committed_files(self) -> dict[str, bytes]:
        """Return exact verified bytes while retaining no mutable path references."""
        with self.history_store._lock():
            result = {}
            for _, snapshot in self._all_snapshots():
                result.update(snapshot)
            return dict(sorted(result.items()))

    @staticmethod
    def _sync_directory(directory):
        fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)

    def _ensure_directory(self):
        self._check_directory()
        if not self.directory.exists():
            self.directory.mkdir()
            self._sync_directory(self.sessions_dir)

    def _publish(self, path: Path, data: bytes, *, replace: bool):
        no_links(path)
        if not replace and path.exists():
            if self._read_bytes(path) != data:
                raise ValueError("existing immutable maintenance entry differs")
            return
        fd, name = tempfile.mkstemp(prefix=".staging-", dir=self.directory)
        try:
            with os.fdopen(fd, "wb") as stream:
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
            if replace:
                os.replace(name, path)
            else:
                os.link(name, path)
                Path(name).unlink()
            self._sync_directory(self.directory)
        finally:
            Path(name).unlink(missing_ok=True)

    def append(self, vehicle_ref: str, expected_head_id: str, *, operation: str, actor: str, recorded_utc: str,
               observation=None, target_entry_id=None, reason=None, transition=None):
        with self.history_store._lock():
            ledger, files = self._snapshot(vehicle_ref)
            if expected_head_id is None:
                raise ValueError("append requires an explicit expected maintenance head")
            self._check_expected(ledger.head, expected_head_id)
            if ledger.head.count >= 2000:
                raise ValueError("maintenance ledger is limited to 2000 entries per vehicle")
            entry = MaintenanceEntry(
                vehicle_ref=vehicle_ref, sequence=ledger.head.count + 1, previous_entry_id=ledger.head.tail_entry_id,
                previous_head_id=ledger.head.head_id, operation=operation, actor=actor, recorded_utc=recorded_utc,
                observation=observation, target_entry_id=target_entry_id, reason=reason, transition=transition,
                preserve_historical_results_acknowledged=True if operation == "transition" else None,
            )
            # User conflicts are HTTP 409; the same invalid links on disk are
            # corruption and project() rejects them with ValueError.
            active = {item.current_entry_id for item in ledger.items if item.status == "active"}
            if operation in ("correct", "retract") and target_entry_id not in active:
                raise RuntimeError("observation revision changed or is no longer active")
            if operation == "transition":
                if entry.transition.request.trigger_entry_id not in active:
                    raise RuntimeError("transition trigger revision changed or is no longer active")
            entries = (*ledger.entries, entry)
            next_head = head_for(vehicle_ref, entries)
            result = project(next_head, entries)
            self._ensure_directory()
            head_path = self._head_path(vehicle_ref)
            if not files:
                # A durable genesis precedes every first-entry publication.
                self._publish(head_path, _canonical(ledger.head), replace=False)
            self._publish(self._entry_path(vehicle_ref, entry.entry_id), entry_bytes(entry), replace=False)
            self._publish(head_path, _canonical(next_head), replace=True)
            return result
