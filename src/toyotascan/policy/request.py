"""B02: outbound request policy.

Every byte sent toward an adapter or vehicle passes through
:class:`RequestPolicy`. A request is approved only when it is

1. an exact query (ECU + payload) listed in the reviewed profile, **and**
2. a read-only diagnostic service with a bounded, well-formed payload.

The read-service allowlist lives in code. A profile can narrow what is sent
but can never grant itself new vehicle authority: listing a clear-DTC,
write, routine, IO-control or security request in a profile only makes the
policy refuse to load it.

Transports accept only :class:`ApprovedRequest` / :class:`ApprovedAdapterCommand`
instances, which only this module mints.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Literal

from toyotascan.contracts.profile import FUNCTIONAL, VehicleProfile

_SEAL = object()

# Read-only services. Value: (description, allowed total payload lengths).
READ_SERVICES: dict[int, tuple[str, frozenset[int]]] = {
    0x01: ("OBD current data", frozenset(range(2, 8))),  # service + 1..6 PIDs
    0x02: ("OBD freeze frame data", frozenset({3})),  # service + PID + frame
    0x03: ("OBD stored DTCs", frozenset({1})),
    0x07: ("OBD pending DTCs", frozenset({1})),
    0x09: ("OBD vehicle information", frozenset({2})),
    0x0A: ("OBD permanent DTCs", frozenset({1})),
    0x19: ("UDS read DTC information", frozenset({2, 3, 4, 5, 6})),
    0x1A: ("KWP read ECU identification", frozenset({2})),
    0x21: ("KWP read data by local identifier", frozenset({2})),
    0x22: ("UDS read data by identifier", frozenset({3, 5, 7})),  # 1..3 DIDs
}

# UDS 0x19 sub-functions that only report.
_UDS_19_REPORT_SUBFUNCTIONS = frozenset({0x01, 0x02, 0x03, 0x04, 0x06, 0x0A, 0x0B, 0x0C, 0x0D, 0x0E, 0x15})

# Named so a denial explains itself. Anything not in READ_SERVICES is denied
# regardless of whether it appears here.
KNOWN_DENIED_SERVICES: dict[int, str] = {
    0x04: "OBD clear DTCs / reset readiness",
    0x08: "OBD control of on-board system",
    0x10: "diagnostic session control",
    0x11: "ECU reset",
    0x14: "clear diagnostic information",
    0x27: "security access",
    0x28: "communication control",
    0x2E: "write data by identifier",
    0x2F: "input/output control",
    0x30: "input/output control by local identifier",
    0x31: "routine control",
    0x34: "request download",
    0x35: "request upload",
    0x36: "transfer data",
    0x37: "request transfer exit",
    0x3B: "write data by local identifier",
    0x3D: "write memory by address",
    0x85: "control DTC setting",
}

# ELM327-style adapter commands that only configure framing or report
# identity. Persistent-parameter, baud-rate, monitor and low-power commands
# are excluded.
_ADAPTER_COMMAND_PATTERNS: tuple[re.Pattern[str], ...] = tuple(
    re.compile(p)
    for p in (
        r"ATZ",
        r"ATWS",
        r"ATD",
        r"ATI",
        r"AT@1",
        r"ATRV",
        r"ATDPN?",
        r"ATE[01]",
        r"ATL[01]",
        r"ATS[01]",
        r"ATH[01]",
        r"ATCAF[01]",
        r"ATAT[012]",
        r"ATST[0-9A-F]{2}",
        r"ATSP[0-9A-C]",
        r"ATSH([0-9A-F]{3}|[0-9A-F]{6})",
        r"ATCRA([0-9A-F]{3}|[0-9A-F]{8})?",
        r"ATCP[0-9A-F]{2}",
        r"ATAR",
    )
)


class PolicyDenied(Exception):
    def __init__(self, reason: str, *, subject: str):
        super().__init__(f"{subject}: {reason}")
        self.reason = reason
        self.subject = subject


@dataclass(frozen=True)
class ApprovedRequest:
    query_id: str
    ecu_id: str
    payload: bytes
    route: tuple["ApprovedAdapterCommand", ...]
    """Adapter addressing commands (e.g. ATSH/ATCRA) derived from the reviewed ECU route."""
    _seal: object = field(repr=False, compare=False)

    def __post_init__(self) -> None:
        if self._seal is not _SEAL:
            raise PolicyDenied("requests can only be approved by RequestPolicy", subject=self.query_id)
        # The seal survives dataclasses.replace(), so re-check the invariants
        # that make a request safe: a bounded read and reviewed adapter commands.
        reason = check_read_payload(self.payload)
        if reason:
            raise PolicyDenied(reason, subject=self.query_id)
        if not all(isinstance(c, ApprovedAdapterCommand) for c in self.route):
            raise PolicyDenied("route commands must be approved adapter commands", subject=self.query_id)

    @property
    def payload_hex(self) -> str:
        return self.payload.hex().upper()


@dataclass(frozen=True)
class ApprovedAdapterCommand:
    command: str
    _seal: object = field(repr=False, compare=False)

    def __post_init__(self) -> None:
        if self._seal is not _SEAL:
            raise PolicyDenied("adapter commands can only be approved by RequestPolicy", subject=self.command)
        if not any(p.fullmatch(self.command) for p in _ADAPTER_COMMAND_PATTERNS):
            raise PolicyDenied("adapter command not on the reviewed list", subject=self.command)


@dataclass(frozen=True)
class PolicyDecision:
    subject: str
    kind: Literal["vehicle_request", "adapter_command"]
    allowed: bool
    reason: str


def check_read_payload(payload: bytes) -> str | None:
    """Return a denial reason, or ``None`` when the payload is a bounded read."""
    if not payload:
        return "empty payload"
    service = payload[0]
    if service not in READ_SERVICES:
        named = KNOWN_DENIED_SERVICES.get(service, "service not on the read allowlist")
        return f"service 0x{service:02X} denied ({named})"
    _, lengths = READ_SERVICES[service]
    if len(payload) not in lengths:
        return f"service 0x{service:02X} payload length {len(payload)} not allowed"
    if service == 0x19 and payload[1] not in _UDS_19_REPORT_SUBFUNCTIONS:
        return f"UDS 0x19 sub-function 0x{payload[1]:02X} is not a report sub-function"
    return None


def normalize_adapter_command(command: str) -> str:
    if any(ord(c) < 0x20 or ord(c) > 0x7E for c in command) or ";" in command:
        raise PolicyDenied("control characters or command separators", subject=repr(command))
    return command.replace(" ", "").upper()


class RequestPolicy:
    """Exact-request policy for one session and one reviewed profile."""

    def __init__(self, profile: VehicleProfile):
        self._decisions: list[PolicyDecision] = []
        self._allowed: dict[str, tuple[str, bytes]] = {}
        for q in profile.queries:
            payload = bytes.fromhex(q.request_payload)
            reason = check_read_payload(payload)
            if reason:
                self._record(q.id, "vehicle_request", False, f"profile query rejected: {reason}")
                raise PolicyDenied(f"profile query rejected: {reason}", subject=q.id)
            self._allowed[q.id] = (q.ecu, payload)
        self._routes: dict[str, tuple[ApprovedAdapterCommand, ...]] = {}
        for e in profile.ecus:
            if e.request_id is not None:
                self._routes[e.id] = self._route_commands(e.request_id, e.response_id, e.id)
        if profile.functional_request_id is not None:
            self._routes[FUNCTIONAL] = self._route_commands(profile.functional_request_id, None, FUNCTIONAL)
        self._initializers: tuple[ApprovedAdapterCommand, ...] = tuple(
            self.approve_adapter_command(c) for c in profile.adapter_initializers
        )

    def _route_commands(self, request_id: str, response_id: str | None, subject: str) -> tuple[ApprovedAdapterCommand, ...]:
        if response_id is not None and len(response_id) != len(request_id):
            raise PolicyDenied("request and response ids must both be 11-bit or both 29-bit", subject=subject)
        if len(request_id) == 3:
            return (
                self.approve_adapter_command(f"ATSH{request_id}"),
                self.approve_adapter_command(f"ATCRA{response_id or ''}"),
            )
        # 29-bit: priority byte via ATCP, remaining 24 bits via ATSH.
        return (
            self.approve_adapter_command(f"ATCP{request_id[:2]}"),
            self.approve_adapter_command(f"ATSH{request_id[2:]}"),
            self.approve_adapter_command(f"ATCRA{response_id or ''}"),
        )

    @property
    def decisions(self) -> tuple[PolicyDecision, ...]:
        return tuple(self._decisions)

    @property
    def initializers(self) -> tuple[ApprovedAdapterCommand, ...]:
        return self._initializers

    def _record(self, subject: str, kind, allowed: bool, reason: str) -> None:
        self._decisions.append(PolicyDecision(subject, kind, allowed, reason))

    def approve(self, query_id: str, ecu_id: str, payload: bytes) -> ApprovedRequest:
        expected = self._allowed.get(query_id)
        if expected is None:
            reason = "query is not in the reviewed profile"
        elif expected != (ecu_id, bytes(payload)):
            reason = "ECU or payload differs from the reviewed query"
        else:
            reason = check_read_payload(bytes(payload))
        if reason:
            self._record(query_id, "vehicle_request", False, reason)
            raise PolicyDenied(reason, subject=query_id)
        self._record(query_id, "vehicle_request", True, "exact reviewed read")
        return ApprovedRequest(query_id, ecu_id, bytes(payload), self._routes.get(ecu_id, ()), _SEAL)

    def approve_adapter_command(self, command: str) -> ApprovedAdapterCommand:
        normalized = normalize_adapter_command(command)
        if not any(p.fullmatch(normalized) for p in _ADAPTER_COMMAND_PATTERNS):
            self._record(normalized, "adapter_command", False, "adapter command not on allowlist")
            raise PolicyDenied("adapter command not on allowlist", subject=normalized)
        self._record(normalized, "adapter_command", True, "reviewed adapter configuration")
        return ApprovedAdapterCommand(normalized, _SEAL)


SYNC_COMMAND = ApprovedAdapterCommand("ATI", _SEAL)
"""The one adapter command a transport may send on its own: an identity query
used to re-align replies with requests after a timeout or stray bytes. It
reads the adapter's identity, never repeats the previous request, and never
reaches the vehicle."""
