"""B05: ELM327-style stream parser and transport.

Framing decision (docs/04-architecture.md, "Connection and transport
contract"): the adapter is configured with headers **on** (``ATH1``) and CAN
auto-formatting on, so every reply line carries the responder CAN id and
the ISO-TP PCI byte. The host reassembles ISO-TP once, here, and hands the
rest of the system assembled diagnostic payloads (service byte onward)
together with the raw adapter text. A headers-off fallback parser exists
for adapters or settings that cannot show headers; it cannot tell
responders apart.

The ``>`` prompt is adapter framing, never payload.
"""

from __future__ import annotations

import re
from collections import deque
import socket
from dataclasses import dataclass, field
from typing import Protocol

from toyotascan.contracts import ExchangeStatus
from toyotascan.policy import SYNC_COMMAND, ApprovedAdapterCommand, ApprovedRequest, PolicyDenied

from .transport import EcuReply, TransportCapabilities, TransportResult

PROMPT = ord(">")


class AdapterRejected(Exception):
    """The adapter answered a configuration command with something other than OK."""

# Adapter status lines and how they map onto exchange status.
_STATUS_LINES: dict[str, ExchangeStatus] = {
    "NO DATA": ExchangeStatus.NO_DATA,
    "STOPPED": ExchangeStatus.TIMEOUT,
    "BUFFER FULL": ExchangeStatus.TRUNCATED,
    "CAN ERROR": ExchangeStatus.ADAPTER_ERROR,
    "BUS ERROR": ExchangeStatus.ADAPTER_ERROR,
    "BUS BUSY": ExchangeStatus.ADAPTER_ERROR,
    "FB ERROR": ExchangeStatus.ADAPTER_ERROR,
    "DATA ERROR": ExchangeStatus.ADAPTER_ERROR,
    "UNABLE TO CONNECT": ExchangeStatus.ADAPTER_ERROR,
    "ERROR": ExchangeStatus.ADAPTER_ERROR,
    "?": ExchangeStatus.ADAPTER_ERROR,
    "ACT ALERT": ExchangeStatus.ADAPTER_ERROR,
    "LV RESET": ExchangeStatus.ADAPTER_ERROR,
    "LP ALERT": ExchangeStatus.ADAPTER_ERROR,
}
_NOISE = re.compile(r"^(SEARCHING\.\.\.|BUS INIT:.*)$")
_HEX = re.compile(r"^[0-9A-F]+$")
_FRAME_LIKE = re.compile(r"^[0-9A-F]+(:[0-9A-F]*)?$")  # hex frame, with or without "n:" index


class PromptReader:
    """Accumulate stream bytes; yield the text before each ``>`` prompt.

    Handles replies split across arbitrary reads and NUL bytes some
    adapters emit.
    """

    def __init__(self) -> None:
        self._buf = bytearray()

    def feed(self, data: bytes) -> list[str]:
        out = []
        for b in data:
            if b == 0:
                continue
            if b == PROMPT:
                out.append(self._buf.decode("ascii", errors="replace"))
                self._buf.clear()
            else:
                self._buf.append(b)
        return out

    @property
    def pending(self) -> bytes:
        return bytes(self._buf)

    def clear(self) -> None:
        self._buf.clear()


def split_lines(text: str, echo: str | None = None) -> list[str]:
    """Normalize line endings, drop blanks, the echoed command and search noise."""
    lines = [ln.strip() for ln in text.replace("\r\n", "\r").replace("\n", "\r").split("\r")]
    lines = [ln for ln in lines if ln]
    if echo is not None and lines and lines[0].replace(" ", "").upper() == echo.replace(" ", "").upper():
        lines = lines[1:]
    return [ln for ln in lines if not _NOISE.match(ln)]


@dataclass
class ParsedResponse:
    status: ExchangeStatus
    replies: tuple[EcuReply, ...] = ()
    adapter_messages: tuple[str, ...] = ()
    problems: tuple[str, ...] = ()

    @property
    def detail(self) -> str | None:
        parts = list(self.adapter_messages) + list(self.problems)
        return "; ".join(parts) if parts else None


