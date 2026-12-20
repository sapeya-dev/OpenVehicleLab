"""AR10 immutable, synthetic-only longitudinal evidence contracts.

Absolute acquisition times are decimal nanosecond strings (safe across JSON/JS).
Source scopes retain their original monotonic clocks. Statistical replication is
at recording level; no contract asserts independent physical experiments.
"""
from __future__ import annotations

import hashlib
import json
from typing import Annotated, Literal

from pydantic import Field, field_validator, model_validator

from .battery_records import BatteryInvestigation, BatteryScope, Direction
from .records import ConfigurationEpoch, RawRef, _Rec, utc_stamp

HISTORY_METHOD = "longitudinal-residual-1"
Fingerprint = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
AbsoluteNs = Annotated[str, Field(pattern=r"^(0|[1-9][0-9]{0,20})$")]
PartitionId = Annotated[str, Field(pattern=r"^hp-[0-9a-f]{64}$")]
BaselineId = Annotated[str, Field(pattern=r"^hb-[0-9a-f]{64}$")]


class _HistoryRecord(_Rec):
    @field_validator("*", mode="after")
    @classmethod
    def _text(cls, value, info):
        if info.field_name in {"label", "title", "declared_by", "accepted_by", "created_by", "rationale"}:
            if not value.strip():
                raise ValueError("operator metadata must not be whitespace-only")
        if info.field_name in {"created_utc", "accepted_utc"}:
            return utc_stamp(value)
        return value


def seal(record: _Rec, field: str, prefix: str) -> None:
    """Fill a new content ID, or verify every persisted payload field it binds."""
    payload = record.model_dump(mode="json", exclude={field})
    expected = prefix + hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":"),
                                                  allow_nan=False).encode()).hexdigest()
    if getattr(record, field) not in ("", expected):
        raise ValueError(f"{field} does not match its complete evidence payload")
    object.__setattr__(record, field, expected)


class HistoryPolicy(_Rec):
    method_version: Literal["longitudinal-residual-1"] = HISTORY_METHOD
    minimum_references: Literal[3] = 3
    maximum_windows: Literal[12] = 12
    minimum_cell_s: Literal[1.0] = 1.0
    minimum_matched_s: Literal[5.0] = 5.0
    minimum_scope_fraction: Literal[0.1] = 0.1
    weights: Literal["equal-reference-common-cells"] = "equal-reference-common-cells"
    center: Literal["equal-recording-mean"] = "equal-recording-mean"
    quantiles: Literal["linear-type-7"] = "linear-type-7"
    variability: Literal["sample-sd-of-complete-recording-scores"] = "sample-sd-of-complete-recording-scores"


class HistoryPartition(_HistoryRecord):
    format: Literal["toyotascan.history-partition"] = "toyotascan.history-partition"
    format_version: Literal[1] = 1
    partition_id: str = ""
    configuration: ConfigurationEpoch
    label: str = Field(min_length=1, max_length=120)
    declared_by: str = Field(min_length=1, max_length=120)
    rationale: str = Field(min_length=1, max_length=2000)
    created_utc: str
    maintenance_transition_required: Literal[True] | None = Field(
        default=None, exclude_if=lambda value: value is None,
        description="Present only on AR11 transition groups; a matching immutable reservation is mandatory.",
    )
    interpretation: Literal["Operator-declared unchanged vehicle/pack configuration; not independently verified."] = "Operator-declared unchanged vehicle/pack configuration; not independently verified."

    @model_validator(mode="after")
    def _valid(self):
        if not self.configuration.synthetic:
            raise ValueError("history currently supports synthetic configurations only")
        seal(self, "partition_id", "hp-")
        return self


class HistorySelection(_Rec):
    scope: BatteryScope
    expected_sha256: Fingerprint


class HistoryWindow(_Rec):
    window_id: str = ""
    partition_id: PartitionId
    acquisition_fingerprint: Fingerprint
    recording_start_utc_ns: AbsoluteNs
    recording_end_utc_ns: AbsoluteNs
    scope_start_utc_ns: AbsoluteNs
    scope_end_utc_ns: AbsoluteNs
    report: BatteryInvestigation

    @model_validator(mode="after")
    def _valid(self):
        a, b, c, d = map(int, (self.recording_start_utc_ns, self.scope_start_utc_ns,
                              self.scope_end_utc_ns, self.recording_end_utc_ns))
        if not a <= b < c <= d:
            raise ValueError("scope must lie within the complete recording time bounds")
        if c - b != self.report.scope.end_ns - self.report.scope.start_ns:
            raise ValueError("absolute scope duration differs from source monotonic scope")
        if self.report.source.integrity != "verified":
            raise ValueError("history requires complete verified recordings")
        seal(self, "window_id", "hw-")
        return self


