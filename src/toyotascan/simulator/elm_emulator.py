"""ELM327-style text emulator over the synthetic ECU network.

Original implementation of the publicly documented ELM327 command/response
conventions, used to exercise :class:`ElmTransport` without hardware:
echo, line endings, spaces, headers on/off, ``SEARCHING...``, ISO-TP
single/first/consecutive frames, multi-ECU replies in shuffled order,
``NO DATA``, ``STOPPED``, ``BUFFER FULL``, split TCP-like chunks, link
loss, replies that arrive after the host has timed out, and the bare-CR
"repeat last command" behaviour. It is not a model of any specific adapter firmware.
"""

from __future__ import annotations

import random
import socketserver
import threading

from toyotascan.contracts import ExchangeStatus
from toyotascan.contracts.profile import FUNCTIONAL

from .ecu import ECU_ADDRESSES, FUNCTIONAL_ID, SimulatedTransport

IDENTITY = "ELM327 v1.5"
_REQUEST_TO_ECU = {req: ecu for ecu, (req, _) in ECU_ADDRESSES.items()}
_REQUEST_TO_ECU[FUNCTIONAL_ID] = FUNCTIONAL
# Padding byte per responder: exercises parsers that must ignore padding.
_PADDING = {"7E8": 0xAA, "7EE": None}


