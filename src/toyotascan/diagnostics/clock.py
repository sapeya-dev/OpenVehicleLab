"""Clocks. Simulation uses virtual time so runs are deterministic; live and
paced sessions use the host monotonic clock."""

from __future__ import annotations

import time
from typing import Protocol


class Clock(Protocol):
    def now_ns(self) -> int: ...
    def advance(self, ns: int) -> None:
        """Account for time spent inside a transaction (virtual clocks only)."""
    def sleep_until(self, t_ns: int) -> None:
        """Wait until ``t_ns`` (virtual clocks jump)."""


class VirtualClock:
    virtual = True

    def __init__(self, start_ns: int = 0):
        self._now = start_ns

    def now_ns(self) -> int:
        return self._now

    def advance(self, ns: int) -> None:
        if ns < 0:
            raise ValueError("time cannot run backwards")
        self._now += ns

    def sleep_until(self, t_ns: int) -> None:
        self._now = max(self._now, t_ns)


class PacedVirtualClock(VirtualClock):
    """Virtual time that also waits in real time (scaled by ``speed``).

    Lets the API stream a simulation at human pace while keeping the
    simulator's own timing model.
    """

    def __init__(self, speed: float = 1.0, start_ns: int = 0, stop_check=None):
        super().__init__(start_ns)
        if speed <= 0:
            raise ValueError("speed must be positive")
        self.speed = speed
        self._stop_check = stop_check

    def _wait(self, ns: int) -> None:
        deadline = time.monotonic() + ns / 1e9 / self.speed
        while (remaining := deadline - time.monotonic()) > 0:
            if self._stop_check and self._stop_check():
                return
            time.sleep(min(remaining, 0.05))

    def advance(self, ns: int) -> None:
        self._wait(ns)
        super().advance(ns)

    def sleep_until(self, t_ns: int) -> None:
        if t_ns > self.now_ns():
            self._wait(t_ns - self.now_ns())
        super().sleep_until(t_ns)


class MonotonicClock:
    virtual = False

    def __init__(self) -> None:
        self._origin = time.monotonic_ns()

    def now_ns(self) -> int:
        return time.monotonic_ns() - self._origin

    def advance(self, ns: int) -> None:  # real time advances by itself
        pass

    def sleep_until(self, t_ns: int) -> None:
        remaining = (t_ns - self.now_ns()) / 1e9
        if remaining > 0:
            time.sleep(remaining)
