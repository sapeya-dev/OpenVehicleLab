"""Time-aware series, joins and integration (AR03).

The rules from docs/19-drive-and-diagnostic-methods.md, "Sampling, alignment
and features", made executable:

* a valid sample is held until the next sample, its freshness deadline, the end
  of its segment or a break event, whichever comes first. It is never extended
  across a connection epoch or a session (``interpolation="hold_until_deadline"``);
* statistics are duration-weighted over eligible time, so an adaptive poller
  that samples densely during one incident cannot change what a mean means (M01);
* integrals (charge, energy) are computed over observed intervals only. Missing
  time is reported as missing coverage and is never bridged (M04);
* a join of two signals uses the latest earlier sample of each, inside the same
  session and connection epoch: no future samples, no cross-epoch joins.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
import math

from toyotascan.contracts import BatterySweep, Measurement, Quality, SessionEvent

METHOD_VERSION = "timeline-2"
ALIGNMENT_RULE = "latest earlier valid sample of each input, held to its freshness deadline, same session and connection epoch"

# Events after which no earlier value may be held: the link or the vehicle went away.
BREAK_EVENTS = frozenset({"disconnected", "epoch_closed", "vehicle_unresponsive", "session_stopped"})
DEFAULT_DEADLINE_MS = 2000


@dataclass(frozen=True)
class Piece:
    """A held value over [t0, t1) on one segment's monotonic clock."""

    t0: int
    t1: int
    value: float

    @property
    def seconds(self) -> float:
        return (self.t1 - self.t0) / 1e9


@dataclass
class SegmentData:
    """Everything recorded in one session's connection epoch."""

    session_id: str
    epoch: int
    start_ns: int
    end_ns: int
    samples: dict[str, list[Measurement]] = field(default_factory=lambda: defaultdict(list))
    breaks: list[int] = field(default_factory=list)
    sweeps: list[BatterySweep] = field(default_factory=list)

    @property
    def duration_s(self) -> float:
        return (self.end_ns - self.start_ns) / 1e9


def t_of(m: Measurement) -> int:
    return m.timestamps.response_completed_monotonic_ns


def split_segments(session_id: str, records: list) -> list[SegmentData]:
    """Group a session's records by connection epoch. A segment runs from the
    epoch's first record to the break that closed it (or its last record)."""
    segs: dict[int, SegmentData] = {}

    def seg(epoch: int, t: int) -> SegmentData:
        s = segs.get(epoch)
        if s is None:
            s = segs[epoch] = SegmentData(session_id, epoch, t, t)
        s.start_ns = min(s.start_ns, t)
        s.end_ns = max(s.end_ns, t)
        return s

    for r in records:
        if isinstance(r, Measurement):
            seg(r.provenance.epoch, t_of(r)).samples[r.signal_id].append(r)
        elif isinstance(r, BatterySweep):
            seg(r.provenance.epoch, r.timestamps.response_completed_monotonic_ns).sweeps.append(r)
        elif isinstance(r, SessionEvent) and r.epoch >= 1:
            if r.kind in BREAK_EVENTS and r.epoch in segs:
                s = seg(r.epoch, r.monotonic_ns)
                s.breaks.append(r.monotonic_ns)
            elif r.kind in ("connected", "vehicle_responsive"):
                seg(r.epoch, r.monotonic_ns)
            elif r.epoch in segs:
                # A durable audit/event marker also establishes elapsed time in
                # an open recording. Holds still expire at their deadlines and
                # a known closing break below remains the hard boundary.
                seg(r.epoch, r.monotonic_ns)
    for s in segs.values():
        if s.breaks:
            s.end_ns = min(s.end_ns, min(s.breaks))
            if any(t_of(m) > s.end_ns for ms in s.samples.values() for m in ms):
                raise ValueError("measurement recorded after its connection epoch closed")
        for lst in s.samples.values():
            lst.sort(key=t_of)
        s.breaks.sort()
    return [segs[k] for k in sorted(segs)]


def observed_windows(seg: SegmentData) -> list[tuple[int, int]]:
    intervals = sorted((p.t0, p.t1) for ms in seg.samples.values() for p in held(ms, seg))
    merged: list[tuple[int, int]] = []
    for a, b in intervals:
        if merged and a <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(b, merged[-1][1]))
        else:
            merged.append((a, b))
    return merged


