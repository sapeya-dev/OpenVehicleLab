import json

import pytest
from pydantic import ValidationError

from toyotascan.contracts import (
    BatterySweep,
    Evidence,
    HealthAssessment,
    Measurement,
    MeasurementKind,
    Provenance,
    Quality,
    SourceMode,
    Timestamps,
    TimestampQuality,
    VehicleProfile,
)

from .conftest import ROOT

TS = Timestamps(
    request_started_monotonic_ns=0,
    response_completed_monotonic_ns=1,
    received_utc="2026-01-01T00:00:00.000Z",
    quality=TimestampQuality.SYNTHETIC_VIRTUAL_CLOCK,
)


def prov(mode=SourceMode.SIMULATION, origin=None):
    return Provenance(
        session_id="s", source_mode=mode, origin_mode=origin or mode, epoch=1,
        profile_id="p", profile_hash="h", decoder_version="d",
    )


def meas(**kw):
    base = dict(
        signal_id="engine.coolant_temperature", value=80.0, unit="degC", kind=MeasurementKind.SYNTHETIC,
        quality=Quality.VALID, evidence=Evidence.SYNTHETIC, ecu_id="E", query_id="q",
        timestamps=TS, provenance=prov(),
    )
    base.update(kw)
    return Measurement(**base)


def test_valid_synthetic_measurement():
    assert meas().health is HealthAssessment.UNKNOWN


@pytest.mark.parametrize(
    "kw, msg",
    [
        (dict(value=None), "must carry a value"),
        (dict(quality=Quality.STALE, value=None), "must state why"),
        (dict(kind=MeasurementKind.ECU_REPORTED, evidence=Evidence.OBSERVED), "simulation output must be kind=synthetic"),
        (dict(evidence=Evidence.CROSS_VALIDATED), "never carry vehicle evidence"),
        (dict(health=HealthAssessment.WITHIN_REFERENCE), "cannot support a health assessment"),
    ],
)
def test_measurement_rules(kw, msg):
    with pytest.raises(ValidationError, match=msg):
        meas(**kw)


def test_replayed_simulation_stays_synthetic():
    m = meas(provenance=prov(SourceMode.REPLAY, SourceMode.SIMULATION))
    assert m.kind is MeasurementKind.SYNTHETIC
    with pytest.raises(ValidationError):
        meas(provenance=prov(SourceMode.REPLAY, SourceMode.SIMULATION), kind=MeasurementKind.ECU_REPORTED,
             evidence=Evidence.OBSERVED)


def test_provenance_origin_rules():
    with pytest.raises(ValidationError, match="cannot be replay"):
        prov(SourceMode.REPLAY, SourceMode.REPLAY)
    with pytest.raises(ValidationError, match="must equal source_mode"):
        prov(SourceMode.HOST_POLLING, SourceMode.SIMULATION)


def test_health_requires_valid_quality():
    with pytest.raises(ValidationError, match="health requires a valid measurement"):
        meas(kind=MeasurementKind.ECU_REPORTED, evidence=Evidence.CROSS_VALIDATED,
             provenance=prov(SourceMode.HOST_POLLING), quality=Quality.STALE, value=None,
             quality_reasons=("old",), health=HealthAssessment.ADVISORY)


def sweep(**kw):
    base = dict(
        sweep_id="x", expected_blocks=17, received_blocks=17, complete=True, span_ms=50,
        source_atomicity="synthetic_scenario", quality=Quality.VALID, timestamps=TS, provenance=prov(),
    )
    base.update(kw)
    return BatterySweep(**base)


def test_sweep_completeness_rules():
    sweep()
    with pytest.raises(ValidationError, match="every expected block"):
        sweep(received_blocks=16, missing_positions=(15,))
    with pytest.raises(ValidationError, match="cannot be valid"):
        sweep(complete=False, received_blocks=16)
    with pytest.raises(ValidationError, match="no pack assessment"):
        sweep(complete=False, received_blocks=16, quality=Quality.INCOMPLETE, quality_reasons=("block_15",),
              health=HealthAssessment.ADVISORY)


def test_profile_hash_is_stable(profile, profile_dict):
    again = VehicleProfile.model_validate(profile_dict)
    assert again.profile_hash == profile.profile_hash
    profile_dict["queries"][0]["rate_hz"] = 0.5
    assert VehicleProfile.model_validate(profile_dict).profile_hash != profile.profile_hash


def test_simulation_profile_cannot_be_live(profile_dict):
    profile_dict["runtime_eligible"] = True
    profile_dict["live_enabled"] = True
    with pytest.raises(ValidationError, match="never be live"):
        VehicleProfile.model_validate(profile_dict)


def test_synthetic_evidence_not_allowed_in_vehicle_profile(profile_dict):
    profile_dict["kind"] = "qualification"
    profile_dict["identity"]["synthetic"] = False
    with pytest.raises(ValidationError, match="only allowed in simulation"):
        VehicleProfile.model_validate(profile_dict)


def test_runtime_profile_needs_cross_validated_evidence(profile_dict):
    profile_dict.update(kind="runtime", runtime_eligible=True)
    profile_dict["identity"]["synthetic"] = False
    for q in profile_dict["queries"]:
        for s in q["signals"]:
            s["evidence"] = "candidate"
    with pytest.raises(ValidationError, match="cross_validated"):
        VehicleProfile.model_validate(profile_dict)
    for q in profile_dict["queries"]:
        for s in q["signals"]:
            s["evidence"] = "cross_validated"
    assert VehicleProfile.model_validate(profile_dict).runtime_eligible


def test_decoder_rejects_unknown_fields_and_out_of_bounds(profile_dict):
    dec = profile_dict["queries"][0]["signals"][0]["decoder"]
    dec["formula"] = "A-40"
    with pytest.raises(ValidationError, match="formula"):
        VehicleProfile.model_validate(profile_dict)
    del dec["formula"]
    dec["offset"] = 5
    with pytest.raises(ValidationError, match="reads past min_response_length"):
        VehicleProfile.model_validate(profile_dict)


def test_planning_draft_is_not_a_loadable_profile():
    draft = json.loads((ROOT / "docs/planning/vehicle-profile-draft.json").read_text())
    with pytest.raises(ValidationError):
        VehicleProfile.model_validate(draft)