@dataclass
class _Assembly:
    responder: str
    expected: int | None = None
    data: bytearray = field(default_factory=bytearray)
    next_seq: int = 1
    problem: str | None = None
    finals: list[bytes] = field(default_factory=list)
    pending: int = 0
    interrupted: list[bytes] = field(default_factory=list)
    """Partial multi-frame messages cut off by a new single or first frame."""

    def abandon_partial(self, by: str) -> None:
        if self.expected is not None and not self.complete:
            self.interrupted.append(bytes(self.data))
            self.problem = f"{by} interrupted a multi-frame message ({len(self.data)}/{self.expected} bytes)"

    @property
    def complete(self) -> bool:
        return self.expected is not None and len(self.data) >= self.expected


def _hex_bytes(s: str) -> bytes | None:
    s = s.replace(" ", "").upper()
    if not s or len(s) % 2 or not _HEX.match(s):
        return None
    return bytes.fromhex(s)


def parse_header_lines(lines: list[str], header_len: int = 3) -> ParsedResponse:
    """Parse headers-on CAN frames and reassemble ISO-TP per responder."""
    messages: list[str] = []
    problems: list[str] = []
    asm: dict[str, _Assembly] = {}
    order: list[str] = []

    def finish(a: _Assembly) -> None:
        payload = bytes(a.data[: a.expected])
        if len(payload) >= 3 and payload[0] == 0x7F and payload[2] == 0x78:
            a.pending += 1  # responsePending: a later final answer should follow
        else:
            a.finals.append(payload)
        a.expected, a.data, a.next_seq = None, bytearray(), 1

    for line in lines:
        upper = line.upper()
        if upper.lstrip("<") in _STATUS_LINES:
            messages.append(upper.lstrip("<"))
            continue
        frame_error = None
        for marker in ("<DATA ERROR", "<RX ERROR"):
            if marker in upper:
                frame_error = marker.lstrip("<")
                upper = upper.split(marker)[0]
        compact = upper.replace(" ", "")
        if len(compact) <= header_len or not _HEX.match(compact):
            problems.append(f"unparseable line {line!r}")
            continue
        responder, data = compact[:header_len], _hex_bytes(compact[header_len:])
        if data is None or not 1 <= len(data) <= 8:
            problems.append(f"bad frame length in {line!r}")
            continue
        if responder not in asm:
            asm[responder] = _Assembly(responder)
            order.append(responder)
        a = asm[responder]
        if frame_error:
            a.problem = f"{frame_error} in frame from {responder}"
            continue
        pci, kind = data[0], data[0] >> 4
        if kind == 0:  # single frame
            n = pci & 0xF
            a.abandon_partial("single frame")
            if n == 0 or n > len(data) - 1:
                a.problem = f"single frame declares {n} bytes, carries {len(data) - 1}"
                continue
            a.expected, a.data = n, bytearray(data[1 : 1 + n])
            finish(a)
        elif kind == 1:  # first frame
            if len(data) < 2:
                a.problem = "short first frame"
                continue
            a.abandon_partial("first frame")
            a.expected = ((pci & 0xF) << 8) | data[1]
            a.data = bytearray(data[2:])
            a.next_seq = 1
        elif kind == 2:  # consecutive frame
            seq = pci & 0xF
            if a.expected is None:
                a.problem = "consecutive frame without first frame"
                continue
            if seq != a.next_seq:
                a.problem = f"sequence gap: expected {a.next_seq:X}, got {seq:X}"
                continue
            a.data += data[1:]
            a.next_seq = (a.next_seq + 1) % 16
            if a.complete:
                finish(a)
        else:
            problems.append(f"ignored frame type {kind} from {responder}")

    replies: list[EcuReply] = []
    truncated = False
    for r in order:
        a = asm[r]
        for p in a.finals:
            replies.append(EcuReply(r, p))
        for p in a.interrupted:
            # Keep the cut-off message visible as truncated; the whole exchange
            # then reads TRUNCATED, so no value from this responder is trusted.
            replies.append(EcuReply(r, p, truncated=True))
            truncated = True
        if a.expected is not None and not a.complete:
            replies.append(EcuReply(r, bytes(a.data), truncated=True))
            truncated = True
            problems.append(f"incomplete message from {r}: {len(a.data)}/{a.expected} bytes")
        if a.problem:
            problems.append(a.problem)
            if not a.finals and a.expected is None:
                truncated = True
        if a.pending and not a.finals and a.expected is None:
            problems.append(f"{r} answered responsePending without a final response")

    return ParsedResponse(_overall_status(replies, messages, truncated), tuple(replies), tuple(messages), tuple(problems))


