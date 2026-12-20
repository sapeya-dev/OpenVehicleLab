"""Analytic AR10 controls. Fixtures are synthetic method inputs, not raw evidence."""
from __future__ import annotations

import hashlib
import math

import pytest

from toyotascan.evidence.battery_records import BatteryCoverage, BatteryInvestigation, BatteryScope, BatteryStratum
from toyotascan.evidence.longitudinal import accept_baseline, compare_history, revalidate_baseline
from toyotascan.evidence.longitudinal_records import AcceptedBaseline, HistoryPartition, HistoryWindow
from toyotascan.evidence.records import ConfigurationEpoch, RawRef

NS = 1_000_000_000
ORIGIN_NS = 1_767_225_600_000_000_000
LOW = ("discharge", "|I| 2–10 A", "50–60 %", "30–35 °C")
HIGH = ("discharge", "|I| 10–30 A", "50–60 %", "30–35 °C")
EXTRA = ("charge", "|I| 10–30 A", "50–60 %", "30–35 °C")
META = {"title": "Synthetic reference", "accepted_by": "Control operator", "rationale": "Analytic method control",
        "accepted_utc": "2026-11-30T20:00:00Z"}
RUN_META = {"title": "Synthetic history", "created_by": "Control operator", "created_utc": "2026-11-30T21:00:00Z"}


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


def partition(label="Control group"):
    configuration = ConfigurationEpoch(
        epoch_id=ConfigurationEpoch.make_id("synthetic-control", "0" * 64, "control-1", ()),
        vehicle_ref="synthetic-control", synthetic=True, profile_id="synthetic-control",
        profile_hash="0" * 64, decoder_version="control-1",
    )
    return HistoryPartition(configuration=configuration, label=label, declared_by="Control operator",
                            rationale="Explicit synthetic unchanged group", created_utc="2026-11-30T19:00:00Z")


def window(group, number, cells, *, scope_s=None, start_ns=None, padding_ns=0, block_ids=tuple(range(1, 18))):
    """One hand-specified AR07 summary; cells maps key to (seconds, block9 mV)."""
    duration = sum(seconds for seconds, _ in cells.values())
    scope_ns = round((scope_s if scope_s is not None else max(1, duration)) * NS)
    scope = BatteryScope(session_id=f"control-{number}", connection_epoch=1, start_ns=0, end_ns=scope_ns)
    report = BatteryInvestigation(
        source=RawRef(session_id=scope.session_id, sha256=digest(f"raw-{number}"), integrity="verified", source_mode="simulation",
                      profile_hash=group.configuration.profile_hash, decoder_version=group.configuration.decoder_version),
        configuration=group.configuration, scope=scope, block_ids=block_ids,
        voltage_coverage=BatteryCoverage(scope_s=scope.duration_s, eligible_s=duration, fraction=duration / scope.duration_s),
        sweeps_total=len(cells), sweeps_used=len(cells), excluded_sweeps={}, intervals=(), traces=(), residuals=(),
        slopes=(), thermal=(), strata=tuple(BatteryStratum(
            direction=key[0], current_band=key[1], soc_band=key[2], temperature_band=key[3], eligible_s=seconds,
            residual_mean_mv=tuple(value if block == 9 else 0 for block in block_ids))
            for key, (seconds, value) in cells.items()), limitations=("Hand-built synthetic method fixture",),
    )
    absolute = ORIGIN_NS + number * 10_000 * NS if start_ns is None else start_ns
    return HistoryWindow(partition_id=group.partition_id, acquisition_fingerprint=digest(f"acquisition-{number}"),
                         recording_start_utc_ns=str(absolute), recording_end_utc_ns=str(absolute + scope_ns + padding_ns),
                         scope_start_utc_ns=str(absolute), scope_end_utc_ns=str(absolute + scope_ns), report=report)


def reference(group=None):
    group = group or partition()
    return accept_baseline(group, [window(group, i, {LOW: (5, 0), HIGH: (5, 0)}) for i in range(3)], **META)


def block9(blocks):
    return next(b for b in blocks if b.block == 9)


def reseal_window(value, edit):
    data = value.model_dump(mode="json")
    data["window_id"] = ""
    edit(data)
    return HistoryWindow.model_validate(data)


def test_target_mix_cannot_change_fixed_matched_change_and_order_is_canonical():
    base = reference()
    a = window(base.partition, 3, {LOW: (90, 10), HIGH: (10, 30)})
    b = window(base.partition, 4, {LOW: (10, 10), HIGH: (90, 30)})
    first = compare_history(base, [a], **RUN_META)
    both = compare_history(base, [b, a], **RUN_META)
    assert first.targets[0] == both.targets[0]
    assert [block9(t.blocks).matched_delta_mv for t in both.targets] == [20, 20]
    assert [block9(t.blocks).unmatched_delta_mv for t in both.targets] == pytest.approx([12, 28])
    assert [c.weight for c in base.cells] == [.5, .5]
    assert both == compare_history(base, [a, b], **RUN_META)
    assert both.baseline == base and both.health_claim_allowed is False