class HistoryCell(_Rec):
    direction: Direction
    current_band: str
    soc_band: str
    temperature_band: str
    weight: float = Field(gt=0, le=1)

    @property
    def key(self) -> tuple[str, str, str, str]:
        return self.direction, self.current_band, self.soc_band, self.temperature_band


class HistorySupport(_Rec):
    window_id: str
    scope_s: float = Field(gt=0)
    matched_s: float = Field(ge=0)
    fraction: float = Field(ge=0, le=1)
    missing_cells: tuple[str, ...] = ()

    @model_validator(mode="after")
    def _valid(self):
        if self.matched_s > self.scope_s + 1e-8 or abs(self.fraction - self.matched_s / self.scope_s) > 1e-7:
            raise ValueError("history support must use the full requested scope")
        return self


class HistoryReferenceBlock(_Rec):
    block: int = Field(ge=1)
    recording_scores_mv: tuple[float, ...]
    center_mv: float
    minimum_mv: float
    q25_mv: float
    median_mv: float
    q75_mv: float
    maximum_mv: float
    sample_sd_mv: float = Field(ge=0)
    unmatched_center_mv: float


class AcceptedBaseline(_HistoryRecord):
    format: Literal["toyotascan.history-baseline"] = "toyotascan.history-baseline"
    format_version: Literal[1] = 1
    baseline_id: str = ""
    status: Literal["accepted"] = "accepted"
    title: str = Field(min_length=1, max_length=160)
    accepted_by: str = Field(min_length=1, max_length=120)
    rationale: str = Field(min_length=1, max_length=2000)
    accepted_utc: str
    reference_statement: Literal["Observed reference only; not a certified healthy battery."] = "Observed reference only; not a certified healthy battery."
    partition: HistoryPartition
    policy: HistoryPolicy = HistoryPolicy()
    references: tuple[HistoryWindow, ...] = Field(min_length=3, max_length=12)
    cells: tuple[HistoryCell, ...] = Field(min_length=1)
    support: tuple[HistorySupport, ...]
    blocks: tuple[HistoryReferenceBlock, ...]
    limitations: tuple[str, ...]
    health_claim_allowed: Literal[False] = False

    @model_validator(mode="after")
    def _valid(self):
        if any(w.partition_id != self.partition.partition_id or w.report.configuration != self.partition.configuration
               for w in self.references):
            raise ValueError("reference vehicle/configuration/manual partition differs")
        if len({c.key for c in self.cells}) != len(self.cells) or abs(sum(c.weight for c in self.cells) - 1) > 1e-10:
            raise ValueError("frozen cells must be unique with normalized weights")
        if any(abs(c.weight - 1 / len(self.cells)) > 1e-12 for c in self.cells):
            raise ValueError("method requires equal frozen reference-cell weights")
        distinct_recordings(self.references)
        if tuple(s.window_id for s in self.support) != tuple(w.window_id for w in self.references):
            raise ValueError("reference support rows must bind every reference in order")
        for s, w in zip(self.support, self.references):
            check_support(s, w)
            if s.missing_cells or s.matched_s < 5 or s.fraction < 0.1:
                raise ValueError("references must meet complete frozen support requirements")
        ids = self.references[0].report.block_ids
        if any(w.report.block_ids != ids for w in self.references) or tuple(b.block for b in self.blocks) != ids:
            raise ValueError("reference block identities differ")
        if any(len(b.recording_scores_mv) != len(self.references) for b in self.blocks):
            raise ValueError("reference scores must give each recording exactly one vote")
        seal(self, "baseline_id", "hb-")
        return self


class HistoryTargetBlock(_Rec):
    block: int = Field(ge=1)
    matched_mean_mv: float | None
    matched_delta_mv: float | None
    unmatched_mean_mv: float | None
    unmatched_delta_mv: float | None


class HistoryTarget(_Rec):
    window: HistoryWindow
    support: HistorySupport
    blocks: tuple[HistoryTargetBlock, ...]
    absence_reasons: tuple[str, ...]

    @model_validator(mode="after")
    def _valid(self):
        check_support(self.support, self.window)
        if tuple(b.block for b in self.blocks) != self.window.report.block_ids:
            raise ValueError("target block identities differ")
        for b in self.blocks:
            if (b.matched_mean_mv is None) != bool(self.absence_reasons) or (b.matched_delta_mv is None) != bool(self.absence_reasons):
                raise ValueError("matched values must be absent exactly when the target abstains")
            if (b.unmatched_mean_mv is None) != (b.unmatched_delta_mv is None):
                raise ValueError("unmatched mean and difference must be present together")
        if (self.support.missing_cells or self.support.matched_s < 5 or self.support.fraction < 0.1) and not self.absence_reasons:
            raise ValueError("inadequate support requires explicit abstention")
        return self


