"""Randomized controls for existing time-aware evidence primitives, all synthetic.

The oracle uses integer millisecond cells rather than the implementation's interval
algorithm. Densifying a constant plateau must not change its duration or integral.
"""

from __future__ import annotations

from hypothesis import given, settings, strategies as st
import pytest
from pydantic import ValidationError

from toyotascan.contracts import Measurement, Quality, SessionEvent
from toyotascan.contracts.measurement import Provenance, Timestamps
from toyotascan.evidence import timeline as tl
from toyotascan.evidence.records import ContextInterval

MS = 1_000_000
CONTROL = settings(max_examples=75, deadline=None)


def sample(t_ms, value, *, deadline=1000, epoch=1, session="synthetic", quality=Quality.VALID):
    # Low-level timeline fixtures deliberately include non-finite/invalid values;
    # no recording or real-vehicle provenance is produced by these controls.
    return Measurement.model_construct(
        signal_id="synthetic.control", value=value, quality=quality, freshness_deadline_ms=deadline,
        timestamps=Timestamps.model_construct(response_completed_monotonic_ns=t_ms * MS),
        provenance=Provenance.model_construct(session_id=session, epoch=epoch), sweep_id=None,
    )


def stats(samples, duration_ms):
    result = tl.Stats()
    result.add(tl.held(samples, tl.SegmentData("synthetic", 1, 0, duration_ms * MS)))
    return result


@CONTROL
@given(a_ms=st.integers(1, 1000), b_ms=st.integers(1, 1000),
       a=st.integers(-300, 300), b=st.integers(-300, 300),
       a_density=st.integers(1, 30), b_density=st.integers(1, 30))
def test_adaptive_sampling_preserves_duration_weighted_statistics(a_ms, b_ms, a, b, a_density, b_density):
    total = a_ms + b_ms
    coarse = [sample(0, a, deadline=total), sample(a_ms, b, deadline=total)]
    dense = [sample(t, a, deadline=total) for t in sorted({i * a_ms // a_density for i in range(a_density)})]
    dense += [sample(a_ms + t, b, deadline=total) for t in sorted({i * b_ms // b_density for i in range(b_density)})]
    sparse, adaptive = stats(coarse, total), stats(dense, total)
    expected = (a * a_ms + b * b_ms) / total
    for result in (sparse, adaptive):
        assert result.eligible_s == pytest.approx(total / 1000)
        assert result.mean == pytest.approx(expected, abs=1e-9)
        assert result.integral == pytest.approx((a * a_ms + b * b_ms) / 1000, abs=1e-9)
        assert result.positive_integral == pytest.approx((max(0, a) * a_ms + max(0, b) * b_ms) / 1000)
        assert result.negative_integral == pytest.approx((min(0, a) * a_ms + min(0, b) * b_ms) / 1000)


@CONTROL
@given(times=st.lists(st.integers(0, 80), unique=True, min_size=1, max_size=20),
       deadline=st.integers(1, 20), stop=st.integers(1, 100),
       invalid=st.sets(st.integers(0, 80), max_size=30))
def test_freshness_gaps_invalid_samples_and_break_boundaries_match_cell_oracle(times, deadline, stop, invalid):
    times = sorted(t for t in times if t <= stop)
    samples = [sample(t, 7 if t not in invalid else None, deadline=deadline,
                      quality=Quality.VALID if t not in invalid else Quality.MISSING) for t in times]
    segment = tl.SegmentData("synthetic", 1, 0, 100 * MS, breaks=[stop * MS])
    pieces = tl.held(samples, segment)
    expected_cells = set()
    for tick in range(stop):
        prior = [t for t in times if t <= tick]
        if prior and prior[-1] not in invalid and tick - prior[-1] < deadline:
            expected_cells.add(tick)
    actual_cells = {tick for p in pieces for tick in range(p.t0 // MS, p.t1 // MS)}
    assert actual_cells == expected_cells
    assert sum(p.t1 - p.t0 for p in pieces) == len(expected_cells) * MS
    assert all(0 <= p.t0 < p.t1 <= stop * MS for p in pieces)


@CONTROL
@given(a=st.integers(0, 100), a_length=st.integers(1, 100),
       b=st.integers(0, 100), b_length=st.integers(1, 100))
def test_join_and_restriction_use_half_open_intersection_without_future_values(a, a_length, b, b_length):
    first = [tl.Piece(a * MS, (a + a_length) * MS, 2)]
    second = [tl.Piece(b * MS, (b + b_length) * MS, 5)]
    expected = set(range(a, a + a_length)) & set(range(b, b + b_length))
    joint = tl.intersect(first, second, lambda current, voltage: current * voltage)
    clipped = tl.restrict(first, [(b * MS, (b + b_length) * MS)])
    assert {t for p in joint for t in range(p.t0 // MS, p.t1 // MS)} == expected
    assert sum(p.seconds for p in joint) == pytest.approx(len(expected) / 1000)
    assert all(p.value == 10 for p in joint)
    assert all(p.value == 2 for p in clipped)
    assert [(p.t0, p.t1) for p in clipped] == [(p.t0, p.t1) for p in joint]
    # Exactly adjacent observations have no common eligible time.
    assert tl.intersect(first, [tl.Piece(first[0].t1, first[0].t1 + MS, 5)], lambda x, y: x * y) == []


@CONTROL
@given(t=st.integers(0, 10000), epoch=st.integers(2, 10000), mismatch=st.booleans())
def test_foreign_session_or_epoch_cannot_be_held(t, epoch, mismatch):
    measurement = sample(t, 1, epoch=epoch if mismatch else 1, session="synthetic" if mismatch else "another")
    with pytest.raises(ValueError, match="session/epoch"):
        tl.held([measurement], tl.SegmentData("synthetic", 1, 0, (t + 1000) * MS))


@CONTROL
@given(close=st.integers(1, 1000), gap=st.integers(1, 1000), late=st.integers(1, 100))
def test_reconnection_preserves_gap_and_rejects_post_close_measurement(close, gap, late):
    records = [sample(0, 1, deadline=10000),
               SessionEvent.model_construct(kind="epoch_closed", epoch=1, monotonic_ns=close * MS),
               sample(close + gap, 2, deadline=10000, epoch=2),
               SessionEvent.model_construct(kind="epoch_closed", epoch=2, monotonic_ns=(close + gap + 10) * MS)]
    first, second = tl.split_segments("synthetic", records)
    assert (first.epoch, second.epoch) == (1, 2)
    assert first.end_ns == close * MS and second.start_ns == (close + gap) * MS
    observed = tl.observed_windows(first) + tl.observed_windows(second)
    assert sum(b - a for a, b in observed) == (close + 10) * MS
    with pytest.raises(ValueError, match="after its connection epoch closed"):
        tl.split_segments("synthetic", records + [sample(close + late, 9)])


@CONTROL
@given(start=st.integers(0, 10000), backwards=st.integers(0, 10000),
       invalid_value=st.sampled_from([None, float("nan"), float("inf"), float("-inf")]))
def test_invalid_bounds_and_values_never_create_eligible_evidence(start, backwards, invalid_value):
    with pytest.raises(ValidationError):
        ContextInterval(dimension="motion", state="moving", session_id="synthetic", connection_epoch=1,
                        start_ns=start, end_ns=start - backwards, inputs=("synthetic.control",),
                        classifier_version="control", basis="synthetic test")
    result = stats([sample(0, invalid_value)], 1000)
    assert result.eligible_s == 0 and result.integral == 0 and result.mean is None