class ElmEmulator:
    def __init__(self, sim: SimulatedTransport, seed: int = 1):
        self.sim = sim
        self.clock = sim.clock
        self._rng = random.Random(seed ^ 0xE1E1)
        self._requests = 0
        self.reset()

    def reset(self) -> None:
        self.echo, self.linefeeds, self.spaces, self.headers = True, False, True, False
        self.header = FUNCTIONAL_ID
        self.receive_filter: str | None = None
        self.searched = False
        self.last_command = ""
        self.delay_ns = 0  # delivery delay for the reply just produced (late-reply fault)

    # -- formatting -------------------------------------------------------
    @property
    def eol(self) -> str:
        return "\r\n" if self.linefeeds else "\r"

    def _hex(self, data: bytes) -> str:
        return (" " if self.spaces else "").join(f"{b:02X}" for b in data)

    def _frames(self, responder: str, payload: bytes) -> list[bytes]:
        pad = _PADDING.get(responder)
        if len(payload) <= 7:
            frame = bytes([len(payload)]) + payload
            return [frame + bytes([pad]) * (8 - len(frame)) if pad is not None else frame]
        frames = [bytes([0x10 | (len(payload) >> 8), len(payload) & 0xFF]) + payload[:6]]
        rest, seq = payload[6:], 1
        while rest:
            chunk, rest = rest[:7], rest[7:]
            frame = bytes([0x20 | seq]) + chunk
            if pad is not None and not rest:
                frame += bytes([pad]) * (8 - len(frame))
            frames.append(frame)
            seq = (seq + 1) % 16
        return frames

    def _lines_for(self, responder: str, payload: bytes) -> list[str]:
        if self.headers:
            sep = " " if self.spaces else ""
            return [f"{responder}{sep}{self._hex(f)}" for f in self._frames(responder, payload)]
        if len(payload) <= 7:
            return [self._hex(payload)]
        lines = [f"{len(payload):03X}"]
        for i in range(0, len(payload), 7):
            lines.append(f"{(i // 7) % 16:X}: {self._hex(payload[i:i + 7])}")
        return lines

    # -- command handling ---------------------------------------------------
    def handle(self, line: str) -> str:
        """Process one command line; return everything up to and including the prompt."""
        raw = line
        cmd = line.strip().replace(" ", "").upper()
        out: list[str] = []
        if self.echo:
            out.append(raw.strip())
        if cmd == "":
            cmd = self.last_command  # like an ELM327: a bare CR repeats the last command
        self.last_command = cmd
        if cmd == "":
            body = []
        elif cmd.startswith("AT"):
            self.sim.sent_adapter_commands.append(cmd)
            self.clock.advance(1_000_000)
            body = self._at(cmd)
        else:
            body = self._obd(cmd)
        out += body
        return self.eol.join(out) + self.eol + self.eol + ">"

    def _at(self, cmd: str) -> list[str]:
        if cmd in ("ATZ", "ATWS", "ATD"):
            self.reset()
            return ["", IDENTITY] if cmd != "ATD" else ["OK"]
        if cmd == "ATI":
            return [IDENTITY]
        if cmd == "AT@1":
            return ["ToyotaScan simulated adapter"]
        if cmd == "ATRV":
            return ["12.6V"]
        if cmd == "ATDP":
            return ["ISO 15765-4 (CAN 11/500)"]
        if cmd == "ATDPN":
            return ["A6"]
        flags = {"ATE": "echo", "ATL": "linefeeds", "ATS": "spaces", "ATH": "headers"}
        if len(cmd) == 4 and cmd[:3] in flags and cmd[3] in "01":
            setattr(self, flags[cmd[:3]], cmd[3] == "1")
            return ["OK"]
        if cmd.startswith("ATSH") and len(cmd) == 7:
            self.header = cmd[4:]
            return ["OK"]
        if cmd.startswith("ATCRA"):
            self.receive_filter = cmd[5:] or None
            return ["OK"]
        if cmd.startswith(("ATSP", "ATAT", "ATST", "ATCAF", "ATAR")):
            return ["OK"]
        return ["?"]

    def _obd(self, cmd: str) -> list[str]:
        try:
            request = bytes.fromhex(cmd)
        except ValueError:
            return ["?"]
        f = self.sim.scenario.faults
        self.sim.sent_requests.append(request)
        self._requests += 1
        lines: list[str] = []
        if not self.searched:
            lines.append("SEARCHING...")
            self.searched = True
        started = self.clock.now_ns()
        duration = self.sim.latency_ns(request)
        if f.elm_stopped_every_nth and self._requests % f.elm_stopped_every_nth == 0:
            self.clock.advance(duration)
            return lines + ["STOPPED"]
        ecu = _REQUEST_TO_ECU.get(self.header)
        if ecu is None:
            self.clock.advance(duration + 50_000_000)
            return lines + ["NO DATA"]
        status, replies, extra, _ = self.sim.answer(ecu, request, started, duration)
        self.clock.advance(duration + extra)
        if f.elm_late_reply_every_nth and self._requests % f.elm_late_reply_every_nth == 0:
            self.delay_ns = max(0, int(f.elm_late_reply_delay_s * 1e9) - duration - extra)
        if status is ExchangeStatus.NO_DATA:
            return lines + ["NO DATA"]
        if self.receive_filter:
            replies = tuple(r for r in replies if r.responder_id == self.receive_filter)
            if not replies:
                return lines + ["NO DATA"]
        replies = list(replies)
        self._rng.shuffle(replies)  # ECUs answer in no guaranteed order
        key = cmd
        for r in replies:
            frame_lines = self._lines_for(r.responder_id, r.payload)
            if r.truncated:
                # The direct transport already cut the payload; re-frame the
                # original length and drop the tail frames instead.
                frame_lines = self._lines_for(r.responder_id, r.payload + bytes(5))[:-1]
            lines += frame_lines
        overflow = f.elm_buffer_full_every_nth.get(key)
        if overflow and self.sim._counts.get(key, 0) % overflow == 0:
            lines = lines[: max(1, len(lines) // 2)] + ["BUFFER FULL"]
        return lines


class EmulatorStream:
    """In-memory byte stream to an :class:`ElmEmulator` (virtual or real clock)."""

    def __init__(self, emulator: ElmEmulator):
        self.emulator = emulator
        self._in = bytearray()
        self._out = bytearray()
        self._held: list[tuple[int, bytes]] = []  # (release time, bytes) for late replies
        self._open = False
        self._rng = random.Random(0xC4)

    def _check_link(self) -> None:
        sim = self.emulator.sim
        if not self._open or sim.link_down(sim.clock.now_ns()):
            self._open = False
            raise ConnectionError("emulated link down")

    def open(self) -> None:
        self._open = True
        self._in.clear()
        self._out.clear()
        self._held.clear()
        self._check_link()
        self.emulator.reset()

    def write(self, data: bytes) -> None:
        self._check_link()
        self._in += data
        while b"\r" in self._in:
            line, _, rest = bytes(self._in).partition(b"\r")
            self._in = bytearray(rest)
            reply = self.emulator.handle(line.decode("ascii", errors="replace")).encode("ascii")
            delay, self.emulator.delay_ns = self.emulator.delay_ns, 0
            if delay or self._held:
                # The adapter answers serially: nothing overtakes a held reply.
                release = self.emulator.clock.now_ns() + delay
                if self._held:
                    release = max(release, self._held[-1][0])
                self._held.append((release, reply))
            else:
                self._out += reply

    def read(self, timeout_s: float) -> bytes:
        self._check_link()
        now = self.emulator.clock.now_ns()
        while self._held and self._held[0][0] <= now:
            self._out += self._held.pop(0)[1]
        if not self._out:
            return b""
        n = len(self._out)
        if self.emulator.sim.scenario.faults.elm_chunking:
            n = min(n, self._rng.randint(1, 7))
        data, self._out = bytes(self._out[:n]), self._out[n:]
        return data

    def close(self) -> None:
        self._open = False


class _Handler(socketserver.BaseRequestHandler):
    def handle(self) -> None:  # pragma: no cover - exercised via tests with sockets
        emulator: ElmEmulator = self.server.emulator  # type: ignore[attr-defined]
        emulator.reset()
        buf = b""
        self.request.settimeout(0.5)
        while not self.server.stopping.is_set():  # type: ignore[attr-defined]
            try:
                data = self.request.recv(1024)
            except TimeoutError:
                continue
            except OSError:
                return
            if not data:
                return
            buf += data
            while b"\r" in buf:
                line, _, buf = buf.partition(b"\r")
                with self.server.lock:  # type: ignore[attr-defined]
                    reply = emulator.handle(line.decode("ascii", errors="replace"))
                self.request.sendall(reply.encode("ascii"))


class ElmEmulatorServer(socketserver.ThreadingTCPServer):
    """Serve the emulator on a local TCP port, like an ELM-over-TCP adapter.

    Binds to loopback by default. One emulator instance is shared by all
    connections (a real adapter has one vehicle too).
    """

    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, emulator: ElmEmulator, host: str = "127.0.0.1", port: int = 0):
        super().__init__((host, port), _Handler)
        self.emulator = emulator
        self.lock = threading.Lock()
        self.stopping = threading.Event()

    def start_background(self) -> threading.Thread:
        t = threading.Thread(target=self.serve_forever, name="elm-emulator", daemon=True)
        t.start()
        return t

    def stop(self) -> None:
        self.stopping.set()
        self.shutdown()
        self.server_close()
