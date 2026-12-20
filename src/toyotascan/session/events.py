"""Bounded, observation-only event capture (AR06).

The acquisition owner feeds this component records it already acquired. It does
not poll, change rates or send commands. Pending windows stop at an epoch or
plan boundary. The append-only recording remains the durable source; the ring
is only bounded working memory for pre/post summaries.
"""
from __future__ import annotations

import hashlib
import json
import math
from collections import deque
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from toyotascan.contracts import BatterySweep, Measurement, Quality, SessionEvent
from toyotascan.evidence import timeline as tl


class _Record(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)


def digest(value) -> str:
    obj = value.model_dump(mode="json") if isinstance(value, BaseModel) else value
    return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(",", ":"),
                                     allow_nan=False).encode()).hexdigest()


class BatterySpreadTrigger(_Record):
    """Illustrative synthetic trigger; never a battery-health threshold."""
    rule_id: str = Field(default="synthetic-spread-step", pattern=r"^[a-z0-9-]{1,64}$")
    above_v: float = Field(default=0.15, gt=0, le=100)
    reset_below_v: float = Field(default=0.08, ge=0, le=100)
    dwell_s: float = Field(default=1, ge=0, le=60)
    cooldown_s: float = Field(default=60, ge=1, le=600)
    synthetic_only: Literal[True] = True

    @model_validator(mode="after")
    def _hysteresis(self):
        if self.reset_below_v >= self.above_v:
            raise ValueError("reset threshold must be below the trigger threshold")
        return self


class CaptureConfig(_Record):
    plan_id: str
    plan_version: str
    plan_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    pre_s: float = Field(ge=0, le=600)
    post_s: float = Field(ge=1e-9, le=600)
    required_signals: tuple[str, ...] = Field(min_length=1)
    trigger: BatterySpreadTrigger | None = None

    @classmethod
    def from_plan(cls, plan):
        return cls(plan_id=plan.plan_id, plan_version=plan.version, plan_sha256=digest(plan),
                   pre_s=plan.event_window.pre_s, post_s=plan.event_window.post_s,
                   required_signals=tuple(sorted({s for g in plan.groups if g.required for s in g.signals})),
                   trigger=getattr(plan, "battery_spread_trigger", None))


class SignalCoverage(_Record):
    signal_id: str
    eligible_s: float = Field(ge=0)
    coverage: float = Field(ge=0, le=1)
    minimum: float | None
    maximum: float | None
    mean: float | None


class EventWindow(_Record):
    format: Literal["toyotascan.event-window"] = "toyotascan.event-window"
    format_version: Literal[1] = 1
    method_version: Literal["events-1"] = "events-1"
    event_id: str = Field(pattern=r"^event-[a-f0-9]{24}$")
    session_id: str
    connection_epoch: int = Field(ge=1)
    trigger_kind: Literal["manual", "automatic"]
    trigger_rule: str | None
    label: str = Field(min_length=1, max_length=120)
    trigger_ns: int = Field(ge=0)
    requested_start_ns: int  # negative means requested prehistory predates this session
    requested_end_ns: int = Field(gt=0)
    start_ns: int = Field(ge=0)
    end_ns: int = Field(ge=0)
    finalized_ns: int = Field(ge=0)
    config: CaptureConfig
    activation_ns: int = Field(ge=0)
    status: Literal["complete", "partial"]
    issues: tuple[str, ...]
    signals: tuple[SignalCoverage, ...]
    spread_min_v: float | None
    spread_max_v: float | None
    exchange_seqs: tuple[int, ...]
    source_kind: Literal["synthetic", "vehicle"]
    health_claim_allowed: Literal[False] = False

    @model_validator(mode="after")
    def _bounds(self):
        if not self.requested_start_ns <= self.start_ns <= self.trigger_ns <= self.end_ns <= self.requested_end_ns:
            raise ValueError("captured bounds must contain the trigger inside the requested window")
        if self.finalized_ns < self.end_ns:
            raise ValueError("event finalized before its captured end")
        if (self.status == "complete") != (not self.issues):
            raise ValueError("completion must agree with exclusions")
        scope = (self.requested_end_ns - self.requested_start_ns) / 1e9
        for s in self.signals:
            if s.eligible_s > scope + 1e-6 or abs(s.coverage - s.eligible_s / scope) > 1e-6:
                raise ValueError("signal coverage must use requested duration")
        if len(self.signals) != len(self.config.required_signals) or {s.signal_id for s in self.signals} != set(self.config.required_signals):
            raise ValueError("coverage must name every required signal once")
        if self.status == "complete" and any(s.coverage < 1 - 1e-8 for s in self.signals):
            raise ValueError("complete event requires full required-signal coverage")
        return self


