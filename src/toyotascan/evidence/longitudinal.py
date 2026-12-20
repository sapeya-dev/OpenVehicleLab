"""Fixed-condition, recording-level descriptive history over accepted AR07 inputs.

This module performs no discovery, raw-file reads, persistence, or acquisition.
The caller binds HistoryWindows to original raw snapshots and manual partitions.
The reference population, condition cells and weights are frozen before targets
are considered; unsupported targets never alter that estimand.
"""
from __future__ import annotations

from collections.abc import Sequence
import math
import statistics

from .battery import BLOCK_IDS
from .battery_records import BATTERY_METHOD
from .longitudinal_records import (
    AcceptedBaseline, HistoryCell, HistoryComparison, HistoryPartition, HistoryPolicy,
    HistoryReferenceBlock, HistorySupport, HistoryTarget, HistoryTargetBlock, HistoryWindow,
    distinct_recordings,
)

POLICY = HistoryPolicy()
LIMITATIONS = (
    "Synthetic observations only; no health, degradation, capacity, remaining-life or causal assessment.",
    "An accepted reference records an operator choice, not a certified healthy battery or manufacturer range.",
    "Each original recording contributes one score. Distinct acquisition identities do not prove statistical independence.",
    "Reference-only common conditions and equal weights are frozen; missing target cells cause abstention without renormalization.",
    "Matched support counts frozen cells with at least 1 s and uses the full requested window, including missing/unclassified time.",
    "Unmatched means use each recording's own duration mix across all eligible AR07 cells; they estimate a different quantity.",
    "Sample SD, range and type-7 quartiles describe complete recording scores; they are not confidence or prediction intervals.",
    "Coarse current/SOC/temperature bands do not remove all differences within conditions or establish why a change occurred.",
    "Recorded clocks and the operator-declared unchanged configuration are not independently verified.",
)


def _validated(kind, value):
    if not isinstance(value, kind):
        raise ValueError(f"expected a {kind.__name__} input")
    # Frozen models still have model_copy/model_construct escape hatches. A
    # dictionary round trip validates all nested fields and content seals.
    return kind.model_validate(value.model_dump(mode="python"))


def _key(row):
    return row.direction, row.current_band, row.soc_band, row.temperature_band


def _index(window: HistoryWindow):
    rows = {}
    for row in window.report.strata:
        key = _key(row)
        if key in rows:
            raise ValueError("duplicate history condition stratum")
        rows[key] = row
    duration = math.fsum(row.eligible_s for row in rows.values())
    if duration > window.report.voltage_coverage.eligible_s + 1e-8:
        raise ValueError("condition time exceeds eligible coherent voltage time")
    return rows


def _ordered(partition: HistoryPartition, windows: Sequence[HistoryWindow], *, minimum: int):
    if not minimum <= len(windows) <= POLICY.maximum_windows:
        raise ValueError(f"history requires {minimum}–{POLICY.maximum_windows} selected source recordings")
    for window in windows:
        if window.partition_id != partition.partition_id or window.report.configuration != partition.configuration:
            raise ValueError("history vehicle/configuration/manual partition differs")
        if window.report.block_ids != BLOCK_IDS or window.report.method_version != BATTERY_METHOD:
            raise ValueError("history requires the reviewed AR07 method and exact 17 block identities in order")
        _index(window)
    distinct_recordings(tuple(windows))
    return tuple(sorted(windows, key=lambda w: (int(w.recording_start_utc_ns), w.report.source.session_id, w.window_id)))


def _support(window: HistoryWindow, cells: tuple[HistoryCell, ...]) -> HistorySupport:
    rows = _index(window)
    supported = {key: row for key, row in rows.items() if row.eligible_s >= POLICY.minimum_cell_s}
    matched = math.fsum(supported[c.key].eligible_s for c in cells if c.key in supported)
    scope = window.report.scope.duration_s
    # Cell durations are already floats in AR07. Do not let an addition-rounding
    # ulp produce fraction >1; structural input validation bounds their total.
    matched = min(matched, scope)
    return HistorySupport(
        window_id=window.window_id, scope_s=scope, matched_s=matched, fraction=matched / scope,
        missing_cells=tuple(" / ".join(c.key) for c in cells if c.key not in supported),
    )


def _reasons(support: HistorySupport) -> tuple[str, ...]:
    reasons = []
    if support.missing_cells:
        reasons.append(f"{len(support.missing_cells)} frozen reference cells have less than 1 s of eligible evidence")
    if support.matched_s < POLICY.minimum_matched_s:
        reasons.append("Fewer than 5 matched seconds in the frozen reference cells")
    if support.fraction < POLICY.minimum_scope_fraction:
        reasons.append("Matched evidence covers less than 10% of the full requested window")
    return tuple(reasons)


def _mean(values: Sequence[float]) -> float:
    # Dividing first avoids overflowing the sum when finite inputs share a
    # large offset. The result is still checked by the immutable finite models.
    return math.fsum(value / len(values) for value in values)


def _quantile(sorted_values: Sequence[float], probability: float) -> float:
    h = (len(sorted_values) - 1) * probability
    lower = math.floor(h)
    upper = math.ceil(h)
    fraction = h - lower
    return math.fsum(((1 - fraction) * sorted_values[lower], fraction * sorted_values[upper]))


def _score(rows, cells: tuple[HistoryCell, ...], index: int) -> float:
    return math.fsum(c.weight * rows[c.key].residual_mean_mv[index] for c in cells)


def _unmatched(rows, index: int) -> float | None:
    duration = math.fsum(row.eligible_s for row in rows.values())
    if not duration:
        return None
    return math.fsum(row.residual_mean_mv[index] * (row.eligible_s / duration) for _, row in sorted(rows.items()))


