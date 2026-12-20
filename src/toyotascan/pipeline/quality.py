"""Freshness tracking: a value that stops updating becomes stale, visibly."""

from __future__ import annotations

from dataclasses import dataclass

from toyotascan.contracts import Measurement, Quality


@dataclass
class _State:
    last_valid_ns: int
    deadline_ms: int
    stale: bool = False


@dataclass(frozen=True)
class FreshnessTransition:
    signal_id: str
    became: str  # "stale" | "recovered"
    detail: str


class FreshnessTracker:
    def __init__(self) -> None:
        self._signals: dict[str, _State] = {}

    def observe(self, m: Measurement) -> FreshnessTransition | None:
        if m.quality is not Quality.VALID or m.freshness_deadline_ms is None:
            return None
        t = m.timestamps.response_completed_monotonic_ns
        state = self._signals.get(m.signal_id)
        if state is None:
            self._signals[m.signal_id] = _State(t, m.freshness_deadline_ms)
            return None
        was_stale = state.stale
        state.last_valid_ns, state.deadline_ms, state.stale = t, m.freshness_deadline_ms, False
        if was_stale:
            return FreshnessTransition(m.signal_id, "recovered", "valid value received")
        return None

    def check(self, now_ns: int) -> list[FreshnessTransition]:
        out = []
        for sid, s in sorted(self._signals.items()):
            age_ms = (now_ns - s.last_valid_ns) / 1e6
            if not s.stale and age_ms > s.deadline_ms:
                s.stale = True
                out.append(FreshnessTransition(sid, "stale", f"no valid update for {age_ms:.0f} ms (deadline {s.deadline_ms} ms)"))
        return out

    def invalidate_all(self, reason: str) -> list[FreshnessTransition]:
        out = []
        for sid, s in sorted(self._signals.items()):
            if not s.stale:
                s.stale = True
                out.append(FreshnessTransition(sid, "stale", reason))
        return out

    def is_stale(self, signal_id: str) -> bool:
        s = self._signals.get(signal_id)
        return s is None or s.stale
