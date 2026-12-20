"""B04: raw session recording format.

A session file is JSON Lines (optionally gzip-compressed with a fixed
mtime so identical sessions produce identical bytes):

    header        session identity, provenance, privacy declaration
    exchange*     every transport transaction, success or failure
    measurement*  normalized values derived from those exchanges
    battery_sweep*
    event*        connection, epoch and freshness transitions
    footer        record count and SHA-256 of every preceding line

A missing footer means the recorder did not close cleanly (crash, power
loss, disk full). The reader still returns every complete line and reports
the file as unterminated rather than failing.
"""

from __future__ import annotations

import gzip
import hashlib
import io
import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import IO, Annotated, Literal, Union

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError, model_validator

from toyotascan.contracts import (
    BatterySweep,
    DtcReport,
    Exchange,
    Finding,
    IdentityReport,
    Measurement,
    MonitorStatusReport,
    SessionEvent,
    SourceMode,
    SupportedPidReport,
)

FORMAT_NAME = "toyotascan.session"


class RecordingFailed(Exception):
    """The session file could not be written (e.g. disk full)."""

FORMAT_VERSION = 1


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class AdapterInfo(_Frozen):
    kind: str
    identity: str | None = None
    firmware: str | None = None
    firmware_hash: str | None = None


class SimulatorInfo(_Frozen):
    scenario: str
    seed: int
    version: str


class VehicleInfo(_Frozen):
    pseudonym: str
    vin: str | None = Field(default=None, description="Full VIN; private local records only")
    synthetic: bool


class PrivacyInfo(_Frozen):
    contains_vin: bool
    contains_location: bool = False
    redacted: bool = False


class SessionHeader(_Frozen):
    record: Literal["header"] = "header"
    format: Literal["toyotascan.session"] = FORMAT_NAME
    format_version: Literal[1] = FORMAT_VERSION
    session_id: str
    source_mode: SourceMode
    created_utc: str
    wall_clock_origin_utc: str
    profile_id: str
    profile_version: str
    profile_hash: str
    decoder_version: str
    adapter: AdapterInfo
    simulator: SimulatorInfo | None = None
    vehicle: VehicleInfo
    privacy: PrivacyInfo

    @model_validator(mode="after")
    def _privacy_consistent(self) -> SessionHeader:
        if (self.vehicle.vin is not None) != self.privacy.contains_vin:
            raise ValueError("privacy.contains_vin must match whether vehicle.vin is present")
        if self.privacy.redacted and self.privacy.contains_vin:
            raise ValueError("a redacted session cannot contain a VIN")
        if self.source_mode is SourceMode.SIMULATION and (self.simulator is None or not self.vehicle.synthetic):
            raise ValueError("simulation sessions need simulator info and a synthetic vehicle")
        if self.source_mode is SourceMode.REPLAY:
            raise ValueError("a recording stores the acquiring mode; replay does not record new sessions")
        return self


class SessionFooter(_Frozen):
    record: Literal["footer"] = "footer"
    records: int = Field(ge=1, description="Lines before the footer, header included")
    sha256: str
    ended_cleanly: bool
    end_reason: str
    identifiers_recorded: tuple[Literal["vin"], ...] = Field(
        default=(), description="Private identifiers that appeared in records after the header was written"
    )


BodyRecord = Union[
    Exchange,
    Measurement,
    BatterySweep,
    SessionEvent,
    DtcReport,
    SupportedPidReport,
    IdentityReport,
    MonitorStatusReport,
    Finding,
]
_body_adapter: TypeAdapter[BodyRecord] = TypeAdapter(
    Annotated[BodyRecord, Field(discriminator="record")]
)


def _dump(model: BaseModel) -> bytes:
    return (model.model_dump_json() + "\n").encode("utf-8")




REDACTED = "[redacted]"