def test_reference_recording_scores_variability_and_type7_quantiles():
    group = partition()
    refs = [window(group, i, {LOW: (seconds, value)}) for i, (seconds, value) in enumerate(((5, 0), (10, 10), (100, 20), (1000, 40)))]
    base = accept_baseline(group, list(reversed(refs)), **META)
    result = block9(base.blocks)
    assert result.recording_scores_mv == (0, 10, 20, 40)
    assert result.center_mv == result.unmatched_center_mv == 17.5
    assert (result.minimum_mv, result.q25_mv, result.median_mv, result.q75_mv, result.maximum_mv) == (0, 7.5, 15, 25, 40)
    assert result.sample_sd_mv == pytest.approx(math.sqrt(875 / 3))
    assert base == accept_baseline(group, refs, **META)
    assert revalidate_baseline(base) == base


def test_reference_variability_is_of_complete_recording_scores_not_pooled_cell_variance():
    group = partition()
    refs = [window(group, i, {LOW: (5, low), HIGH: (5, high)})
            for i, (low, high) in enumerate(((0, 100), (50, 50), (100, 0)))]
    result = block9(accept_baseline(group, refs, **META).blocks)
    assert result.recording_scores_mv == (50, 50, 50)
    assert result.sample_sd_mv == 0 and result.minimum_mv == result.maximum_mv == 50


def test_unmatched_center_gives_each_recording_one_vote_and_includes_nonfrozen_cells():
    group = partition()
    refs = [window(group, 0, {LOW: (10, 0), EXTRA: (90, 100)}),
            window(group, 1, {LOW: (5, 10)}), window(group, 2, {LOW: (50, 20)})]
    base = accept_baseline(group, refs, **META)
    assert len(base.cells) == 1 and base.cells[0].key == LOW
    result = block9(base.blocks)
    assert result.center_mv == 10
    assert result.unmatched_center_mv == pytest.approx(40)  # (90 + 10 + 20) / 3
    assert [s.fraction for s in base.support] == [.1, 1, 1]


@pytest.mark.parametrize("cells,scope_s", [({LOW: (10, 10)}, 10),
                                          ({LOW: (10, 10), HIGH: (.5, 30)}, 10.5), ({}, 20)])
def test_missing_frozen_cell_never_renormalizes_remaining_conditions(cells, scope_s):
    base = reference()
    target = window(base.partition, 3, cells, scope_s=scope_s)
    result = compare_history(base, [target], **RUN_META).targets[0]
    assert result.absence_reasons and result.support.missing_cells
    assert all(b.matched_mean_mv is None and b.matched_delta_mv is None for b in result.blocks)
    assert (block9(result.blocks).unmatched_mean_mv is None) == (not cells)
    assert result.support.scope_s == scope_s


@pytest.mark.parametrize("cell_s,matched", [(1 - 1e-9, False), (1, True), (1 + 1e-9, True)])
def test_one_second_cell_boundary(cell_s, matched):
    base = reference()
    result = compare_history(base, [window(base.partition, 3, {LOW: (cell_s, 10), HIGH: (5, 30)}, scope_s=10)], **RUN_META).targets[0]
    assert (block9(result.blocks).matched_mean_mv is not None) is matched


@pytest.mark.parametrize("seconds,scope_s,matched", [(5 - 1e-9, 10, False), (5, 50, True), (5, 50 + 1e-9, False)])
def test_total_time_and_full_scope_boundaries(seconds, scope_s, matched):
    group = partition()
    base = accept_baseline(group, [window(group, i, {LOW: (5, 0)}) for i in range(3)], **META)
    result = compare_history(base, [window(group, 3, {LOW: (seconds, 10)}, scope_s=scope_s)], **RUN_META).targets[0]
    assert (block9(result.blocks).matched_mean_mv is not None) is matched
    assert result.support.fraction == pytest.approx(seconds / scope_s)


@pytest.mark.parametrize("cells,scope_s,match", [({}, 10, "no condition"), ({LOW: (4.9, 0)}, 10, "insufficient support"),
                                               ({LOW: (5, 0)}, 51, "insufficient support"),
                                               ({LOW: (.5, 0)}, 10, "no condition")])
def test_every_reference_must_qualify_no_silent_dropping(cells, scope_s, match):
    group = partition()
    refs = [window(group, i, {LOW: (10, 0)}) for i in range(2)] + [window(group, 2, cells, scope_s=scope_s)]
    with pytest.raises(ValueError, match=match):
        accept_baseline(group, refs, **META)


