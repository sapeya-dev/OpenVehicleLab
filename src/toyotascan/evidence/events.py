"""Raw-backed event evidence and append-only case/event associations."""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Literal

from pydantic import Field, model_validator

from toyotascan.contracts import SessionEvent
from toyotascan.session.events import EventWindow, digest

from .cases import DiagnosticCase
from .records import _Rec
from .trip import read_evidence
from .timeline import split_segments


class EventEvidence(_Rec):
    format: Literal["toyotascan.event-evidence"] = "toyotascan.event-evidence"
    format_version: Literal[1] = 1
    raw_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    raw_integrity: Literal["verified", "unterminated"]
    event_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    window: EventWindow
    health_claim_allowed: Literal[False] = False

    @model_validator(mode="after")
    def _hash(self):
        if digest(self.window) != self.event_sha256:
            raise ValueError("event hash differs from its recorded content")
        return self


class CaseEventLink(_Rec):
    format: Literal["toyotascan.case-event"] = "toyotascan.case-event"
    format_version: Literal[1] = 1
    case_id: str = Field(pattern=r"^case-[a-f0-9]{24}$")
    window_id: str = Field(pattern=r"^window-[a-f0-9]{24}$")
    role: Literal["symptom", "comparison"]
    evidence: EventEvidence


def validate_case_link(case: DiagnosticCase, link: CaseEventLink) -> None:
    window = next((w for w in case.windows if w.window_id == link.window_id), None)
    if window is None or link.case_id != case.case_id:
        raise ValueError("event association references another case window")
    spec, event = window.spec, link.evidence.window
    if (link.role != spec.role or link.evidence.raw_sha256 != window.raw_sha256
            or event.session_id != spec.session_id or event.connection_epoch != spec.connection_epoch
            or not event.start_ns <= spec.start_ns < spec.end_ns <= event.end_ns):
        raise ValueError("event association differs from case role, source or interval")


def recorded_windows(recording) -> list[EventWindow]:
    windows = []
    seen = set()
    segments = {s.epoch: s for s in split_segments(recording.header.session_id, recording.records)}
    for r in recording.records:
        if not isinstance(r, SessionEvent) or r.kind != "event_window":
            continue
        window = EventWindow.model_validate_json(r.detail or "{}")
        segment = segments.get(window.connection_epoch)
        if window.session_id != recording.header.session_id or window.connection_epoch != r.epoch:
            raise ValueError("event belongs to another session or epoch")
        if window.finalized_ns > r.monotonic_ns or window.trigger_ns > r.monotonic_ns:
            raise ValueError("event marker predates its evidence")
        if segment is None or not segment.start_ns <= window.start_ns <= window.end_ns <= segment.end_ns:
            raise ValueError("event crosses its connection epoch boundary")
        expected_kind = "synthetic" if recording.header.vehicle.synthetic else "vehicle"
        if window.source_kind != expected_kind:
            raise ValueError("event source differs from recording")
        if window.event_id in seen:
            raise ValueError("duplicate event identity")
        seen.add(window.event_id)
        windows.append(window)
    return windows


def event_evidence(path: Path, expected_sha256: str | None = None) -> list[EventEvidence]:
    rec, sha = read_evidence(path, expected_sha256)
    return [EventEvidence(raw_sha256=sha, raw_integrity=rec.integrity, event_sha256=digest(w), window=w)
            for w in recorded_windows(rec)]


def case_event_links(case: DiagnosticCase, paths: dict[str, Path], selection: dict[str, str]) -> list[CaseEventLink]:
    out = []
    for role, event_id in selection.items():
        window = next((w for w in case.windows if w.spec.role == role), None)
        if window is None:
            raise ValueError("event role has no case window")
        events = event_evidence(paths[window.spec.session_id], window.raw_sha256)
        event = next((e for e in events if e.window.event_id == event_id), None)
        if event is None:
            raise ValueError("event is not recorded in the selected window's source")
        e, s = event.window, window.spec
        if (s.connection_epoch != e.connection_epoch or
                not e.start_ns <= s.start_ns < s.end_ns <= e.end_ns):
            raise ValueError("case window must be a nonempty subset of its event in the same epoch")
        link = CaseEventLink(case_id=case.case_id, window_id=window.window_id, role=role, evidence=event)
        validate_case_link(case, link)
        out.append(link)
    return out


class EventStore:
    """Separate associations keep existing case v1 bytes and hashes unchanged."""
    def __init__(self, sessions_dir: Path):
        self.directory = sessions_dir

    def _save(self, folder: str, prefix: str, suffix: str, value) -> Path:
        directory = self.directory / folder
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / f"{prefix}.{digest(value)[:24]}.{suffix}.json"
        data = value.model_dump_json(indent=1)
        try:
            with path.open("x", encoding="utf-8") as f:
                f.write(data)
        except FileExistsError:
            if path.read_text() != data:
                raise ValueError("existing evidence snapshot differs") from None
        return path

    def save_event(self, evidence: EventEvidence) -> Path:
        return self._save("events", evidence.window.event_id, "event", evidence)

    def save_link(self, link: CaseEventLink) -> Path:
        self.save_event(link.evidence)
        return self._save("case-events", link.case_id, "case-event", link)

    def links(self, case_id: str) -> list[CaseEventLink]:
        if not re.fullmatch(r"case-[a-f0-9]{24}", case_id):
            raise ValueError("invalid case identifier")
        result = []
        for p in sorted((self.directory / "case-events").glob(f"{case_id}.*.case-event.json")):
            link = CaseEventLink.model_validate_json(p.read_text())
            expected = f"{case_id}.{digest(link)[:24]}.case-event.json"
            if p.name != expected or link.case_id != case_id:
                raise ValueError("case event association hash differs")
            result.append(link)
        return result
