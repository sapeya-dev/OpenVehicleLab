"""Acceptance and negative controls for the complete drive/case slice.

All evidence is original synthetic data. These tests establish software behavior,
not measurement validity or a vehicle-health threshold.
"""
import hashlib
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from toyotascan.api.app import create_app
from toyotascan.contracts import Measurement, SessionEvent
from toyotascan.evidence import derive_trip, write_sidecar
from toyotascan.evidence.cases import CaseStore, CurrentStratum, WindowSpec, make_case, compare_windows, window_evidence
from toyotascan.evidence.context import classify_segment
from toyotascan.evidence.records import DerivationManifest
from toyotascan.evidence import timeline as tl
from toyotascan.recording.session_file import SessionWriter, read_session

from .test_evidence import record, feature, m, seg, full_trip, ORIGIN
from .conftest import SIM_PROFILE
from .test_api import H, TOKEN


def rewrite(path, target, change):
    rec = read_session(path)
    with SessionWriter(target, rec.header) as writer:
        for r in change(rec.records):
            writer.write(r)
    return target


def specs(man):
    sid = man.raw[0].session_id
    return [WindowSpec(session_id=sid, connection_epoch=1, start_ns=35_000_000_000, end_ns=45_000_000_000,
                       role="comparison", label="Normal synthetic comparison"),
            WindowSpec(session_id=sid, connection_epoch=2, start_ns=275_000_000_000, end_ns=285_000_000_000,
                       role="symptom", label="Invented block-9 deviation")]


def case_of(path, man):
    return make_case(man, {man.raw[0].session_id: path}, specs(man), title="Synthetic battery investigation",
                     complaint="Does the recorded block spread repeat under similar load?",
                     hypothesis="Injected voltage deviation; compare matching current bands.",
                     next_test="Review another synthetic window; no vehicle procedure is executed.")


def test_full_trip_case_reopens_with_a_deviation_and_reference(full_trip, tmp_path):
    path, man = full_trip
    before = path.read_bytes()
    c = case_of(path, man)
    assert c.comparison.matched_delta_v > .30
    assert c.comparison.common_bands and c.comparison.symptom_common_fraction > .8
    assert {w.spec.role for w in c.windows} == {"symptom", "comparison"}
    assert all(w.raw_sha256 == hashlib.sha256(before).hexdigest() for w in c.windows)
    assert all(w.derivation_sha256 == man.digest() for w in c.windows)
    assert all(not w.health_claim_allowed and all(not f.health_claim for f in w.features) for w in c.windows)
    store = CaseStore(tmp_path / "cases")
    store.save(c); store.save(c)
    assert store.read(c.case_id) == c and len(store.list()) == 1
    assert path.read_bytes() == before


def test_m05_current_mix_changes_raw_mean_but_not_matched_behavior(full_trip):
    path, man = full_trip
    w = case_of(path, man).windows[0]
    low, high = "discharge 2–20 A", "discharge >20 A"
    before = w.model_copy(update={"strata": (CurrentStratum(band=low, eligible_s=90, spread_mean_v=.05),
                                           CurrentStratum(band=high, eligible_s=10, spread_mean_v=.2))})
    after = w.model_copy(update={"strata": (CurrentStratum(band=low, eligible_s=10, spread_mean_v=.05),
                                          CurrentStratum(band=high, eligible_s=90, spread_mean_v=.2))})
    cmp = compare_windows(after, before)
    assert cmp.unmatched_delta_v == pytest.approx(.12)
    assert cmp.matched_delta_v == pytest.approx(0)
    assert cmp.symptom_common_fraction == 1
    assert compare_windows(after, before.model_copy(update={"strata": ()})).matched_delta_v is None


def test_no_ready_observation_produces_unknown_not_inferred_ready(full_trip, tmp_path):
    path, _ = full_trip
    p = rewrite(path, tmp_path / "without-ready.jsonl", lambda rs: [r for r in rs if not
                (isinstance(r, Measurement) and r.signal_id == "hybrid.ready")])
    man = derive_trip([p])
    assert {c.state for c in man.contexts if c.dimension == "vehicle_power"} == {"unknown"}
    assert feature(man, "context.engine_stopped_ready").value is None
    assert any(c.state == "ecus_answering" for c in man.contexts)


