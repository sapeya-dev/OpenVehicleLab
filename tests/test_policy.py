import pytest

from toyotascan.contracts import VehicleProfile
from toyotascan.diagnostics.clock import VirtualClock
from toyotascan.policy import ApprovedRequest, PolicyDenied, RequestPolicy, check_read_payload
from toyotascan.policy.request import ApprovedAdapterCommand
from toyotascan.session import SimulationSession
from toyotascan.simulator import SimulatedTransport, get_scenario


def test_exact_profile_read_is_approved(profile):
    policy = RequestPolicy(profile)
    req = policy.approve("engine.coolant", "SIM-ENGINE", bytes.fromhex("0105"))
    assert req.payload_hex == "0105"


@pytest.mark.parametrize(
    "query, ecu, payload",
    [
        ("engine.coolant", "SIM-ENGINE", "0104"),  # different PID than reviewed
        ("engine.coolant", "SIM-HV", "0105"),  # different ECU
        ("not.in.profile", "SIM-ENGINE", "0105"),
        ("engine.coolant", "SIM-ENGINE", "04"),  # clear DTCs smuggled into a known query id
    ],
)
def test_anything_but_the_exact_reviewed_request_is_denied(profile, query, ecu, payload):
    policy = RequestPolicy(profile)
    with pytest.raises(PolicyDenied):
        policy.approve(query, ecu, bytes.fromhex(payload))
    assert policy.decisions[-1].allowed is False


@pytest.mark.parametrize(
    "payload, fragment",
    [
        ("04", "clear DTCs"),
        ("14FFFFFF", "clear diagnostic information"),
        ("2EF19001", "write data by identifier"),
        ("3101FF00", "routine control"),
        ("2701", "security access"),
        ("1101", "ECU reset"),
        ("1003", "session control"),
        ("2F123403", "input/output control"),
        ("3001", "input/output control by local identifier"),
        ("A0", "not on the read allowlist"),
        ("1914", "not a report sub-function"),
        ("010C0D0E0F101112", "length 8"),
    ],
)
def test_read_payload_check_denies_non_reads(payload, fragment):
    reason = check_read_payload(bytes.fromhex(payload))
    assert reason is not None and fragment in reason


def _profile_with(profile, **changes):
    d = profile.model_dump(mode="json")
    for k, v in changes.items():
        if k == "request":
            d["queries"][0]["request_payload"] = v
        else:
            d[k] = v
    return VehicleProfile.model_validate(d)


def test_write_in_profile_query_is_refused_before_any_send(profile):
    bad = _profile_with(profile, request="04")
    with pytest.raises(PolicyDenied, match="clear DTCs"):
        SimulationSession(bad, get_scenario("normal"))


@pytest.mark.parametrize("init", ["ATZ;04", "AT PP 0C SV 01", "ATMA", "ATBRD 23", "ATZ\r04", "04"])
def test_hidden_commands_in_initializers_are_refused(profile, init):
    bad = _profile_with(profile, adapter_initializers=["ATE0", init])
    with pytest.raises(PolicyDenied):
        RequestPolicy(bad)


def test_initializers_are_normalized(profile):
    p = _profile_with(profile, adapter_initializers=["at sh 7e0", "ATSP6"])
    assert [c.command for c in RequestPolicy(p).initializers] == ["ATSH7E0", "ATSP6"]


def test_approved_tokens_cannot_be_forged():
    with pytest.raises(PolicyDenied):
        ApprovedRequest("q", "E", b"\x04", (), object())
    with pytest.raises(PolicyDenied):
        ApprovedAdapterCommand("ATPP", object())


def test_transport_rejects_unapproved_requests():
    t = SimulatedTransport(get_scenario("normal"), seed=1, clock=VirtualClock())
    t.connect()
    with pytest.raises(PolicyDenied):
        t.execute(b"\x04")  # type: ignore[arg-type]
    assert t.sent_requests == []


def test_only_profile_requests_reach_the_transport(profile):
    s = SimulationSession(profile, get_scenario("normal"))
    s.run(10)
    allowed = {bytes.fromhex(q.request_payload) for q in profile.queries}
    assert s.transport.sent_requests and set(s.transport.sent_requests) <= allowed
    identity = {c.query_id for c in profile.identity_checks}
    on_demand = {bytes.fromhex(q.request_payload) for q in profile.queries
                 if q.schedule == "on_demand" and q.id not in identity}
    assert not set(s.transport.sent_requests) & on_demand  # nothing on-demand without a request
    assert bytes.fromhex("0904") in s.transport.sent_requests  # identity is checked at epoch start
    assert s.transport.sent_adapter_commands[:4] == ["ATE0", "ATL0", "ATS0", "ATH1"]
