"""Acquisition session coordinator.

Owns one transport, one scheduler and one request policy for one session in
one acquisition mode. Each ``step`` performs at most one transaction:

    scheduler.next -> policy.approve -> transport.execute -> Exchange(s)
      -> normalizer -> records -> freshness -> sinks

On a disconnect it cancels pending jobs, invalidates live values, closes the
epoch and reconnects with bounded backoff into a new epoch. It never resumes
an on-demand job after reconnecting.
"""

from __future__ import annotations

import math
import threading
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Callable

from toyotascan.contracts import (
    BatterySweep,
    DtcReport,
    Exchange,
    ExchangeStatus,
    Measurement,
    Provenance,
    SessionEvent,
    SourceMode,
    SupportedPidReport,
    Timestamps,
    TimestampQuality,
    VehicleProfile,
)
from toyotascan.contracts.profile import FUNCTIONAL
from toyotascan.diagnostics.scheduler import Planned, QueryScheduler, Subscription
from toyotascan.pipeline import DECODER_VERSION, FreshnessTracker, Normalizer
from toyotascan.policy import PolicyDenied, RequestPolicy

DEFAULT_WALL_ORIGIN = datetime(2026, 1, 1, tzinfo=timezone.utc)
RECONNECT_BACKOFF_S = (1.0, 2.0, 4.0, 8.0)

Sink = Callable[[object], None]


def iso(dt: datetime) -> str:
    return dt.isoformat(timespec="milliseconds").replace("+00:00", "Z")


@dataclass
class SessionSummary:
    session_id: str
    scenario: str
    duration_s: float
    exchanges: int = 0
    exchange_status: dict[str, int] = field(default_factory=dict)
    measurements: int = 0
    measurement_quality: dict[str, int] = field(default_factory=dict)
    sweeps: int = 0
    complete_sweeps: int = 0
    sweep_reasons: dict[str, int] = field(default_factory=dict)
    dtc_reports: int = 0
    events: dict[str, int] = field(default_factory=dict)
    epochs: int = 1
    transport_sends: int = 0
    first_last: dict[str, tuple[float, float]] = field(default_factory=dict)

    def observe(self, rec) -> None:
        if isinstance(rec, Exchange):
            self.exchanges += 1
            self.exchange_status[rec.status.value] = self.exchange_status.get(rec.status.value, 0) + 1
        elif isinstance(rec, Measurement):
            self.measurements += 1
            q = rec.quality.value
            self.measurement_quality[q] = self.measurement_quality.get(q, 0) + 1
            if rec.value is not None:
                first = self.first_last.get(rec.signal_id, (rec.value, rec.value))[0]
                self.first_last[rec.signal_id] = (first, rec.value)
        elif isinstance(rec, BatterySweep):
            self.sweeps += 1
            self.complete_sweeps += rec.complete
            for r in rec.quality_reasons:
                key = r.split(":")[0]
                self.sweep_reasons[key] = self.sweep_reasons.get(key, 0) + 1
        elif isinstance(rec, DtcReport):
            self.dtc_reports += 1
        elif isinstance(rec, SessionEvent):
            self.events[rec.kind] = self.events.get(rec.kind, 0) + 1