def test_epoch_boundaries_are_enforced_in_windows_and_holds(full_trip):
    path, man = full_trip
    bad = specs(man)[0].model_copy(update={"start_ns": 145_000_000_000, "end_ns": 170_000_000_000})
    with pytest.raises(ValueError, match="one session and connection epoch"):
        window_evidence(man, path, bad)
    sample = next(r for r in read_session(path).records if isinstance(r, Measurement))
    wrong = sample.model_copy(update={"provenance": sample.provenance.model_copy(update={"epoch": 2})})
    s = tl.SegmentData(sample.provenance.session_id, 1, 0, int(10e9))
    with pytest.raises(ValueError, match="session/epoch"):
        tl.held([wrong], s)


def test_battery_sweep_cannot_borrow_another_sessions_provenance(full_trip, tmp_path):
    from toyotascan.contracts import BatterySweep
    path, _ = full_trip
    foreign = rewrite(path, tmp_path / "foreign-sweep.jsonl", lambda rs: [
        r.model_copy(update={"provenance": r.provenance.model_copy(update={"session_id": "another-session"})})
        if isinstance(r, BatterySweep) else r for r in rs])
    with pytest.raises(ValueError, match="provenance disagrees"):
        derive_trip([foreign])


def test_missing_interval_within_epoch_is_visible_and_not_observed(full_trip, tmp_path):
    path, _ = full_trip
    p = rewrite(path, tmp_path / "hole.jsonl", lambda rs: [r for r in rs if not
                (hasattr(r, "timestamps") and 50e9 < r.timestamps.response_completed_monotonic_ns < 80e9)])
    man = derive_trip([p])
    holes = [g for g in man.trip.missing if g.reason == "no_fresh_inputs"]
    assert sum((datetime.fromisoformat(g.wall_end_utc.replace('Z','+00:00')) -
                datetime.fromisoformat(g.wall_start_utc.replace('Z','+00:00'))).total_seconds()
               for g in holes) > 24
    assert feature(man, "trip.observed_time").eligible_s < 265


def test_trailing_disconnect_remains_inside_recorded_trip_coverage(full_trip, tmp_path):
    path, _ = full_trip
    def stop_early(rs):
        kept = [r for r in rs if not (
            isinstance(r, SessionEvent) and r.monotonic_ns >= 100e9 or
            hasattr(r, "timestamps") and r.timestamps.response_completed_monotonic_ns >= 100e9)]
        kept += [SessionEvent(kind=kind, epoch=1, monotonic_ns=int(t * 1e9),
                              wall_utc=(ORIGIN + timedelta(seconds=t)).isoformat())
                 for kind, t in (("disconnected", 100), ("session_stopped", 300))]
        return kept
    stopped = rewrite(path, tmp_path / "trailing-gap.jsonl", stop_early)
    man = derive_trip([stopped])
    obs = feature(man, "trip.observed_time")
    assert obs.scope_s == 300 and obs.coverage < 1 / 3
    assert man.trip.segments[-1].end_ns == 100_000_000_000
    assert any(g.reason == "link_down" and g.wall_end_utc == man.trip.wall_end_utc for g in man.trip.missing)
    assert all(c.end_ns <= 100e9 for c in man.contexts)
    other = record(tmp_path, "normal", duration=20, sid="overlapping-tail", origin=ORIGIN + timedelta(seconds=250))
    with pytest.raises(ValueError, match="overlap"):
        derive_trip([stopped, other])


def test_manifest_rejects_ghost_contexts_and_bad_versions(full_trip):
    _, man = full_trip
    doc = man.model_dump(mode="json")
    doc["contexts"][0]["connection_epoch"] = 99
    with pytest.raises(ValidationError, match="outside"):
        DerivationManifest.model_validate(doc)
    doc = man.model_dump(mode="json"); doc["contexts"][0]["classifier_version"] = "ghost"
    with pytest.raises(ValidationError, match="version"):
        DerivationManifest.model_validate(doc)


