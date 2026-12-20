"""Live session hub: one acquisition owner, a bounded live store and
bounded per-client stream queues.

Acquisition and replay run in a worker thread. Records flow to the session
file (written only by that thread), the live store, and a pending deque the
event loop drains into stream batches every 100 ms. A slow WebSocket client
loses its oldest batches and is told how many; nothing is fabricated to
fill a gap.
"""

from __future__ import annotations

import asyncio
import gzip
import itertools
import json
import re
import secrets
import threading
import time
from collections import defaultdict, deque
from contextlib import contextmanager
from copy import deepcopy
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

from pydantic import BaseModel

from toyotascan.contracts import (
    BatterySweep,
    DtcReport,
    Finding,
    IdentityReport,
    Measurement,
    MonitorStatusReport,
    Quality,
    SessionEvent,
    SupportedPidReport,
    VehicleProfile,
)
from toyotascan.diagnostics.clock import PacedVirtualClock
from toyotascan.diagnostics.scheduler import signal_ids_for
from toyotascan.recording import RecordingFailed, ReplaySession, SessionHeader, SessionWriter, read_session
from toyotascan.simulator import get_scenario

SESSION_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,95}$")
BATCH_INTERVAL_S = 0.1
CLIENT_QUEUE_BATCHES = 64
STORE_POINTS_PER_SIGNAL = 7200


class StreamMeasurement(BaseModel):
    """Compact measurement for the live stream (full records stay in files)."""

    record: Literal["m"] = "m"
    signal_id: str
    value: float | None
    unit: str
    quality: Quality
    reasons: tuple[str, ...] = ()
    evidence: str
    t_ns: int
    epoch: int
    sweep_id: str | None = None


def to_stream(rec) -> dict | None:
    if isinstance(rec, Measurement):
        return StreamMeasurement(
            signal_id=rec.signal_id, value=rec.value, unit=rec.unit, quality=rec.quality,
            reasons=rec.quality_reasons, evidence=rec.evidence.value,
            t_ns=rec.timestamps.response_completed_monotonic_ns, epoch=rec.provenance.epoch, sweep_id=rec.sweep_id,
        ).model_dump(mode="json")
    if isinstance(rec, (BatterySweep, DtcReport, SupportedPidReport, SessionEvent, IdentityReport,
                        MonitorStatusReport, Finding)):
        d = rec.model_dump(mode="json")
        d.pop("provenance", None)
        return d
    return None  # raw exchanges stay in the session file


# -- storage helpers ---------------------------------------------------------

