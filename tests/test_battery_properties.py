"""Randomized AR07 controls with time-cell and closed-form numerical oracles."""
from __future__ import annotations

from pathlib import Path
from tempfile import TemporaryDirectory

from hypothesis import given, settings, strategies as st
import pytest

from toyotascan.evidence.battery import compare_battery

from .test_battery_pack import analyze, context, header, residual, sweep, write_control

CONTROL = settings(max_examples=35, deadline=None)


@CONTROL
@given(a_ms=st.integers(1000, 10_000), b_ms=st.integers(1000, 10_000),
       a_mv=st.integers(-200, 200), b_mv=st.integers(-200, 200), density=st.integers(2, 25))
def test_random_adaptive_density_preserves_time_mean(a_ms, b_ms, a_mv, b_mv, density):
    total = a_ms + b_ms
    h = header()
    with TemporaryDirectory() as folder:
        results = []
        for name, times in (("coarse", [0, a_ms]),
                            ("dense", [0, *sorted({a_ms + i * b_ms // density for i in range(density)})])):
            rows = context(h, 0, deadline=total)
            for t in times:
                rows += sweep(h, t / 1000, a_mv if t < a_ms else b_mv, deadline=total)
            result = analyze(write_control(Path(folder) / f"{name}.jsonl", h, rows, total / 1000), total / 1000)
            results.append(result)
        expected = (a_mv * a_ms + b_mv * b_ms) / total
        for result in results:
            assert residual(result)[0].mean_mv == pytest.approx(expected, abs=1e-9)
            assert result.voltage_coverage.eligible_s == pytest.approx(total / 1000)
            assert result.strata[0].residual_mean_mv[8] == pytest.approx(expected, abs=1e-9)


@CONTROL
@given(times=st.sets(st.integers(0, 60), min_size=1, max_size=20),
       invalid=st.sets(st.integers(0, 60), max_size=20), deadline=st.integers(1, 20),
       start=st.integers(0, 20), end=st.integers(61, 80))
def test_freshness_invalid_sweeps_and_scope_match_millisecond_oracle(times, invalid, deadline, start, end):
    h = header()
    rows = []
    for t in sorted(times):
        records = sweep(h, t / 1000, 50, deadline=deadline)
        rows += records[:2] if t in invalid else records
    with TemporaryDirectory() as folder:
        result = analyze(write_control(Path(folder) / "cells.jsonl", h, rows, end / 1000),
                         end / 1000, start=start / 1000)
    expected = set()
    for tick in range(start, end):
        before = [t for t in times if t <= tick]
        if before and max(before) not in invalid and tick - max(before) < deadline:
            expected.add(tick)
    actual = {tick for i in result.intervals for tick in range(i.start_ns // 1_000_000, i.end_ns // 1_000_000)}
    assert actual == expected
    assert result.voltage_coverage.eligible_s == pytest.approx(len(expected) / 1000)
    assert all(start * 1_000_000 <= i.start_ns < i.end_ns <= end * 1_000_000 for i in result.intervals)


@CONTROL
@given(a=st.integers(5, 15), b=st.integers(30, 70), a_s=st.integers(10, 30), b_s=st.integers(10, 30),
       slope=st.integers(-5, 5), intercept=st.integers(-30, 30), density=st.integers(2, 12),
       sign=st.sampled_from([-1, 1]))
def test_weighted_load_fit_matches_exact_line_despite_adaptive_density(a, b, a_s, b_s, slope, intercept, density, sign):
    h = header()
    rows = []
    times = [0, *[a_s + i * b_s / density for i in range(density)]]
    for t in times:
        current = sign * (a if t < a_s else b)
        rows += sweep(h, t, intercept + slope * current, deadline=(a_s + b_s) * 1000)
        rows += context(h, t, current=current, deadline=(a_s + b_s) * 1000)
    with TemporaryDirectory() as folder:
        result = analyze(write_control(Path(folder) / "fit.jsonl", h, rows, a_s + b_s), a_s + b_s)
    fit = next(s for s in result.slopes if s.block == 9 and s.direction == ("charge" if sign < 0 else "discharge"))
    assert fit.coverage.eligible_s == pytest.approx(a_s + b_s)
    assert fit.current_range_a == b - a
    assert fit.slope_mv_per_a == pytest.approx(slope, abs=1e-9)
    assert fit.fit_rmse_mv == pytest.approx(0, abs=1e-9)


@CONTROL
@given(a_s=st.integers(5, 30), b_s=st.integers(5, 30), c_s=st.integers(5, 30), d_s=st.integers(5, 30),
       low=st.integers(-100, 100), high=st.integers(-100, 100), difference=st.integers(-50, 50))
def test_comparison_matches_conditioned_delta_using_minimum_time_weights(a_s, b_s, c_s, d_s, low, high, difference):
    reports = []
    with TemporaryDirectory() as folder:
        for name, durations, delta in (("before", (a_s, b_s), 0), ("after", (c_s, d_s), difference)):
            h = header(name)
            rows = sweep(h, 0, low + delta, deadline=durations[0] * 1000)
            rows += context(h, 0, current=5, deadline=durations[0] * 1000)
            rows += sweep(h, durations[0], high + delta, deadline=durations[1] * 1000)
            rows += context(h, durations[0], current=15, deadline=durations[1] * 1000)
            reports.append(analyze(write_control(Path(folder) / f"{name}.jsonl", h, rows, sum(durations)), sum(durations)))
    result = compare_battery(*reports)
    weights = (min(a_s, c_s), min(b_s, d_s))
    expected_mean = (low * weights[0] + high * weights[1]) / sum(weights)
    block = next(d for d in result.differences if d.block == 9)
    assert result.common_support_s == sum(weights)
    assert result.comparison_fraction == pytest.approx(sum(weights) / (a_s + b_s))
    assert result.symptom_fraction == pytest.approx(sum(weights) / (c_s + d_s))
    assert block.comparison_mean_mv == pytest.approx(expected_mean, abs=1e-9)
    assert block.symptom_mean_mv == pytest.approx(expected_mean + difference, abs=1e-9)
    assert block.difference_mv == pytest.approx(difference, abs=1e-9)
