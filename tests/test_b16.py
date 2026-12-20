"""B16: index, bookmarks, exports, redaction, report, compare, backup."""

import csv
import gzip
import io
import json
import tarfile

import pytest

from toyotascan.analysis.report import render_report
from toyotascan.analysis.summary import compare, summarize
from toyotascan.contracts import IdentityReport
from toyotascan.recording import read_session
from toyotascan.recording.backup import BackupError, create_backup, restore_backup
from toyotascan.recording.export import (
    RedactionError,
    csv_safe,
    export_csv,
    export_json,
    redact_recording,
    write_redacted,
)
from toyotascan.recording.index import SessionIndex
from toyotascan.session import run_to_file
from toyotascan.simulator import get_scenario

VIN = "SYNTHVN0000000001"


@pytest.fixture
def with_vin(profile, tmp_path):
    path = tmp_path / "vin.jsonl.gz"
    run_to_file(profile, get_scenario("stored_dtcs"), path, duration_s=12,
                scans={2.0: ["ident.vin", "obd.dtc_stored", "obd.monitor_status"]})
    return path


@pytest.fixture
def plain(profile, tmp_path):
    path = tmp_path / "plain.jsonl.gz"
    run_to_file(profile, get_scenario("block_deviation"), path, duration_s=40)
    return path


def raw_text(path):
    return gzip.decompress(path.read_bytes()).decode()


def test_vin_session_is_flagged(with_vin):
    rec = read_session(with_vin)
    assert rec.contains_vin and rec.footer.identifiers_recorded == ("vin",)
    assert any(isinstance(r, IdentityReport) and r.values == (VIN,) for r in rec.records)
    assert VIN.encode().hex().upper() in raw_text(with_vin)


def test_redaction_removes_every_form_of_the_vin(with_vin, tmp_path):
    out = write_redacted(with_vin, tmp_path / "r.jsonl.gz")
    text = raw_text(out)
    for form in (VIN, VIN.lower(), VIN.encode().hex(), VIN.encode().hex().upper()):
        assert form not in text
    rec = read_session(out)
    assert rec.integrity == "verified" and rec.header.privacy.redacted and not rec.contains_vin


def test_redaction_fails_closed_when_an_identifier_survives(with_vin):
    rec = read_session(with_vin)
    # An identifier the code cannot strip (it is the profile id) must abort.
    with pytest.raises(RedactionError):
        redact_recording(rec, extra_identifiers=(rec.header.profile_id,))


def test_csv_export_is_redacted_and_formula_safe(with_vin):
    data = export_csv(read_session(with_vin))
    assert VIN not in data
    rows = list(csv.DictReader(io.StringIO(data)))
    assert rows and {"measurement"} <= {r["record"] for r in rows}
    assert csv_safe("=HYPERLINK(\"x\")") == "'=HYPERLINK(\"x\")" and csv_safe("-1+2") == "'-1+2"
    assert csv_safe(-1.5) == -1.5


def test_json_export_states_mode(plain):
    doc = json.loads(export_json(read_session(plain)))
    assert doc["source_mode"] == "simulation" and "not vehicle evidence" in doc["evidence_note"]
    assert doc["header"]["privacy"]["redacted"] is True


def test_summary_and_report(plain, with_vin):
    s = summarize(read_session(plain))
    assert s.source_mode == "simulation" and s.sweeps["complete"] == s.sweeps["total"] > 0
    assert any(f["rule_id"] == "battery.block_spread" for f in s.findings)
    assert {a["area"]: a["status"] for a in s.systems}["Brakes and stability"] == "not scanned"
    html = render_report(s)
    assert "SIMULATION" in html and "Not vehicle evidence" in html and "<script" not in html
    d = summarize(read_session(with_vin))
    html = render_report(d)
    assert "P0128" in html and "MIL ON" in html


def test_report_escapes_user_text(plain):
    s = summarize(read_session(plain))
    html = render_report(s, bookmarks=[{"t_ns": 1, "label": "<img src=x onerror=alert(1)>", "note": None}])
    assert "<img" not in html and "&lt;img" in html


def test_dtc_no_answer_is_not_no_codes(profile, tmp_path):
    path = tmp_path / "d.jsonl"
    run_to_file(profile, get_scenario("normal"), path, duration_s=8, scans={2.0: ["obd.dtc_stored"]})
    html = render_report(summarize(read_session(path)))
    assert "answered: no codes reported" in html


def test_condition_filtered_compare(profile, tmp_path):
    a, b = tmp_path / "a.jsonl", tmp_path / "b.jsonl"
    run_to_file(profile, get_scenario("normal"), a, duration_s=60)
    run_to_file(profile, get_scenario("block_deviation"), b, duration_s=60)
    c = compare(read_session(a), read_session(b), condition=("abs_current_below", 10.0))
    row = next(r for r in c["rows"] if r["signal_id"] == "hv_battery.block_voltage.09")
    assert row["delta_mean"] is not None and row["delta_mean"] < 0
    assert c["condition"] == "abs_current_below 10.0"


def test_index_and_bookmarks(plain, tmp_path):
    idx = SessionIndex(tmp_path / "idx" / "index.sqlite")
    sid = idx.ensure_indexed(plain)
    assert idx.ensure_indexed(plain) == sid
    pts = idx.samples(sid, "engine.coolant_temperature")
    assert len(pts) > 30 and pts == sorted(pts)
    b = idx.add_bookmark(sid, 5_000_000_000, "hill", "climbing")
    assert idx.bookmarks(sid)[0]["label"] == "hill"
    assert idx.delete_bookmark(sid, b["id"]) and idx.bookmarks(sid) == []
    idx.close()


def test_backup_restore_round_trip(plain, tmp_path):
    sessions = plain.parent
    idx = SessionIndex(sessions / "index.sqlite")
    sid = idx.ensure_indexed(plain)
    idx.add_bookmark(sid, 1, "mark")
    idx.close()
    archive = tmp_path / "out" / "b.tar.gz"
    m = create_backup(sessions, archive)
    assert f"sessions/{plain.name}" in m["files"]
    dst = tmp_path / "restored"
    restored = restore_backup(archive, dst)
    assert (dst / plain.name).read_bytes() == plain.read_bytes() and restored
    assert SessionIndex(dst / "index.sqlite").bookmarks(sid)[0]["label"] == "mark"
    assert restore_backup(archive, dst) == []  # never overwrites
    with pytest.raises(FileExistsError):
        create_backup(sessions, archive)


def test_restore_rejects_tampered_or_unsafe_archives(plain, tmp_path):
    archive = tmp_path / "b.tar.gz"
    create_backup(plain.parent, archive)
    with tarfile.open(archive) as t:
        members = {m.name: t.extractfile(m).read() for m in t.getmembers()}
    bad = tmp_path / "bad.tar.gz"
    with tarfile.open(bad, "w:gz") as t:
        for name, data in members.items():
            if name.startswith("sessions/"):
                data = data[:-1] + b"X"
            info = tarfile.TarInfo(name)
            info.size = len(data)
            t.addfile(info, io.BytesIO(data))
    with pytest.raises(BackupError, match="checksum"):
        restore_backup(bad, tmp_path / "r1")
    evil = tmp_path / "evil.tar.gz"
    with tarfile.open(evil, "w:gz") as t:
        info = tarfile.TarInfo("../escape.jsonl")
        info.size = 1
        t.addfile(info, io.BytesIO(b"x"))
    with pytest.raises(BackupError, match="unsafe"):
        restore_backup(evil, tmp_path / "r2")
    assert not (tmp_path / "escape.jsonl").exists()
