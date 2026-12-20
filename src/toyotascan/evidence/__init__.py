"""Derived evidence: trips, configuration epochs, context and features (AR01–AR04).

Everything here reads raw session files and writes separate derived sidecars.
Nothing in this package can send a request to a vehicle.
"""

from .records import (
    ConfigurationEpoch,
    ContextInterval,
    DerivationManifest,
    FeatureResult,
    MissingInterval,
    Segment,
    Trip,
)
from .trip import TripMixError, derive_trip, write_sidecar

__all__ = ["ConfigurationEpoch", "ContextInterval", "DerivationManifest", "FeatureResult", "MissingInterval",
           "Segment", "Trip", "TripMixError", "derive_trip", "write_sidecar"]
