"""Session summaries and condition-filtered comparison (B16)."""

from __future__ import annotations

import bisect
import math
from dataclasses import asdict, dataclass, field

from toyotascan.contracts import (
    BatterySweep,
    DtcReport,
    Finding,
    IdentityReport,
    Measurement,
    MonitorStatusReport,
    Quality,
    SessionEvent,
)
from toyotascan.recording.session_file import SessionRecording


@dataclass
class SignalSummary:
    signal_id: str
    unit: str
    evidence: str
    valid: int = 0
    not_valid: int = 0
    min: float | None = None
    max: float | None = None
    mean: float | None = None
    first_t_s: float | None = None
    last_t_s: float | None = None
    achieved_hz: float | None = None
    gaps: int = 0
    longest_gap_s: float = 0.0


@dataclass
class SessionSummaryReport:
    session_id: str
    source_mode: str
    scenario: str | None
    profile_id: str
    profile_hash: str
    decoder_version: str
    integrity: str
    contains_vin: bool
    redacted: bool
    duration_s: float
    epochs: list[int]
    events: dict[str, int]
    signals: list[SignalSummary]
    sweeps: dict[str, int]
    dtc: list[dict]
    readiness: list[dict]
    identity: list[dict]
    findings: list[dict]
    systems: list[dict] = field(default_factory=list)
    condition: str | None = None

    def to_dict(self) -> dict:
        return asdict(self)


# User areas from docs/03 and the signal systems that can feed them.
AREAS = (
    ("Engine health", ("engine",)),
    ("Hybrid battery", ("hv_battery",)),
    ("Vehicle motion", ("vehicle",)),
    ("Electrical (12 V)", ()),
    ("Hybrid system", ()),
    ("Brakes and stability", ()),
    ("Climate and cooling", ()),
    ("Body and safety", ()),
)


def _system_of(signal_id: str) -> str:
    return signal_id.split(".", 1)[0]


Condition = tuple[str, float]  # (kind, value): ("abs_current_below", 10.0)


def _condition_mask(recording: SessionRecording, condition: Condition | None):
    if condition is None:
        return None
    kind, limit = condition
    if kind != "abs_current_below":
        raise ValueError(f"unknown condition {kind}")
    from toyotascan.evidence.timeline import held, split_segments

    by_epoch = {}
    for seg in split_segments(recording.header.session_id, recording.records):
        pieces = held(seg.samples.get("hv_battery.current", []), seg)
        by_epoch[(seg.session_id, seg.epoch)] = ([p.t0 for p in pieces], pieces)

    def ok(m: Measurement) -> bool:
        times, pieces = by_epoch.get((m.provenance.session_id, m.provenance.epoch), ([], []))
        t = m.timestamps.response_completed_monotonic_ns
        i = bisect.bisect_right(times, t) - 1
        return i >= 0 and t < pieces[i].t1 and abs(pieces[i].value) < limit

    return ok


