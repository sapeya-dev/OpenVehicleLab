"""Backup and restore of session files and user data (bookmarks).

The archive holds a ``manifest.json`` with SHA-256 per file. Restore
verifies every checksum before writing anything, rejects unsafe member
names, and never overwrites an existing file. The SQLite index is rebuilt
from session files; only bookmarks are carried, as JSON.
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import re
import sqlite3
import tarfile
import tempfile
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath

FORMAT = "toyotascan.backup"
_ALLOWED = (".jsonl", ".jsonl.gz")


class BackupError(ValueError):
    pass


def _bookmarks(sessions_dir: Path) -> list[dict]:
    db = sessions_dir / "index.sqlite"
    if not db.is_file():
        return []
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    try:
        rows = con.execute("SELECT session_id, t_ns, label, note, created_utc FROM bookmarks ORDER BY id").fetchall()
    except sqlite3.OperationalError:
        rows = []
    finally:
        con.close()
    return [dict(zip(("session_id", "t_ns", "label", "note", "created_utc"), r)) for r in rows]


def _add(tar: tarfile.TarFile, name: str, data: bytes) -> None:
    info = tarfile.TarInfo(name)
    info.size = len(data)
    info.mtime = 0
    info.mode = 0o600
    tar.addfile(info, io.BytesIO(data))


def create_backup(sessions_dir: Path, out: Path) -> dict:
    # History has linked immutable files and assignment reservations. Serialize
    # discovery and snapshotting against history publication so a backup cannot
    # include a run but miss a concurrently created assignment it requires.
    history = sessions_dir / "drive-history"
    maintenance = sessions_dir / "maintenance"
    investigations = sessions_dir / "investigations"
    if any(p.exists() or p.is_symlink() for p in (history, maintenance, investigations)):
        from toyotascan.evidence.longitudinal_store import HistoryStore
        from toyotascan.evidence.maintenance_store import MaintenanceStore
        from toyotascan.evidence.maintenance_runtime import validate_transition_links, validate_transition_reservations
        from toyotascan.evidence.investigation_store import InvestigationStore
        store = HistoryStore(sessions_dir)
        with store._lock():
            store.partitions()
            validate_transition_reservations(store)
            ledger = MaintenanceStore(sessions_dir, history_store=store)
            for vehicle in ledger.vehicles():
                validate_transition_links(ledger.read(vehicle), store)
            cases = InvestigationStore(sessions_dir, history_store=store)
            return _create_backup(sessions_dir, out, maintenance_files=ledger.committed_files(),
                                  investigation_files=cases.committed_files())
    # No history existed at this snapshot boundary. Do not discover a partially
    # published first history transaction later while copying unrelated files.
    return _create_backup(sessions_dir, out, include_history=False)


def _create_backup(sessions_dir: Path, out: Path, *, include_history: bool = True,
                   maintenance_files=None, investigation_files=None) -> dict:
    files = sorted(p for p in sessions_dir.iterdir() if p.is_file() and p.name.endswith(_ALLOWED)) \
        if sessions_dir.is_dir() else []
    entries = {f"sessions/{p.name}": p for p in files}
    for folder, suffix in (("cases", ".case.json"), ("derived", ".derived.json"),
                           ("events", ".event.json"), ("case-events", ".case-event.json"),
                           ("case-battery", ".battery-case.json"), ("drive-history", ".history.json")):
        if folder == "drive-history" and not include_history:
            continue
        entries.update({f"{folder}/{p.name}": p for p in sorted((sessions_dir / folder).glob(f"*{suffix}")) if p.is_file()})
    entries.update({f"maintenance/{name}": data for name, data in (maintenance_files or {}).items()})
    entries.update({f"investigations/{name}": data for name, data in (investigation_files or {}).items()})
    bookmarks = json.dumps(_bookmarks(sessions_dir), indent=1).encode()
    manifest = {
        "format": FORMAT, "format_version": 1,
        "created_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "files": {},
        "bookmarks_sha256": hashlib.sha256(bookmarks).hexdigest(),
        "note": "Session files may contain a VIN; keep backups private.",
    }
    out.parent.mkdir(parents=True, exist_ok=True)
    # Hash the exact snapshot archived, with bounded memory for long recordings.
    with tempfile.TemporaryDirectory(prefix="toyotascan-backup-") as staging:
        snapshots = {}
        for n, (name, p) in enumerate(entries.items()):
            if isinstance(p, bytes):
                target = Path(staging) / str(n)
                target.write_bytes(p)
                manifest["files"][name] = hashlib.sha256(p).hexdigest()
                snapshots[name] = target
                continue
            if p.is_symlink() or p.parent.is_symlink():
                raise BackupError(f"refusing symlink source: {p}")
            target = Path(staging) / str(n)
            sha = hashlib.sha256()
            with p.open("rb") as source, target.open("xb") as snapshot:
                for chunk in iter(lambda: source.read(1024 * 1024), b""):
                    sha.update(chunk)
                    snapshot.write(chunk)
            manifest["files"][name] = sha.hexdigest()
            snapshots[name] = target
        if investigation_files:
            # Validate the exact copied snapshot, not mutable source paths. This
            # also detects a dependency changed by a legacy writer while copied.
            graph = Path(staging) / "graph"
            graph.mkdir()
            for name, source in snapshots.items():
                target = _destination(graph, name)
                target.parent.mkdir(parents=True, exist_ok=True)
                os.link(source, target)
            _validate_graph(graph, {n: p.read_bytes() for n, p in snapshots.items()
                                    if n.startswith(("maintenance/", "investigations/"))})
        with open(out, "xb") as raw, tarfile.open(fileobj=raw, mode="w:gz") as tar:
            _add(tar, "manifest.json", json.dumps(manifest, indent=1).encode())
            _add(tar, "bookmarks.json", bookmarks)
            for name, p in snapshots.items():
                info = tarfile.TarInfo(name)
                info.size, info.mtime, info.mode = p.stat().st_size, 0, 0o600
                with p.open("rb") as snapshot:
                    tar.addfile(info, snapshot)
    return manifest


def _safe(name: str) -> bool:
    pp = PurePosixPath(name)
    return pp.as_posix() == name and not pp.is_absolute() and ".." not in pp.parts and (
        name in ("manifest.json", "bookmarks.json")
        or (len(pp.parts) == 2 and pp.parts[0] == "sessions" and pp.name.endswith(_ALLOWED))
        or (len(pp.parts) == 2 and pp.parts[0] == "cases" and pp.name.endswith(".case.json"))
        or (len(pp.parts) == 2 and pp.parts[0] == "derived" and pp.name.endswith(".derived.json"))
        or (len(pp.parts) == 2 and pp.parts[0] == "events" and pp.name.endswith(".event.json"))
        or (len(pp.parts) == 2 and pp.parts[0] == "case-events" and pp.name.endswith(".case-event.json"))
        or (len(pp.parts) == 2 and pp.parts[0] == "case-battery" and pp.name.endswith(".battery-case.json"))
        or (len(pp.parts) == 2 and pp.parts[0] == "drive-history"
            and re.fullmatch(r"h[pabct]-[0-9a-f]{64}\.history\.json", pp.name) is not None)
        or (len(pp.parts) == 2 and pp.parts[0] == "maintenance"
            and re.fullmatch(r"mv-[0-9a-f]{64}\.(head|me-[0-9a-f]{64})\.maintenance\.json", pp.name) is not None)
        or (len(pp.parts) == 2 and pp.parts[0] == "investigations"
            and re.fullmatch(r"inv-[0-9a-f]{32}\.(head|ir-[0-9a-f]{64})\.investigation\.json", pp.name) is not None)
    )


def _destination(root, name):
    part = PurePosixPath(name)
    return root / part.name if part.parts[0] == "sessions" else root / name


def _validate_graph(staged, contents):
    from toyotascan.evidence.longitudinal_store import HistoryStore
    from toyotascan.evidence.maintenance_store import MaintenanceStore
    from toyotascan.evidence.maintenance_runtime import validate_transition_links, validate_transition_reservations
    from toyotascan.evidence.investigation_runtime import validate_investigation_graph

    check = HistoryStore(staged)
    validate_transition_reservations(check)
    check.partitions()
    for path in check.directory.glob("ha-*.history.json"):
        check.assignment(path.name.removeprefix("ha-").removesuffix(".history.json"))
    check.index()
    ledger = MaintenanceStore(staged, history_store=check)
    for vehicle in ledger.vehicles():
        validate_transition_links(ledger.read(vehicle), check)
    committed = {f"maintenance/{name}": data for name, data in ledger.committed_files().items()}
    if committed != {n: d for n, d in contents.items() if n.startswith("maintenance/")}:
        raise BackupError("archive includes uncommitted maintenance entries")
    cases = {f"investigations/{name}": data for name, data in validate_investigation_graph(staged, history_store=check).items()}
    if cases != {n: d for n, d in contents.items() if n.startswith("investigations/")}:
        raise BackupError("archive includes uncommitted investigation revisions")


def restore_backup(archive: Path, sessions_dir: Path) -> list[Path]:
    contents: dict[str, bytes] = {}
    with tarfile.open(archive, mode="r:gz") as tar:
        for m in tar.getmembers():
            if not m.isfile() or not _safe(m.name):
                raise BackupError(f"unsafe or unexpected archive member: {m.name!r}")
            if m.name in contents:
                raise BackupError(f"duplicate archive member: {m.name!r}")
            fh = tar.extractfile(m)
            contents[m.name] = fh.read() if fh else b""
    try:
        manifest = json.loads(contents["manifest.json"])
    except (KeyError, ValueError):
        raise BackupError("archive has no valid manifest") from None
    if manifest.get("format") != FORMAT or manifest.get("format_version") != 1:
        raise BackupError("not a ToyotaScan backup")
    expected = manifest.get("files")
    if not isinstance(expected, dict):
        raise BackupError("invalid backup file manifest")
    present = {k for k in contents if k.startswith(("sessions/", "cases/", "derived/", "events/", "case-events/", "case-battery/", "drive-history/", "maintenance/", "investigations/"))}
    if present != set(expected):
        raise BackupError("archive files do not match the manifest")
    for name, digest in expected.items():
        if hashlib.sha256(contents[name]).hexdigest() != digest:
            raise BackupError(f"checksum mismatch for {name}")
    bookmarks_raw = contents.get("bookmarks.json", b"[]")
    if hashlib.sha256(bookmarks_raw).hexdigest() != manifest.get("bookmarks_sha256"):
        raise BackupError("checksum mismatch for bookmarks.json")

    try:
        bookmarks = json.loads(bookmarks_raw)
    except ValueError:
        raise BackupError("invalid bookmarks JSON") from None
    if not isinstance(bookmarks, list) or any(
        not isinstance(b, dict) or not isinstance(b.get("session_id"), str)
        or not isinstance(b.get("label"), str) or type(b.get("t_ns")) is not int
        or not 0 <= b["t_ns"] <= 2**63 - 1 or b.get("note") is not None and not isinstance(b["note"], str)
        for b in bookmarks
    ):
        raise BackupError("invalid bookmark fields")
    if any(name.startswith(("drive-history/", "maintenance/", "investigations/")) for name in expected):
        from toyotascan.evidence.longitudinal_store import HistoryStore
        # Validate the self-contained immutable graph before touching the
        # destination. Historical embedded results can outlive their raw files;
        # raw presence is separately disclosed, not silently reconstructed.
        with tempfile.TemporaryDirectory(prefix="toyotascan-restore-history-") as temporary:
            staged = Path(temporary)
            for name in expected:
                destination = _destination(staged, name)
                destination.parent.mkdir(parents=True, exist_ok=True)
                destination.write_bytes(contents[name])
            _validate_graph(staged, contents)
        # Archive contents are validated before acquiring/creating local state.
        # Preflight and publication share the same lock as history readers,
        # writers and backup snapshots, including concurrent first restoration.
        with HistoryStore(sessions_dir)._lock():
            return _restore_contents(contents, expected, bookmarks, sessions_dir)
    return _restore_contents(contents, expected, bookmarks, sessions_dir)


def _restore_contents(contents, expected, bookmarks, sessions_dir: Path) -> list[Path]:
    # Validate every destination before any write. A same-name/different-content
    # recording cannot be skipped while its event/case sidecars are restored.
    destinations = {}
    if sessions_dir.is_symlink():
        raise BackupError("restore destination must not be a symlink")
    for name in sorted(expected):
        part = PurePosixPath(name)
        dst = sessions_dir / part.name if part.parts[0] == "sessions" else sessions_dir / part.parts[0] / part.name
        if dst.is_symlink() or dst.parent.is_symlink():
            raise BackupError(f"symlink restore destination: {dst}")
        if dst.exists() and (not dst.is_file() or hashlib.sha256(dst.read_bytes()).hexdigest() != expected[name]):
            raise BackupError(f"existing destination differs: {dst}")
        destinations[name] = dst
    if (sessions_dir / "index.sqlite").is_symlink():
        raise BackupError("bookmark index must not be a symlink")
    sessions_dir.mkdir(parents=True, exist_ok=True)
    restored = []
    def restore_order(item):
        name, _ = item
        pp = PurePosixPath(name)
        # Raw/legacy evidence first, then every declaration, every assignment,
        # every baseline, and finally comparisons. Interrupted publication can
        # leave conservative prerequisites but never a newly published history
        # result whose prerequisites were scheduled later.
        rank = {"ht": 1, "hp": 2, "ha": 3, "hb": 4, "hc": 5}
        if pp.parts[0] == "maintenance":
            return (7 if ".head." in pp.name else 6, name)
        if pp.parts[0] == "investigations":
            return (9 if ".head." in pp.name else 8, name)
        return (rank.get(pp.name.split("-", 1)[0], 0) if pp.parts[0] == "drive-history" else 0, name)

    for name, dst in sorted(destinations.items(), key=restore_order):
        if dst.exists():
            continue
        dst.parent.mkdir(parents=True, exist_ok=True)
        fd, staging = tempfile.mkstemp(prefix=".restore-", dir=dst.parent)
        try:
            with os.fdopen(fd, "wb") as fh:
                fh.write(contents[name])
                fh.flush()
                os.fsync(fh.fileno())
            os.link(staging, dst)  # exclusive atomic publication, never partial JSON/raw
            directory_fd = os.open(dst.parent, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(directory_fd)
            finally:
                os.close(directory_fd)
        finally:
            Path(staging).unlink(missing_ok=True)
        restored.append(dst)
    if bookmarks:
        from .index import SessionIndex

        idx = SessionIndex(sessions_dir / "index.sqlite")
        try:
            existing = {(b["session_id"], b["t_ns"], b["label"]) for sid in {x["session_id"] for x in bookmarks}
                        for b in idx.bookmarks(sid)}
            for b in bookmarks:
                if (b["session_id"], b["t_ns"], b["label"]) not in existing:
                    idx.add_bookmark(b["session_id"], b["t_ns"], b["label"], b.get("note"))
        finally:
            idx.close()
    return restored
