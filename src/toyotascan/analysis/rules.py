"""B14: contextual health rules.

Rules are reviewed data (``profiles/rules/*.rules.json``), not hard-coded
numbers. Each records its scope, basis, signals, threshold, hysteresis,
persistence and required data quality. The engine turns normalized records
into :class:`Finding` records.

Gate: a finding's ``assessment`` equals the rule's ``proposed`` state only
when the rule basis is not illustrative **and** every input is
cross-validated vehicle data. Otherwise the assessment stays ``unknown``
and ``gate_reason`` says why; the UI may show the proposed state only with
that label. Stale, missing or incomplete inputs always yield ``unknown``.
"""

from __future__ import annotations

import hashlib
import json
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from toyotascan.contracts import (
    BatterySweep,
    DtcReport,
    Evidence,
    Finding,
    HealthAssessment,
    Measurement,
    MonitorStatusReport,
    Quality,
    SessionEvent,
    SourceMode,
)

RuleKind = Literal[
    "threshold", "context_state", "sweep_spread", "channel_spread", "step_change",
    "current_soc_consistency", "dtc_present", "mil_on",
]


class RuleDef(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str = Field(pattern=r"^[a-z][a-z0-9_.]*$")
    version: str
    title: str
    kind: RuleKind
    basis: Literal["illustrative", "oem", "observed", "user", "vehicle_reported"]
    source: str = Field(description="Where the threshold comes from")
    scope_profiles: tuple[str, ...] = ("*",)
    signals: tuple[str, ...] = ()
    unit: str | None = None
    severity: Literal["warming", "advisory", "critical"]
    raise_above: float | None = None
    raise_below: float | None = None
    clear_above: float | None = None
    clear_below: float | None = None
    persistence_s: float = Field(default=0.0, ge=0)
    hold_s: float = Field(default=30.0, ge=0, description="step_change: how long a step stays raised")
    max_gap_s: float = Field(default=5.0, gt=0, description="step_change: samples further apart are not compared")
    window_s: float = Field(default=60.0, gt=0)
    min_soc_delta: float = 1.0
    min_ah: float = 0.05
    explanation: str

    @model_validator(mode="after")
    def _shape(self) -> RuleDef:
        if self.kind in ("threshold", "sweep_spread", "channel_spread", "step_change"):
            if self.raise_above is None:
                raise ValueError(f"{self.id}: {self.kind} needs raise_above")
            if self.kind != "step_change" and (self.clear_below is None or self.clear_below > self.raise_above):
                raise ValueError(f"{self.id}: clear_below must be set and not above raise_above (hysteresis)")
        if self.kind == "context_state":
            if self.raise_below is None or self.clear_above is None or self.clear_above < self.raise_below:
                raise ValueError(f"{self.id}: context_state needs raise_below <= clear_above")
        if self.kind in ("threshold", "context_state", "step_change", "channel_spread") and not self.signals:
            raise ValueError(f"{self.id}: needs signals")
        if self.kind == "current_soc_consistency" and len(self.signals) != 2:
            raise ValueError(f"{self.id}: needs [current, soc] signals")
        return self


class RuleSet(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    rule_set_id: str
    version: str
    description: str
    rules: tuple[RuleDef, ...]

    @property
    def hash(self) -> str:
        canon = json.dumps(self.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))
        return "sha256:" + hashlib.sha256(canon.encode()).hexdigest()


def load_rules(path: str | Path) -> RuleSet:
    return RuleSet.model_validate_json(Path(path).read_text(encoding="utf-8"))


from toyotascan.resources import DEMONSTRATION_RULES as DEFAULT_RULES  # noqa: E402

_SEVERITY = {"warming": HealthAssessment.WARMING, "advisory": HealthAssessment.ADVISORY,
             "critical": HealthAssessment.CRITICAL}


@dataclass
class _Latest:
    value: float | None
    t_ns: int
    quality: Quality
    evidence: Evidence
    origin: SourceMode


@dataclass
class _State:
    active: bool = False
    pending_since: int | None = None
    since_ns: int = 0
    last_emit_ns: int = 0
    unknown: bool = False
    extra: dict = field(default_factory=dict)


class RuleEngine:
    UPDATE_EVERY_NS = 10_000_000_000

    def __init__(self, rules: RuleSet, profile_id: str):
        self.rules = tuple(r for r in rules.rules if "*" in r.scope_profiles or profile_id in r.scope_profiles)
        self.rule_set = rules
        self._latest: dict[str, _Latest] = {}
        self._state = {r.id: _State() for r in self.rules}
        self._sweeps: dict[str, dict[str, float]] = {}
        self._complete_sweeps: dict[str, BatterySweep] = {}
        self._series: dict[str, deque] = {}
        self.epoch = 0

    # -- gate ------------------------------------------------------------------
    def _gate(self, rule: RuleDef, inputs: list[_Latest] | None, origin: SourceMode | None = None):
        proposed = _SEVERITY[rule.severity]
        reasons = []
        if rule.basis == "illustrative":
            reasons.append("illustrative threshold, not a validated vehicle limit")
        origins = {i.origin for i in inputs or []} | ({origin} if origin else set())
        if SourceMode.SIMULATION in origins:
            reasons.append("synthetic simulator data")
        if inputs and any(i.evidence is not Evidence.CROSS_VALIDATED for i in inputs):
            weakest = sorted({i.evidence.value for i in inputs if i.evidence is not Evidence.CROSS_VALIDATED})
            if "synthetic" not in weakest or len(weakest) > 1:
                reasons.append(f"input evidence {', '.join(weakest)}")
        if reasons:
            return proposed, HealthAssessment.UNKNOWN, "; ".join(reasons)
        return proposed, proposed, None

    def _finding(self, rule: RuleDef, state: str, t_ns: int, *, value=None, threshold=None, context=None,
                 inputs=None, origin=None, explanation=None, proposed=None) -> Finding:
        st = self._state[rule.id]
        if state == "unknown":
            prop, assess, gate = HealthAssessment.UNKNOWN, HealthAssessment.UNKNOWN, None
        elif state == "cleared":
            prop, assess, gate = HealthAssessment.UNKNOWN, HealthAssessment.UNKNOWN, None
        else:
            prop, assess, gate = self._gate(rule, inputs, origin)
        ctx = dict(context or {})
        if explanation is None:
            fmt = {**ctx, "value": value, "threshold": threshold, "duration": (t_ns - st.since_ns) / 1e9}
            try:
                explanation = rule.explanation.format(**fmt)
            except (KeyError, ValueError, TypeError):
                explanation = rule.explanation
        return Finding(
            rule_id=rule.id, rule_version=rule.version, title=rule.title, state=state, proposed=prop,
            assessment=assess, basis=rule.basis, gate_reason=gate, signals=rule.signals or (), value=value,
            unit=rule.unit, threshold=threshold, explanation=explanation, context=ctx,
            since_ns=min(st.since_ns, t_ns), t_ns=t_ns, epoch=self.epoch,
        )

    # -- core state machine ------------------------------------------------------
    def _evaluate(self, rule: RuleDef, t_ns: int, met: bool | None, *, value=None, threshold=None,
                  clear: bool | None = None, context=None, inputs=None, origin=None) -> list[Finding]:
        """``met``: raise condition; ``clear``: clear condition while active
        (defaults to ``not met``); ``None`` means inputs unavailable."""
        st = self._state[rule.id]
        out: list[Finding] = []
        if met is None:
            st.pending_since = None
            if st.active or not st.unknown:
                if st.active:
                    out.append(self._finding(rule, "unknown", t_ns, explanation=(
                        f"{rule.title}: no current conclusion; input stale, missing or incomplete")))
                st.active, st.unknown = False, True
            return out
        st.unknown = False
        if not st.active:
            if met:
                if st.pending_since is None:
                    st.pending_since = t_ns
                if (t_ns - st.pending_since) / 1e9 >= rule.persistence_s:
                    st.active, st.since_ns, st.last_emit_ns = True, st.pending_since, t_ns
                    out.append(self._finding(rule, "raised", t_ns, value=value, threshold=threshold, context=context,
                                             inputs=inputs, origin=origin))
            else:
                st.pending_since = None
        else:
            should_clear = (not met) if clear is None else clear
            if should_clear:
                st.active, st.pending_since = False, None
                out.append(self._finding(rule, "cleared", t_ns, value=value, threshold=threshold, context=context,
                                         explanation=f"{rule.title}: back within the clear condition"))
            elif t_ns - st.last_emit_ns >= self.UPDATE_EVERY_NS:
                st.last_emit_ns = t_ns
                out.append(self._finding(rule, "updated", t_ns, value=value, threshold=threshold, context=context,
                                         inputs=inputs, origin=origin))
        return out

    # -- inputs --------------------------------------------------------------------
    def _valid(self, sid: str) -> _Latest | None:
        x = self._latest.get(sid)
        return x if x is not None and x.quality is Quality.VALID and x.value is not None else None

    def _ctx(self) -> dict:
        out = {}
        for key, sid in (("current", "hv_battery.current"), ("soc", "hv_battery.soc"),
                         ("coolant", "engine.coolant_temperature"), ("rpm", "engine.speed_rpm")):
            v = self._valid(sid)
            out[key] = round(v.value, 3) if v else None
        return out

    def observe(self, rec) -> list[Finding]:
        out: list[Finding] = []
        if isinstance(rec, SessionEvent):
            if rec.kind in ("connected", "vehicle_responsive"):
                self.epoch = rec.epoch
            if rec.kind in ("signal_stale", "epoch_closed"):
                sids = {rec.signal_id} if rec.kind == "signal_stale" else set(self._latest)
                for sid in sids:
                    if sid in self._latest:
                        self._latest[sid].quality = Quality.STALE
                for rule in self.rules:
                    if rec.kind == "epoch_closed" or (rec.signal_id in rule.signals) or (
                            rule.kind == "sweep_spread" and rec.signal_id and "block_voltage" in rec.signal_id):
                        out += self._evaluate(rule, rec.monotonic_ns, None)
            return out

        if isinstance(rec, Measurement):
            t = rec.timestamps.response_completed_monotonic_ns
            prev = self._latest.get(rec.signal_id)
            self._latest[rec.signal_id] = _Latest(rec.value, t, rec.quality, rec.evidence, rec.provenance.origin_mode)
            if rec.sweep_id and rec.quality is Quality.VALID:
                self._sweeps.setdefault(rec.sweep_id, {})[rec.signal_id] = rec.value
            for rule in self.rules:
                if rule.kind == "sweep_spread" and rec.sweep_id:
                    out += self._sweep_rule(rule, rec, t)
                elif rec.signal_id in rule.signals:
                    out += self._signal_rule(rule, rec, t, prev)
            return out

        if isinstance(rec, BatterySweep):
            self._complete_sweeps[rec.sweep_id] = rec
            if not rec.complete:
                for rule in self.rules:
                    if rule.kind == "sweep_spread":
                        out += self._evaluate(rule, rec.timestamps.response_completed_monotonic_ns, None)
            while len(self._sweeps) > 4:
                self._sweeps.pop(next(iter(self._sweeps)))
            while len(self._complete_sweeps) > 4:
                self._complete_sweeps.pop(next(iter(self._complete_sweeps)))
            return out

        if isinstance(rec, (DtcReport, MonitorStatusReport)):
            t = rec.timestamps.response_completed_monotonic_ns
            for rule in self.rules:
                if rule.kind == "dtc_present" and isinstance(rec, DtcReport) and rec.service in ("stored", "permanent"):
                    key = f"{rec.ecu_id}:{rec.service}"
                    st = self._state[rule.id]
                    seen = st.extra.setdefault("codes", {})
                    if rec.quality is not Quality.VALID:
                        continue  # no answer is not "no codes"; keep the last known state
                    seen[key] = rec.codes
                    codes = sorted({c for v in seen.values() for c in v})
                    out += self._evaluate(rule, t, bool(codes), value=float(len(codes)), origin=rec.provenance.origin_mode,
                                          context={"codes": ", ".join(codes) or None, "ecu": rec.ecu_id})
                if rule.kind == "mil_on" and isinstance(rec, MonitorStatusReport):
                    met = None if rec.quality is not Quality.VALID else bool(rec.mil_on)
                    out += self._evaluate(rule, t, met, value=float(rec.dtc_count or 0),
                                          origin=rec.provenance.origin_mode, context={"ecu": rec.ecu_id})
        return out

    def _signal_rule(self, rule: RuleDef, rec: Measurement, t: int, prev: _Latest | None) -> list[Finding]:
        cur = self._valid(rec.signal_id)
        if rule.kind == "threshold":
            if cur is None:
                return self._evaluate(rule, t, None)
            return self._evaluate(rule, t, cur.value > rule.raise_above, clear=cur.value < rule.clear_below,
                                  value=cur.value, threshold=rule.raise_above, context=self._ctx(), inputs=[cur])
        if rule.kind == "context_state":
            if cur is None:
                return self._evaluate(rule, t, None)
            return self._evaluate(rule, t, cur.value < rule.raise_below, clear=cur.value >= rule.clear_above,
                                  value=cur.value, threshold=rule.raise_below, context=self._ctx(), inputs=[cur])
        if rule.kind == "channel_spread":
            vals = [self._valid(s) for s in rule.signals]
            if any(v is None for v in vals):
                return self._evaluate(rule, t, None)
            spread = max(v.value for v in vals) - min(v.value for v in vals)
            hi = max(zip(vals, rule.signals), key=lambda p: p[0].value)[1]
            return self._evaluate(rule, t, spread > rule.raise_above, clear=spread < rule.clear_below,
                                  value=round(spread, 3), threshold=rule.raise_above,
                                  context={**self._ctx(), "highest": hi.rsplit(".", 1)[-1]}, inputs=vals)
        if rule.kind == "step_change":
            st = self._state[rule.id]
            if cur is None:
                return []  # missing samples are handled by freshness, not as steps
            if prev is not None and prev.quality is Quality.VALID and prev.value is not None \
                    and (t - prev.t_ns) / 1e9 <= rule.max_gap_s:
                step = cur.value - prev.value
                if abs(step) > rule.raise_above:
                    st.extra["last_step_ns"] = t
                    st.extra["step"] = (rec.signal_id, step)
            last = st.extra.get("last_step_ns")
            met = last is not None and (t - last) / 1e9 <= rule.hold_s
            sid, step = st.extra.get("step", (rec.signal_id, 0.0))
            return self._evaluate(rule, t, met, value=round(step, 2), threshold=rule.raise_above,
                                  context={"channel": sid.rsplit(".", 1)[-1]}, inputs=[cur])
        if rule.kind == "current_soc_consistency":
            current_id, soc_id = rule.signals
            ser = self._series.setdefault(rec.signal_id, deque())
            if cur is not None:
                ser.append((t, cur.value))
            horizon = t - int(rule.window_s * 1e9)
            for s in (self._series.get(current_id), self._series.get(soc_id)):
                while s and s[0][0] < horizon:
                    s.popleft()
            if rec.signal_id != soc_id:
                return []
            cs, ss = self._series.get(current_id), self._series.get(soc_id)
            if not cs or not ss or len(ss) < 2 or (ss[-1][0] - ss[0][0]) < 0.8 * rule.window_s * 1e9:
                return []
            pts = list(cs)
            ah = sum(pts[k][1] * (pts[k + 1][0] - pts[k][0]) / 1e9 for k in range(len(pts) - 1)) / 3600
            dsoc = ss[-1][1] - ss[0][1]
            meaningful = abs(dsoc) >= rule.min_soc_delta and abs(ah) >= rule.min_ah
            inconsistent = meaningful and (dsoc > 0) == (ah > 0)
            inputs = [x for x in (self._valid(current_id), self._valid(soc_id)) if x]
            return self._evaluate(rule, t, inconsistent, clear=meaningful and not inconsistent,
                                  value=round(dsoc, 2), context={"soc_delta": round(dsoc, 2), "ah": round(ah, 3),
                                                                 "window_s": rule.window_s}, inputs=inputs)
        return []

    def _sweep_rule(self, rule: RuleDef, rec: Measurement, t: int) -> list[Finding]:
        sweep = self._complete_sweeps.get(rec.sweep_id)
        blocks = self._sweeps.get(rec.sweep_id, {})
        if sweep is None or not sweep.complete or len(blocks) != sweep.expected_blocks:
            return []
        lowest = min(blocks, key=blocks.get)
        spread = max(blocks.values()) - blocks[lowest]
        inputs = [self._latest[s] for s in blocks]
        self._sweeps.pop(rec.sweep_id, None)
        return self._evaluate(rule, t, spread > rule.raise_above, clear=spread < rule.clear_below,
                              value=round(spread, 3), threshold=rule.raise_above,
                              context={**self._ctx(), "lowest": lowest.rsplit(".", 1)[-1]}, inputs=inputs)
