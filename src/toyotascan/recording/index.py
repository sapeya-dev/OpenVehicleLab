"""SQLite index for finished sessions and user bookmarks.

Session files stay the immutable evidence. The index is derived data (it
can be rebuilt from the files) except for bookmarks/annotations, which are
user data and are included in backups.
"""

from __future__ import annotations

import json
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path

from toyotascan.contracts import Measurement

from .session_file import read_session

SCHEMA = """
PRAGMA journal_mode=WAL;
CREATE TABLE IF NOT EXISTS sessions (
    id TEXT PRIMARY KEY, file TEXT NOT NULL, mtime_ns INTEGER NOT NULL, size INTEGER NOT NULL,
    integrity TEXT NOT NULL, header_json TEXT NOT NULL, indexed_utc TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS samples (
    session_id TEXT NOT NULL, signal_id TEXT NOT NULL, t_ns INTEGER NOT NULL,
    value REAL, quality TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS samples_by_signal ON samples(session_id, signal_id, t_ns);
CREATE TABLE IF NOT EXISTS bookmarks (
    id INTEGER PRIMARY KEY AUTOINCREMENT, session_id TEXT NOT NULL, t_ns INTEGER NOT NULL,
    label TEXT NOT NULL, note TEXT, created_utc TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS bookmarks_by_session ON bookmarks(session_id, t_ns);
"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


class SessionIndex:
    def __init__(self, db_path: str | Path):
        self.path = Path(db_path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._db = sqlite3.connect(self.path, check_same_thread=False)
        self._db.executescript(SCHEMA)

    def close(self) -> None:
        with self._lock:
            self._db.close()

    def ensure_indexed(self, path: Path) -> str:
        """Index a finished session file if new or changed. Returns its id."""
        st = path.stat()
        rec = None
        with self._lock:
            row = self._db.execute("SELECT id, mtime_ns, size FROM sessions WHERE file = ?", (path.name,)).fetchone()
        if row and row[1] == st.st_mtime_ns and row[2] == st.st_size:
            return row[0]
        rec = read_session(path)
        sid = rec.header.session_id
        rows = [(sid, m.signal_id, m.timestamps.response_completed_monotonic_ns, m.value, m.quality.value)
                for m in rec.of_type(Measurement)]
        with self._lock, self._db:
            self._db.execute("DELETE FROM samples WHERE session_id = ?", (sid,))
            self._db.executemany("INSERT INTO samples VALUES (?, ?, ?, ?, ?)", rows)
            self._db.execute(
                "INSERT OR REPLACE INTO sessions VALUES (?, ?, ?, ?, ?, ?, ?)",
                (sid, path.name, st.st_mtime_ns, st.st_size, rec.integrity, rec.header.model_dump_json(), _now()),
            )
        return sid

    def samples(self, session_id: str, signal_id: str, start_ns: int | None = None,
                end_ns: int | None = None) -> list[tuple[int, float | None, str]]:
        q = "SELECT t_ns, value, quality FROM samples WHERE session_id = ? AND signal_id = ?"
        args: list = [session_id, signal_id]
        if start_ns is not None:
            q += " AND t_ns >= ?"
            args.append(start_ns)
        if end_ns is not None:
            q += " AND t_ns < ?"
            args.append(end_ns)
        with self._lock:
            return [tuple(r) for r in self._db.execute(q + " ORDER BY t_ns", args)]

    def indexed(self) -> list[dict]:
        with self._lock:
            rows = self._db.execute("SELECT id, file, integrity, header_json FROM sessions ORDER BY id").fetchall()
        return [{"id": r[0], "file": r[1], "integrity": r[2], "header": json.loads(r[3])} for r in rows]

    # -- bookmarks ------------------------------------------------------------
    def add_bookmark(self, session_id: str, t_ns: int, label: str, note: str | None = None) -> dict:
        created = _now()
        with self._lock, self._db:
            cur = self._db.execute(
                "INSERT INTO bookmarks (session_id, t_ns, label, note, created_utc) VALUES (?, ?, ?, ?, ?)",
                (session_id, t_ns, label, note, created),
            )
        return {"id": cur.lastrowid, "session_id": session_id, "t_ns": t_ns, "label": label, "note": note,
                "created_utc": created}

    def bookmarks(self, session_id: str) -> list[dict]:
        with self._lock:
            rows = self._db.execute(
                "SELECT id, session_id, t_ns, label, note, created_utc FROM bookmarks WHERE session_id = ? ORDER BY t_ns",
                (session_id,),
            ).fetchall()
        return [dict(zip(("id", "session_id", "t_ns", "label", "note", "created_utc"), r)) for r in rows]

    def delete_bookmark(self, session_id: str, bookmark_id: int) -> bool:
        with self._lock, self._db:
            cur = self._db.execute("DELETE FROM bookmarks WHERE session_id = ? AND id = ?", (session_id, bookmark_id))
        return cur.rowcount > 0
