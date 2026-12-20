"""Event capture controls: recorded prehistory, missing time and bounded memory."""
from __future__ import annotations

import hashlib

import pytest

from toyotascan.contracts import BatterySweep, Measurement, SessionEvent
from toyotascan.recording.session_file import read_session
from toyotascan.session.events import BatterySpreadTrigger, CaptureConfig, EventCapture, digest

from .test_evidence import full_trip


def config(**changes):
    values = dict(plan_id="test-capture", plan_version="1", plan_sha256="0" * 64,
                  pre_s=30, post_s=30, required_signals=("hv_battery.current",),
                  trigger=BatterySpreadTrigger())
    values.update(changes)
    return CaptureConfig(**values)


def time_of(record):
    if isinstance(record, SessionEvent):
        return record.monotonic_ns
    if isinstance(record, (Measurement, BatterySweep)):
        return record.timestamps.response_completed_monotonic_ns
    return None


def feed(path, marks=(), **limits):
    rec = read_session(path)
    capture = EventCapture(rec.header.session_id, synthetic=True, **limits)
    capture.configure(config(), 0)
    remaining = list(marks)
    done = []
    for r in rec.records:
        now = time_of(r)
        if now is None:
            continue
        while remaining and now >= remaining[0] * 1e9:
            t = remaining.pop(0)
            capture.mark(int(t * 1e9), f"Manual event at {t}s")
        done.extend(capture.observe(r))
    return capture, done


def test_manual_and_automatic_windows_preserve_pre_post_extrema(full_trip):
    path, _ = full_trip
    before = hashlib.sha256(path.read_bytes()).hexdigest()
    capture, done = feed(path, marks=(35, 145, 295))
    manual = [e for e in done if e.trigger_kind == "manual"]
    assert len(manual) == 3
    first = manual[0]
    assert (first.start_ns, first.end_ns) == (5_000_000_000, 65_000_000_000)
    assert first.status == "complete" and first.signals[0].coverage == pytest.approx(1)
    gap = manual[1]
    assert gap.connection_epoch == 1 and gap.end_ns < 155e9
    assert "post_window_unavailable" in gap.issues and gap.signals[0].coverage < 1
    assert "post_window_unavailable" in manual[2].issues
    automatic = [e for e in done if e.trigger_kind == "automatic"]
    assert len(automatic) == 1  # sustained deviation does not generate a storm
    event = automatic[0]
    assert 240e9 < event.trigger_ns < 245e9 and event.connection_epoch == 2
    assert event.spread_min_v < .05 and event.spread_max_v > .35
    assert not event.health_claim_allowed and event.exchange_seqs
    assert not capture.pending and hashlib.sha256(path.read_bytes()).hexdigest() == before


def test_event_results_repeat_with_fixed_source_and_mark_schedule(full_trip):
    path, _ = full_trip
    _, a = feed(path, marks=(35, 145))
    _, b = feed(path, marks=(35, 145))
    assert [digest(e) for e in a] == [digest(e) for e in b]


def test_ring_limits_are_explicit_and_cannot_make_missing_time_complete(full_trip):
    path, _ = full_trip
    capture, done = feed(path, marks=(35,), max_records=20, max_bytes=30000)
    first = next(e for e in done if e.trigger_kind == "manual")
    assert first.status == "partial" and "buffer_limit" in first.issues
    assert first.signals[0].coverage < .1
    assert len(capture.buffer) <= 20 and capture.buffer_bytes <= 30000


def test_manual_preconditions_pending_limit_and_empty_prehistory():
    capture = EventCapture("s", synthetic=True, max_pending=1)
    with pytest.raises(ValueError, match="active capture plan"):
        capture.mark(0, "before capture")
    capture.configure(config(trigger=None), 0)
    capture.observe(SessionEvent(kind="connected", epoch=1, monotonic_ns=0, wall_utc="2026-01-01T00:00:00Z"))
    capture.mark(5_000_000_000, "Early mark")
    with pytest.raises(ValueError, match="pending event limit"):
        capture.mark(6_000_000_000, "Too many")
    event = capture.finish(7_000_000_000, "session_stopped")[0]
    assert event.requested_start_ns < 0 and event.start_ns == 0
    assert {"pre_window_unavailable", "post_window_unavailable"} <= set(event.issues)
    assert "buffer_limit" not in event.issues  # negative prehistory is not an eviction
    assert event.signals[0].coverage == 0 and event.signals[0].maximum is None


def test_subnanosecond_window_is_rejected_before_acquisition():
    with pytest.raises(ValueError):
        config(pre_s=0, post_s=1e-12)


def test_plan_change_closes_pending_window_with_original_identity():
    capture = EventCapture("s", synthetic=True)
    capture.configure(config(trigger=None), 0)
    capture.observe(SessionEvent(kind="connected", epoch=1, monotonic_ns=0, wall_utc="2026-01-01T00:00:00Z"))
    capture.mark(40_000_000_000, "Before replacement")
    done = capture.configure(config(plan_id="replacement", trigger=None), 45_000_000_000)
    assert done[0].config.plan_id == "test-capture" and "plan_changed" in done[0].issues
    assert not capture.pending and capture.activation_ns == 45e9


def test_auto_trigger_needs_complete_coherent_synthetic_sweeps(full_trip):
    path, _ = full_trip
    rec = read_session(path)
    for synthetic in (True, False):
        capture = EventCapture(rec.header.session_id, synthetic=synthetic)
        capture.configure(config(), 0)
        done = []
        for r in rec.records:
            if isinstance(r, BatterySweep) and synthetic:
                r = r.model_copy(update={"complete": False})
            if time_of(r) is not None:
                done.extend(capture.observe(r))
        assert not done and not capture.pending