class EventCapture:
    """Single-owner ring; the session's lock serializes observe/mark/status.

    Counts and bytes are both bounded. Eviction narrows the captured bounds;
    unavailable history is never reconstructed into the original event summary.
    """
    def __init__(self, session_id: str, *, synthetic: bool, max_records: int = 25000,
                 max_bytes: int = 16 * 1024 * 1024, max_pending: int = 16):
        if min(max_records, max_bytes, max_pending) < 1:
            raise ValueError("buffer limits must be positive")
        self.session_id = session_id
        self.synthetic = synthetic
        self.max_records, self.max_bytes, self.max_pending = max_records, max_bytes, max_pending
        self.buffer: deque = deque()
        self.buffer_bytes = 0
        self.pending: list[dict] = []
        self.completed: deque[EventWindow] = deque(maxlen=128)
        self.config: CaptureConfig | None = None
        self.epoch = 0
        self.epoch_start = 0
        self.activation_ns = 0
        self.open = False
        self.evicted_through = -1
        self._serial = 0
        self._candidate_ns: int | None = None
        self._last_spread_ns: int | None = None
        self._spread_deadline_ns = 0
        self._last_trigger_ns: int | None = None
        self._armed = True
        self._latest_sweep: BatterySweep | None = None
        self._sweep_samples: list[Measurement] = []
        self.suppressed_triggers = 0

    def configure(self, config: CaptureConfig | None, now_ns: int) -> list[EventWindow]:
        done = self.finish(now_ns, "plan_changed")
        self.config = config
        self.activation_ns = now_ns
        self._reset_buffer()
        return done

    def _reset_buffer(self):
        self.buffer.clear()
        self.buffer_bytes = 0
        self.evicted_through = -1
        self._candidate_ns = self._last_spread_ns = self._last_trigger_ns = None
        self._armed = True
        self._latest_sweep = None
        self._sweep_samples = []

    def observe(self, record) -> list[EventWindow]:
        if isinstance(record, SessionEvent):
            now = record.monotonic_ns
            if record.kind in ("connected", "vehicle_responsive"):
                done = self.finish(now, "epoch_changed")
                self._reset_buffer()
                self.epoch, self.epoch_start, self.open = record.epoch, now, True
                return done
            if record.kind in tl.BREAK_EVENTS or record.kind == "recording_failed":
                done = self.finish(now, record.kind)
                self.open = False
                self._reset_buffer()
                return done
            return self.tick(now)
        if not isinstance(record, (Measurement, BatterySweep)) or not self.open or self.config is None:
            return []
        if record.provenance.session_id != self.session_id or record.provenance.epoch != self.epoch:
            raise ValueError("event input belongs to another session or epoch")
        now = record.timestamps.response_completed_monotonic_ns
        size = len(record.model_dump_json().encode())
        self.buffer.append((now, size, record))
        self.buffer_bytes += size
        self._trim(now)
        if isinstance(record, BatterySweep):
            # Normalization emits the sweep descriptor BEFORE its block values.
            self._latest_sweep, self._sweep_samples = record, []
            if not record.complete or record.quality is not Quality.VALID:
                self._candidate_ns = self._last_spread_ns = None
        elif record.sweep_id and self._latest_sweep and record.sweep_id == self._latest_sweep.sweep_id:
            self._sweep_samples.append(record)
            if len(self._sweep_samples) == self._latest_sweep.expected_blocks:
                self._automatic(self._latest_sweep, self._sweep_samples)
        return self.tick(now)

    def _trim(self, now):
        if self.config is None:
            return
        # Keep an extra 60 s for freshness anchors; still subject to hard limits.
        oldest = min([now - int((self.config.pre_s + 60) * 1e9)] +
                     [p["requested_start_ns"] - 60_000_000_000 for p in self.pending])
        while self.buffer and (self.buffer[0][0] < oldest or len(self.buffer) > self.max_records or
                               self.buffer_bytes > self.max_bytes):
            t, size, _ = self.buffer.popleft()
            self.buffer_bytes -= size
            self.evicted_through = max(self.evicted_through, t)

    def mark(self, now_ns: int, label: str, *, kind="manual", rule=None) -> dict:
        if self.config is None or not self.open:
            raise ValueError("an active capture plan and open epoch are required")
        label = label.strip()
        if not 1 <= len(label) <= 120:
            raise ValueError("event label must have 1–120 characters")
        if len(self.pending) >= self.max_pending:
            raise ValueError("pending event limit reached; wait for existing windows")
        self._serial += 1
        p = dict(session_id=self.session_id, connection_epoch=self.epoch, trigger_kind=kind,
                 trigger_rule=rule, label=label, trigger_ns=now_ns,
                 requested_start_ns=now_ns - int(self.config.pre_s * 1e9),
                 requested_end_ns=now_ns + int(self.config.post_s * 1e9),
                 activation_ns=self.activation_ns, config=self.config)
        event_id = "event-" + digest({"session": self.session_id, "epoch": self.epoch,
                                      "time": now_ns, "serial": self._serial,
                                      "plan": self.config.plan_sha256, "kind": kind})[:24]
        p["event_id"] = event_id
        self.pending.append(p)
        return {"event_id": event_id, "status": "pending", "trigger_ns": now_ns,
                "requested_end_ns": p["requested_end_ns"], "label": label,
                "connection_epoch": self.epoch, "trigger_kind": kind}

    def _automatic(self, sweep: BatterySweep, ms: list[Measurement]):
        rule = self.config.trigger if self.config else None
        if rule is None or not self.synthetic:
            return
        now = sweep.timestamps.response_completed_monotonic_ns
        expected = {f"hv_battery.block_voltage.{n:02d}" for n in range(1, sweep.expected_blocks + 1)}
        eligible = (sweep.complete and sweep.quality is Quality.VALID and
                    sweep.source_atomicity == "synthetic_scenario" and len(ms) == sweep.expected_blocks and
                    {m.signal_id for m in ms} == expected and all(
                        m.quality is Quality.VALID and m.value is not None and math.isfinite(m.value) and
                        m.unit == "V" and tl.t_of(m) == now for m in ms))
        if not eligible:
            self._candidate_ns = self._last_spread_ns = None
            return
        if self._last_spread_ns is not None and now > self._spread_deadline_ns:
            self._candidate_ns = None
        self._last_spread_ns = now
        self._spread_deadline_ns = now + min(m.freshness_deadline_ms or 2000 for m in ms) * 1_000_000
        spread = max(m.value for m in ms) - min(m.value for m in ms)
        if spread <= rule.reset_below_v:
            self._armed = True
            self._candidate_ns = None
        elif spread < rule.above_v:
            self._candidate_ns = None
        elif self._armed:
            if self._candidate_ns is None:
                self._candidate_ns = now
            ready = now - self._candidate_ns >= int(rule.dwell_s * 1e9)
            cooled = self._last_trigger_ns is None or now - self._last_trigger_ns >= int(rule.cooldown_s * 1e9)
            if ready and cooled:
                if len(self.pending) < self.max_pending:
                    self.mark(now, "Synthetic battery spread event", kind="automatic", rule=rule.rule_id)
                else:
                    self.suppressed_triggers += 1
                self._armed = False
                self._last_trigger_ns = now

    def tick(self, now_ns: int) -> list[EventWindow]:
        done = []
        for p in list(self.pending):
            if now_ns >= p["requested_end_ns"]:
                done.append(self._finalize(p, now_ns, "window_elapsed"))
        return done

    def finish(self, now_ns: int, reason: str) -> list[EventWindow]:
        return [self._finalize(p, now_ns, reason) for p in list(self.pending)]

    def _finalize(self, p, now, reason) -> EventWindow:
        config = p["config"]
        # A hard-limit eviction can remove an entire simultaneous block group.
        # Move past that timestamp rather than claim a partially retained instant.
        a = max(0, p["requested_start_ns"], self.epoch_start, p["activation_ns"], self.evicted_through + 1)
        a = min(a, p["trigger_ns"])  # no future 'prehistory'; eligibility still reports lost data
        b = min(p["requested_end_ns"], now)
        sd = tl.SegmentData(self.session_id, p["connection_epoch"], a, b)
        for _, _, r in self.buffer:
            if isinstance(r, Measurement):
                sd.samples[r.signal_id].append(r)
            elif isinstance(r, BatterySweep):
                sd.sweeps.append(r)
        scope = (p["requested_end_ns"] - p["requested_start_ns"]) / 1e9
        signals = []
        for sid in config.required_signals:
            stats = tl.Stats()
            stats.add(tl.held(sd.samples.get(sid, []), sd))
            signals.append(SignalCoverage(signal_id=sid, eligible_s=stats.eligible_s,
                                          coverage=min(1.0, stats.eligible_s / scope),
                                          minimum=stats.minimum, maximum=stats.maximum, mean=stats.mean))
        spread = tl.Stats()
        spread.add(tl.restrict(tl.battery_series(sd, "spread"), [(a, b)]))
        issues = []
        if a > p["requested_start_ns"]:
            issues.append("pre_window_unavailable")
        if b < p["requested_end_ns"]:
            issues.extend(("post_window_unavailable", reason))
        if self.evicted_through >= 0 and self.evicted_through >= p["requested_start_ns"]:
            issues.append("buffer_limit")
        if any(s.coverage < 1 - 1e-8 for s in signals):
            issues.append("required_signal_coverage_incomplete")
        seqs = {r.exchange_seq for _, _, r in self.buffer if isinstance(r, Measurement)
                and r.exchange_seq is not None and tl.t_of(r) < b}
        result = EventWindow(**p, start_ns=a, end_ns=b, finalized_ns=now,
                             status="partial" if issues else "complete", issues=tuple(issues),
                             signals=tuple(signals), spread_min_v=spread.minimum, spread_max_v=spread.maximum,
                             exchange_seqs=tuple(sorted(seqs)), source_kind="synthetic" if self.synthetic else "vehicle")
        self.pending.remove(p)
        self.completed.append(result)
        return result

    def status(self) -> dict:
        return {"pending": [{"status": "pending", **{k: v for k, v in p.items() if k != "config"}} for p in self.pending],
                "events": [e.model_dump(mode="json") for e in self.completed],
                "buffer": {"records": len(self.buffer), "bytes": self.buffer_bytes,
                           "max_records": self.max_records, "max_bytes": self.max_bytes},
                "suppressed_triggers": self.suppressed_triggers, "live_history_limit": 128}
