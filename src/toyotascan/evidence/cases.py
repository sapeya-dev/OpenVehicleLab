"""Initial diagnostic cases: immutable window evidence and a bounded comparison.

No diagnostic or vehicle operation is performed here. A 'comparison' window is
operator-selected counterevidence, never a certificate that the car is healthy.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Literal

from pydantic import Field, model_validator

from . import timeline as tl
from .records import DerivationManifest, FeatureResult, InputRef, Exclusion, _Rec, content_digest
from .trip import read_evidence

WINDOW_VERSION = "window-1"


class WindowSpec(_Rec):
    session_id: str = Field(min_length=1, max_length=200)
    connection_epoch: int = Field(ge=1)
    start_ns: int = Field(ge=0)
    end_ns: int = Field(gt=0)
    role: Literal["symptom", "comparison"]
    label: str = Field(min_length=1, max_length=120)

    @model_validator(mode="after")
    def _range(self):
        if not 0 < self.end_ns - self.start_ns <= 3_600_000_000_000:
            raise ValueError("evidence window must be positive and at most one hour")
        return self


class CurrentStratum(_Rec):
    band: str
    eligible_s: float = Field(gt=0)
    spread_mean_v: float


class WindowEvidence(_Rec):
    window_id: str
    spec: WindowSpec
    raw_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    derivation_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    vehicle_ref: str
    configuration_epoch_id: str
    source_kind: Literal["synthetic", "vehicle"]
    method_version: Literal["window-1"] = WINDOW_VERSION
    features: tuple[FeatureResult, ...]
    strata: tuple[CurrentStratum, ...]
    exchange_seqs: tuple[int, ...]
    health_claim_allowed: Literal[False] = False


class Comparison(_Rec):
    symptom_window_id: str
    comparison_window_id: str
    unmatched_delta_v: float | None
    matched_delta_v: float | None
    common_bands: tuple[str, ...]
    symptom_common_fraction: float = Field(ge=0, le=1)
    comparison_common_fraction: float = Field(ge=0, le=1)
    absence_reason: str | None
    method: str = "Equal weight per shared signed-current band; duration-weighted mean inside each band"
    limitation: str = "Current bands only: temperature and SOC are not matched. This is descriptive evidence, not a cause or health assessment."


class DiagnosticCase(_Rec):
    format: Literal["toyotascan.case"] = "toyotascan.case"
    format_version: Literal[1] = 1
    case_id: str
    title: str = Field(min_length=1, max_length=160)
    complaint: str = Field(min_length=1, max_length=2000)
    hypothesis: str = Field(default="", max_length=2000)
    next_test: str = Field(default="", max_length=2000)
    outcome: str = Field(default="Unresolved; no repair or diagnosis established.", max_length=2000)
    status: Literal["investigating"] = "investigating"
    vehicle_ref: str
    configuration_epoch_id: str
    source_kind: Literal["synthetic", "vehicle"]
    windows: tuple[WindowEvidence, ...] = Field(min_length=2, max_length=2)
    comparison: Comparison
    health_claim_allowed: Literal[False] = False

    @model_validator(mode="after")
    def _scope(self):
        if {w.spec.role for w in self.windows} != {"symptom", "comparison"}:
            raise ValueError("case requires one symptom and one comparison window")
        if len({w.window_id for w in self.windows}) != 2:
            raise ValueError("case windows must be distinct")
        for w in self.windows:
            if (w.vehicle_ref, w.configuration_epoch_id, w.source_kind) != (
                    self.vehicle_ref, self.configuration_epoch_id, self.source_kind):
                raise ValueError("case cannot mix vehicles, configurations or source kinds")
        by_role = {w.spec.role: w.window_id for w in self.windows}
        if (self.comparison.symptom_window_id, self.comparison.comparison_window_id) != (
                by_role["symptom"], by_role["comparison"]):
            raise ValueError("comparison must reference this case's windows")
        return self


def _band(current: float) -> str:
    if current < -20:
        return "charge >20 A"
    if current < -2:
        return "charge 2–20 A"
    if current <= 2:
        return "near zero ±2 A"
    if current <= 20:
        return "discharge 2–20 A"
    return "discharge >20 A"


def window_evidence(man: DerivationManifest, path: Path, spec: WindowSpec) -> WindowEvidence:
    raw = next((r for r in man.raw if r.session_id == spec.session_id), None)
    if raw is None:
        raise ValueError("raw recording changed or is outside this derivation")
    rec, _ = read_evidence(path, raw.sha256)
    if rec.header.session_id != spec.session_id:
        raise ValueError("session identity differs from requested window")
    seg = next((s for s in tl.split_segments(spec.session_id, rec.records)
                if s.epoch == spec.connection_epoch), None)
    if seg is None or not seg.start_ns <= spec.start_ns < spec.end_ns <= seg.end_ns:
        raise ValueError("window must stay inside one session and connection epoch")
    scope = (spec.end_ns - spec.start_ns) / 1e9
    selected = [(spec.start_ns, spec.end_ns)]
    current = tl.restrict(tl.held(seg.samples.get("hv_battery.current", []), seg), selected)
    spread = tl.restrict(tl.battery_series(seg, "spread"), selected)
    features = []
    for fid, series, unit, inputs in (
        ("battery.spread_mean", spread, "V", tuple(f"hv_battery.block_voltage.{i:02d}" for i in range(1, 18))),
        ("battery.current_mean", current, "A", ("hv_battery.current",)),
        ("battery.soc_mean", tl.restrict(tl.held(seg.samples.get("hv_battery.soc", []), seg), selected), "%", ("hv_battery.soc",)),
        ("engine.coolant_mean", tl.restrict(tl.held(seg.samples.get("engine.coolant_temperature", []), seg), selected), "degC", ("engine.coolant_temperature",)),
    ):
        st = tl.Stats(); st.add(series)
        features.append(FeatureResult(
            feature_id=fid, method="duration-weighted window mean", method_version=WINDOW_VERSION,
            unit=unit, value=st.mean, absence_reason=None if st.mean is not None else "no eligible inputs",
            scope=f"{spec.session_id}/{spec.connection_epoch}:{spec.start_ns}..{spec.end_ns}",
            inputs=tuple(InputRef(session_id=spec.session_id, sha256=raw.sha256, signal_id=s) for s in inputs),
            scope_s=scope, eligible_s=st.eligible_s, coverage=min(1.0, st.eligible_s / scope), samples=len(series),
            interpolation="hold_until_deadline", alignment=tl.ALIGNMENT_RULE,
            uncertainty="Held values within declared freshness; battery spread requires complete atomic synthetic sweeps",
            exclusions=(Exclusion(reason="inputs_missing_or_ineligible", seconds=max(0, scope - st.eligible_s)),)))
    strata: dict[str, tl.Stats] = {}
    # Intersections carry the spread value; the current at that interval decides its stratum.
    for a in current:
        joined = tl.intersect([a], spread, lambda _i, v: v)
        strata.setdefault(_band(a.value), tl.Stats()).add(joined)
    # Include the preceding observation that can anchor a hold at the left
    # boundary, plus observations/invalidation inside the half-open window.
    sequences = set()
    input_signals = {ref.signal_id for feature in features for ref in feature.inputs}
    for sid in input_signals:
        ms = seg.samples.get(sid, [])
        prior = next((m for m in reversed(ms) if tl.t_of(m) < spec.start_ns), None)
        selected_samples = [m for m in ms if spec.start_ns <= tl.t_of(m) < spec.end_ns]
        for m in ([prior] if prior is not None else []) + selected_samples:
            if m.exchange_seq is not None:
                sequences.add(m.exchange_seq)
    payload = dict(spec=spec, raw_sha256=raw.sha256, derivation_sha256=man.digest(),
                   vehicle_ref=man.trip.vehicle_ref, configuration_epoch_id=man.configuration.epoch_id,
                   source_kind=man.source_kind, features=tuple(features), exchange_seqs=tuple(sorted(sequences)),
                   strata=tuple(CurrentStratum(band=band, eligible_s=s.eligible_s, spread_mean_v=s.mean)
                                for band, s in sorted(strata.items()) if s.eligible_s > 0))
    provisional = WindowEvidence(window_id="pending", **payload)
    return provisional.model_copy(update={"window_id": "window-" + content_digest(provisional)[:24]})


def compare_windows(symptom: WindowEvidence, comparison: WindowEvidence) -> Comparison:
    if (symptom.vehicle_ref, symptom.configuration_epoch_id, symptom.source_kind) != (
            comparison.vehicle_ref, comparison.configuration_epoch_id, comparison.source_kind):
        raise ValueError("comparison requires the same vehicle, configuration and source kind")
    a = {s.band: s for s in symptom.strata}; b = {s.band: s for s in comparison.strata}
    common = sorted(a.keys() & b.keys())
    def mean(rows):
        total = sum(s.eligible_s for s in rows.values())
        return sum(s.spread_mean_v * s.eligible_s for s in rows.values()) / total if total else None
    ma, mb = mean(a), mean(b)
    def fraction(rows):
        total = sum(s.eligible_s for s in rows.values())
        return sum(rows[k].eligible_s for k in common) / total if total else 0.0
    return Comparison(symptom_window_id=symptom.window_id, comparison_window_id=comparison.window_id,
                      unmatched_delta_v=ma - mb if ma is not None and mb is not None else None,
                      matched_delta_v=sum(a[k].spread_mean_v - b[k].spread_mean_v for k in common) / len(common) if common else None,
                      common_bands=tuple(common), symptom_common_fraction=fraction(a), comparison_common_fraction=fraction(b),
                      absence_reason=None if common else "No common current bands with eligible spread observations")


def make_case(man: DerivationManifest, paths: dict[str, Path], specs: list[WindowSpec], *, title: str,
              complaint: str, hypothesis: str = "", next_test: str = "", outcome: str = "Unresolved; no repair or diagnosis established.") -> DiagnosticCase:
    windows = tuple(window_evidence(man, paths[s.session_id], s) for s in specs)
    roles = {w.spec.role: w for w in windows}
    if set(roles) != {"symptom", "comparison"} or len(windows) != 2:
        raise ValueError("select one symptom and one comparison window")
    a, b = roles["symptom"].spec, roles["comparison"].spec
    if a.session_id == b.session_id and a.connection_epoch == b.connection_epoch and max(a.start_ns, b.start_ns) < min(a.end_ns, b.end_ns):
        raise ValueError("symptom and comparison windows must not overlap")
    case = DiagnosticCase(case_id="pending", title=title, complaint=complaint, hypothesis=hypothesis,
                          next_test=next_test, outcome=outcome, vehicle_ref=man.trip.vehicle_ref,
                          configuration_epoch_id=man.configuration.epoch_id, source_kind=man.source_kind,
                          windows=windows, comparison=compare_windows(roles["symptom"], roles["comparison"]))
    return case.model_copy(update={"case_id": "case-" + content_digest(case)[:24]})


class CaseStore:
    """Content-addressed immutable snapshots; a changed case creates a new revision."""
    def __init__(self, directory: Path):
        self.directory = directory

    def _path(self, case_id: str) -> Path:
        if not re.fullmatch(r"case-[a-f0-9]{24}", case_id):
            raise ValueError("invalid case identifier")
        return self.directory / f"{case_id}.case.json"

    def save(self, case: DiagnosticCase) -> Path:
        path = self._path(case.case_id)
        self.directory.mkdir(parents=True, exist_ok=True)
        data = case.model_dump_json(indent=1)
        try:
            with path.open("x", encoding="utf-8") as f:
                f.write(data)
        except FileExistsError:
            if path.read_text() != data:
                raise ValueError("existing case evidence differs") from None
        return path

    def read(self, case_id: str) -> DiagnosticCase:
        case = DiagnosticCase.model_validate_json(self._path(case_id).read_text())
        expected = "case-" + content_digest(case.model_copy(update={"case_id": "pending"}))[:24]
        if expected != case.case_id or case.case_id != case_id:
            raise ValueError("case content hash does not match")
        return case

    def list(self) -> list[dict]:
        return [dict(case_id=c.case_id, title=c.title, source_kind=c.source_kind, vehicle_ref=c.vehicle_ref)
                for p in sorted(self.directory.glob("*.case.json")) for c in [self.read(p.name.removesuffix(".case.json"))]]