def test_duplicate_and_overlapping_raw_sessions_are_rejected(tmp_path):
    a = record(tmp_path, "normal", duration=20, sid="part-a")
    b = record(tmp_path, "normal", duration=20, sid="part-b", origin=ORIGIN + timedelta(seconds=10))
    with pytest.raises(ValueError, match="duplicate"):
        derive_trip([a, a])
    with pytest.raises(ValueError, match="overlap"):
        derive_trip([a, b])
    with pytest.raises(ValueError, match="at least one"):
        derive_trip([])


def test_mid_recording_calibration_change_refused(full_trip, tmp_path):
    from toyotascan.contracts import IdentityReport
    path, _ = full_trip
    def alter(rs):
        ident = next(r for r in rs if isinstance(r, IdentityReport) and r.kind == "calibration_id")
        return rs + [ident.model_copy(update={"values": ("DIFFERENT",)})]
    p = rewrite(path, tmp_path / "changed-cal.jsonl", alter)
    with pytest.raises(ValueError, match="calibration changed"):
        derive_trip([p])


def test_corruption_and_changed_raw_evidence_are_rejected(full_trip, tmp_path):
    path, man = full_trip
    changed = tmp_path / "corrupt.jsonl"
    changed.write_bytes(path.read_bytes().replace(b'"seed":1', b'"seed":2', 1))
    with pytest.raises(ValueError, match="hash_mismatch"):
        derive_trip([changed])
    with pytest.raises(ValueError, match="changed"):
        window_evidence(man, changed, specs(man)[0])


def test_derivation_hashes_the_same_byte_snapshot_it_parses(full_trip, tmp_path, monkeypatch):
    from toyotascan.evidence import trip
    original, _ = full_trip
    path = tmp_path / original.name
    before = original.read_bytes()
    path.write_bytes(before)
    parse = trip.read_session_bytes

    def changed_after_capture(data, **kwargs):
        # Another process can change the path between byte capture and parsing.
        # The derived identity must still name exactly the captured inputs.
        path.write_bytes(before + b"external modification\n")
        return parse(data, **kwargs)

    monkeypatch.setattr(trip, "read_session_bytes", changed_after_capture)
    man = derive_trip([path])
    assert man.raw[0].sha256 == hashlib.sha256(before).hexdigest()
    assert man.raw[0].sha256 != hashlib.sha256(path.read_bytes()).hexdigest()
    with pytest.raises(ValueError, match="changed"):
        window_evidence(man, path, specs(man)[0])


def test_window_references_hold_anchors_before_its_left_boundary(full_trip):
    path, man = full_trip
    spec = specs(man)[0]
    evidence = window_evidence(man, path, spec)
    sd = tl.split_segments(spec.session_id, read_session(path).records)[0]
    for sid in ("hv_battery.current", "hv_battery.block_voltage.09", "hv_battery.soc"):
        anchor = next(m for m in reversed(sd.samples[sid]) if tl.t_of(m) < spec.start_ns)
        assert anchor.exchange_seq in evidence.exchange_seqs


def test_immutable_derivations_preserve_both_versions(full_trip, tmp_path):
    _, man = full_trip
    a = write_sidecar(man, tmp_path)
    b = write_sidecar(man.model_copy(update={"software_version": "next-analysis"}), tmp_path)
    assert a != b and a.exists() and b.exists()
    assert write_sidecar(man, tmp_path) == a


def test_backup_restores_raw_case_and_derivation(full_trip, tmp_path):
    from toyotascan.recording.backup import create_backup, restore_backup
    path, man = full_trip
    folder = tmp_path / "source"; folder.mkdir()
    (folder / path.name).write_bytes(path.read_bytes())
    case = case_of(path, man)
    CaseStore(folder / "cases").save(case)
    derived = write_sidecar(man, folder / "derived")
    archive = tmp_path / "backup.tar.gz"
    create_backup(folder, archive)
    restored = tmp_path / "restored"
    restore_backup(archive, restored)
    assert CaseStore(restored / "cases").read(case.case_id) == case
    assert (restored / "derived" / derived.name).read_bytes() == derived.read_bytes()
    assert (restored / path.name).read_bytes() == path.read_bytes()