@pytest.mark.parametrize("count", [0, 1, 2, 13])
def test_reference_count_uses_distinct_recordings_not_duration(count):
    group = partition()
    refs = [window(group, i, {LOW: (1000, 0)}) for i in range(count)]
    with pytest.raises(ValueError, match="3–12"):
        accept_baseline(group, refs, **META)


@pytest.mark.parametrize("identity", ["session", "raw", "fingerprint"])
def test_duplicate_acquisition_identity_rejected_even_for_disjoint_windows(identity):
    group = partition()
    refs = [window(group, i, {LOW: (10, i)}) for i in range(3)]

    def edit(data):
        if identity == "session":
            data["report"]["source"]["session_id"] = refs[0].report.source.session_id
            data["report"]["scope"]["session_id"] = refs[0].report.scope.session_id
        elif identity == "raw":
            data["report"]["source"]["sha256"] = refs[0].report.source.sha256
        else:
            data["acquisition_fingerprint"] = refs[0].acquisition_fingerprint

    refs[-1] = reseal_window(refs[-1], edit)
    with pytest.raises(ValueError, match="distinct source"):
        accept_baseline(group, refs, **META)


def test_whole_recordings_cannot_overlap_even_if_selected_windows_are_separate():
    group = partition()
    refs = [window(group, 0, {LOW: (5, 0)}, start_ns=ORIGIN_NS, padding_ns=20 * NS),
            window(group, 1, {LOW: (5, 0)}, start_ns=ORIGIN_NS + 10 * NS),
            window(group, 2, {LOW: (5, 0)}, start_ns=ORIGIN_NS + 30 * NS)]
    with pytest.raises(ValueError, match="whole recording intervals"):
        accept_baseline(group, refs, **META)


def test_integer_nanosecond_overlap_and_adjacent_boundary():
    base = reference()
    boundary = int(base.references[-1].recording_end_utc_ns)
    adjacent = window(base.partition, 3, {LOW: (5, 0), HIGH: (5, 0)}, start_ns=boundary)
    assert not compare_history(base, [adjacent], **RUN_META).targets[0].absence_reasons
    overlap = window(base.partition, 3, {LOW: (5, 0), HIGH: (5, 0)}, start_ns=boundary - 1)
    with pytest.raises(ValueError, match="whole recording intervals"):
        compare_history(base, [overlap], **RUN_META)


def test_reference_reuse_future_reference_and_target_overlap_rejected():
    base = reference()
    with pytest.raises(ValueError, match="distinct source"):
        compare_history(base, [base.references[0]], **RUN_META)
    old = window(base.partition, 10, {LOW: (5, 0), HIGH: (5, 0)}, start_ns=ORIGIN_NS - 100 * NS)
    with pytest.raises(ValueError, match="after all complete reference"):
        compare_history(base, [old], **RUN_META)
    a = window(base.partition, 3, {LOW: (5, 0), HIGH: (5, 0)})
    b = window(base.partition, 4, {LOW: (5, 0), HIGH: (5, 0)}, start_ns=int(a.recording_start_utc_ns) + 1)
    with pytest.raises(ValueError, match="whole recording intervals"):
        compare_history(base, [a, b], **RUN_META)


def test_full_configuration_and_manual_partition_equality_are_required():
    base = reference()
    other_group = partition("Different explicit group")
    with pytest.raises(ValueError, match="partition differs"):
        compare_history(base, [window(other_group, 3, {LOW: (5, 0), HIGH: (5, 0)})], **RUN_META)
    target = window(base.partition, 3, {LOW: (5, 0), HIGH: (5, 0)})
    altered = reseal_window(target, lambda d: d["report"]["configuration"].update(profile_id="another-profile-name"))
    # ConfigurationEpoch IDs omit profile_id; equality must check the full object.
    assert altered.report.configuration.epoch_id == base.partition.configuration.epoch_id
    with pytest.raises(ValueError, match="configuration/manual partition"):
        compare_history(base, [altered], **RUN_META)


def test_exact_reviewed_block_identity_required():
    group = partition()
    refs = [window(group, i, {LOW: (5, 0)}, block_ids=tuple(range(1, 19))) for i in range(3)]
    with pytest.raises(ValueError, match="exact 17"):
        accept_baseline(group, refs, **META)


