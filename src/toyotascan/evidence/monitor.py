"""Project a bounded local recorder snapshot. No transport or session control."""
from datetime import datetime
from hashlib import sha256
import json
import os
from pathlib import Path
import stat
from threading import Lock
import time
import zlib

from toyotascan.contracts import Exchange, SessionEvent, SourceMode, TimestampQuality
from toyotascan.recording.session_file import read_session_bytes

from .monitor_records import MonitorSample, MonitorTrace, VehicleMonitor

PROFILE = "qualification.camry-hybrid-2010-generic"
DIGEST = "sha256:beb6f722bd56589d199bda6285cb50c2dd91272c213b3ae069eb2c947f6106f0"
_LIMIT = 8 * 1024 * 1024
_CHANNELS = {
    "vehicle.speed": ("0D", 2000),
    "engine.rpm": ("0C", 2000),
    "engine.coolant": ("05", 3000),
    "engine.intake_air": ("0F", 5000),
}


def _check(condition):
    if not condition:
        raise ValueError("unsupported recording")


def _unique(pairs):
    obj = dict(pairs)
    _check(len(obj) == len(pairs))
    return obj


def _latest(root: Path, sessions: Path):
    _check(root.is_absolute() and root == root.resolve() and not root.is_relative_to(sessions.resolve()))
    try:
        fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    except FileNotFoundError:
        return b"", False
    try:
        candidates = []
        with os.scandir(fd) as entries:
            for i, item in enumerate(entries):
                _check(i < 1024)
                if item.name.endswith((".jsonl", ".jsonl.gz")):
                    info = item.stat(follow_symlinks=False)
                    _check(stat.S_ISREG(info.st_mode) and info.st_nlink == 1)
                    candidates.append((info.st_mtime_ns, item.name, info))
        if not candidates:
            return b"", False
        _, name, before = max(candidates)
        flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
        with os.fdopen(os.open(name, flags, dir_fd=fd), "rb") as f:
            info = os.fstat(f.fileno())
            _check(os.path.samestat(before, info) and info.st_nlink == 1 and info.st_size <= _LIMIT)
            data = f.read(info.st_size)
            _check(len(data) == info.st_size)
            return data, name.endswith(".gz")
    finally:
        os.close(fd)


def _decode(ex: Exchange, pid: str):
    if (ex.status.value != "ok" or ex.detail or ex.ecu_id != "engine" or ex.responder_id != "7E8"
            or ex.request_payload != "01" + pid):
        return None
    payload = ex.response_payload or ""
    if not payload.startswith("41" + pid) or len(payload) != (8 if pid == "0C" else 6):
        return None
    n = int(payload[4:], 16)
    if pid == "0C":
        return n / 4 if n <= 32000 else None
    return n - 40 if pid in ("05", "0F") else n