def parse_headerless_lines(lines: list[str]) -> ParsedResponse:
    """Parse headers-off output. Single frames are bare payload lines;
    multi-frame messages appear as a length line followed by ``N:`` lines."""
    messages: list[str] = []
    problems: list[str] = []
    replies: list[EcuReply] = []
    expected: int | None = None
    data = bytearray()
    next_index = 0
    truncated = False
    for line in lines:
        upper = line.upper()
        if upper in _STATUS_LINES:
            messages.append(upper)
            continue
        m = re.match(r"^([0-9A-F]):\s*(.*)$", upper)
        if m and expected is not None:
            idx = int(m.group(1), 16)
            if idx != next_index:
                problems.append(f"multi-frame index gap: expected {next_index:X}, got {idx:X}")
                truncated = True
                continue
            chunk = _hex_bytes(m.group(2))
            if chunk is None:
                problems.append(f"unparseable line {line!r}")
                continue
            data += chunk
            next_index = (next_index + 1) % 16
            if len(data) >= expected:
                replies.append(EcuReply(None, bytes(data[:expected])))
                expected, data = None, bytearray()
            continue
        compact = upper.replace(" ", "")
        if len(compact) == 3 and _HEX.match(compact):
            expected, data, next_index = int(compact, 16), bytearray(), 0
            continue
        payload = _hex_bytes(compact)
        if payload is None:
            problems.append(f"unparseable line {line!r}")
            continue
        replies.append(EcuReply(None, payload))
    if expected is not None:
        replies.append(EcuReply(None, bytes(data), truncated=True))
        problems.append(f"incomplete multi-frame message: {len(data)}/{expected} bytes")
        truncated = True
    return ParsedResponse(_overall_status(replies, messages, truncated), tuple(replies), tuple(messages), tuple(problems))


def _overall_status(replies: list[EcuReply], messages: list[str], truncated: bool) -> ExchangeStatus:
    worst = [_STATUS_LINES[m] for m in messages]
    if ExchangeStatus.TRUNCATED in worst or truncated or any(r.truncated for r in replies):
        return ExchangeStatus.TRUNCATED
    if replies:
        if all(r.payload[:1] == b"\x7F" for r in replies):
            return ExchangeStatus.NEGATIVE_RESPONSE
        return ExchangeStatus.OK
    for status in (ExchangeStatus.ADAPTER_ERROR, ExchangeStatus.TIMEOUT, ExchangeStatus.NO_DATA):
        if status in worst:
            return status
    return ExchangeStatus.NO_DATA


# -- streams --------------------------------------------------------------

class ByteStream(Protocol):
    def open(self) -> None: ...
    def write(self, data: bytes) -> None: ...
    def read(self, timeout_s: float) -> bytes:
        """Return available bytes, ``b""`` on timeout; raise ConnectionError when closed."""
    def close(self) -> None: ...


class TcpStream:
    """Plain TCP byte stream (e.g. an ELM-over-TCP adapter on a private link)."""

    def __init__(self, host: str, port: int, connect_timeout_s: float = 3.0):
        self.host, self.port, self.connect_timeout_s = host, port, connect_timeout_s
        self._sock: socket.socket | None = None

    def open(self) -> None:
        self.close()
        self._sock = socket.create_connection((self.host, self.port), timeout=self.connect_timeout_s)
        self._sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)

    def write(self, data: bytes) -> None:
        if self._sock is None:
            raise ConnectionError("not connected")
        try:
            self._sock.sendall(data)
        except OSError as e:
            raise ConnectionError(str(e)) from e

    def read(self, timeout_s: float) -> bytes:
        if self._sock is None:
            raise ConnectionError("not connected")
        self._sock.settimeout(max(timeout_s, 0.001))
        try:
            data = self._sock.recv(4096)
        except socket.timeout:
            return b""
        except OSError as e:
            raise ConnectionError(str(e)) from e
        if not data:
            raise ConnectionError("peer closed the connection")
        return data

    def close(self) -> None:
        if self._sock is not None:
            try:
                self._sock.close()
            finally:
                self._sock = None


