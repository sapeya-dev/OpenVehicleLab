"""Operating-context segmentation (AR04).

A versioned classifier with an explicit ``unknown`` state and independent
dimensions (docs/19-drive-and-diagnostic-methods.md, "What a complete drive
means"). Each dimension reads only its own inputs, held by the same freshness
rules as every other feature, so a gap or a stale input gives ``unknown``
instead of the last known state.

Deliberate limits:

* ``engine_rotation`` says whether the crankshaft turns. RPM alone cannot tell
  combustion from a spinning engine with fuel cut, so the classifier never
  claims "combustion".
* ``vehicle_power`` uses an explicit READY observation. ECU responsiveness is
  a separate dimension. Older recordings without READY retain unknown power.
* Thresholds are illustrative, not manufacturer limits.
"""

from __future__ import annotations

from toyotascan.contracts import SessionEvent

from .records import ContextInterval
from .timeline import Piece, SegmentData, held

CLASSIFIER_VERSION = "context-2"

# dimension -> (input signal, [(state, lower bound inclusive)], basis). States are tried highest bound first.
_BANDS: dict[str, tuple[str, list[tuple[str, float]], str]] = {
    "thermal": ("engine.coolant_temperature", [("warm", 70.0), ("warming", 40.0), ("cold", float("-inf"))],
                "coolant temperature bands 40/70 °C (illustrative, not manufacturer limits)"),
    "motion": ("vehicle.speed_kph", [("moving", 1.0), ("stopped", float("-inf"))],
               "vehicle speed at or above 1 km/h"),
    "engine_rotation": ("engine.speed_rpm", [("rotating", 100.0), ("stopped", float("-inf"))],
                        "engine speed at or above 100 rpm; rotation does not prove combustion"),
    "battery_flow": ("hv_battery.current", [("discharge", 2.0), ("near_zero", -2.0), ("charge", float("-inf"))],
                     "signed pack current beyond ±2 A, positive = discharge as decoded by the profile; "
                     "charging does not identify the energy source"),
}


def _band(value: float, bands: list[tuple[str, float]]) -> str:
    for state, lower in bands:
        if value >= lower:
            return state
    return "unknown"


def _fill(seg: SegmentData, dimension: str, pieces: list[tuple[int, int, str]], inputs: tuple[str, ...],
          basis: str) -> list[ContextInterval]:
    """Merge equal neighbours and fill uncovered time in the segment with ``unknown``."""
    out: list[ContextInterval] = []
    cursor = seg.start_ns

    def emit(t0: int, t1: int, state: str, why: str) -> None:
        if t1 <= t0:
            return
        if out and out[-1].state == state and out[-1].end_ns == t0:
            last = out.pop()
            t0 = last.start_ns
        out.append(ContextInterval(dimension=dimension, state=state, session_id=seg.session_id,  # type: ignore[arg-type]
                                   connection_epoch=seg.epoch, start_ns=t0, end_ns=t1, inputs=inputs,
                                   classifier_version=CLASSIFIER_VERSION, basis=why))

    for t0, t1, state in sorted(pieces):
        t0 = max(t0, cursor)
        t1 = min(t1, seg.end_ns)
        emit(cursor, t0, "unknown", "input missing, invalid or past its freshness deadline")
        emit(t0, t1, state, basis)
        cursor = max(cursor, t1)
    emit(cursor, seg.end_ns, "unknown", "input missing, invalid or past its freshness deadline")
    return out


def classify_segment(seg: SegmentData, events: list[SessionEvent]) -> list[ContextInterval]:
    out: list[ContextInterval] = []
    for dim, (signal, bands, basis) in _BANDS.items():
        pieces = [(p.t0, p.t1, _band(p.value, bands)) for p in held(seg.samples.get(signal, []), seg)]
        out += _fill(seg, dim, pieces, (signal,), basis)
    out += _power(seg, events)
    ready = [(p.t0, p.t1, "ready" if p.value == 1 else "not_ready" if p.value == 0 else "unknown")
             for p in held(seg.samples.get("hybrid.ready", []), seg)]
    out += _fill(seg, "vehicle_power", ready, ("hybrid.ready",),
                 "explicit READY flag; simulator FD04 is invented and supplies no Toyota compatibility evidence")
    return out


def _power(seg: SegmentData, events: list[SessionEvent]) -> list[ContextInterval]:
    """ECUs answering (any fresh valid value) versus the coordinator's
    vehicle-unresponsive state. Neither one is READY."""
    silent: list[tuple[int, int]] = []
    start = None
    for e in sorted((e for e in events if e.epoch == seg.epoch), key=lambda e: e.monotonic_ns):
        if e.kind == "vehicle_unresponsive" and start is None:
            start = e.monotonic_ns
        elif e.kind in ("vehicle_responsive", "epoch_closed", "disconnected", "session_stopped") and start is not None:
            silent.append((start, e.monotonic_ns))
            start = None
    if start is not None:
        silent.append((start, seg.end_ns))

    answering: list[Piece] = []
    for lst in seg.samples.values():
        answering += held(lst, seg)
    merged: list[tuple[int, int]] = []
    for p in sorted(answering, key=lambda p: p.t0):
        if merged and p.t0 <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], p.t1))
        else:
            merged.append((p.t0, p.t1))

    pieces: list[tuple[int, int, str]] = [(a, b, "not_answering") for a, b in silent]
    for a, b in merged:
        # Silence reported by the coordinator wins over a value still inside its deadline.
        for s0, s1 in silent:
            if s0 < b and s1 > a:
                if a < s0:
                    pieces.append((a, s0, "ecus_answering"))
                a = max(a, s1)
        if b > a:
            pieces.append((a, b, "ecus_answering"))
    return _fill(seg, "ecu_response", pieces, ("all signals", "vehicle_unresponsive events"),
                 "ECUs answering requests; this does not establish READY")


def overlap(contexts: list[ContextInterval], session_id: str, epoch: int, **states: str) -> list[tuple[int, int]]:
    """Windows where every named dimension is in the named state at once."""
    windows: list[tuple[int, int]] | None = None
    for dim, state in states.items():
        mine = sorted((c.start_ns, c.end_ns) for c in contexts
                      if c.session_id == session_id and c.connection_epoch == epoch
                      and c.dimension == dim and c.state == state)
        if windows is None:
            windows = mine
            continue
        nxt: list[tuple[int, int]] = []
        for a0, a1 in windows:
            for b0, b1 in mine:
                t0, t1 = max(a0, b0), min(a1, b1)
                if t1 > t0:
                    nxt.append((t0, t1))
        windows = nxt
    return windows or []
