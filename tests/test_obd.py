"""B07: generic OBD codecs against independently worked values (SAE J1979)."""

import pytest

from toyotascan.diagnostics.obd import (
    MODE01,
    decode_dtc,
    matches_standard,
    next_range_supported,
    parse_dtc_response,
    parse_supported_pids,
)
from toyotascan.pipeline.decode import decode_scalar


@pytest.mark.parametrize(
    "response, expected",
    [
        ("410C1AF8", 1726.0),  # (0x1A*256 + 0xF8) / 4
        ("41057B", 83.0),  # 0x7B - 40
        ("410D3C", 60.0),
        ("411001F4", 5.0),  # 500 / 100 g/s
        ("4142375A", 14.17),  # 0x375A / 1000 V
        ("410F00", -40.0),
        ("411F0E10", 3600.0),
    ],
)
def test_mode01_worked_values(response, expected):
    payload = bytes.fromhex(response)
    assert decode_scalar(payload, MODE01[payload[1]].decoder).value == pytest.approx(expected)


def test_percentage_scaling():
    assert decode_scalar(bytes.fromhex("410480"), MODE01[0x04].decoder).value == pytest.approx(50.196, abs=1e-3)
    assert decode_scalar(bytes.fromhex("4111FF"), MODE01[0x11].decoder).value == pytest.approx(100.0)


def test_supported_pid_bitmap():
    base, pids = parse_supported_pids(bytes.fromhex("4100BE1FA813"))
    assert base == 0
    assert pids == (0x01, 0x03, 0x04, 0x05, 0x06, 0x07, 0x0C, 0x0D, 0x0E, 0x0F, 0x10,
                    0x11, 0x13, 0x15, 0x1C, 0x1F, 0x20)
    assert next_range_supported(base, pids)
    with pytest.raises(ValueError):
        parse_supported_pids(bytes.fromhex("410C1AF8"))


@pytest.mark.parametrize("raw, code", [("0133", "P0133"), ("C123", "U0123"), ("0A80", "P0A80"),
                                       ("9A80", "B1A80"), ("4300", "C0300")])
def test_dtc_decoding(raw, code):
    assert decode_dtc(bytes.fromhex(raw)) == code


def test_dtc_response_parsing():
    ok = parse_dtc_response(bytes.fromhex("430401330221C1230005"))
    assert ok.kind == "stored" and ok.codes == ("P0133", "P0221", "U0123", "P0005") and ok.problem is None
    none = parse_dtc_response(bytes.fromhex("4700"))
    assert none.kind == "pending" and none.codes == () and none.problem is None
    padded = parse_dtc_response(bytes.fromhex("4A0101330000"))
    assert padded.codes == ("P0133",) and padded.problem is None
    bad = parse_dtc_response(bytes.fromhex("43020133"))
    assert bad.problem == "declared 2 DTCs, decoded 1"


def test_simulation_profile_uses_standard_scaling(profile):
    generic = [q for q in profile.queries if q.codec == "signals" and q.request_payload.startswith("01")]
    assert generic and all(matches_standard(q) for q in generic)


def test_discovery_and_dtc_reports_through_session(profile):
    from toyotascan.contracts import DtcReport, Quality, SupportedPidReport
    from toyotascan.session import SimulationSession
    from toyotascan.simulator import get_scenario

    s = SimulationSession(profile, get_scenario("stored_dtcs"))
    recs = []
    s.sinks.append(recs.append)
    s.run(10, scans={2.0: ["obd.supported_pids_01_20", "obd.supported_pids_21_40", "obd.supported_pids_41_60",
                           "obd.dtc_stored", "obd.dtc_pending"]})
    pids = {r.base: r.pids for r in recs if isinstance(r, SupportedPidReport)}
    assert pids == {0x00: (0x01, 0x05, 0x0C, 0x0D, 0x0F, 0x20), 0x20: (0x40,), 0x40: (0x42, 0x46)}
    dtcs = {(r.ecu_id, r.service): r.codes for r in recs if isinstance(r, DtcReport)}
    assert dtcs == {("SIM-ENGINE", "stored"): ("P0128",), ("SIM-HV", "stored"): ("P0A80",),
                    ("SIM-ENGINE", "pending"): ("P0171",), ("SIM-HV", "pending"): ()}
    assert all(r.quality is Quality.VALID for r in recs if isinstance(r, DtcReport))


def test_no_reply_is_not_reported_as_no_codes(profile):
    from toyotascan.contracts import DtcReport, Exchange, ExchangeStatus, Provenance, Timestamps
    from toyotascan.pipeline import Normalizer

    prov = Provenance(session_id="s", source_mode="simulation", origin_mode="simulation", epoch=1,
                      profile_id=profile.profile_id, profile_hash=profile.profile_hash, decoder_version="d")
    ex = Exchange(seq=0, epoch=1, query_id="obd.dtc_stored", ecu_id="FUNCTIONAL", request_payload="03",
                  status=ExchangeStatus.NO_DATA,
                  timestamps=Timestamps(request_started_monotonic_ns=0, response_completed_monotonic_ns=1,
                                        received_utc="2026-01-01T00:00:00Z", quality="synthetic_virtual_clock"))
    (report,) = Normalizer(profile, prov).normalize(ex).reports
    assert isinstance(report, DtcReport) and report.quality.value == "missing" and report.codes == ()