def summarize(recording: SessionRecording, signals: list[str] | None = None,
              condition: Condition | None = None) -> SessionSummaryReport:
    h = recording.header
    mask = _condition_mask(recording, condition)
    by_signal: dict[str, list[Measurement]] = {}
    for m in recording.of_type(Measurement):
        if signals and m.signal_id not in signals:
            continue
        by_signal.setdefault(m.signal_id, []).append(m)
    out_signals = []
    t_end = 0
    for sid in sorted(by_signal):
        ms = by_signal[sid]
        s = SignalSummary(sid, ms[0].unit, ms[0].evidence.value)
        vals, times = [], []
        deadline = (ms[0].freshness_deadline_ms or 5000) / 1e3
        prev_t, prev_epoch = None, None
        for m in ms:
            t = m.timestamps.response_completed_monotonic_ns
            t_end = max(t_end, t)
            if m.quality is not Quality.VALID or m.value is None:
                s.not_valid += 1
                continue
            if prev_t is not None:
                gap = (t - prev_t) / 1e9
                if gap > deadline or m.provenance.epoch != prev_epoch:
                    s.gaps += 1
                    s.longest_gap_s = max(s.longest_gap_s, round(gap, 3))
            prev_t, prev_epoch = t, m.provenance.epoch
            if mask is not None and not mask(m):
                continue
            vals.append(m.value)
            times.append(t)
        s.valid = len(vals)
        if vals:
            s.min, s.max = min(vals), max(vals)
            s.mean = round(math.fsum(vals) / len(vals), 4)
            s.first_t_s, s.last_t_s = times[0] / 1e9, times[-1] / 1e9
            span = (times[-1] - times[0]) / 1e9
            s.achieved_hz = round((len(vals) - 1) / span, 3) if span > 0 and mask is None else None
        out_signals.append(s)

    events: dict[str, int] = {}
    epochs = set()
    for e in recording.of_type(SessionEvent):
        events[e.kind] = events.get(e.kind, 0) + 1
        if e.kind in ("connected", "vehicle_responsive"):
            epochs.add(e.epoch)
        t_end = max(t_end, e.monotonic_ns)
    sweeps = recording.of_type(BatterySweep)
    reasons: dict[str, int] = {}
    for sw in sweeps:
        for r in sw.quality_reasons:
            k = r.split(":")[0]
            reasons[k] = reasons.get(k, 0) + 1

    dtc = [{"ecu": d.ecu_id, "service": d.service, "codes": list(d.codes), "quality": d.quality.value,
            "reasons": list(d.quality_reasons), "t_s": d.timestamps.response_completed_monotonic_ns / 1e9}
           for d in recording.of_type(DtcReport)]
    readiness = [{"ecu": r.ecu_id, "mil_on": r.mil_on, "dtc_count": r.dtc_count, "quality": r.quality.value,
                  "monitors": [m.model_dump() for m in r.monitors]} for r in recording.of_type(MonitorStatusReport)]
    identity = [{"ecu": r.ecu_id, "kind": r.kind, "values": list(r.values), "quality": r.quality.value}
                for r in recording.of_type(IdentityReport)]
    findings = [f.model_dump(mode="json") for f in recording.of_type(Finding) if f.state in ("raised", "cleared", "unknown")]

    present = {_system_of(s.signal_id) for s in out_signals if s.valid}
    systems = []
    for area, sysnames in AREAS:
        if not sysnames:
            systems.append({"area": area, "status": "not scanned", "reason": "no reviewed queries in this profile"})
        elif present & set(sysnames):
            systems.append({"area": area, "status": "data", "reason": None})
        else:
            systems.append({"area": area, "status": "no valid data", "reason": "queries ran but returned no valid values"})

    return SessionSummaryReport(
        session_id=h.session_id, source_mode=h.source_mode.value,
        scenario=h.simulator.scenario if h.simulator else None, profile_id=h.profile_id, profile_hash=h.profile_hash,
        decoder_version=h.decoder_version, integrity=recording.integrity, contains_vin=recording.contains_vin,
        redacted=h.privacy.redacted, duration_s=round(t_end / 1e9, 3), epochs=sorted(epochs), events=events,
        signals=out_signals,
        sweeps={"total": len(sweeps), "complete": sum(s.complete for s in sweeps), **{f"reason:{k}": v for k, v in reasons.items()}},
        dtc=dtc, readiness=readiness, identity=identity, findings=findings, systems=systems,
        condition=f"{condition[0]} {condition[1]}" if condition else None,
    )


def compare(a: SessionRecording, b: SessionRecording, signals: list[str] | None = None,
            condition: Condition | None = None) -> dict:
    sa, sb = summarize(a, signals, condition), summarize(b, signals, condition)
    ib = {s.signal_id: s for s in sb.signals}
    rows = []
    for s in sa.signals:
        o = ib.get(s.signal_id)
        rows.append({
            "signal_id": s.signal_id, "unit": s.unit,
            "a": {"mean": s.mean, "min": s.min, "max": s.max, "valid": s.valid},
            "b": {"mean": o.mean, "min": o.min, "max": o.max, "valid": o.valid} if o else None,
            "delta_mean": round(o.mean - s.mean, 4) if o and o.mean is not None and s.mean is not None else None,
        })
    return {"a": sa.session_id, "b": sb.session_id, "a_mode": sa.source_mode, "b_mode": sb.source_mode,
            "condition": sa.condition, "rows": rows,
            "note": "Differences are descriptive; compare under similar conditions before drawing conclusions."}