def _project(data: bytes, compressed: bool) -> VehicleMonitor:
    if compressed:
        stream = zlib.decompressobj(16 + zlib.MAX_WBITS)
        try:
            data = stream.decompress(data, _LIMIT + 1)
        except zlib.error:
            raise ValueError("invalid gzip") from None
        _check(len(data) <= _LIMIT and not stream.unused_data)
    if b"\n" not in data:
        _check(len(data) < 65536 and not (compressed and stream.eof))
        return VehicleMonitor(state="waiting")
    lines = data.split(b"\n")
    _check(len(lines) <= 30000)
    for line in lines[:-1]:
        _check(len(line) <= 65536 and isinstance(json.loads(line, object_pairs_hook=_unique), dict))
    rec = read_session_bytes(data)
    header = rec.header
    _check(header.source_mode is SourceMode.HOST_POLLING and not header.vehicle.synthetic
           and header.simulator is None and header.adapter.kind == "wican-pro-elm-tcp"
           and header.profile_id == PROFILE and header.profile_version == "0.1.0"
           and header.profile_hash == DIGEST and header.created_utc == header.wall_clock_origin_utc
           and header.created_utc.endswith("Z"))
    origin = datetime.fromisoformat(header.created_utc)
    _check(rec.integrity in ("verified", "unterminated"))
    if compressed:
        _check(stream.eof == (rec.footer is not None))
    def check_clock(utc, ns):
        _check(utc.endswith("Z"))
        wall_ms = (datetime.fromisoformat(utc) - origin).total_seconds() * 1000
        _check(abs(wall_ms - ns / 1e6) <= 1.01)

    epoch = last_ns = boundary = 0
    prior = None
    matched = False
    opened = stopped = failed = False
    seq = tx = -1
    points = {key: [] for key in _CHANNELS}
    for row in rec.records:
        if isinstance(row, SessionEvent):
            check_clock(row.wall_utc, row.monotonic_ns)
            _check(row.monotonic_ns >= boundary)
            boundary = row.monotonic_ns
            if row.kind != "signal_recovered":
                prior = None
            if row.kind in ("connected", "vehicle_responsive"):
                _check(not opened and not stopped and row.epoch == epoch + 1)
                epoch = row.epoch
                opened = True
                points = {key: [] for key in _CHANNELS}
            _check(row.epoch == epoch)
            if row.kind in ("disconnected", "vehicle_unresponsive", "epoch_closed", "session_stopped"):
                opened = False
            stopped |= row.kind == "session_stopped"
            failed |= row.kind == "recording_failed"
            continue
        if not isinstance(row, Exchange):
            continue
        ts = row.timestamps
        _check(opened and row.epoch == epoch and row.seq > seq and row.transaction is not None
               and row.transaction >= tx and ts.quality is TimestampQuality.HOST_RECEIVE
               and ts.response_completed_monotonic_ns >= last_ns and ts.received_utc.endswith("Z"))
        last_ns = ts.response_completed_monotonic_ns
        check_clock(ts.received_utc, last_ns)
        if row.transaction == tx:
            _check(prior is not None and prior.timestamps == ts and prior.query_id == row.query_id
                   and prior.request_payload == row.request_payload)
        else:
            _check(ts.request_started_monotonic_ns >= boundary)
            boundary = last_ns
            matched = False
        if row.status.value == "disconnected":
            opened = False
        if row.query_id in _CHANNELS:
            pid, _ = _CHANNELS[row.query_id]
            channel = points[row.query_id]
            if row.transaction != tx:
                channel.append(MonitorSample(at_ms=last_ns // 10**6, value=None))
            if row.responder_id == "7E8":
                _check(not matched)
                matched = True
                channel[-1] = MonitorSample(at_ms=last_ns // 10**6, value=_decode(row, pid))
        seq, tx, prior = row.seq, row.transaction, row
    end = last_ns // 10**6
    traces = tuple(MonitorTrace(pid=pid, freshness_ms=limit, samples=tuple(
        s for s in points[key][-180:] if s.at_ms >= end - 60000))
        for key, (pid, limit) in _CHANNELS.items())
    state = "provisional" if opened else "disconnected"
    if rec.footer:
        state = "sealed" if rec.integrity == "verified" and not failed else "interrupted"
    elif stopped or failed:
        state = "interrupted"
    return VehicleMonitor(state=state, started_utc=origin.isoformat(timespec="milliseconds").replace("+00:00", "Z"),
                          epoch=epoch, end_ms=end, traces=traces)


class FileMonitor:
    """Share a projection across viewers. Only the four traces survive a request."""

    def __init__(self, root: Path, sessions: Path):
        self.root, self.sessions = root, sessions
        self.lock = Lock()
        self.key = self.snapshot = None

    def read(self) -> VehicleMonitor:
        with self.lock:
            data, compressed = _latest(self.root, self.sessions)
            key = sha256(data).digest(), compressed
            if self.key != key:
                self.snapshot = _project(data, compressed)
                self.key = key
            snap = self.snapshot
            if not snap.started_utc:
                return snap
            elapsed = int(time.time() * 1000) - round(datetime.fromisoformat(snap.started_utc).timestamp() * 1000)
            _check(elapsed >= snap.end_ms)
            state = snap.state
            if state == "provisional" and not any(
                t.samples and t.samples[-1].value is not None and elapsed - t.samples[-1].at_ms < t.freshness_ms
                for t in snap.traces
            ):
                state = "stale"
            return snap.model_copy(update={"elapsed_ms": elapsed, "state": state})