def test_pack_uses_shortest_deadline_and_unique_block_positions(full_trip):
    path, man = full_trip
    sd = tl.split_segments(man.raw[0].session_id, read_session(path).records)[0]
    sw = sd.sweeps[0]
    t = sw.timestamps.response_completed_monotonic_ns
    sd.sweeps = [sw]; sd.end_ns = t + int(10e9)
    sd.samples = {sid: [m.model_copy(update={"freshness_deadline_ms": 1000 if sid.endswith(".01") else 5000})
                        for m in ms if m.sweep_id == sw.sweep_id]
                  for sid, ms in sd.samples.items() if sid.startswith("hv_battery.block_voltage.")}
    assert tl.pack_voltage(sd)[0].seconds == pytest.approx(1)
    sd.samples["hv_battery.block_voltage.02"] = sd.samples["hv_battery.block_voltage.01"]
    assert tl.pack_voltage(sd) == []


def test_cold_start_does_not_borrow_a_later_intake_sample(full_trip, tmp_path):
    path, _ = full_trip
    p = rewrite(path, tmp_path / "late-air.jsonl", lambda rs: [r for r in rs if not
                (isinstance(r, Measurement) and r.signal_id == "engine.intake_air_temperature" and tl.t_of(r) < 50e9)])
    assert feature(derive_trip([p]), "trip.cold_start").value is None


def test_old_summary_current_filter_uses_epoch_and_never_future(full_trip):
    from toyotascan.analysis.summary import _condition_mask
    path, _ = full_trip
    rec = read_session(path)
    current = next(r for r in rec.records if isinstance(r, Measurement) and r.signal_id == "hv_battery.current")
    current = current.model_copy(update={"value": 1.0})
    end = SessionEvent(kind="session_stopped", epoch=1, monotonic_ns=tl.t_of(current) + int(5e9), wall_utc="2026-01-01T00:00:00Z")
    rec.records = [current, end]
    mask = _condition_mask(rec, ("abs_current_below", 10))
    assert mask(current)
    assert not mask(current.model_copy(update={"provenance": current.provenance.model_copy(update={"epoch": 2})}))
    assert not mask(current.model_copy(update={"timestamps": current.timestamps.model_copy(update={
        "response_completed_monotonic_ns": tl.t_of(current) - 1})}))


def test_cases_and_trace_api_use_auth_and_persist(full_trip, tmp_path):
    path, man = full_trip
    dst = tmp_path / path.name; dst.write_bytes(path.read_bytes())
    app = create_app(SIM_PROFILE, tmp_path, token=TOKEN, allowed_hosts=("testserver",))
    sid = man.raw[0].session_id
    with TestClient(app) as client:
        body = {"sessions": [sid], "title": "Review case", "complaint": "Compare the injected deviation",
                "windows": [w.model_dump() for w in specs(man)]}
        assert client.post("/api/v1/cases", json=body).status_code == 401
        r = client.post("/api/v1/cases", headers=H, json=body)
        assert r.status_code == 201, r.text
        cid = r.json()["case_id"]
        assert client.get(f"/api/v1/cases/{cid}", headers=H).json() == r.json()
        assert len(client.get("/api/v1/cases", headers=H).json()["cases"]) == 1
        trace = client.get(f"/api/v1/sessions/{sid}/drive-series", headers=H).json()
        assert trace["raw_sha256"] == man.raw[0].sha256
        assert {s["connection_epoch"] for s in trace["series"]} == {1, 2}
        assert any(s["signal_id"] == "battery.spread" and s["points"] for s in trace["series"])
        assert client.get("/api/v1/trips", params={"sessions": ",,"}, headers=H).status_code == 422
        body["windows"][1]["end_ns"] = 500_000_000_000
        assert client.post("/api/v1/cases", headers=H, json=body).status_code == 422
    # A new application process can read the saved case.
    again = create_app(SIM_PROFILE, tmp_path, token=TOKEN, allowed_hosts=("testserver",))
    with TestClient(again) as client:
        assert client.get(f"/api/v1/cases/{cid}", headers=H).json()["title"] == "Review case"
