"""Head-published investigation revisions under the shared history transaction lock.

Only revisions named by a verified head are committed. Interrupted writes may
leave immutable orphans; discovery and backups never promote them implicitly.
"""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
import re
import stat
import tempfile

from .investigation_records import MAX_REVISIONS, InvestigationHead, InvestigationRevision
from .investigations import _canonical, head_for, project, revision_bytes
from .longitudinal_store import HistoryStore, no_links

_ID = re.compile(r"inv-[0-9a-f]{32}")
_HEAD = re.compile(r"(inv-[0-9a-f]{32})\.head\.investigation\.json")
_REVISION = re.compile(r"(inv-[0-9a-f]{32})\.(ir-[0-9a-f]{64})\.investigation\.json")
_HEAD_ID = re.compile(r"ih-[0-9a-f]{64}")


class InvestigationStore:
    def __init__(self, sessions_dir: Path, *, history_store: HistoryStore | None = None):
        no_links(Path(sessions_dir))
        self.sessions_dir = Path(os.path.abspath(sessions_dir))
        self.directory = self.sessions_dir / "investigations"
        self.history_store = history_store if history_store is not None else HistoryStore(self.sessions_dir)
        if (not isinstance(self.history_store, HistoryStore) or
                Path(os.path.abspath(self.history_store.directory)) != self.sessions_dir / "drive-history"):
            raise ValueError("investigations must share the HistoryStore for this exact sessions directory")

    def _head_path(self, investigation_id):
        if not isinstance(investigation_id, str) or _ID.fullmatch(investigation_id) is None:
            raise ValueError("invalid investigation identity")
        return self.directory / f"{investigation_id}.head.investigation.json"

    def _revision_path(self, investigation_id, revision_id):
        self._head_path(investigation_id)
        if not isinstance(revision_id, str) or re.fullmatch(r"ir-[0-9a-f]{64}", revision_id) is None:
            raise ValueError("invalid investigation revision identity")
        return self.directory / f"{investigation_id}.{revision_id}.investigation.json"

    def _check_directory(self):
        no_links(self.directory)
        if self.directory.exists() and not self.directory.is_dir():
            raise ValueError("investigation evidence directory is not a directory")

    @staticmethod
    def _read_bytes(path):
        no_links(path)
        try:
            fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            with os.fdopen(fd, "rb") as stream:
                if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
                    raise ValueError("investigation evidence must be a regular file")
                return stream.read()
        except OSError as exc:
            raise ValueError(f"cannot read committed investigation evidence: {path.name}") from exc

    @staticmethod
    def _check_expected(head, expected_head_id):
        if expected_head_id is None:
            return
        if not isinstance(expected_head_id, str) or _HEAD_ID.fullmatch(expected_head_id) is None:
            raise ValueError("invalid expected investigation head identity")
        if expected_head_id != head.head_id:
            raise RuntimeError("investigation head changed; reload before retrying")

    def _snapshot(self, investigation_id, *, head_data=None, allow_genesis=False):
        self._check_directory()
        head_path = self._head_path(investigation_id)
        no_links(head_path)
        if head_data is None and not head_path.exists():
            if any(self.directory.glob(f"{investigation_id}.*.investigation.json")):
                raise ValueError("investigation revision files exist without their committed head")
            if not allow_genesis:
                raise FileNotFoundError("unknown investigation")
            genesis = head_for(investigation_id, ())
            return project(genesis, ()), {}
        data = self._read_bytes(head_path) if head_data is None else head_data
        head = InvestigationHead.model_validate_json(data)
        if head.investigation_id != investigation_id or data != _canonical(head):
            raise ValueError("investigation head identity or canonical persisted bytes differ")
        snapshot = {head_path.name: data}
        revisions = []
        for ref in head.revisions:
            path = self._revision_path(investigation_id, ref.revision_id)
            data = self._read_bytes(path)
            if hashlib.sha256(data).hexdigest() != ref.sha256:
                raise ValueError("investigation revision bytes differ from the committed head hash")
            revision = InvestigationRevision.model_validate_json(data)
            if revision.revision_id != ref.revision_id or data != revision_bytes(revision):
                raise ValueError("investigation revision filename or canonical persisted bytes differ")
            revisions.append(revision)
            snapshot[path.name] = data
        return project(head, revisions), snapshot

    def read(self, investigation_id: str, expected_head_id: str | None = None):
        with self.history_store._lock():
            ledger, _ = self._snapshot(investigation_id)
            self._check_expected(ledger.head, expected_head_id)
            return ledger

    def _inventory(self):
        self._check_directory()
        heads, owners = {}, set()
        for path in sorted(self.directory.glob("*.investigation.json")):
            no_links(path)
            head, revision = _HEAD.fullmatch(path.name), _REVISION.fullmatch(path.name)
            if head:
                heads[head[1]] = path
            elif revision:
                owners.add(revision[1])
            else:
                raise ValueError("unrecognized investigation evidence filename")
        if owners - heads.keys():
            raise ValueError("investigation revision files exist without their committed head")
        return heads

    def _all_snapshots(self):
        return [self._snapshot(identity, head_data=self._read_bytes(path))
                for identity, path in self._inventory().items()]

    def investigation_ids(self) -> tuple[str, ...]:
        with self.history_store._lock():
            return tuple(sorted(ledger.head.investigation_id for ledger, _ in self._all_snapshots()))

    def committed_files(self) -> dict[str, bytes]:
        """Return exact validated committed bytes, with no mutable path handoff."""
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

    def _publish(self, path, data, *, replace):
        no_links(path)
        if not replace and path.exists():
            if self._read_bytes(path) != data:
                raise ValueError("existing immutable investigation revision differs")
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

    def append(self, investigation_id: str, expected_head_id: str, *, scope, origin, maintenance_checkpoint,
               content, actor: str, reason: str, recorded_utc: str):
        with self.history_store._lock():
            ledger, files = self._snapshot(investigation_id, allow_genesis=True)
            if expected_head_id is None:
                raise ValueError("append requires an explicit expected investigation head")
            self._check_expected(ledger.head, expected_head_id)
            if ledger.head.count >= MAX_REVISIONS:
                raise ValueError(f"investigation is limited to {MAX_REVISIONS} revisions")
            revision = InvestigationRevision(
                investigation_id=investigation_id, sequence=ledger.head.count + 1,
                previous_revision_id=ledger.head.tail_revision_id, previous_head_id=ledger.head.head_id,
                scope=scope, origin=origin, maintenance_checkpoint=maintenance_checkpoint, content=content,
                actor=actor, reason=reason, recorded_utc=recorded_utc,
            )
            revisions = (*ledger.revisions, revision)
            next_head = head_for(investigation_id, revisions)
            result = project(next_head, revisions)
            self._ensure_directory()
            head_path = self._head_path(investigation_id)
            if not files:
                self._publish(head_path, _canonical(ledger.head), replace=False)
            self._publish(self._revision_path(investigation_id, revision.revision_id), revision_bytes(revision), replace=False)
            self._publish(head_path, _canonical(next_head), replace=True)
            return result