@pytest.mark.parametrize("fault", ["duplicate_strata", "nan", "infinite", "wrong_method", "unterminated", "wrong_id"])
def test_nested_model_copy_bypass_is_revalidated(fault):
    group = partition()
    refs = [window(group, i, {LOW: (5, 0)}) for i in range(3)]
    w, report = refs[-1], refs[-1].report
    if fault == "duplicate_strata":
        report = report.model_copy(update={"strata": report.strata * 2})
    elif fault in {"nan", "infinite"}:
        values = tuple(float("nan") if fault == "nan" else float("inf") for _ in range(17))
        report = report.model_copy(update={"strata": (report.strata[0].model_copy(update={"residual_mean_mv": values}),)})
    elif fault == "wrong_method":
        report = report.model_copy(update={"method_version": "unreviewed-2"})
    elif fault == "unterminated":
        report = report.model_copy(update={"source": report.source.model_copy(update={"integrity": "unterminated"})})
    refs[-1] = w.model_copy(update={"report": report, "window_id": "wrong" if fault == "wrong_id" else ""})
    with pytest.raises(ValueError):
        accept_baseline(group, refs, **META)


def test_condition_time_cannot_exceed_eligible_coherent_voltage():
    group = partition()
    refs = [window(group, i, {LOW: (5, 0)}) for i in range(3)]
    refs[-1] = reseal_window(refs[-1], lambda d: d["report"]["voltage_coverage"].update(eligible_s=1, fraction=.2))
    with pytest.raises(ValueError, match="condition time exceeds"):
        accept_baseline(group, refs, **META)


@pytest.mark.parametrize("field,value", [("center_mv", 999), ("sample_sd_mv", 1), ("q25_mv", 1),
                                        ("unmatched_center_mv", 1), ("recording_scores_mv", [1, 0, 0])])
def test_numerical_baseline_changes_fail_recomputation_even_after_resealing(field, value):
    base = reference()
    payload = base.model_dump(mode="json")
    payload["baseline_id"] = ""
    payload["blocks"][8][field] = value
    forged = AcceptedBaseline.model_validate(payload)
    assert forged.baseline_id != base.baseline_id
    with pytest.raises(ValueError, match="deterministic recomputation"):
        revalidate_baseline(forged)
    with pytest.raises(ValueError, match="deterministic recomputation"):
        compare_history(forged, [window(base.partition, 3, {LOW: (5, 0), HIGH: (5, 0)})], **RUN_META)


def test_recomputed_baseline_restores_full_reference_only_cell_intersection():
    base = reference()
    payload = base.model_dump(mode="json")
    payload["baseline_id"] = ""
    payload["cells"] = [dict(payload["cells"][0], weight=1)]
    forged = AcceptedBaseline.model_validate(payload)
    with pytest.raises(ValueError, match="deterministic recomputation"):
        revalidate_baseline(forged)


def test_revalidation_recomputes_support_and_does_not_mutate_inputs():
    base = reference()
    original = base.model_dump_json()
    payload = base.model_dump(mode="json")
    payload["baseline_id"] = ""
    payload["support"][0].update(matched_s=9, fraction=.9)
    forged = AcceptedBaseline.model_validate(payload)
    with pytest.raises(ValueError, match="deterministic recomputation"):
        revalidate_baseline(forged)
    compare_history(base, [window(base.partition, 3, {LOW: (5, 0), HIGH: (5, 0)})], **RUN_META)
    assert base.model_dump_json() == original


@pytest.mark.parametrize("count", [0, 13])
def test_target_count_is_bounded(count):
    base = reference()
    with pytest.raises(ValueError, match="1–12"):
        compare_history(base, [window(base.partition, i + 3, {LOW: (5, 0), HIGH: (5, 0)}) for i in range(count)], **RUN_META)


def test_finite_inputs_cannot_produce_a_nonfinite_comparison():
    group = partition()
    base = accept_baseline(group, [window(group, i, {LOW: (5, 1e308)}) for i in range(3)], **META)
    assert math.isfinite(block9(base.blocks).center_mv)
    with pytest.raises(ValueError):
        compare_history(base, [window(group, 3, {LOW: (5, -1e308)})], **RUN_META)


@pytest.mark.parametrize("metadata", [{"accepted_by": " "}, {"rationale": "\n"},
                                       {"accepted_utc": "2026-11-30T12:00:00"}])
def test_acceptance_metadata_is_explicit_and_aware(metadata):
    group = partition()
    with pytest.raises(ValueError):
        accept_baseline(group, [window(group, i, {LOW: (5, 0)}) for i in range(3)], **(META | metadata))


def test_content_identity_binds_acceptance_and_canonical_utc():
    base = reference()
    same = accept_baseline(base.partition, base.references, **(META | {"accepted_utc": "2026-11-30T10:00:00-10:00"}))
    changed = accept_baseline(base.partition, base.references, **(META | {"rationale": "Another explicit acceptance"}))
    assert same.baseline_id == base.baseline_id
    assert changed.baseline_id != base.baseline_id
