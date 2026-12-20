"""Diagnostic capture plans (AR05).

A capture plan names the channel groups an investigation needs, their base
rates, the minimum rate below which the plan is not met, and an optional boost
ceiling. Plans are reviewed JSON files (``profiles/capture/``), checked against
the vehicle profile before use.

The plan does not get its own path to the vehicle. It is applied through the
session coordinator, which stays the single acquisition owner, and turns into
ordinary scheduler subscriptions. Every change is recorded as a session event
with the planned rates, and a report of achieved rates is recorded when the
plan ends, so rate changes are auditable afterwards.

Rules enforced here (docs/21-advanced-architecture.md, "Capture plans"):
* a plan can only name signals of periodic queries in the profile, at or below
  the profile's rate cap: it cannot invent a PID or exceed a reviewed rate;
* the base rates must fit the scheduler's occupancy budget (bounded load);
* a boost may raise one group up to its ceiling only if every required group
  still gets at least its minimum rate; otherwise it is refused and reverted.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, model_validator
from .events import BatterySpreadTrigger

from toyotascan.contracts import Exchange, Measurement, Quality, SessionEvent, VehicleProfile


class PlanRejected(ValueError):
    """The plan or change would break a rule; nothing was changed."""


class _M(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)


class ChannelGroup(_M):
    name: str = Field(pattern=r"^[a-z][a-z0-9_]{0,40}$")
    signals: tuple[str, ...] = Field(min_length=1)
    base_rate_hz: float = Field(gt=0, le=20)
    min_rate_hz: float = Field(gt=0, le=20, description="Below this the plan is not met")
    max_rate_hz: float | None = Field(default=None, gt=0, le=20, description="Boost ceiling; None = no boost")
    required: bool = True

    @model_validator(mode="after")
    def _rates(self) -> ChannelGroup:
        if self.min_rate_hz > self.base_rate_hz:
            raise ValueError(f"{self.name}: minimum rate above base rate")
        if self.max_rate_hz is not None and self.max_rate_hz < self.base_rate_hz:
            raise ValueError(f"{self.name}: boost ceiling below base rate")
        return self


class EventWindowSpec(_M):
    pre_s: float = Field(ge=0, le=600)
    post_s: float = Field(ge=1e-9, le=600)


class CapturePlan(_M):
    plan_id: str = Field(pattern=r"^[a-z][a-z0-9-]{2,60}$")
    version: str
    title: str
    purpose: str
    groups: tuple[ChannelGroup, ...] = Field(min_length=1)
    event_window: EventWindowSpec = EventWindowSpec(pre_s=30, post_s=30)
    battery_spread_trigger: BatterySpreadTrigger | None = None
    review: str = Field(description="Who reviewed the plan and on what basis")

    @model_validator(mode="after")
    def _unique(self) -> CapturePlan:
        names = [g.name for g in self.groups]
        if len(set(names)) != len(names):
            raise ValueError("group names must be unique")
        sigs = [s for g in self.groups for s in g.signals]
        if len(set(sigs)) != len(sigs):
            raise ValueError("a signal may belong to one group only")
        if not any(g.required for g in self.groups):
            raise ValueError("a plan needs at least one required group")
        return self

    def group(self, name: str) -> ChannelGroup:
        for g in self.groups:
            if g.name == name:
                return g
        raise PlanRejected(f"plan {self.plan_id} has no group {name!r}")


def check_plan(plan: CapturePlan, profile: VehicleProfile, est_tx_s: dict[str, float], ceiling: float) -> list[str]:
    """Problems that make the plan unusable with this profile; empty when it is usable.

    ``est_tx_s`` maps query id to its current transaction-time estimate (seconds).
    """
    problems: list[str] = []
    from toyotascan.diagnostics.scheduler import signal_ids_for

    if not math.isfinite(ceiling) or not 0 < ceiling <= 1:
        return ["occupancy budget must be finite and between 0 and 1"]
    if any(not math.isfinite(v) or v <= 0 for v in est_tx_s.values()):
        return ["transaction estimates must be finite and positive"]

    sig_query = {sid: q for q in profile.queries for sid in signal_ids_for(profile, q)}
    demand: dict[str, float] = {}
    for g in plan.groups:
        for sid in g.signals:
            q = sig_query.get(sid)
            if q is None:
                problems.append(f"{g.name}: {sid} is not a signal of profile {profile.profile_id}")
                continue
            if q.schedule != "periodic":
                problems.append(f"{g.name}: {sid} belongs to on-demand query {q.id}")
                continue
            cap = q.rate_hz or 0.0
            top = g.max_rate_hz or g.base_rate_hz
            if top > cap + 1e-9:
                problems.append(f"{g.name}: {top:g} Hz exceeds the reviewed {cap:g} Hz of query {q.id}")
            demand[q.id] = max(demand.get(q.id, 0.0), g.base_rate_hz)
    occupancy = sum(hz * est_tx_s.get(qid, 0.1) for qid, hz in demand.items())
    if occupancy > ceiling + 1e-9:
        problems.append(f"base rates need {occupancy:.2f} occupancy; the budget is {ceiling:.2f}")
    return problems


def load_plan(path: str | Path) -> CapturePlan:
    return CapturePlan.model_validate_json(Path(path).read_text(encoding="utf-8"))


def load_plans(directory: str | Path) -> dict[str, CapturePlan]:
    plans: dict[str, CapturePlan] = {}
    for p in sorted(Path(directory).glob("*.json")):
        plan = load_plan(p)
        if plan.plan_id in plans:
            raise ValueError(f"duplicate capture plan id {plan.plan_id}")
        plans[plan.plan_id] = plan
    return plans


def plan_detail(plan: CapturePlan, **extra) -> str:
    return json.dumps({"plan_id": plan.plan_id, "version": plan.version, **extra}, sort_keys=True, allow_nan=False)


@dataclass
class SignalProgress:
    """Constant-size full-activation counters; raw samples remain in the recording."""

    start_ns: int
    min_rate_hz: float
    valid: int = 0
    invalid: int = 0
    missing: int = 0
    first_ns: int | None = None
    last_ns: int | None = None
    max_gap_ns: int = 0
    gaps: int = 0

    @property
    def gap_limit_ns(self) -> int:
        return math.ceil(1e9 / self.min_rate_hz)

    def observe(self, rec: Measurement) -> None:
        t = rec.timestamps.response_completed_monotonic_ns
        if t < self.start_ns:
            return
        if rec.quality is Quality.VALID and rec.value is not None and math.isfinite(rec.value):
            gap = t - (self.last_ns if self.last_ns is not None else self.start_ns)
            self.max_gap_ns = max(self.max_gap_ns, gap)
            self.gaps += gap > self.gap_limit_ns
            self.first_ns = t if self.first_ns is None else self.first_ns
            self.last_ns = t
            self.valid += 1
        elif rec.value is None:
            self.missing += 1
        else:
            self.invalid += 1

    def trailing_gap_ns(self, now_ns: int) -> int:
        return max(0, now_ns - (self.last_ns if self.last_ns is not None else self.start_ns))

    def report(self, now_ns: int) -> dict:
        span = max(0, now_ns - self.start_ns) / 1e9
        trailing = self.trailing_gap_ns(now_ns)
        gaps = self.gaps + (trailing > self.gap_limit_ns)
        hz = self.valid / span if span > 0 else 0.0
        return {"valid_observations": self.valid, "invalid_observations": self.invalid,
                "missing_observations": self.missing, "valid_hz": round(hz, 4),
                "first_valid_ns": self.first_ns, "last_valid_ns": self.last_ns,
                "gap_count": gaps, "max_gap_ns": max(self.max_gap_ns, trailing),
                "gap_limit_ns": self.gap_limit_ns,
                "met": self.valid > 0 and hz >= self.min_rate_hz and gaps == 0}


@dataclass
class CaptureActivation:
    """Plan-specific accounting, independent of the scheduler's rolling attempts."""

    activation_id: str
    plan: CapturePlan
    start_ns: int
    start_epoch: int
    signals: dict[str, SignalProgress] = field(init=False)
    attempts: dict[str, int] = field(default_factory=dict)
    epoch_boundaries: list[dict] = field(default_factory=list)
    end_ns: int | None = None
    _last_attempt: tuple | None = None

    def __post_init__(self) -> None:
        self.signals = {s: SignalProgress(self.start_ns, g.min_rate_hz) for g in self.plan.groups for s in g.signals}

    def observe(self, rec) -> None:
        if self.end_ns is not None:
            return
        if isinstance(rec, Measurement) and rec.signal_id in self.signals:
            self.signals[rec.signal_id].observe(rec)
        elif isinstance(rec, Exchange):
            key = (rec.epoch, rec.transaction if rec.transaction is not None else rec.seq)
            if key != self._last_attempt:
                self.attempts[rec.query_id] = self.attempts.get(rec.query_id, 0) + 1
                self._last_attempt = key
        elif isinstance(rec, SessionEvent) and rec.kind in ("connected", "vehicle_responsive", "epoch_closed"):
            self.epoch_boundaries.append({"kind": rec.kind, "epoch": rec.epoch,
                                          "monotonic_ns": rec.monotonic_ns, "reason": rec.detail})

    def metadata(self, now_ns: int) -> dict:
        end = self.end_ns if self.end_ns is not None else now_ns
        return {"activation_id": self.activation_id, "start_ns": self.start_ns, "end_ns": end,
                "start_epoch": self.start_epoch, "duration_s": max(0, end - self.start_ns) / 1e9,
                "epoch_boundaries": list(self.epoch_boundaries)}
