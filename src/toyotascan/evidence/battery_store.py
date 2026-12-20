"""Immutable battery attachments preserve case-v1 and raw recording bytes."""
from __future__ import annotations

import re
from pathlib import Path

from .battery_records import BatteryCaseEvidence, BatteryScope, battery_digest
from .cases import DiagnosticCase


def validate_battery_case(case: DiagnosticCase, evidence: BatteryCaseEvidence) -> None:
    if evidence.case_id != case.case_id or evidence.case_sha256 != battery_digest(case):
        raise ValueError("battery attachment belongs to another case snapshot")
    for role, report, window_id in (
        ("comparison", evidence.comparison, evidence.comparison_window_id),
        ("symptom", evidence.symptom, evidence.symptom_window_id),
    ):
        window = next((w for w in case.windows if w.spec.role == role), None)
        if window is None or window.window_id != window_id:
            raise ValueError("battery attachment belongs to another case window")
        expected = BatteryScope(session_id=window.spec.session_id, connection_epoch=window.spec.connection_epoch,
                                start_ns=window.spec.start_ns, end_ns=window.spec.end_ns)
        if report.scope != expected or report.source.sha256 != window.raw_sha256:
            raise ValueError("battery attachment source or bounds differ from the case")
        if report.configuration.vehicle_ref != case.vehicle_ref:
            raise ValueError("battery attachment vehicle differs from the case")
        if report.configuration.epoch_id != case.configuration_epoch_id:
            raise ValueError("battery attachment configuration differs from the case")
        if not report.configuration.synthetic or case.source_kind != "synthetic" or window.source_kind != "synthetic":
            raise ValueError("battery attachment source kind differs from the case")
    if evidence.comparison.configuration != evidence.symptom.configuration:
        raise ValueError("battery comparison configurations differ")
    # Recheck numerical comparison on readback as well as its content-addressed
    # filename. An attachment cannot silently substitute a different assessment.
    from .battery import compare_battery
    if compare_battery(evidence.comparison, evidence.symptom) != evidence.assessment:
        raise ValueError("battery comparison differs from its source evidence")


def make_battery_case(case: DiagnosticCase, paths: dict[str, Path]) -> BatteryCaseEvidence:
    from .battery import compare_battery, investigate_battery
    reports, windows = {}, {}
    for window in case.windows:
        s = window.spec
        if s.session_id not in paths:
            raise ValueError("case source is unavailable")
        reports[s.role] = investigate_battery(
            paths[s.session_id], BatteryScope(session_id=s.session_id, connection_epoch=s.connection_epoch,
                                             start_ns=s.start_ns, end_ns=s.end_ns), window.raw_sha256)
        windows[s.role] = window.window_id
    result = BatteryCaseEvidence(case_id=case.case_id, case_sha256=battery_digest(case),
                                 comparison_window_id=windows["comparison"], symptom_window_id=windows["symptom"],
                                 comparison=reports["comparison"], symptom=reports["symptom"],
                                 assessment=compare_battery(reports["comparison"], reports["symptom"]))
    validate_battery_case(case, result)
    return result


class BatteryStore:
    def __init__(self, sessions_dir: Path):
        self.directory = Path(sessions_dir) / "case-battery"

    @staticmethod
    def _no_links(path: Path) -> None:
        if any(p.is_symlink() for p in (path, *path.parents)):
            raise ValueError("battery evidence path must not contain symlinks")

    def save(self, case: DiagnosticCase, evidence: BatteryCaseEvidence) -> Path:
        validate_battery_case(case, evidence)
        self._no_links(self.directory)
        self.directory.mkdir(parents=True, exist_ok=True)
        path = self.directory / f"{case.case_id}.{battery_digest(evidence)[:24]}.battery-case.json"
        self._no_links(path)
        data = evidence.model_dump_json(indent=1)
        try:
            with path.open("x", encoding="utf-8") as stream:
                stream.write(data)
        except FileExistsError:
            if path.read_text() != data:
                raise ValueError("existing battery evidence snapshot differs") from None
        return path

    def read(self, case: DiagnosticCase) -> list[BatteryCaseEvidence]:
        if not re.fullmatch(r"case-[a-f0-9]{24}", case.case_id):
            raise ValueError("invalid case identity")
        self._no_links(self.directory)
        out = []
        for path in sorted(self.directory.glob(f"{case.case_id}.*.battery-case.json")):
            self._no_links(path)
            evidence = BatteryCaseEvidence.model_validate_json(path.read_text())
            expected = f"{case.case_id}.{battery_digest(evidence)[:24]}.battery-case.json"
            if path.name != expected:
                raise ValueError("battery evidence content digest differs")
            validate_battery_case(case, evidence)
            out.append(evidence)
        return out