class HistoryComparison(_HistoryRecord):
    format: Literal["toyotascan.history-comparison"] = "toyotascan.history-comparison"
    format_version: Literal[1] = 1
    comparison_id: str = ""
    title: str = Field(min_length=1, max_length=160)
    created_by: str = Field(min_length=1, max_length=120)
    created_utc: str
    baseline: AcceptedBaseline
    targets: tuple[HistoryTarget, ...] = Field(min_length=1, max_length=12)
    limitations: tuple[str, ...]
    health_claim_allowed: Literal[False] = False

    @model_validator(mode="after")
    def _valid(self):
        windows = tuple(t.window for t in self.targets)
        distinct_recordings((*self.baseline.references, *windows))
        last = max(int(w.recording_end_utc_ns) for w in self.baseline.references)
        for w in windows:
            if (w.partition_id != self.baseline.partition.partition_id
                    or w.report.configuration != self.baseline.partition.configuration
                    or w.report.block_ids != self.baseline.references[0].report.block_ids):
                raise ValueError("target vehicle/configuration/manual partition/block identities differ")
            if int(w.recording_start_utc_ns) < last:
                raise ValueError("targets must start after all complete reference recordings end")
        seal(self, "comparison_id", "hc-")
        return self


class HistoryCandidate(_Rec):
    source: RawRef
    configuration: ConfigurationEpoch
    acquisition_fingerprint: Fingerprint
    recording_start_utc_ns: AbsoluteNs
    recording_end_utc_ns: AbsoluteNs
    scope_start_utc_ns: AbsoluteNs
    scope_end_utc_ns: AbsoluteNs
    scope: BatteryScope
    assigned_partition_id: str | None = None


class HistoryCatalogue(_Rec):
    candidates: tuple[HistoryCandidate, ...]
    excluded: dict[str, str]
    partitions: tuple[HistoryPartition, ...]
    limitations: tuple[str, ...]


class HistoryBaselineSummary(_Rec):
    baseline_id: BaselineId
    title: str
    partition_id: PartitionId
    vehicle_ref: str
    accepted_utc: str
    reference_count: int


class HistoryComparisonSummary(_Rec):
    comparison_id: str
    baseline_id: BaselineId
    title: str
    created_utc: str
    target_count: int
    abstaining_count: int


class HistoryIndex(_Rec):
    baselines: tuple[HistoryBaselineSummary, ...]
    comparisons: tuple[HistoryComparisonSummary, ...]


class HistoryPartitionRequest(_HistoryRecord):
    anchor: HistorySelection
    label: str = Field(min_length=1, max_length=120)
    declared_by: str = Field(min_length=1, max_length=120)
    rationale: str = Field(min_length=1, max_length=2000)


class HistoryBaselineRequest(_HistoryRecord):
    partition_id: PartitionId
    references: tuple[HistorySelection, ...] = Field(min_length=3, max_length=12)
    title: str = Field(min_length=1, max_length=160)
    accepted_by: str = Field(min_length=1, max_length=120)
    rationale: str = Field(min_length=1, max_length=2000)
    observed_reference_acknowledged: Literal[True]


class HistoryComparisonRequest(_HistoryRecord):
    partition_id: PartitionId
    targets: tuple[HistorySelection, ...] = Field(min_length=1, max_length=12)
    title: str = Field(min_length=1, max_length=160)
    created_by: str = Field(min_length=1, max_length=120)
    unchanged_configuration_acknowledged: Literal[True]


def check_support(support: HistorySupport, window: HistoryWindow) -> None:
    if support.window_id != window.window_id or abs(support.scope_s - window.report.scope.duration_s) > 1e-8:
        raise ValueError("support must name the exact window and full requested scope")


def distinct_recordings(windows: tuple[HistoryWindow, ...]) -> None:
    for keys in ((w.report.source.session_id for w in windows), (w.report.source.sha256 for w in windows),
                 (w.acquisition_fingerprint for w in windows)):
        if len(set(keys)) != len(windows):
            raise ValueError("history requires distinct source recordings and acquisition fingerprints")
    ordered = sorted(windows, key=lambda w: int(w.recording_start_utc_ns))
    if any(int(a.recording_end_utc_ns) > int(b.recording_start_utc_ns) for a, b in zip(ordered, ordered[1:])):
        raise ValueError("whole recording intervals must not overlap")
