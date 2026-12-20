"""Randomized longitudinal controls with exact rational and algebraic oracles."""
from __future__ import annotations

from fractions import Fraction
import math

from hypothesis import given, settings, strategies as st
import pytest

from toyotascan.evidence.longitudinal import accept_baseline, compare_history, revalidate_baseline

from .test_longitudinal import HIGH, LOW, META, RUN_META, block9, partition, reference, window

CONTROL = settings(max_examples=60, deadline=None)


@CONTROL
@given(ref_values=st.lists(st.integers(-500, 500), min_size=3, max_size=12),
       durations=st.lists(st.integers(5, 500), min_size=12, max_size=12))
def test_one_vote_statistics_match_exact_recording_oracle(ref_values, durations):
    group = partition()
    refs = [window(group, i, {LOW: (durations[i], v)}) for i, v in enumerate(ref_values)]
    baseline = accept_baseline(group, list(reversed(refs)), **META)
    result = block9(baseline.blocks)
    n = len(ref_values)
    mean = Fraction(sum(ref_values), n)
    variance = sum((Fraction(v) - mean) ** 2 for v in ref_values) / (n - 1)
    ordered = sorted(ref_values)

    def quantile(numerator):
        h = Fraction((n - 1) * numerator, 4)
        lower = h.numerator // h.denominator
        fraction = h - lower
        upper = min(lower + 1, n - 1)
        return float((1 - fraction) * ordered[lower] + fraction * ordered[upper])

    assert result.recording_scores_mv == tuple(ref_values)
    assert result.center_mv == result.unmatched_center_mv == pytest.approx(float(mean))
    assert result.sample_sd_mv == pytest.approx(math.sqrt(float(variance)))
    assert result.q25_mv == pytest.approx(quantile(1))
    assert result.median_mv == pytest.approx(quantile(2))
    assert result.q75_mv == pytest.approx(quantile(3))
    assert revalidate_baseline(baseline) == baseline


@CONTROL
@given(low=st.integers(-500, 500), high=st.integers(-500, 500),
       a=st.integers(1, 100), b=st.integers(5, 100), c=st.integers(1, 100), d=st.integers(5, 100))
def test_target_duration_mix_changes_unmatched_but_not_frozen_scores(low, high, a, b, c, d):
    baseline = reference()
    first = window(baseline.partition, 3, {LOW: (a, low), HIGH: (b, high)})
    second = window(baseline.partition, 4, {LOW: (c, low), HIGH: (d, high)})
    result = compare_history(baseline, [second, first], **RUN_META)
    expected = Fraction(low + high, 2)
    for target, durations in zip(result.targets, ((a, b), (c, d))):
        block = block9(target.blocks)
        unmatched = Fraction(low * durations[0] + high * durations[1], sum(durations))
        assert block.matched_mean_mv == block.matched_delta_mv == pytest.approx(float(expected))
        assert block.unmatched_mean_mv == pytest.approx(float(unmatched))
    assert result.targets[0] == compare_history(baseline, [first], **RUN_META).targets[0]
    assert result == compare_history(baseline, [first, second], **RUN_META)


@CONTROL
@given(center=st.integers(-200, 200), offsets=st.lists(st.integers(-300, 300), min_size=3, max_size=12),
       low_s=st.integers(1, 100), high_s=st.integers(5, 100))
def test_correlated_cells_with_identical_recording_scores_have_zero_variability(center, offsets, low_s, high_s):
    group = partition()
    refs = [window(group, i, {LOW: (low_s, center + offset), HIGH: (high_s, center - offset)})
            for i, offset in enumerate(offsets)]
    result = block9(accept_baseline(group, refs, **META).blocks)
    assert result.recording_scores_mv == tuple(center for _ in offsets)
    assert result.sample_sd_mv == 0
    assert (result.minimum_mv, result.q25_mv, result.median_mv, result.q75_mv, result.maximum_mv) == (center,) * 5


@CONTROL
@given(low=st.integers(-500, 500), high=st.integers(-500, 500), shift=st.integers(-500, 500),
       delta_low=st.integers(-200, 200), delta_high=st.integers(-200, 200), multiplier=st.integers(1, 100))
def test_common_translation_and_duration_replication_cannot_create_change(low, high, shift, delta_low, delta_high, multiplier):
    results = []
    for offset in (0, shift):
        group = partition()
        refs = [window(group, i, {LOW: (2 * (i + 1), low + offset), HIGH: (5 * (i + 1), high + offset)}) for i in range(3)]
        baseline = accept_baseline(group, refs, **META)
        target = window(group, 3, {LOW: (2 * multiplier, low + offset + delta_low),
                                   HIGH: (5 * multiplier, high + offset + delta_high)})
        results.append(block9(compare_history(baseline, [target], **RUN_META).targets[0].blocks))
    expected = (delta_low + delta_high) / 2
    assert results[0].matched_delta_mv == results[1].matched_delta_mv == pytest.approx(expected)
    assert results[0].unmatched_delta_mv == pytest.approx(results[1].unmatched_delta_mv)


@CONTROL
@given(short_ns=st.integers(1, 999_999_999), other_s=st.integers(5, 200), value=st.integers(-1000, 1000))
def test_arbitrarily_short_missing_cell_cannot_gain_weight_by_renormalization(short_ns, other_s, value):
    baseline = reference()
    target = window(baseline.partition, 3, {LOW: (short_ns / 1e9, -value), HIGH: (other_s, value)})
    result = compare_history(baseline, [target], **RUN_META).targets[0]
    assert result.support.matched_s == other_s
    assert len(result.support.missing_cells) == 1
    assert result.absence_reasons
    assert all(b.matched_mean_mv is None and b.matched_delta_mv is None for b in result.blocks)
    expected = Fraction(-value * short_ns + value * other_s * 1_000_000_000,
                        short_ns + other_s * 1_000_000_000)
    assert block9(result.blocks).unmatched_mean_mv == pytest.approx(float(expected))
