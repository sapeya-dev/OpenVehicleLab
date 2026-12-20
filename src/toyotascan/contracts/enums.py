"""Enumerations shared by every contract.

Measurement quality, support evidence and health assessment are deliberately
separate axes (docs/04-architecture.md, "Data contracts"). A value can be
``valid`` while its evidence is only ``synthetic`` and its health ``unknown``.
"""

from enum import StrEnum


class SourceMode(StrEnum):
    """Exactly one acquisition mode per session."""

    SIMULATION = "simulation"
    REPLAY = "replay"
    HOST_POLLING = "host_polling"
    WICAN_TELEMETRY = "wican_telemetry"


class MeasurementKind(StrEnum):
    ECU_REPORTED = "ecu_reported"
    DERIVED = "derived"
    USER_ANNOTATION = "user_annotation"
    SYNTHETIC = "synthetic"


class Quality(StrEnum):
    VALID = "valid"
    STALE = "stale"
    MISSING = "missing"
    INVALID = "invalid"
    INCOMPLETE = "incomplete"


class Evidence(StrEnum):
    """Support evidence for a signal on a vehicle configuration.

    ``synthetic`` is off the evidence ladder: it marks simulator output and can
    never be promoted to vehicle evidence.
    """

    SYNTHETIC = "synthetic"
    CANDIDATE = "candidate"
    DOCUMENTED = "documented"
    OBSERVED = "observed"
    CROSS_VALIDATED = "cross_validated"


class HealthAssessment(StrEnum):
    UNKNOWN = "unknown"
    WITHIN_REFERENCE = "within_reference"
    WARMING = "warming"
    ADVISORY = "advisory"
    CRITICAL = "critical"


class TimestampQuality(StrEnum):
    SYNTHETIC_VIRTUAL_CLOCK = "synthetic_virtual_clock"
    HOST_RECEIVE = "host_receive"
    SOURCE_SUPPLIED = "source_supplied"


class ExchangeStatus(StrEnum):
    """Outcome of one diagnostic transaction at the transport boundary."""

    OK = "ok"
    NO_DATA = "no_data"
    TIMEOUT = "timeout"
    NEGATIVE_RESPONSE = "negative_response"
    TRUNCATED = "truncated"
    ADAPTER_ERROR = "adapter_error"
    DISCONNECTED = "disconnected"


class ProfileKind(StrEnum):
    SIMULATION = "simulation"
    QUALIFICATION = "qualification"
    RUNTIME = "runtime"