def _assemble_baseline(partition, references, *, title, accepted_by, rationale, accepted_utc):
    references = _ordered(partition, references, minimum=POLICY.minimum_references)
    indexed = [_index(window) for window in references]
    common = set.intersection(*({key for key, row in rows.items() if row.eligible_s >= POLICY.minimum_cell_s}
                                for rows in indexed))
    if not common:
        raise ValueError("no condition cell has at least 1 s in every reference recording")
    cells = tuple(HistoryCell(direction=d, current_band=c, soc_band=s, temperature_band=t, weight=1 / len(common))
                  for d, c, s, t in sorted(common))
    support = tuple(_support(window, cells) for window in references)
    for row in support:
        if reasons := _reasons(row):
            raise ValueError(f"reference {row.window_id} has insufficient support: {'; '.join(reasons)}")
    blocks = []
    for index, block in enumerate(BLOCK_IDS):
        scores = tuple(_score(rows, cells, index) for rows in indexed)
        ordered = sorted(scores)
        blocks.append(HistoryReferenceBlock(
            block=block, recording_scores_mv=scores, center_mv=_mean(scores), minimum_mv=ordered[0],
            q25_mv=_quantile(ordered, .25), median_mv=_quantile(ordered, .5), q75_mv=_quantile(ordered, .75),
            maximum_mv=ordered[-1], sample_sd_mv=statistics.stdev(scores),
            unmatched_center_mv=_mean(tuple(_unmatched(rows, index) for rows in indexed)),
        ))
    return AcceptedBaseline(
        title=title, accepted_by=accepted_by, rationale=rationale, accepted_utc=accepted_utc,
        partition=partition, policy=POLICY, references=references, cells=cells, support=support,
        blocks=tuple(blocks), limitations=LIMITATIONS,
    )


def accept_baseline(partition: HistoryPartition, references: Sequence[HistoryWindow], *, title: str,
                    accepted_by: str, rationale: str, accepted_utc: str) -> AcceptedBaseline:
    """Accept a reference from 3–12 compatible, distinct original recordings.

    Reference selection never silently drops a recording. Inadequate common
    support rejects the selection, so the operator can review it explicitly.
    """
    partition = _validated(HistoryPartition, partition)
    if not POLICY.minimum_references <= len(references) <= POLICY.maximum_windows:
        raise ValueError("an accepted history reference requires 3–12 original recordings")
    references = tuple(_validated(HistoryWindow, w) for w in references)
    try:
        return _assemble_baseline(partition, references, title=title, accepted_by=accepted_by,
                                  rationale=rationale, accepted_utc=accepted_utc)
    except ArithmeticError as exc:
        raise ValueError("reference arithmetic exceeds finite representable values") from exc


def revalidate_baseline(baseline: AcceptedBaseline) -> AcceptedBaseline:
    """Verify seals, method semantics, and every recomputed reference result.

    Raw acquisition/fingerprint validation remains the caller's responsibility;
    this verifies the method against the embedded immutable window snapshots.
    """
    baseline = _validated(AcceptedBaseline, baseline)
    try:
        expected = _assemble_baseline(
            baseline.partition, baseline.references, title=baseline.title, accepted_by=baseline.accepted_by,
            rationale=baseline.rationale, accepted_utc=baseline.accepted_utc,
        )
    except ArithmeticError as exc:
        raise ValueError("reference arithmetic exceeds finite representable values") from exc
    if expected.baseline_id != baseline.baseline_id:
        raise ValueError("baseline differs from deterministic recomputation of its accepted inputs")
    return expected


def compare_history(baseline: AcceptedBaseline, targets: Sequence[HistoryWindow], *, title: str,
                    created_by: str, created_utc: str) -> HistoryComparison:
    """Compare later recordings with one unchanged reference and frozen weights.

    Identity/time/configuration errors reject a run; missing target support is
    retained as explicit abstention, with unmatched observations still visible.
    """
    baseline = revalidate_baseline(baseline)
    if not 1 <= len(targets) <= POLICY.maximum_windows:
        raise ValueError("a history comparison requires 1–12 original target recordings")
    targets = _ordered(baseline.partition, tuple(_validated(HistoryWindow, w) for w in targets), minimum=1)
    distinct_recordings((*baseline.references, *targets))
    last_reference = max(int(w.recording_end_utc_ns) for w in baseline.references)
    if any(int(w.recording_start_utc_ns) < last_reference for w in targets):
        raise ValueError("targets must start after all complete reference recordings end")
    results = []
    try:
        for window in targets:
            rows = _index(window)
            support = _support(window, baseline.cells)
            reasons = _reasons(support)
            blocks = []
            for index, reference in enumerate(baseline.blocks):
                matched = None if reasons else _score(rows, baseline.cells, index)
                unmatched = _unmatched(rows, index)
                blocks.append(HistoryTargetBlock(
                    block=reference.block, matched_mean_mv=matched,
                    matched_delta_mv=None if matched is None else matched - reference.center_mv,
                    unmatched_mean_mv=unmatched,
                    unmatched_delta_mv=None if unmatched is None else unmatched - reference.unmatched_center_mv,
                ))
            results.append(HistoryTarget(window=window, support=support, blocks=tuple(blocks), absence_reasons=reasons))
    except ArithmeticError as exc:
        raise ValueError("comparison arithmetic exceeds finite representable values") from exc
    return HistoryComparison(title=title, created_by=created_by, created_utc=created_utc,
                             baseline=baseline, targets=tuple(results), limitations=LIMITATIONS)