# -- transport ------------------------------------------------------------

@dataclass
class ElmSettings:
    echo: bool = True  # ELM327 power-on default
    headers: bool = False
    header_len: int = 3
    route: tuple[str, ...] = ()


class ElmTransport:
    """Executes approved requests over an ELM327-style text stream."""

    def __init__(self, stream: ByteStream, clock, *, timeout_s: float = 2.0, label: str = "elm"):
        self.stream = stream
        self.clock = clock
        self.timeout_s = timeout_s
        self.settings = ElmSettings()
        self._reader = PromptReader()
        self._needs_resync = False
        self._ready: deque[str] = deque()
        self.identity: str | None = None
        """Adapter identity learnt at connect; later syncs must see the same answer."""
        self.discarded: deque[str] = deque(maxlen=50)
        """Text that arrived outside any command and was thrown away (late replies)."""
        self.adapter_reply_log: list[tuple[str, str]] = []
        self.capabilities = TransportCapabilities(
            identity=f"elm-transport/0.1 ({label})", framing="elm327-text/headers-on-isotp"
        )

    # -- low level ----------------------------------------------------------
    def _read_prompt(self, deadline: int | None = None) -> tuple[str | None, str]:
        """Read until a prompt. Returns (text, raw_so_far); text None on timeout."""
        if self._ready:
            return self._ready.popleft(), ""
        if deadline is None:
            deadline = self.clock.now_ns() + int(self.timeout_s * 1e9)
        raw = bytearray()
        while True:
            remaining = (deadline - self.clock.now_ns()) / 1e9
            data = self.stream.read(max(remaining, 0.0))
            if not data:
                if remaining <= 0:  # one last read at the deadline has happened
                    return None, raw.decode("ascii", errors="replace")
                if getattr(self.clock, "virtual", False):
                    self.clock.advance(max(0, deadline - self.clock.now_ns()))
                continue
            raw += data
            done = self._reader.feed(data)
            if done:
                self._ready.extend(done[1:])  # never drop a second prompt read in the same chunk
                return done[0], raw.decode("ascii", errors="replace")

    def _drain(self) -> str:
        """Take everything that arrived outside a command (late replies, noise)."""
        junk = bytearray(self._reader.pending)
        self._reader.clear()
        for text in self._ready:
            junk += text.encode("ascii", errors="replace") + b">"
        self._ready.clear()
        while True:
            data = self.stream.read(0)
            if not data:
                break
            junk += data
        return junk.decode("ascii", errors="replace")

    @staticmethod
    def _identity_lines(text: str) -> list[str]:
        lines = split_lines(text, SYNC_COMMAND.command)
        # An identity is text: it has a letter outside A-F and carries no frame
        # error marker. Late frames, statuses and "OK" never qualify.
        return [ln for ln in lines
                if ln.upper() not in _STATUS_LINES and ln.upper() != "OK" and "<" not in ln
                and not _FRAME_LIKE.match(ln.replace(" ", "").upper())
                and re.search(r"[G-Zg-z]", ln)]

    def _sync(self) -> bool:
        """Re-align replies with requests.

        A real ELM327 repeats the previous command on a bare CR, so that is never
        used. Instead: one byte interrupts any command still running (it answers
        STOPPED), then the identity query is sent and every prompt before its
        answer is discarded. The adapter answers serially, so a late reply to an
        earlier request always arrives before the identity answer.
        """
        stale = self._drain()
        self.stream.write(b" ")
        self.stream.write(SYNC_COMMAND.command.encode("ascii") + b"\r")
        deadline = self.clock.now_ns() + int(self.timeout_s * 1e9)
        while True:
            text, raw = self._read_prompt(deadline)
            if text is None:
                self._needs_resync = True
                if stale or raw:
                    self.discarded.append(stale + raw)
                return False
            ident = self._identity_lines(text)
            if ident and (self.identity is None or self.identity in ident):
                self.identity = self.identity or ident[0]
                self.adapter_reply_log.append((SYNC_COMMAND.command, " ".join(ident)))
                self._needs_resync = False
                if stale:
                    self.discarded.append(stale)
                return True
            stale += text + ">"

    def _command(self, line: str) -> tuple[str | None, str]:
        if not self._needs_resync:
            stale = self._drain()
            if stale.replace("\x00", "").strip():  # NULs and blank lines are adapter padding
                # Bytes outside any command mean replies and requests may be out of step.
                self.discarded.append(stale)
                self._needs_resync = True
        if self._needs_resync and not self._sync():
            return None, "adapter not re-synchronized"
        self.stream.write(line.encode("ascii") + b"\r")
        text, raw = self._read_prompt()
        if text is None:
            self._needs_resync = True
        return text, raw

    # -- Transport protocol -------------------------------------------------
    def connect(self) -> bool:
        try:
            self.stream.open()
            self._reader.clear()
            self._ready.clear()
            self.settings = ElmSettings()
            self.identity = None
            self._needs_resync = False
            return self._sync()
        except (ConnectionError, OSError):
            return False

    def close(self) -> None:
        self.stream.close()

    def send_adapter_command(self, cmd: ApprovedAdapterCommand) -> str:
        if not isinstance(cmd, ApprovedAdapterCommand):
            raise PolicyDenied("transport accepts only approved adapter commands", subject=repr(cmd))
        text, raw = self._command(cmd.command)
        if text is None:
            raise ConnectionError(f"adapter did not answer {cmd.command}")
        lines = split_lines(text, cmd.command if self.settings.echo else None)
        reply = " ".join(lines)
        self.adapter_reply_log.append((cmd.command, reply))
        c = cmd.command
        if c in ("ATZ", "ATWS", "ATD"):
            self.settings = ElmSettings()
        elif c.startswith("ATE") and c in ("ATE0", "ATE1"):
            self.settings.echo = c == "ATE1"
        elif c in ("ATH0", "ATH1"):
            self.settings.headers = c == "ATH1"
        if reply not in ("OK",) and c not in ("ATZ", "ATWS", "ATI", "AT@1", "ATRV", "ATDP", "ATDPN"):
            raise AdapterRejected(f"adapter rejected {c}: {reply!r}")
        return reply

    def execute(self, req: ApprovedRequest) -> TransportResult:
        if not isinstance(req, ApprovedRequest):
            raise PolicyDenied("transport accepts only approved requests", subject=repr(req))
        started = self.clock.now_ns()
        try:
            route = tuple(c.command for c in req.route)
            if route and route != self.settings.route:
                for c in req.route:
                    self.send_adapter_command(c)
                self.settings.route = route
                self.settings.header_len = 8 if any(c.startswith("ATCP") for c in route) else 3
            text, raw = self._command(req.payload_hex)
        except AdapterRejected as e:
            self.settings.route = ()
            return TransportResult(ExchangeStatus.ADAPTER_ERROR, started, self.clock.now_ns(), detail=str(e))
        except ConnectionError as e:
            return TransportResult(ExchangeStatus.DISCONNECTED, started, self.clock.now_ns(), detail=str(e))
        if text is None:
            return TransportResult(ExchangeStatus.TIMEOUT, started, self.clock.now_ns(), raw_text=raw,
                                   detail=f"no prompt within {self.timeout_s:.1f} s")
        lines = split_lines(text, req.payload_hex if self.settings.echo else None)
        parsed = (
            parse_header_lines(lines, self.settings.header_len) if self.settings.headers
            else parse_headerless_lines(lines)
        )
        return TransportResult(parsed.status, started, self.clock.now_ns(), parsed.replies, raw_text=text,
                               detail=parsed.detail)
