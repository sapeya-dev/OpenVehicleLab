"""B16: redaction and data exports.

Redaction fails closed: after transforming a session, every output line is
searched for each identifier (ASCII and hex, any case). If one survives,
nothing is written.

CSV export guards against spreadsheet formula injection in text cells.
"""

from __future__ import annotations

import csv
import io
import json
from pathlib import Path

from toyotascan.contracts import Exchange, Finding, IdentityReport, Measurement

from .session_file import REDACTED, PrivacyInfo, SessionRecording, SessionWriter, read_session


class RedactionError(Exception):
    pass


def identifiers_in(recording: SessionRecording, extra: tuple[str, ...] = ()) -> list[str]:
    ids = set(extra)
    if recording.header.vehicle.vin:
        ids.add(recording.header.vehicle.vin)
    for r in recording.records:
        if isinstance(r, IdentityReport) and r.kind == "vin":
            ids.update(v for v in r.values if v and v != REDACTED)
    return sorted(i for i in ids if len(i) >= 6)


def _forms(identifier: str) -> list[str]:
    raw = identifier.encode("ascii", errors="ignore")
    hx = raw.hex()
    spaced = " ".join(hx[i:i + 2] for i in range(0, len(hx), 2))
    return [identifier, identifier.lower(), hx, hx.upper(), spaced, spaced.upper()]


def _contains(text: str, identifiers: list[str]) -> str | None:
    for ident in identifiers:
        for form in _forms(ident):
            if form and form in text:
                return ident
    return None


def redact_recording(recording: SessionRecording, extra_identifiers: tuple[str, ...] = ()):
    """Return (header, records) with identifiers removed. Raises RedactionError
    if an identifier would survive."""
    idents = identifiers_in(recording, extra_identifiers)
    h = recording.header
    vehicle = h.vehicle.model_copy(update={"vin": None})
    if _contains(vehicle.pseudonym, idents):
        vehicle = vehicle.model_copy(update={"pseudonym": "redacted-vehicle"})
    session_id = h.session_id if not _contains(h.session_id, idents) else "redacted-session"
    header = h.model_copy(update={
        "vehicle": vehicle, "session_id": session_id,
        "privacy": PrivacyInfo(contains_vin=False, contains_location=False, redacted=True),
    })
    out = []
    for r in recording.records:
        if isinstance(r, IdentityReport) and r.kind == "vin" and r.values:
            r = r.model_copy(update={"values": (REDACTED,)})
        elif isinstance(r, Exchange):
            payload = r.response_payload
            changed = False
            if payload:
                for ident in idents:
                    hx = ident.encode("ascii", errors="ignore").hex().upper()
                    if hx in payload:
                        payload = payload.replace(hx, ("2A" * len(ident)))  # '*'
                        changed = True
            raw = r.raw_adapter_text
            if raw is not None and (changed or _contains(raw.replace(" ", ""), idents) or _contains(raw, idents)):
                raw = None
                changed = True
            if changed:
                r = r.model_copy(update={"response_payload": payload, "raw_adapter_text": raw,
                                         "detail": ((r.detail + "; ") if r.detail else "") + "identifier redacted"})
        if hasattr(r, "provenance") and r.provenance.session_id != session_id:
            r = r.model_copy(update={"provenance": r.provenance.model_copy(update={"session_id": session_id})})
        out.append(r)
    # Fail closed: nothing identifying may remain anywhere.
    for line in [header.model_dump_json()] + [r.model_dump_json() for r in out]:
        flat = line.replace(" ", "")
        hit = _contains(line, idents) or _contains(flat, idents)
        if hit:
            raise RedactionError("identifier still present after redaction")
    return header, out


def write_redacted(src: str | Path, dst: str | Path, extra_identifiers: tuple[str, ...] = ()) -> Path:
    rec = read_session(src)
    header, records = redact_recording(rec, extra_identifiers)
    dst = Path(dst)
    with SessionWriter(dst, header) as w:
        for r in records:
            w.write(r)
    return dst


_FORMULA_START = ("=", "+", "-", "@", "\t", "\r")


def csv_safe(cell) -> str | float | int:
    if isinstance(cell, (int, float)) or cell is None:
        return "" if cell is None else cell
    text = str(cell)
    return "'" + text if text.startswith(_FORMULA_START) else text


CSV_COLUMNS = ("t_s", "wall_utc", "record", "signal_or_rule", "value", "unit", "quality", "reasons", "evidence",
               "kind", "source_mode", "epoch", "exchange_seq", "sweep_id")


def export_csv(recording: SessionRecording, redact: bool = True) -> str:
    records = redact_recording(recording)[1] if redact else recording.records
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(CSV_COLUMNS)
    mode = recording.header.source_mode.value
    for r in records:
        if isinstance(r, Measurement):
            row = (r.timestamps.response_completed_monotonic_ns / 1e9, r.timestamps.received_utc, "measurement",
                   r.signal_id, r.value, r.unit, r.quality.value, "; ".join(r.quality_reasons), r.evidence.value,
                   r.kind.value, mode, r.provenance.epoch, r.exchange_seq, r.sweep_id)
        elif isinstance(r, Finding):
            row = (r.t_ns / 1e9, "", f"finding:{r.state}", r.rule_id, r.value, r.unit,
                   f"proposed={r.proposed.value} assessment={r.assessment.value}", r.explanation, r.basis, "rule",
                   mode, r.epoch, None, None)
        else:
            continue
        w.writerow([csv_safe(c) for c in row])
    return buf.getvalue()


def export_json(recording: SessionRecording, redact: bool = True) -> str:
    header, records = redact_recording(recording) if redact else (recording.header, recording.records)
    doc = {
        "format": "toyotascan.export", "format_version": 1,
        "source_mode": header.source_mode.value,
        "evidence_note": "simulation data is synthetic and is not vehicle evidence"
        if header.source_mode.value == "simulation" else "per-record evidence fields apply",
        "integrity": recording.integrity,
        "header": header.model_dump(mode="json"),
        "footer": recording.footer.model_dump(mode="json") if recording.footer else None,
        "records": [r.model_dump(mode="json") for r in records],
    }
    return json.dumps(doc, indent=1)