def held(samples: list[Measurement], seg: SegmentData) -> list[Piece]:
    """Piecewise-constant valid value of one signal in one segment."""
    out: list[Piece] = []
    for i, m in enumerate(samples):
        if m.quality is not Quality.VALID or m.value is None or not math.isfinite(m.value):
            continue
        if hasattr(m, "provenance") and (m.provenance.session_id != seg.session_id or m.provenance.epoch != seg.epoch):
            raise ValueError("sample does not belong to this session/epoch")
        t0 = max(t_of(m), seg.start_ns)
        deadline = t_of(m) + (m.freshness_deadline_ms or DEFAULT_DEADLINE_MS) * 1_000_000
        t1 = min(deadline, seg.end_ns)
        if i + 1 < len(samples):
            t1 = min(t1, t_of(samples[i + 1]))
        nxt_break = next((b for b in seg.breaks if b >= t0), None)
        if nxt_break is not None:
            t1 = min(t1, nxt_break)
        if t1 > t0:
            out.append(Piece(t0, t1, m.value))
    return out


def battery_series(seg: SegmentData, metric: str = "sum") -> list[Piece]:
    """Complete atomic sweep statistics. Missing/duplicate/stale positions invalidate a sweep.

    A single response does not establish ECU sample simultaneity on a real car.
    Until snapshot semantics are qualified, only synthetic atomic sweeps are eligible.
    """
    by_sweep: dict[str, list[Measurement]] = defaultdict(list)
    for sid, lst in seg.samples.items():
        if sid.startswith("hv_battery.block_voltage"):
            for m in lst:
                if m.sweep_id:
                    by_sweep[m.sweep_id].append(m)
    out: list[Piece] = []
    sweeps = sorted(seg.sweeps, key=lambda s: s.timestamps.response_completed_monotonic_ns)
    for i, sw in enumerate(sweeps):
        t0 = sw.timestamps.response_completed_monotonic_ns
        if not sw.complete or sw.quality is not Quality.VALID or sw.source_atomicity != "synthetic_scenario":
            continue
        blocks = [m for m in by_sweep.get(sw.sweep_id, []) if m.quality is Quality.VALID and m.value is not None]
        expected = {f"hv_battery.block_voltage.{n:02d}" for n in range(1, sw.expected_blocks + 1)}
        if len(blocks) != sw.expected_blocks or {m.signal_id for m in blocks} != expected:
            continue
        if any(m.unit != "V" or not math.isfinite(m.value) or t_of(m) != t0 for m in blocks):
            continue
        t1 = min(seg.end_ns, *(t_of(m) + (m.freshness_deadline_ms or DEFAULT_DEADLINE_MS) * 1_000_000
                              for m in blocks))
        if i + 1 < len(sweeps):
            t1 = min(t1, sweeps[i + 1].timestamps.response_completed_monotonic_ns)
        nxt_break = next((b for b in seg.breaks if b >= t0), None)
        if nxt_break is not None:
            t1 = min(t1, nxt_break)
        if t1 > t0:
            values = [m.value for m in blocks]
            value = sum(values) if metric == "sum" else max(values) - min(values)
            out.append(Piece(t0, t1, value))
    return out


def pack_voltage(seg: SegmentData) -> list[Piece]:
    return battery_series(seg)


def intersect(a: list[Piece], b: list[Piece], combine) -> list[Piece]:
    """Join two piecewise series of the same segment over their common time."""
    out: list[Piece] = []
    i = j = 0
    while i < len(a) and j < len(b):
        t0, t1 = max(a[i].t0, b[j].t0), min(a[i].t1, b[j].t1)
        if t1 > t0:
            out.append(Piece(t0, t1, combine(a[i].value, b[j].value)))
        if a[i].t1 <= b[j].t1:
            i += 1
        else:
            j += 1
    return out


def restrict(pieces: list[Piece], windows: list[tuple[int, int]]) -> list[Piece]:
    """Keep only the parts of ``pieces`` inside the given [t0, t1) windows."""
    return intersect(pieces, [Piece(a, b, 0.0) for a, b in sorted(windows)], lambda v, _w: v)


@dataclass
class Stats:
    eligible_s: float = 0.0
    weighted_sum: float = 0.0
    integral: float = 0.0          # value x seconds
    positive_integral: float = 0.0
    negative_integral: float = 0.0
    minimum: float | None = None
    maximum: float | None = None

    def add(self, pieces: list[Piece]) -> None:
        for p in pieces:
            s = p.seconds
            self.eligible_s += s
            self.weighted_sum += p.value * s
            self.integral += p.value * s
            if p.value >= 0:
                self.positive_integral += p.value * s
            else:
                self.negative_integral += p.value * s
            self.minimum = p.value if self.minimum is None else min(self.minimum, p.value)
            self.maximum = p.value if self.maximum is None else max(self.maximum, p.value)

    @property
    def mean(self) -> float | None:
        return self.weighted_sum / self.eligible_s if self.eligible_s > 0 else None