class SessionWriter:
    """Append-only writer. Use as a context manager."""

    def __init__(self, path: str | os.PathLike, header: SessionHeader):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._raw: IO[bytes] = open(self.path, "xb")  # never overwrite an existing session
        self._fh: IO[bytes] = (
            gzip.GzipFile(filename="", mode="wb", fileobj=self._raw, mtime=0)  # type: ignore[assignment]
            if self.path.suffix == ".gz"
            else self._raw
        )
        self._hash = hashlib.sha256()
        self._count = 0
        self._closed = False
        self._identifiers: set[str] = set()
        self.failed: str | None = None
        self._write_line(_dump(header))

    @classmethod
    def to_stream(cls, fh: IO[bytes], header: SessionHeader) -> SessionWriter:
        """Write an uncompressed session to an open binary stream (exports)."""
        self = cls.__new__(cls)
        self.path = None
        self._raw = fh
        self._fh = fh
        self._hash = hashlib.sha256()
        self._count = 0
        self._closed = False
        self._identifiers = set()
        self.failed = None
        self._write_line(_dump(header))
        return self

    def _write_line(self, line: bytes) -> None:
        self._fh.write(line)
        self._hash.update(line)
        self._count += 1

    def write(self, record: BodyRecord) -> None:
        if self._closed:
            raise RuntimeError("session already closed")
        if self.failed:
            raise RecordingFailed(self.failed)
        if isinstance(record, IdentityReport) and record.kind == "vin" and any(
                v != REDACTED for v in record.values):
            self._identifiers.add("vin")
        line = _dump(record)
        try:
            self._write_line(line)
        except OSError as e:
            self.failed = f"{type(e).__name__}: {e}"
            raise RecordingFailed(self.failed) from e

    def flush(self) -> None:
        self._fh.flush()

    def close(self, end_reason: str = "stopped", ended_cleanly: bool = True) -> SessionFooter:
        if self._closed:
            raise RuntimeError("session already closed")
        if self.failed:
            # Never claim a clean end for a file whose writes failed.
            self.abandon()
            raise RecordingFailed(self.failed)
        footer = SessionFooter(records=self._count, sha256=self._hash.hexdigest(), ended_cleanly=ended_cleanly,
                               end_reason=end_reason, identifiers_recorded=tuple(sorted(self._identifiers)))
        self._fh.write(_dump(footer))
        self._finish(sync=True)
        return footer

    def _finish(self, sync: bool) -> None:
        if self._fh is not self._raw:
            self._fh.close()  # writes the gzip trailer; leaves the raw file open
        self._raw.flush()
        if self.path is None:  # caller owns the stream
            self._closed = True
            return
        if sync:
            os.fsync(self._raw.fileno())
        self._raw.close()
        self._closed = True

    def abandon(self) -> None:
        """Close without a footer (crash simulation, or after a failed write)."""
        try:
            self._fh.flush()
        except OSError:
            pass
        try:
            self._finish(sync=False)
        except OSError:
            self._closed = True

    def __enter__(self) -> SessionWriter:
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        if self._closed:
            return
        if self.failed:
            self.abandon()
        elif exc_type is None:
            self.close()
        else:
            self.close(end_reason=f"error: {exc_type.__name__}", ended_cleanly=False)


Integrity = Literal["verified", "unterminated", "hash_mismatch", "corrupt"]


@dataclass
class SessionRecording:
    header: SessionHeader
    records: list[BodyRecord] = field(default_factory=list)
    footer: SessionFooter | None = None
    integrity: Integrity = "unterminated"
    notes: list[str] = field(default_factory=list)

    def of_type(self, cls: type) -> list:
        return [r for r in self.records if isinstance(r, cls)]

    @property
    def contains_vin(self) -> bool:
        footer_vin = self.footer is not None and "vin" in self.footer.identifiers_recorded
        recorded_vin = any(isinstance(r, IdentityReport) and r.kind == "vin" and any(v != REDACTED for v in r.values)
                           for r in self.records)
        return self.header.privacy.contains_vin or footer_vin or recorded_vin


def read_session(path: str | os.PathLike) -> SessionRecording:
    path = Path(path)
    return read_session_bytes(path.read_bytes(), compressed=path.suffix == ".gz", source=str(path))


def read_session_bytes(data: bytes, *, compressed: bool = False, source: str = "<bytes>") -> SessionRecording:
    """Parse one captured byte snapshot, so its external hash and records agree."""
    if compressed:
        try:
            data = gzip.decompress(data)
        except (EOFError, gzip.BadGzipFile, OSError):
            # Truncated gzip stream: recover whatever decompresses.
            buf = io.BytesIO()
            with gzip.GzipFile(fileobj=io.BytesIO(data)) as g:
                try:
                    while chunk := g.read(65536):
                        buf.write(chunk)
                except (EOFError, OSError):
                    pass
            data = buf.getvalue()

    lines = data.split(b"\n")
    trailing = lines.pop()  # b"" when the file ended with a newline
    if not lines:
        raise ValueError(f"{source}: no complete header line")

    digest = hashlib.sha256()
    header = SessionHeader.model_validate_json(lines[0])
    digest.update(lines[0] + b"\n")
    rec = SessionRecording(header=header)
    corrupt_lines = 0
    after_footer = False
    for i, line in enumerate(lines[1:], start=2):
        try:
            obj = json.loads(line)
            if obj.get("record") == "footer":
                rec.footer = SessionFooter.model_validate(obj)
                if i != len(lines):
                    rec.notes.append("records found after footer")
                    after_footer = True
                break
            rec.records.append(_body_adapter.validate_python(obj))
        except (ValueError, ValidationError) as exc:
            corrupt_lines += 1
            if corrupt_lines <= 5:
                rec.notes.append(f"line {i}: unreadable record skipped ({type(exc).__name__})")
        digest.update(line + b"\n")

    if trailing:
        rec.notes.append(f"discarded partial final line ({len(trailing)} bytes)")
        after_footer = after_footer or rec.footer is not None
    if corrupt_lines or after_footer:
        # Bytes after a footer mean the file was modified after it was closed.
        rec.integrity = "corrupt"
        rec.notes.append(f"{corrupt_lines} unreadable record(s)")
    elif rec.footer is None:
        rec.integrity = "unterminated"
        rec.notes.append("no footer: recorder did not close cleanly")
    elif rec.footer.sha256 != digest.hexdigest() or rec.footer.records != 1 + len(rec.records):
        rec.integrity = "hash_mismatch"
    elif not rec.footer.ended_cleanly:
        # Hash intact (nothing altered), but the recorder stopped on an error.
        rec.integrity = "unterminated"
        rec.notes.append(f"recorder ended on an error: {rec.footer.end_reason}")
    else:
        rec.integrity = "verified"
    return rec
