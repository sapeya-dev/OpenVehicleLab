"""Transport contract shared by the simulator, the ELM adapter and later
raw-CAN adapters. Transports frame and move bytes; they never interpret
vehicle health."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol

from toyotascan.contracts import ExchangeStatus
from toyotascan.policy import ApprovedAdapterCommand, ApprovedRequest


@dataclass(frozen=True)
class EcuReply:
    """One responder's assembled diagnostic payload (service byte onward)."""

    responder_id: str | None
    payload: bytes
    truncated: bool = False


@dataclass(frozen=True)
class TransportResult:
    status: ExchangeStatus
    started_ns: int
    completed_ns: int
    replies: tuple[EcuReply, ...] = ()
    raw_text: str | None = None
    detail: str | None = None

    @property
    def duration_ns(self) -> int:
        return self.completed_ns - self.started_ns


@dataclass(frozen=True)
class TransportCapabilities:
    identity: str
    framing: str
    can_execute_requests: bool = True
    multi_responder: bool = True
    max_payload_bytes: int = 4095
    notes: tuple[str, ...] = field(default_factory=tuple)


class Transport(Protocol):
    capabilities: TransportCapabilities

    def connect(self) -> bool: ...
    def send_adapter_command(self, cmd: ApprovedAdapterCommand) -> str: ...
    def execute(self, req: ApprovedRequest) -> TransportResult: ...
    def close(self) -> None: ...
