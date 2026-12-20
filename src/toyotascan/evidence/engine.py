"""Read-only, duration-weighted AR08 measurements on a single recorded epoch."""
from pathlib import Path

from toyotascan.contracts import Measurement, Quality, SessionEvent, SourceMode

from . import timeline as tl
from .engine_records import CoolantChange, DISPLAY_LIMIT, EngineInvestigation, EngineScope
from .trip import configuration_of, read_evidence
from .workspace_records import WorkspaceInterval

RPM = "engine.speed_rpm"
COOLANT = "engine.coolant_temperature"
READY = "hybrid.ready"
UNITS = {RPM: "rpm", COOLANT: "degC", READY: "flag"}


def _segment(rec, scope):
    h = rec.header
    if h.session_id != scope.session_id or h.source_mode != SourceMode.SIMULATION or not h.vehicle.synthetic:
        raise ValueError("engine analysis requires the selected synthetic recording")
    closures = {}
    openings = {}
    for record in rec.records:
        if isinstance(record, SessionEvent) and record.kind in tl.BREAK_EVENTS:
            closures[record.epoch] = min(closures.get(record.epoch, record.monotonic_ns), record.monotonic_ns)
        if isinstance(record, SessionEvent) and record.kind in {"connected", "vehicle_responsive"}:
            if record.epoch in openings:
                raise ValueError("duplicate engine epoch opening")
            openings[record.epoch] = record.monotonic_ns
        pr = getattr(record, "provenance", None)
        if pr and ((pr.session_id, pr.profile_id, pr.profile_hash, pr.decoder_version) !=
                   (h.session_id, h.profile_id, h.profile_hash, h.decoder_version)
                   or pr.origin_mode != h.source_mode or pr.source_mode != h.source_mode):
            raise ValueError("record provenance differs from engine source")
        if not isinstance(record, Measurement) or record.signal_id not in UNITS:
            continue
        if record.unit != UNITS[record.signal_id]:
            raise ValueError(f"unsupported unit for {record.signal_id}")
        if record.quality == Quality.VALID:
            value = record.value
            if ((record.signal_id == RPM and not 0 <= value <= 8000)
                    or (record.signal_id == COOLANT and not -40 <= value <= 215)
                    or (record.signal_id == READY and value not in (0, 1))):
                raise ValueError(f"invalid value for {record.signal_id}")
    segments = tl.split_segments(h.session_id, rec.records)
    for previous, current in zip(segments, segments[1:]):
        if previous.end_ns > current.start_ns:
            raise ValueError("connection epochs overlap or run backwards")
    seg = next((s for s in segments if s.epoch == scope.connection_epoch), None)
    if seg is None or not seg.start_ns <= scope.start_ns < scope.end_ns <= seg.end_ns:
        raise ValueError("select an interval inside a single recorded connection epoch")
    if openings.get(seg.epoch, seg.start_ns) != seg.start_ns:
        raise ValueError("engine measurement predates connection")
    if closures.get(seg.epoch, seg.end_ns) < seg.end_ns:
        raise ValueError("connection epoch already closed")
    for signal in UNITS:
        prior = None
        for m in seg.samples.get(signal, ()):
            if m.timestamps.request_started_monotonic_ns < seg.start_ns or prior == tl.t_of(m):
                raise ValueError("ambiguous engine timestamp or request across epochs")
            prior = tl.t_of(m)
    return seg


def _duration(pieces):
    return sum(p.t1 - p.t0 for p in pieces)


def _mean(pieces):
    stats = tl.Stats()
    stats.add(pieces)
    return stats.mean


def _change(joint, observed):
    """Rank uninterrupted runs by duration, keeping actual in-run observations."""
    first = last = best = None
    run_start = previous_end = None
    longest = 0
    for p in joint:
        if previous_end != p.t0:
            run_start = p.t0
            first = last = None
        previous_end = p.t1
        if p.t0 in observed:
            if first is None:
                first = p
            else:
                last = p
        if last is not None and p.t1 - run_start > longest:
            longest = p.t1 - run_start
            best = (first, last)
    if best is None:
        return None
    first, last = best
    return CoolantChange(first_ns=first.t0, first_c=first.value, last_ns=last.t0, last_c=last.value)


def _trace(pieces):
    return tuple(WorkspaceInterval(start_ns=p.t0, end_ns=p.t1, value=p.value) for p in pieces[:DISPLAY_LIMIT])


def investigate_engine(path: Path, scope: EngineScope, expected_sha256: str) -> EngineInvestigation:
    rec, sha = read_evidence(path, expected_sha256)
    if sha != expected_sha256:
        raise ValueError("expected raw recording hash required")
    if rec.integrity != "verified" or not rec.footer or not rec.footer.ended_cleanly:
        raise ValueError("engine analysis requires a verified, finished recording")
    seg = _segment(rec, scope)
    window = [(scope.start_ns, scope.end_ns)]

    def trace(signal):
        return tl.restrict(tl.held(seg.samples.get(signal, []), seg), window)

    rpm, coolant, ready = trace(RPM), trace(COOLANT), trace(READY)
    qualified = tl.intersect(rpm, [p for p in ready if p.value == 1], lambda speed, _: speed)
    rotating = [p for p in qualified if p.value >= 100]
    joint = tl.intersect(coolant, rotating, lambda temp, _: temp)
    stopped_ns = _duration(qualified) - _duration(rotating)
    off_ns = _duration(p for p in ready if p.value == 0)
    unknown_ns = scope.end_ns - scope.start_ns - _duration(qualified) - off_ns
    observed = {tl.t_of(m) for m in seg.samples.get(COOLANT, []) if m.quality == Quality.VALID}
    return EngineInvestigation(
        method="engine-operation-1", scope=scope, configuration=configuration_of(rec), raw_sha256=sha,
        rotating_ready_ns=_duration(rotating), stopped_ready_ns=stopped_ns, not_ready_ns=off_ns,
        unknown_ns=unknown_ns, mean_rotating_rpm=_mean(rotating), coolant_rotating_ns=_duration(joint),
        mean_rotating_c=_mean(joint), coolant_change=_change(joint, observed),
        coolant=_trace(coolant), rpm=_trace(rpm), display_truncated=max(len(coolant), len(rpm)) > DISPLAY_LIMIT,
        calculated_load="unavailable", combustion="unsupported", health_claim_allowed=False,
    )