def bucketize(points: list[tuple[int, float | None, str]], start_ns: int, end_ns: int, max_points: int) -> list[dict]:
    """Min/max/last per time bucket. Empty buckets are explicit (count 0)."""
    if end_ns <= start_ns or max_points < 1:
        return []
    width = max(1, (end_ns - start_ns + max_points - 1) // max_points)
    buckets = [
        {"t0_ns": start_ns + i * width, "t1_ns": min(end_ns, start_ns + (i + 1) * width),
         "count": 0, "invalid": 0, "min": None, "max": None, "last": None}
        for i in range(max_points)
        if start_ns + i * width < end_ns
    ]
    for t, v, q in points:
        if not start_ns <= t < end_ns:
            continue
        b = buckets[min(len(buckets) - 1, (t - start_ns) // width)]
        if v is None or q != Quality.VALID.value:
            b["invalid"] += 1
            continue
        b["count"] += 1
        b["min"] = v if b["min"] is None else min(b["min"], v)
        b["max"] = v if b["max"] is None else max(b["max"], v)
        b["last"] = v
    return buckets


class LiveStore:
    def __init__(self, maxlen: int = STORE_POINTS_PER_SIGNAL):
        self._series: dict[str, deque] = defaultdict(lambda: deque(maxlen=maxlen))
        self.latest: dict[str, dict] = {}
        self._lock = threading.Lock()
        self.last_t_ns = 0

        self.reports: dict[str, dict] = {}
        self.findings: dict[str, dict] = {}
        self.sweep: dict | None = None
        self.events: deque = deque(maxlen=200)

    def add(self, rec) -> None:
        if isinstance(rec, Measurement):
            t = rec.timestamps.response_completed_monotonic_ns
            with self._lock:
                self._series[rec.signal_id].append((t, rec.value, rec.quality.value))
                self.latest[rec.signal_id] = to_stream(rec)
                self.last_t_ns = max(self.last_t_ns, t)
            return
        msg = to_stream(rec)
        if msg is None:
            return
        with self._lock:
            if isinstance(rec, (DtcReport, SupportedPidReport, IdentityReport, MonitorStatusReport)):
                key = f"{rec.record}:{rec.ecu_id}:{getattr(rec, 'service', getattr(rec, 'kind', ''))}"
                if isinstance(rec, SupportedPidReport):
                    key += f":{rec.base}"
                self.reports[key] = msg
            elif isinstance(rec, Finding):
                self.findings[rec.rule_id] = msg
            elif isinstance(rec, BatterySweep):
                self.sweep = msg
            elif isinstance(rec, SessionEvent):
                self.events.append(msg)
                self.last_t_ns = max(self.last_t_ns, rec.monotonic_ns)

    def snapshot(self) -> dict:
        with self._lock:
            return {"latest": dict(self.latest), "reports": list(self.reports.values()),
                    "findings": list(self.findings.values()), "sweep": self.sweep,
                    "events": list(self.events), "last_t_ns": self.last_t_ns}

    def points(self, signal_id: str) -> list:
        with self._lock:
            return list(self._series.get(signal_id, ()))


def read_header(path: Path) -> SessionHeader | None:
    try:
        opener = gzip.open if path.suffix == ".gz" else open
        with opener(path, "rb") as fh:
            return SessionHeader.model_validate_json(fh.readline())
    except Exception:
        return None


# -- clients -----------------------------------------------------------------

@dataclass
class Client:
    id: str
    queue: asyncio.Queue = field(default_factory=lambda: asyncio.Queue(maxsize=CLIENT_QUEUE_BATCHES))
    signals: frozenset[str] | None = None
    dropped: int = 0

    def offer(self, message: dict) -> None:
        """Queue a message; when full, drop the oldest and count it."""
        if self.queue.full():
            try:
                self.queue.get_nowait()
                self.dropped += 1
            except asyncio.QueueEmpty:
                pass
        self.queue.put_nowait(message)

    def _annotate(self, message: dict) -> dict:
        # Report drops on the next batch actually delivered, so the count
        # cannot itself be lost with a dropped message.
        if self.dropped and message.get("type") == "batch":
            message = {**message, "dropped_batches": self.dropped}
            self.dropped = 0
        return message

    async def next_message(self) -> dict:
        return self._annotate(await self.queue.get())

    def next_message_nowait(self) -> dict:
        return self._annotate(self.queue.get_nowait())


# -- running sessions ---------------------------------------------------------

@dataclass
class RunningSession:
    id: str
    mode: Literal["simulation", "replay"]
    path: Path | None
    store: LiveStore
    detail: dict
    started_utc: str
    state: str = "starting"
    error: str | None = None
    stop_requested: threading.Event = field(default_factory=threading.Event)
    session: object = None
    thread: threading.Thread | None = None
    published_status: dict = field(default_factory=dict, repr=False)

    @property
    def active(self) -> bool:
        return self.state in ("starting", "running", "stopping")


def scenario_needs_elm(sc) -> bool:
    import dataclasses

    defaults = type(sc.faults)()
    return any(getattr(sc.faults, f.name) != getattr(defaults, f.name)
               for f in dataclasses.fields(sc.faults) if f.name.startswith("elm_"))


class Hub:
    def __init__(self, profile: VehicleProfile, sessions_dir: Path):
        self.profile = profile
        self.sessions_dir = Path(sessions_dir)
        self.current: RunningSession | None = None
        self.pending: deque = deque()
        self.clients: dict[str, Client] = {}
        self._lock = threading.Lock()
        self._batch_seq = itertools.count(1)
        self._client_ids = itertools.count(1)
        self.signal_catalog = self._catalog()
        self._index = None

    @property
    def index(self):
        if self._index is None:
            from toyotascan.recording.index import SessionIndex

            self._index = SessionIndex(self.sessions_dir / "index.sqlite")
        return self._index

    def _catalog(self) -> list[dict]:
        out = []
        for q in self.profile.queries:
            for sid in signal_ids_for(self.profile, q):
                base = q.signals[0] if len(q.signals) == 1 else next(s for s in q.signals if s.id == sid)
                out.append({
                    "id": sid, "name": base.name + (f" {sid.rsplit('.', 1)[1]}" if sid != base.id else ""),
                    "system": base.system, "unit": base.unit, "evidence": base.evidence.value,
                    "query_id": q.id, "ecu": q.ecu, "max_rate_hz": q.rate_hz, "priority": q.priority,
                    "freshness_ms": base.freshness_ms,
                })
        return out

    # -- lifecycle ------------------------------------------------------------
    def _claim(self) -> None:
        if self.current is not None and (self.current.active or
                                        (self.current.thread is not None and self.current.thread.is_alive())):
            raise RuntimeError(f"session {self.current.id} is still running; stop it first")

    def _new_id(self, prefix: str) -> str:
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        return f"{prefix}-{stamp}-{secrets.token_hex(2)}"

    def start_simulation(self, scenario: str, seed: int = 1, speed: float = 1.0, framing: str | None = None,
                         duration_s: float | None = None, record: bool = True) -> RunningSession:
        from toyotascan.session import SimulationSession

        sc = get_scenario(scenario)
        if framing is None:
            # ELM faults only exist in ELM framing; running such a scenario direct would
            # silently show a clean session.
            framing = "elm" if scenario_needs_elm(sc) else "direct"
        with self._lock:
            self._claim()
            sid = self._new_id(f"sim-{sc.name}")
            path = self.sessions_dir / f"{sid}.jsonl.gz" if record else None
            rs = RunningSession(sid, "simulation", path, LiveStore(), started_utc=_now(),
                                detail={"scenario": sc.name, "seed": seed, "speed": speed, "framing": framing,
                                        "duration_s": duration_s})
            clock = PacedVirtualClock(speed=speed, stop_check=rs.stop_requested.is_set)
            session = SimulationSession(self.profile, sc, seed=seed, session_id=sid, framing=framing, clock=clock,
                                        wall_origin=datetime.now(timezone.utc))
            rs.session = session
            for c in self.clients.values():
                if c.signals:
                    session.subscribe(c.id, c.signals)
            self._publish_status(rs)
            self.current = rs
            rs.thread = threading.Thread(target=self._run_simulation, args=(rs,), name=f"acq-{sid}", daemon=True)
            rs.thread.start()
            return rs

    def _run_simulation(self, rs: RunningSession) -> None:
        session = rs.session
        writer = None
        terminal_state = "error"
        try:
            if rs.path is not None:
                writer = SessionWriter(rs.path, session.header())
                session.sinks.append(writer.write)
            session.sinks.append(self._sink(rs))
            session.start(json.dumps(rs.detail))
            rs.state = "running"
            self._publish_status(rs)
            end_ns = int(rs.detail["duration_s"] * 1e9) if rs.detail.get("duration_s") else None
            while not rs.stop_requested.is_set():
                more = session.step(end_ns, max_wait_ns=200_000_000)
                self._publish_status(rs)
                if not more:
                    break
            session.stop("stop requested" if rs.stop_requested.is_set() else "duration reached")
            if session.recording_error:
                rs.error = f"recording failed: {session.recording_error}"
            else:
                terminal_state = "stopped" if rs.stop_requested.is_set() else "finished"
        except Exception as e:  # keep the hub alive and say what happened
            rs.error = f"{type(e).__name__}: {e}"
            try:
                session.stop(f"error: {rs.error}")
            except Exception:
                pass
        finally:
            rs.state = "stopping"
            if not self._publish_closing_status(rs):
                terminal_state = "error"
            with session._lock:
                if writer is not None:
                    try:
                        writer.close(end_reason=terminal_state, ended_cleanly=terminal_state != "error")
                    except (RecordingFailed, OSError) as e:
                        terminal_state, rs.error = "error", f"recording failed: {e}"
                    finally:
                        if writer.write in session.sinks:
                            session.sinks.remove(writer.write)
                # Evidence APIs must not observe a terminal state before the footer.
                rs.state = terminal_state
                self._publish_closing_status(rs)

    def start_replay(self, session_id: str, speed: float = 1.0) -> RunningSession:
        path = self.session_path(session_id)
        recording = read_session(path)
        with self._lock:
            self._claim()
            rs = RunningSession(self._new_id(f"replay-{session_id}")[:96], "replay", None, LiveStore(),
                                started_utc=_now(),
                                detail={"source_session": session_id, "speed": speed, "integrity": recording.integrity})
            from toyotascan.analysis.rules import DEFAULT_RULES, RuleEngine, load_rules

            replay = ReplaySession(recording, self.profile,
                                   rules=RuleEngine(load_rules(DEFAULT_RULES), self.profile.profile_id))
            rs.session = replay
            self._publish_status(rs)
            self.current = rs
            rs.thread = threading.Thread(target=self._run_replay, args=(rs, replay, speed), daemon=True)
            rs.thread.start()
            return rs

    def _run_replay(self, rs: RunningSession, replay: ReplaySession, speed: float) -> None:
        try:
            rs.state = "running"
            self._publish_status(rs)
            clock = PacedVirtualClock(speed=speed, stop_check=rs.stop_requested.is_set)
            sink = self._sink(rs)

            def guarded(rec):
                if rs.stop_requested.is_set():
                    replay.stop()
                    return
                sink(rec)

            replay.run([guarded], clock=clock)
            rs.state = "stopped" if rs.stop_requested.is_set() else "finished"
        except Exception as e:
            rs.state, rs.error = "error", f"{type(e).__name__}: {e}"
        finally:
            self._publish_closing_status(rs)

    def stop(self, session_id: str, timeout_s: float = 5.0) -> RunningSession:
        rs = self.current
        if rs is None or rs.id != session_id:
            raise KeyError(session_id)
        rs.stop_requested.set()
        if isinstance(rs.session, ReplaySession):
            rs.session.stop()
        if rs.thread is not None:
            rs.thread.join(timeout_s)
        return rs

    def shutdown(self) -> None:
        if self.current is not None and self.current.active:
            self.stop(self.current.id)
        if self._index is not None:
            self._index.close()
            self._index = None

    def _sink(self, rs: RunningSession):
        def sink(rec) -> None:
            rs.store.add(rec)
            msg = to_stream(rec)
            if msg is not None:
                self.pending.append((rs.id, msg))
        return sink

    # -- scans & subscriptions -------------------------------------------------
    def acquisition(self):
        rs = self.current
        if rs is None or not rs.active or rs.mode != "simulation":
            raise RuntimeError("no running acquisition session")
        return rs.session

    @contextmanager
    def acquisition_operation(self, session_id: str | None = None):
        """Bind a mutation to one ready session and serialize it with stop/write.

        Never hold the Hub lock while acquiring the session lock: session sinks
        may acquire the Hub lock. The second identity check closes the lookup race.
        """
        rs = self.current
        if rs is None or rs.mode != "simulation" or rs.state != "running":
            raise RuntimeError("no ready acquisition session")
        if session_id is not None and rs.id != session_id:
            raise RuntimeError("capture session is no longer the current acquisition")
        session = rs.session
        with session._lock:
            if (self.current is not rs or rs.state != "running" or rs.stop_requested.is_set()
                    or rs.session is not session):
                raise RuntimeError("acquisition changed or is stopping")
            session.require_capture_ready()
            yield session
            session.require_capture_ready()

    def scan(self, query_ids: list[str]) -> list[str]:
        return self.acquisition().request_scan(query_ids)

    def subscribe(self, client: Client, signals, rate_hz: float | None) -> None:
        known = {s["id"] for s in self.signal_catalog}
        unknown = set(signals) - known
        if unknown:
            raise KeyError(f"unknown signals: {sorted(unknown)}")
        client.signals = frozenset(signals)
        rs = self.current
        if rs is not None and rs.active and rs.mode == "simulation":
            periodic = [s for s in signals if self.profile.query(
                next(c["query_id"] for c in self.signal_catalog if c["id"] == s)).schedule == "periodic"]
            rs.session.subscribe(client.id, periodic, rate_hz)

    def add_client(self) -> Client:
        c = Client(f"client-{next(self._client_ids)}")
        self.clients[c.id] = c
        return c

    def remove_client(self, client: Client) -> None:
        self.clients.pop(client.id, None)
        rs = self.current
        if rs is not None and rs.active and rs.mode == "simulation":
            rs.session.unsubscribe(client.id)

    # -- streaming -------------------------------------------------------------
    def flush(self) -> None:
        """Drain pending records into one batch per client (event loop only)."""
        if not self.pending:
            return
        # One batch per session, in order: records left over from a session that just
        # ended must not be labelled with the id of the session that replaced it.
        groups: list[tuple[str, list[dict]]] = []
        while self.pending:
            sid, m = self.pending.popleft()
            if not groups or groups[-1][0] != sid:
                groups.append((sid, []))
            groups[-1][1].append(m)
        for sid, items in groups:
            seq = next(self._batch_seq)
            for c in list(self.clients.values()):
                recs = [m for m in items if not (m.get("record") == "m" and c.signals is not None
                                                  and m["signal_id"] not in c.signals)]
                c.offer({"type": "batch", "seq": seq, "session_id": sid, "records": recs})

    async def flush_loop(self) -> None:
        last_status = 0.0
        last_state = None
        while True:
            await asyncio.sleep(BATCH_INTERVAL_S)
            self.flush()
            status = {"type": "status", **self.status()}
            session = status["session"] or {}
            state = tuple(session.get(key) for key in ("id", "state", "error", "connected", "epoch"))
            if state != last_state or time.monotonic() - last_status >= 1.0:
                last_status = time.monotonic()
                last_state = state
                for c in list(self.clients.values()):
                    c.offer(status)

    # -- reporting -------------------------------------------------------------
    def _publish_status(self, rs: RunningSession) -> None:
        """Replace a complete snapshot before startup and from the session owner.

        Readers never acquire the acquisition lock: a paced transaction or sleep
        holds it, and waiting for it on the event loop can hide an entire outage.
        Publication after each bounded step includes one coherent scheduler,
        capture, epoch and clock state. Published values are never mutated.
        """
        sess = {"id": rs.id, "mode": rs.mode, "state": rs.state, "error": rs.error, "started_utc": rs.started_utc,
                "recording": rs.path.name if rs.path else None, **rs.detail}
        s = rs.session
        if rs.mode == "simulation" and s is not None:
            with s._lock:
                stats = s.scheduler.stats(s.clock.now_ns())
                sess.update({
                    "state": rs.state, "error": rs.error,
                    "epoch": s.epoch, "connected": s.epoch_open, "virtual_time_s": round(s.clock.now_ns() / 1e9, 3),
                    "transport": s.transport.capabilities.identity,
                    "capture_plan": s.capture_status(),
                    "scheduler": {
                        "planned_occupancy": stats.planned_occupancy, "measured_occupancy": stats.measured_occupancy,
                        "ceiling": stats.ceiling, "degraded": stats.degraded, "pending_jobs": stats.pending_jobs,
                        "queries": [q.__dict__ for q in stats.queries],
                    },
                })
        rs.published_status = deepcopy(sess)

    def _publish_closing_status(self, rs: RunningSession) -> bool:
        """Reporting failures must not prevent footer cleanup or hide an error."""
        try:
            self._publish_status(rs)
            return True
        except Exception as exc:
            detail = f"status publication failed: {type(exc).__name__}: {exc}"
            if not rs.error:
                rs.error = detail
            elif detail not in rs.error:
                rs.error += f"; {detail}"
            if rs.state != "stopping":
                rs.state = "error"
            # Keep the last coherent time/epoch, discard unavailable reports,
            # and disclose that acquisition has stopped even if reporting broke.
            snapshot = {k: v for k, v in rs.published_status.items() if k not in ("scheduler", "capture_plan")}
            snapshot.update(state=rs.state, error=rs.error)
            if rs.mode == "simulation":
                snapshot["connected"] = False
            rs.published_status = snapshot
            return False

    def status(self) -> dict:
        rs = self.current
        return {
            "profile": {"id": self.profile.profile_id, "version": self.profile.profile_version,
                        "kind": self.profile.kind.value, "hash": self.profile.profile_hash},
            "session": deepcopy(rs.published_status) if rs is not None else None,
            "clients": len(self.clients),
        }

    def session_path(self, session_id: str) -> Path:
        if not SESSION_ID.match(session_id):
            raise KeyError(session_id)
        # CLI recordings may have an operator-chosen filename. Identity comes
        # from the header, just as list_sessions reports it, not the basename.
        matches = []
        for p in self.sessions_dir.glob("*.jsonl*"):
            if p.name.endswith((".jsonl", ".jsonl.gz")) and p.is_file():
                header = read_header(p)
                if header is not None and header.session_id == session_id:
                    matches.append(p)
        if len(matches) > 1:
            raise RuntimeError("multiple recordings claim this session identity; resolve the duplicate before analysis")
        if matches:
            return matches[0]
        raise KeyError(session_id)

    def list_sessions(self) -> list[dict]:
        out = []
        if self.sessions_dir.is_dir():
            for p in sorted(self.sessions_dir.glob("*.jsonl*")):
                h = read_header(p)
                if h is None:
                    continue
                out.append({"id": h.session_id, "file": p.name, "mode": h.source_mode.value,
                            "created_utc": h.created_utc, "profile_id": h.profile_id,
                            "scenario": h.simulator.scenario if h.simulator else None, "bytes": p.stat().st_size})
        return out

    def samples(self, session_id: str, signal_id: str, start_ns: int | None, end_ns: int | None,
                max_points: int) -> dict:
        rs = self.current
        if rs is not None and rs.id == session_id:
            points = rs.store.points(signal_id)
            last = rs.store.last_t_ns
        else:
            path = self.session_path(session_id)
            self.index.ensure_indexed(path)
            points = self.index.samples(session_id, signal_id)
            last = points[-1][0] if points else 0
        start = 0 if start_ns is None else start_ns
        end = (last + 1) if end_ns is None else end_ns
        unit = next((s["unit"] for s in self.signal_catalog if s["id"] == signal_id), None)
        if unit is None:
            raise KeyError(signal_id)
        return {"session_id": session_id, "signal_id": signal_id, "unit": unit, "start_ns": start, "end_ns": end,
                "aggregation": "min_max_last", "buckets": bucketize(points, start, end, max_points)}


    # -- B16: recorded-session tools -----------------------------------------------
    def recording(self, session_id: str):
        rs = self.current
        if rs is not None and rs.id == session_id and rs.active:
            raise RuntimeError("session is still running; stop it before exporting or reporting")
        return read_session(self.session_path(session_id))

    def snapshot(self, session_id: str | None = None) -> dict:
        rs = self.current
        if rs is None or (session_id is not None and rs.id != session_id):
            raise KeyError(session_id or "no session")
        return {"session_id": rs.id, "mode": rs.mode, "state": rs.state, **rs.store.snapshot()}

    def bookmark_session_id(self, session_id: str) -> str:
        rs = self.current
        if rs is not None and rs.id == session_id:
            return session_id
        self.session_path(session_id)  # raises KeyError if unknown
        return session_id


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
