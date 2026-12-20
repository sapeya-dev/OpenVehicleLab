"""B06: central query scheduler.

One scheduler per session owns *what* is asked and *when*. Views and the
recorder subscribe to signals; the scheduler unions those subscriptions,
maps signals to queries, and runs each query once at the highest requested
rate (capped by the profile). Closing a view removes only its own
subscription, so recorded channels never disappear with it.

Rates are planned against a measured occupancy budget: the sum over queries
of ``rate x observed transaction time``. This is scheduler occupancy, not
CAN bus load. When the budget is exceeded, display-only and low-priority
queries slow down first.

Failed queries back off exponentially (bounded). A timeout or NO DATA is
"no response under these conditions", not proof of lack of support.
"""

from __future__ import annotations

import math
import statistics
from collections import deque
from dataclasses import dataclass, field
from typing import Literal

from toyotascan.contracts import ExchangeStatus, QueryDefinition, VehicleProfile

Purpose = Literal["display", "record"]
PRIORITY_RANK = {"high": 0, "normal": 1, "low": 2}
FAILURES = {
    ExchangeStatus.NO_DATA,
    ExchangeStatus.TIMEOUT,
    ExchangeStatus.NEGATIVE_RESPONSE,
    ExchangeStatus.TRUNCATED,
    ExchangeStatus.ADAPTER_ERROR,
}
STATS_WINDOW_NS = 10_000_000_000


@dataclass(frozen=True)
class Subscription:
    id: str
    signals: frozenset[str]
    purpose: Purpose = "display"
    rate_hz: float | None = None


@dataclass
class _QueryState:
    query: QueryDefinition
    due_ns: int = 0
    planned_hz: float = 0.0
    recorded: bool = False
    est_tx_ns: float = 100_000_000.0  # conservative guess until measured
    failures: int = 0
    total: int = 0
    ok: int = 0
    window: deque = field(default_factory=deque)  # (completed_ns, tx_ns, delay_ns, ok)


@dataclass(frozen=True)
class Planned:
    query: QueryDefinition
    due_ns: int
    job_id: str | None = None


@dataclass(frozen=True)
class QueryStats:
    query_id: str
    planned_hz: float
    achieved_hz: float
    transactions: int
    failures_in_row: int
    tx_p50_ms: float | None
    tx_p95_ms: float | None
    queue_delay_p95_ms: float | None
    in_backoff: bool


@dataclass(frozen=True)
class SchedulerStats:
    planned_occupancy: float
    measured_occupancy: float
    ceiling: float
    degraded: bool
    pending_jobs: int
    queries: tuple[QueryStats, ...]


def _pct(values: list[float], q: float) -> float | None:
    if not values:
        return None
    if len(values) == 1:
        return values[0]
    return statistics.quantiles(values, n=100, method="inclusive")[int(q) - 1]