class AcquisitionSession:
    def __init__(
        self,
        profile: VehicleProfile,
        transport,
        clock,
        *,
        mode: SourceMode,
        session_id: str,
        scheduler: QueryScheduler | None = None,
        wall_origin: datetime | None = DEFAULT_WALL_ORIGIN,
        record_all: bool = True,
        rules=None,
    ):
        if mode is SourceMode.REPLAY:
            raise ValueError("replay sessions have no transport; use recording.replay")
        if mode is not SourceMode.SIMULATION and not (profile.live_enabled or profile.kind.value == "qualification"):
            raise PolicyDenied(
                "live acquisition needs a live-enabled or qualification profile", subject=profile.profile_id
            )
        if mode is SourceMode.SIMULATION and profile.kind.value != "simulation":
            raise ValueError("simulation sessions use simulation profiles")
        self.profile = profile
        self.transport = transport
        self.clock = clock
        self.mode = mode
        self.session_id = session_id
        self.wall_origin = wall_origin
        self.policy = RequestPolicy(profile)  # refuses non-read profiles before any send
        self.scheduler = scheduler or QueryScheduler(profile)
        if record_all:
            self.scheduler.subscribe_recording()
        self.tracker = FreshnessTracker()
        self.epoch = 0
        self.epoch_open = False
        self.stopped = False
        self._started = False
        self.sinks: list[Sink] = []
        self._seq = 0
        self._transaction = 0
        self._connect_attempt = 0
        self._next_connect_ns = 0
        self._lock = threading.RLock()
        self._responder_ecu = {e.response_id: e.id for e in profile.ecus if e.response_id}
        self._job_outcomes: dict[str, str] = {}
        self.awaiting_vehicle = False
        self._next_probe_ns = 0
        self._silent: list[str] = []
        self.generic_mode_ecus: dict[str, str] = {}
        self.recording_error: str | None = None
        self.rules = rules  # analysis.rules.RuleEngine or None
        self.capture_plan = None  # AR05: active CapturePlan, applied through this coordinator only
        self.capture_activation = None
        self._capture_seq = 0
        self._capture_reasons: tuple[str, ...] = ()
        self._capture_rates: dict[str, float] = {}
        self._capture_previous_recording = None
        self._boosts: dict[str, int] = {}
        from .events import EventCapture
        self.event_capture = EventCapture(session_id, synthetic=mode is SourceMode.SIMULATION)
        prov = Provenance(
            session_id=session_id,
            source_mode=mode,
            origin_mode=mode,
            epoch=1,
            profile_id=profile.profile_id,
            profile_hash=profile.profile_hash,
            decoder_version=DECODER_VERSION,
            adapter=transport.capabilities.identity,
        )
        self.normalizer = Normalizer(profile, prov)

    # -- time & events -----------------------------------------------------
    def wall(self, t_ns: int) -> str:
        if self.wall_origin is None:
            return iso(datetime.now(timezone.utc))
        return iso(self.wall_origin + timedelta(microseconds=t_ns // 1000))

    def _emit(self, rec) -> None:
        from toyotascan.recording import RecordingFailed
        from .events import CaptureConfig

        if self.capture_activation is not None:
            self.capture_activation.observe(rec)
        if isinstance(rec, SessionEvent) and rec.kind == "capture_plan_applied":
            completed = self.event_capture.configure(CaptureConfig.from_plan(self.capture_plan), rec.monotonic_ns)
        elif (isinstance(rec, SessionEvent) and rec.kind == "capture_plan_changed"
              and self.capture_plan is None):
            completed = self.event_capture.configure(None, rec.monotonic_ns)
        else:
            completed = self.event_capture.observe(rec)
        for sink in list(self.sinks):
            try:
                sink(rec)
            except RecordingFailed as e:
                self._recording_failed(sink, str(e))
        for window in completed:
            self._emit(SessionEvent(kind="event_window", epoch=window.connection_epoch,
                                    monotonic_ns=self.clock.now_ns(), wall_utc=self.wall(self.clock.now_ns()),
                                    detail=window.model_dump_json()))
        if self.rules is not None:
            for finding in self.rules.observe(rec):
                self._emit(finding)

    def _recording_failed(self, sink, error: str) -> None:
        """Evidence can no longer be preserved: say so and stop acquiring."""
        if sink in self.sinks:
            self.sinks.remove(sink)
        if self.recording_error:
            return
        self.recording_error = error
        self._event("recording_failed", detail=error)
        self.stop(f"recording failed: {error}")

    def _event(self, kind: str, signal_id: str | None = None, detail: str | None = None) -> None:
        now = self.clock.now_ns()
        self._emit(SessionEvent(kind=kind, epoch=self.epoch, monotonic_ns=now, wall_utc=self.wall(now),
                                signal_id=signal_id, detail=detail))

    # -- lifecycle ---------------------------------------------------------
    def mark_event(self, label: str) -> dict:
        with self._lock:
            self.require_capture_ready()
            return self.event_capture.mark(self.clock.now_ns(), label)

    def start(self, detail: str = "") -> None:
        with self._lock:
            if self.stopped:
                raise RuntimeError("session is stopped")
            if not self._started:
                self._started = True
                self._event("session_started", detail=detail or None)

    def stop(self, reason: str = "stopped") -> None:
        with self._lock:
            if self.stopped:
                return
            self.stopped = True
            cancelled = self.scheduler.cancel_jobs()
            if self.epoch_open:
                self._event("epoch_closed", detail="session stop")
                self.epoch_open = False
            if self.capture_plan is not None:
                self.capture_report("session stop", final=True)
            self._event("session_stopped", detail=reason + (f"; {cancelled} job(s) cancelled" if cancelled else ""))
            self.transport.close()

    def request_scan(self, query_ids) -> list[str]:
        with self._lock:
            if self.stopped or not self.epoch_open:
                raise RuntimeError("no open connection epoch")
            for qid in query_ids:
                q = self.profile.query(qid)
                self.policy.approve(q.id, q.ecu, bytes.fromhex(q.request_payload))  # fail fast
            jobs = self.scheduler.request(query_ids)
            for j, q in zip(jobs, query_ids):
                self._job_outcomes[j] = "pending"
                self._event("scan_requested", detail=f"{j} {q}")
            return jobs

    def job_status(self, job_id: str) -> str | None:
        return self._job_outcomes.get(job_id)

    # -- connection --------------------------------------------------------
    def _try_connect(self) -> bool:
        self._connect_attempt += 1
        self._event("connect_attempt", detail=f"attempt {self._connect_attempt}")
        if self.stopped:
            return False
        connected = self.transport.connect()
        if connected:
            try:
                for cmd in self.policy.initializers:
                    self.transport.send_adapter_command(cmd)
            except Exception as e:  # ConnectionError or AdapterRejected
                self._event("disconnected", detail=f"adapter initialization failed: {e}")
                connected = False
        if connected:
            self._connect_attempt = 0
            self._open_epoch("connected")
            return True
        delay = RECONNECT_BACKOFF_S[min(self._connect_attempt - 1, len(RECONNECT_BACKOFF_S) - 1)]
        self._next_connect_ns = self.clock.now_ns() + int(delay * 1e9)
        return False

    GENERIC_SERVICES = frozenset({0x01, 0x02, 0x03, 0x07, 0x09, 0x0A})
    UNRESPONSIVE_AFTER = 8
    PROBE_INTERVAL_NS = 5_000_000_000

    def _open_epoch(self, kind: str) -> None:
        self.epoch += 1
        self.epoch_open = True
        self.awaiting_vehicle = False
        self._silent.clear()
        self._event(kind, detail=f"epoch {self.epoch}")
        self._check_identity()
        self.scheduler.reset(self.clock.now_ns())
        self._refresh_capture_state()

    def _check_identity(self) -> None:
        """Compare calibration ids with the profile. An ECU that does not
        match (or does not answer) is used in generic mode only."""
        from toyotascan.contracts import IdentityReport

        if not self.profile.identity_checks:
            return
        self.generic_mode_ecus = {}
        for chk in self.profile.identity_checks:
            if self.stopped:
                return
            q = self.profile.query(chk.query_id)
            records = self._execute(Planned(q, self.clock.now_ns()), announce=False)
            reports = [r for r in records if isinstance(r, IdentityReport)]
            values = {v for r in reports if r.quality.value == "valid" for v in r.values}
            if values & set(chk.expected):
                self._event("identity_checked", detail=f"{chk.ecu}: {', '.join(sorted(values))} matches the profile")
            else:
                why = f"reported {', '.join(sorted(values))}" if values else "no calibration id answer"
                self.generic_mode_ecus[chk.ecu] = why
                self._event("identity_mismatch",
                            detail=f"{chk.ecu}: {why}; expected {' or '.join(chk.expected)}; using generic mode")
        disabled = [
            q.id for q in self.profile.queries
            if q.ecu in self.generic_mode_ecus and bytes.fromhex(q.request_payload)[0] not in self.GENERIC_SERVICES
        ]
        self.scheduler.restrict(disabled)

    def _vehicle_unresponsive(self) -> None:
        self._event("vehicle_unresponsive",
                    detail=f"{len(self._silent)} consecutive unanswered reads from {', '.join(sorted(set(self._silent)))}; "
                           "vehicle off or asleep")
        for job in [j for j, st in self._job_outcomes.items() if st == "pending"]:
            self._job_outcomes[job] = "cancelled: vehicle unresponsive"
        self.scheduler.cancel_jobs()
        for t in self.tracker.invalidate_all("vehicle unresponsive"):
            self._event("signal_stale", t.signal_id, t.detail)
        self._event("epoch_closed", detail="vehicle unresponsive")
        self.epoch_open = False
        self.awaiting_vehicle = True
        self._silent.clear()
        self._next_probe_ns = self.clock.now_ns() + self.PROBE_INTERVAL_NS
        self._refresh_capture_state()

    def _probe_vehicle(self) -> None:
        """One low-rate read to see whether the vehicle answers again."""
        probe = next(q for q in self.profile.queries if q.schedule == "periodic")
        approved = self.policy.approve(probe.id, probe.ecu, bytes.fromhex(probe.request_payload))
        result = self.transport.execute(approved)
        if result.status is ExchangeStatus.DISCONNECTED:
            self.awaiting_vehicle = False
            self._event("disconnected", detail="transport reported link down while waiting for the vehicle")
            self._next_connect_ns = self.clock.now_ns()
            return
        if result.status is ExchangeStatus.OK:
            self._open_epoch("vehicle_responsive")
        else:
            self._next_probe_ns = self.clock.now_ns() + self.PROBE_INTERVAL_NS

    def _handle_disconnect(self) -> None:
        self._event("disconnected", detail="transport reported link down")
        for job in [j for j, s in self._job_outcomes.items() if s == "pending"]:
            self._job_outcomes[job] = "cancelled: disconnected"
        self.scheduler.cancel_jobs()
        for t in self.tracker.invalidate_all("source disconnected"):
            self._event("signal_stale", t.signal_id, t.detail)
        self._event("epoch_closed", detail="disconnect")
        self.epoch_open = False
        self._next_connect_ns = self.clock.now_ns()
        self._refresh_capture_state()

    # -- main loop ---------------------------------------------------------
    # -- AR05: capture plans (applied through this coordinator, the single owner) ----
    def require_capture_ready(self) -> None:
        """Call under the session lock, including after waiting for an API operation."""
        if not self._started or self.stopped or self.recording_error:
            raise RuntimeError("capture requires a started, non-stopped acquisition session")

    @staticmethod
    def _without_plan_subs(subscriptions):
        return {k: v for k, v in subscriptions.items() if not k.startswith(("plan:", "plan-boost:"))}

    def _plan_minimums(self, plan) -> dict[str, float]:
        minimums = {}
        for g in plan.groups:
            if g.required:
                for s in g.signals:
                    qid = self.scheduler.query_for_signal(s)
                    minimums[qid] = max(minimums.get(qid, 0.0), g.min_rate_hz)
        return minimums

    def apply_capture_plan(self, plan) -> dict:
        """Replace the default recording subscription with the plan's groups.
        Raises PlanRejected and changes nothing if the plan is unusable or a
        required group would not get its minimum rate."""
        from pydantic import ValidationError

        from .capture import CaptureActivation, CapturePlan, PlanRejected, check_plan, plan_detail

        with self._lock:
            self.require_capture_ready()
            try:
                plan = CapturePlan.model_validate(plan.model_dump())
            except ValidationError as e:
                raise PlanRejected(str(e)) from None
            problems = check_plan(plan, self.profile, self.scheduler.est_tx_s(), self.scheduler.ceiling)
            if problems:
                raise PlanRejected("; ".join(problems))
            before = self.scheduler.subscriptions()
            proposed = self._without_plan_subs(before)
            proposed.pop("recording", None)
            for g in plan.groups:
                sub_id = f"plan:{g.name}"
                proposed[sub_id] = Subscription(sub_id, frozenset(g.signals), "record", g.base_rate_hz)
            minimums = self._plan_minimums(plan)
            allocation = self.scheduler.preview_subscriptions(proposed, minimum_hz=minimums)
            short = self._plan_shortfalls(plan, allocation)
            if short:
                raise PlanRejected("required groups would not get their minimum rate: " + "; ".join(short))
            if self.capture_plan is not None:
                self.capture_report("replaced", final=True)
                self.require_capture_ready()  # a failed audit write stops acquisition
            else:
                self._capture_previous_recording = before.get("recording")
            self.scheduler.replace_subscriptions(proposed, minimum_hz=minimums)
            self.capture_plan, self._boosts = plan, {}
            self._capture_seq += 1
            self.capture_activation = CaptureActivation(
                f"{self.session_id}:capture:{self._capture_seq}", plan, self.clock.now_ns(), self.epoch)
            rates = self._group_rates(plan)
            state = self.capture_status()
            self._capture_rates, self._capture_reasons = rates, tuple(state["shortfalls"])
            self._event("capture_plan_applied", detail=plan_detail(plan, **state))
            self.require_capture_ready()
            return rates

    def boost_capture(self, group: str, rate_hz: float, duration_s: float) -> dict:
        """Temporarily raise one group's rate, up to its reviewed ceiling, without
        starving any required group. Reverted automatically after ``duration_s``."""
        from .capture import PlanRejected

        with self._lock:
            self.require_capture_ready()
            plan = self.capture_plan
            if plan is None:
                raise PlanRejected("no capture plan is active")
            g = plan.group(group)
            if not math.isfinite(rate_hz) or rate_hz <= 0:
                raise PlanRejected("boost rate must be finite and positive")
            if g.max_rate_hz is None or rate_hz > g.max_rate_hz + 1e-9:
                raise PlanRejected(f"group {group} may be boosted to at most {g.max_rate_hz or g.base_rate_hz:g} Hz")
            if not math.isfinite(duration_s) or not 0 < duration_s <= 600:
                raise PlanRejected("a boost lasts between 0 and 600 s")
            if rate_hz < g.base_rate_hz:
                raise PlanRejected("boost rate must be at least the group's base rate")
            proposed = self.scheduler.subscriptions()
            sub_id = f"plan-boost:{group}"
            proposed[sub_id] = Subscription(sub_id, frozenset(g.signals), "record", rate_hz)
            allocation = self.scheduler.preview_subscriptions(proposed)
            short = self._plan_shortfalls(plan, allocation)
            if any(allocation.get(self.scheduler.query_for_signal(s), 0.0) + 1e-9 < rate_hz for s in g.signals):
                short.append("requested boost does not fit the remaining occupancy budget")
            if short:
                raise PlanRejected("boost refused, it would starve: " + "; ".join(short))
            self.scheduler.replace_subscriptions(proposed)
            until = self.clock.now_ns() + int(duration_s * 1e9)
            self._boosts[group] = until
            rates = self._group_rates(plan)
            self._capture_change(boost={"group": group, "rate_hz": rate_hz, "duration_s": duration_s,
                                        "until_ns": until})
            self.require_capture_ready()
            return rates

    def clear_capture_plan(self, reason: str = "cleared") -> None:
        from .capture import plan_detail

        with self._lock:
            self.require_capture_ready()
            if self.capture_plan is None:
                return
            proposed = self._without_plan_subs(self.scheduler.subscriptions())
            if self._capture_previous_recording is not None:
                proposed["recording"] = self._capture_previous_recording
            self.capture_report(reason, final=True)
            self.require_capture_ready()
            self.scheduler.replace_subscriptions(proposed, minimum_hz={})
            old_plan, old_activation = self.capture_plan, self.capture_activation
            self.capture_plan, self._boosts = None, {}
            self.capture_activation = None
            self._capture_previous_recording = None
            self._capture_rates, self._capture_reasons = {}, ()
            self._event("capture_plan_changed", detail=plan_detail(
                old_plan, activation_id=old_activation.activation_id, cleared=True, state="cleared", reason=reason))
            self.require_capture_ready()

    def capture_report(self, reason: str = "report", *, final: bool = False) -> dict | None:
        """Report the entire activation, separating valid observations from attempts."""
        from .capture import plan_detail

        with self._lock:
            plan = self.capture_plan
            activation = self.capture_activation
            if plan is None or activation is None or activation.end_ns is not None:
                return None
            now = self.clock.now_ns()
            span = max(0, now - activation.start_ns) / 1e9
            if final:
                activation.end_ns = now
            signals = {sid: progress.report(now) for sid, progress in activation.signals.items()}
            planned_rates = self._group_rates(plan)
            achieved = {}
            for g in plan.groups:
                qids = {self.scheduler.query_for_signal(s) for s in g.signals}
                valid_hz = min(signals[s]["valid_hz"] for s in g.signals)
                attempts = {qid: activation.attempts.get(qid, 0) for qid in sorted(qids)}
                achieved[g.name] = {"planned_hz": planned_rates[g.name],
                                    "achieved_hz": valid_hz, "valid_hz": valid_hz,
                                    "attempt_hz": round(min(attempts.values(), default=0) / span, 4) if span > 0 else 0.0,
                                    "query_attempts": attempts, "min_rate_hz": g.min_rate_hz,
                                    "required": g.required, "met": all(signals[s]["met"] for s in g.signals),
                                    "signals": {s: signals[s] for s in g.signals}}
            self._event("capture_plan_report", detail=plan_detail(
                plan, reason=reason, final=final, groups=achieved,
                rate_basis="valid observations over the complete activation interval",
                **activation.metadata(now)))
            return achieved

    def capture_status(self) -> dict | None:
        """Snapshot for API/analysis hooks; all observations come through _emit."""
        with self._lock:
            plan, activation = self.capture_plan, self.capture_activation
            if plan is None or activation is None:
                return None
            now = self.clock.now_ns()
            reasons = self._plan_shortfalls(plan)
            if not self.epoch_open:
                reasons.append("no open connection epoch")
            for g in plan.groups:
                if g.required:
                    for sid in g.signals:
                        progress = activation.signals[sid]
                        if progress.trailing_gap_ns(now) > progress.gap_limit_ns:
                            reasons.append(f"{g.name}: {sid} valid observations below minimum cadence")
            return {"plan_id": plan.plan_id, "version": plan.version,
                    **activation.metadata(now), "state": "ended" if activation.end_ns is not None else
                    ("degraded" if reasons else "active"), "shortfalls": sorted(set(reasons)),
                    "planned_hz": self._group_rates(plan),
                    "occupancy": round(self.scheduler.planned_occupancy, 4)}

    def _capture_change(self, **details) -> None:
        from .capture import plan_detail

        state = self.capture_status()
        if state is not None and state["state"] != "ended":
            self._capture_rates = state["planned_hz"]
            self._capture_reasons = tuple(state["shortfalls"])
            self._event("capture_plan_changed", detail=plan_detail(self.capture_plan, **state, **details))

    def _refresh_capture_state(self) -> None:
        state = self.capture_status()
        if state is not None and (state["planned_hz"] != self._capture_rates
                                  or tuple(state["shortfalls"]) != self._capture_reasons):
            self._capture_change(reason="allocation or evidence availability changed")

    def _expire_boosts(self) -> None:
        now = self.clock.now_ns()
        for group, until in list(self._boosts.items()):
            if now >= until:
                self.scheduler.unsubscribe(f"plan-boost:{group}")
                del self._boosts[group]
                self._capture_change(boost_ended=group)

    def _plan_shortfalls(self, plan, allocation: dict[str, float] | None = None) -> list[str]:
        out = []
        for g in plan.groups:
            if not g.required:
                continue
            for s in g.signals:
                q = self.scheduler.query_for_signal(s)
                if q in self.scheduler.disabled_query_ids:
                    out.append(f"{g.name}: {s} is disabled (identity mismatch)")
                else:
                    hz = self.scheduler.planned_hz(q) if allocation is None else allocation.get(q, 0.0)
                    if hz + 1e-9 < g.min_rate_hz:
                        out.append(f"{g.name}: {s} planned {hz:.2f} Hz < {g.min_rate_hz:g} Hz")
        return sorted(set(out))

    def _group_rates(self, plan) -> dict[str, float]:
        return {g.name: round(min(self.scheduler.planned_hz(self.scheduler.query_for_signal(s)) for s in g.signals), 4)
                for g in plan.groups}

    def subscribe(self, sub_id: str, signals, rate_hz: float | None = None):
        with self._lock:
            if sub_id == "recording" or sub_id.startswith(("plan:", "plan-boost:")):
                raise ValueError("subscription id is reserved for acquisition")
            sub = self.scheduler.subscribe(sub_id, signals, purpose="display", rate_hz=rate_hz)
            self._refresh_capture_state()
            return sub

    def unsubscribe(self, sub_id: str) -> None:
        with self._lock:
            if sub_id == "recording" or sub_id.startswith(("plan:", "plan-boost:")):
                raise ValueError("subscription id is reserved for acquisition")
            self.scheduler.unsubscribe(sub_id)
            self._refresh_capture_state()

    def step(self, until_ns: int | None = None, max_wait_ns: int | None = None) -> bool:
        """Do one unit of work. Returns False when nothing more can happen
        before ``until_ns`` (or the session is stopped). ``max_wait_ns`` caps
        how long one call may wait, so other threads can get the lock."""
        if max_wait_ns is not None:
            if self.stopped:
                return False
            cap = self.clock.now_ns() + max_wait_ns
            until_cap = cap if until_ns is None else min(cap, until_ns)
            if self._step(until_cap):
                return True
            return until_ns is None or self.clock.now_ns() < until_ns
        return self._step(until_ns)

    def _step(self, until_ns: int | None) -> bool:
        with self._lock:
            if self.stopped:
                return False
            now = self.clock.now_ns()
            if until_ns is not None and now >= until_ns:
                return False
            if self._boosts:
                self._expire_boosts()
            self._refresh_capture_state()
            if self.stopped:
                return False
            if self.awaiting_vehicle:
                if now < self._next_probe_ns:
                    target = self._next_probe_ns if until_ns is None else min(self._next_probe_ns, until_ns)
                    self.clock.sleep_until(target)
                    return until_ns is None or self.clock.now_ns() < until_ns
                self._probe_vehicle()
                return True
            if not self.epoch_open:
                if now < self._next_connect_ns:
                    target = self._next_connect_ns if until_ns is None else min(self._next_connect_ns, until_ns)
                    self.clock.sleep_until(target)
                    return until_ns is None or self.clock.now_ns() < until_ns
                self._try_connect()
                return True
            planned = self.scheduler.next(now)
            if planned is None:
                if until_ns is None:
                    return False
                self.clock.sleep_until(until_ns)
                return False
            if planned.due_ns > now:
                target = planned.due_ns if until_ns is None else min(planned.due_ns, until_ns)
                self.clock.sleep_until(target)
                return True
            self._execute(planned)
            return True

    def run_until(self, end_ns: int) -> None:
        while self.step(end_ns):
            pass

    def _execute(self, planned: Planned, announce: bool = True) -> list:
        q = planned.query
        produced: list = []
        if self.stopped:
            return produced
        try:
            approved = self.policy.approve(q.id, q.ecu, bytes.fromhex(q.request_payload))
        except PolicyDenied as e:
            self._event("policy_denied", detail=str(e))
            if announce:
                self.scheduler.complete(planned, ExchangeStatus.NEGATIVE_RESPONSE, self.clock.now_ns(),
                                        self.clock.now_ns())
            return produced
        result = self.transport.execute(approved)
        if announce:
            self.scheduler.complete(planned, result.status, result.started_ns, result.completed_ns)

        transaction = self._transaction
        self._transaction += 1
        ts = Timestamps(
            request_started_monotonic_ns=result.started_ns,
            response_completed_monotonic_ns=result.completed_ns,
            received_utc=self.wall(result.completed_ns),
            quality=TimestampQuality.SYNTHETIC_VIRTUAL_CLOCK if getattr(self.clock, "virtual", False)
            else TimestampQuality.HOST_RECEIVE,
        )
        replies = result.replies or (None,)
        for reply in replies:
            if reply is None:
                status, payload, responder = result.status, None, None
            else:
                status = result.status
                if reply.truncated:
                    status = ExchangeStatus.TRUNCATED
                elif reply.payload[:1] == b"\x7F" and status is ExchangeStatus.OK:
                    status = ExchangeStatus.NEGATIVE_RESPONSE
                elif status is ExchangeStatus.NEGATIVE_RESPONSE and reply.payload[:1] != b"\x7F":
                    status = ExchangeStatus.OK
                payload, responder = reply.payload.hex().upper(), reply.responder_id
            ecu_id = q.ecu
            if q.ecu == FUNCTIONAL and responder in self._responder_ecu:
                ecu_id = self._responder_ecu[responder]
            ex = Exchange(
                seq=self._seq, epoch=self.epoch, query_id=q.id, ecu_id=ecu_id,
                request_payload=approved.payload_hex, status=status, response_payload=payload,
                responder_id=responder, detail=result.detail, transaction=transaction,
                raw_adapter_text=result.raw_text, timestamps=ts,
            )
            self._seq += 1
            self._emit(ex)
            if status is ExchangeStatus.DISCONNECTED:
                break
            norm = self.normalizer.normalize(ex)
            for rec in norm.records():
                produced.append(rec)
                self._emit(rec)
                if isinstance(rec, Measurement):
                    t = self.tracker.observe(rec)
                    if t:
                        self._event("signal_recovered", t.signal_id, t.detail)

        if planned.job_id is not None:
            self._job_outcomes[planned.job_id] = f"completed: {result.status.value}"
            self._event("scan_completed", detail=f"{planned.job_id} {q.id} {result.status.value}")
        if result.status is ExchangeStatus.DISCONNECTED:
            self._handle_disconnect()
            return produced
        if announce and planned.job_id is None:
            if result.status in (ExchangeStatus.NO_DATA, ExchangeStatus.TIMEOUT):
                self._silent.append(q.ecu)
            else:
                self._silent.clear()
            active_ecus = {self.profile.query(qid).ecu for qid in self.scheduler.active_query_ids}
            if (len(self._silent) >= self.UNRESPONSIVE_AFTER
                    and len(set(self._silent)) >= min(2, len(active_ecus))):
                self._vehicle_unresponsive()
                return produced
        for t in self.tracker.check(self.clock.now_ns()):
            self._event("signal_stale", t.signal_id, t.detail)
        self._refresh_capture_state()
        return produced


__all__ = ["AcquisitionSession", "SessionSummary", "DtcReport", "SupportedPidReport"]