class QueryScheduler:
    def __init__(
        self,
        profile: VehicleProfile,
        *,
        occupancy_ceiling: float = 0.6,
        max_backoff_s: float = 30.0,
        min_rate_hz: float = 0.05,
        ewma_alpha: float = 0.2,
        initial_tx_ms: float = 100.0,
    ):
        self.profile = profile
        self.ceiling = occupancy_ceiling
        self.max_backoff_ns = int(max_backoff_s * 1e9)
        self.min_rate_hz = min_rate_hz
        self.alpha = ewma_alpha
        self._subs: dict[str, Subscription] = {}
        self._signal_query: dict[str, str] = {}
        for q in profile.queries:
            for sid in signal_ids_for(profile, q):
                self._signal_query[sid] = q.id
        self._states = {q.id: _QueryState(q, est_tx_ns=initial_tx_ms * 1e6) for q in profile.queries}
        self._order = {q.id: i for i, q in enumerate(profile.queries)}
        self._active: dict[str, _QueryState] = {}
        self._jobs: deque[tuple[str, str]] = deque()  # (job_id, query_id)
        self._job_seq = 0
        self._completions = 0
        self._throttled = False
        self._disabled: frozenset[str] = frozenset()
        self._minimum_hz: dict[str, float] = {}
        self._available_ns = 0  # occupancy debt, including on-demand transactions

    # -- subscriptions -----------------------------------------------------
    @property
    def known_signals(self) -> frozenset[str]:
        return frozenset(self._signal_query)

    def subscribe(self, sub_id: str, signals, purpose: Purpose = "display", rate_hz: float | None = None) -> Subscription:
        sub = Subscription(sub_id, frozenset(signals), purpose, rate_hz)
        self.replace_subscriptions({**self._subs, sub_id: sub})
        return sub

    def _validate_subscription(self, sub: Subscription) -> None:
        signals = sub.signals
        unknown = signals - self._signal_query.keys()
        if unknown:
            raise KeyError(f"unknown signals: {sorted(unknown)}")
        for sid in signals:
            if self.profile.query(self._signal_query[sid]).schedule != "periodic":
                raise ValueError(f"{sid} belongs to an on-demand query")
        if sub.purpose not in ("record", "display"):
            raise ValueError("unknown subscription purpose")
        if sub.rate_hz is not None and (not math.isfinite(sub.rate_hz) or sub.rate_hz <= 0):
            raise ValueError("subscription rate must be finite and positive")

    def preview_subscriptions(self, subscriptions: dict[str, Subscription], *,
                              minimum_hz: dict[str, float] | None = None) -> dict[str, float]:
        """Validate and allocate a proposal without changing any scheduler state."""
        minimum = self._minimum_hz if minimum_hz is None else minimum_hz
        for key, sub in subscriptions.items():
            if key != sub.id:
                raise ValueError("subscription key and id differ")
            self._validate_subscription(sub)
        for qid, hz in minimum.items():
            cap = self.profile.query(qid).rate_hz or 0.0
            if not math.isfinite(hz) or not 0 < hz <= cap:
                raise ValueError("reserved minimum must be finite, positive and within the profile cap")
        return self._allocate(subscriptions, minimum)[0]

    def replace_subscriptions(self, subscriptions: dict[str, Subscription], *,
                              minimum_hz: dict[str, float] | None = None) -> None:
        """Commit one validated allocation; query deadlines and backoff survive."""
        self.preview_subscriptions(subscriptions, minimum_hz=minimum_hz)
        self._subs = dict(subscriptions)
        if minimum_hz is not None:
            self._minimum_hz = dict(minimum_hz)
        self._replan()

    def subscribe_recording(self) -> Subscription:
        periodic = [s for s, q in self._signal_query.items() if self.profile.query(q).schedule == "periodic"]
        return self.subscribe("recording", periodic, purpose="record")

    def unsubscribe(self, sub_id: str) -> None:
        self.replace_subscriptions({k: v for k, v in self._subs.items() if k != sub_id})

    def restrict(self, disabled_query_ids) -> None:
        """Disable queries (e.g. enhanced reads for an ECU whose identity did
        not match). Subscriptions stay; the queries simply do not run."""
        self._disabled = frozenset(disabled_query_ids)
        self._replan()

    @property
    def disabled_query_ids(self) -> frozenset[str]:
        return self._disabled

    @property
    def active_query_ids(self) -> frozenset[str]:
        return frozenset(qid for qid, st in self._active.items() if st.planned_hz > 0)

    def query_for_signal(self, signal_id: str) -> str:
        return self._signal_query[signal_id]

    # -- planning ----------------------------------------------------------
    def _allocate(self, subscriptions, minimum_hz):
        demand: dict[str, float] = {}
        recorded: set[str] = set()
        for sub in subscriptions.values():
            for sid in sub.signals:
                qid = self._signal_query[sid]
                if qid in self._disabled:
                    continue
                cap = self.profile.query(qid).rate_hz or 0.0
                want = min(cap if sub.rate_hz is None else sub.rate_hz, cap)
                demand[qid] = max(demand.get(qid, 0.0), want)
                if sub.purpose == "record":
                    recorded.add(qid)

        # Required context is reserved before all optional/display demand.
        planned = {q: min(hz, minimum_hz.get(q, 0.0)) for q, hz in demand.items()}
        cost = lambda q: self._states[q].est_tx_ns / 1e9
        reserved = sum(hz * cost(q) for q, hz in planned.items())
        ceiling = max(0.0, self.ceiling)
        if reserved > ceiling:
            planned = {q: hz * ceiling / reserved for q, hz in planned.items()}
        remaining = max(0.0, ceiling - reserved)

        # Allocate the remainder: recorded before display-only, then by priority.
        def tier(qid: str) -> tuple[int, int]:
            return (0 if qid in recorded else 1, PRIORITY_RANK[self.profile.query(qid).priority])

        for t in sorted({tier(q) for q in demand}):
            members = [q for q in demand if tier(q) == t]
            need = sum((demand[q] - planned[q]) * cost(q) for q in members)
            scale = 1.0 if need <= remaining else remaining / need
            for q in members:
                planned[q] += (demand[q] - planned[q]) * scale
            remaining = max(0.0, remaining - need)
        return planned, recorded, any(planned[q] + 1e-12 < demand[q] for q in demand)

    def _replan(self) -> None:
        planned, recorded, self._throttled = self._allocate(self._subs, self._minimum_hz)

        new_active = {}
        for qid, hz in planned.items():
            st = self._states[qid]
            st.planned_hz, st.recorded = hz, qid in recorded
            new_active[qid] = st
        for qid, st in self._states.items():
            if qid not in new_active:
                st.planned_hz, st.recorded = 0.0, False
        self._active = new_active

    def est_tx_s(self) -> dict[str, float]:
        """Current transaction-time estimate per query, in seconds."""
        return {qid: st.est_tx_ns / 1e9 for qid, st in self._states.items()}

    def planned_hz(self, query_id: str) -> float:
        st = self._active.get(query_id)
        return st.planned_hz if st is not None else 0.0

    def subscriptions(self) -> dict[str, Subscription]:
        return dict(self._subs)

    @property
    def planned_occupancy(self) -> float:
        return sum(st.planned_hz * st.est_tx_ns / 1e9 for st in self._active.values())

    # -- on-demand jobs ----------------------------------------------------
    def request(self, query_ids) -> list[str]:
        ids = []
        for qid in query_ids:
            q = self.profile.query(qid)
            if q.schedule != "on_demand":
                raise ValueError(f"{qid} is periodic; subscribe to its signals instead")
            self._job_seq += 1
            job_id = f"job-{self._job_seq}"
            self._jobs.append((job_id, qid))
            ids.append(job_id)
        return ids

    # -- execution ---------------------------------------------------------
    def next(self, now_ns: int) -> Planned | None:
        """Choose the next transaction. On-demand jobs go first; then, among
        periodic queries already due, the highest priority; otherwise the one
        due soonest (the caller waits until its ``due_ns``)."""
        if self.ceiling <= 0:
            return None
        active = [st for st in self._active.values() if st.planned_hz > 0]
        required_due = [st for st in active if st.query.id in self._minimum_hz and st.due_ns <= now_ns]
        if self._jobs and not required_due:
            job_id, qid = self._jobs[0]
            return Planned(self.profile.query(qid), max(now_ns, self._available_ns), job_id)
        if not active:
            return None
        due_now = required_due or [st for st in active if st.due_ns <= now_ns]
        if due_now:
            st = min(due_now, key=lambda s: (PRIORITY_RANK[s.query.priority], s.due_ns, self._order[s.query.id]))
        else:
            st = min(active, key=lambda s: (s.due_ns, self._order[s.query.id]))
        return Planned(st.query, max(st.due_ns, self._available_ns))

    def complete(self, planned: Planned, status: ExchangeStatus, started_ns: int, completed_ns: int) -> None:
        tx = completed_ns - started_ns
        if tx < 0:
            raise ValueError("transaction completed before it started")
        # Pay for every transaction before another is sent. This bounds actual
        # acquisition occupancy even when scans preempt periodic work.
        if self.ceiling > 0:
            self._available_ns = max(self._available_ns, started_ns) + math.ceil(tx / self.ceiling)
        st = self._states[planned.query.id]
        st.total += 1
        ok = status is ExchangeStatus.OK
        st.est_tx_ns = (1 - self.alpha) * st.est_tx_ns + self.alpha * tx
        st.window.append((completed_ns, tx, max(0, started_ns - planned.due_ns), ok))
        while st.window and st.window[0][0] < completed_ns - STATS_WINDOW_NS:
            st.window.popleft()
        if planned.job_id is not None:
            if self._jobs and self._jobs[0][0] == planned.job_id:
                self._jobs.popleft()
            return
        if st.planned_hz <= 0:
            return
        period = math.ceil(1e9 / st.planned_hz)
        if status in FAILURES:
            st.failures += 1
            # The retry limit may cap extra delay, never shorten the reviewed
            # sampling period (which can itself exceed max_backoff_ns).
            backoff = max(period, min(self.max_backoff_ns, period * (2 ** min(st.failures, 16))))
            st.due_ns = completed_ns + backoff
        else:
            if ok:
                st.ok += 1
            st.failures = 0
            # Keep cadence, but never schedule into the past (no burst catch-up).
            st.due_ns = max(planned.due_ns + period, started_ns + period, completed_ns)
        self._replan_if_drifted()

    REPLAN_EVERY = 20

    def _replan_if_drifted(self) -> None:
        """Re-plan when measured transaction times push the plan over budget,
        and periodically so throttled queries recover when times improve."""
        self._completions += 1
        if self.planned_occupancy > self.ceiling * 1.05 or (
            self._throttled and self._completions % self.REPLAN_EVERY == 0
        ):
            self._replan()

    def reset(self, now_ns: int) -> None:
        """After a reconnect: everything due now, backoff cleared, jobs dropped."""
        for st in self._states.values():
            st.due_ns, st.failures = now_ns, 0
        self._jobs.clear()

    def cancel_jobs(self) -> int:
        n = len(self._jobs)
        self._jobs.clear()
        return n

    # -- reporting ---------------------------------------------------------
    def stats(self, now_ns: int) -> SchedulerStats:
        qs = []
        busy = 0
        for qid, st in self._states.items():
            win = [w for w in st.window if w[0] >= now_ns - STATS_WINDOW_NS]
            busy += sum(w[1] for w in win)
            if qid not in self._active and not win:
                continue
            span_s = min(STATS_WINDOW_NS, max(now_ns, 1)) / 1e9
            qs.append(
                QueryStats(
                    query_id=qid,
                    planned_hz=round(st.planned_hz, 4),
                    achieved_hz=round(len(win) / span_s, 4),
                    transactions=st.total,
                    failures_in_row=st.failures,
                    tx_p50_ms=_round(_pct([w[1] / 1e6 for w in win], 50)),
                    tx_p95_ms=_round(_pct([w[1] / 1e6 for w in win], 95)),
                    queue_delay_p95_ms=_round(_pct([w[2] / 1e6 for w in win], 95)),
                    in_backoff=st.failures > 0,
                )
            )
        span = min(STATS_WINDOW_NS, max(now_ns, 1))
        return SchedulerStats(
            planned_occupancy=round(self.planned_occupancy, 4),
            measured_occupancy=round(busy / span, 4),
            ceiling=self.ceiling,
            degraded=any(q.in_backoff for q in qs),
            pending_jobs=len(self._jobs),
            queries=tuple(qs),
        )


def _round(x: float | None) -> float | None:
    return None if x is None else round(x, 3)


def signal_ids_for(profile: VehicleProfile, query: QueryDefinition) -> list[str]:
    """Concrete signal ids a query produces (block arrays expand per block)."""
    from toyotascan.contracts import BlockArrayDecoder

    out = []
    for s in query.signals:
        if isinstance(s.decoder, BlockArrayDecoder):
            n = profile.topology.battery.block_count if profile.topology.battery else 0
            out += [s.decoder.signal_id_template.format(n=i) for i in range(1, n + 1)]
        else:
            out.append(s.id)
    return out
