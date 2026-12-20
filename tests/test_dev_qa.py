"""Evidence gates must fail closed, preserve exit codes, and bind their source."""

from __future__ import annotations

import json
import io
import importlib.util
import marshal
import os
from pathlib import Path
import shutil
import subprocess
import struct
import sys
import tarfile

import pytest

from tools.dev import bootstrap, qa, qa_support as support

ROOT = Path(__file__).resolve().parents[1]


def test_command_failure_missing_tool_and_timeout_are_retained(tmp_path):
    for name, command, status in [
        ("failure", [sys.executable, "-c", "print('failure evidence'); raise SystemExit(23)"], "failed"),
        ("missing", [str(tmp_path / "absent-executable")], "missing"),
        ("timeout", [sys.executable, "-c", "import time; time.sleep(10)"], "timeout"),
    ]:
        result = support.run_command(name, command, cwd=tmp_path, env=os.environ.copy(), log=tmp_path / f"{name}.log", timeout=.1)
        assert result["status"] == status
        assert result["log_sha256"] == support.sha256(Path(result["log"]))
        if name == "failure":
            assert result["exit_code"] == 23
            assert "failure evidence" in Path(result["log"]).read_text()


@pytest.mark.parametrize("dirty,changed,missing,fast,expected", [
    (False, False, False, False, True),
    (True, False, False, False, False),
    (False, True, False, False, False),
    (False, False, True, False, False),
    (True, False, False, True, True),
])
def test_only_clean_unchanged_complete_full_run_is_accepted(dirty, changed, missing, fast, expected):
    before = {"clean": not dirty, "revision": "a", "sha256": "h", "status": "dirty" if dirty else ""}
    after = dict(before, sha256="changed" if changed else "h")
    result = support.outcome("fast" if fast else "full", before, after,
                             [{"required": True, "status": "missing" if missing else "passed"}])
    assert (result["status"] == "passed") is expected
    assert result["full_automated_acceptance"] is (expected and not fast)
    assert "separate reviewed evidence" in result["scope"]


def test_worktree_concurrent_qa_is_rejected(tmp_path):
    with qa.worktree_lock(tmp_path):
        with pytest.raises(RuntimeError, match="already running"):
            with qa.worktree_lock(tmp_path):
                pytest.fail("overlapping QA acquired the lock")


def test_environment_overrides_cannot_filter_tests_or_redirect_installs(tmp_path, monkeypatch):
    monkeypatch.setenv("PYTEST_ADDOPTS", "-k never_run")
    monkeypatch.setenv("UV_PROJECT", "/another-worker")
    monkeypatch.setenv("UV_PROJECT_ENVIRONMENT", "/another-venv")
    monkeypatch.setenv("NODE_OPTIONS", "--require /unexpected-code.js")
    monkeypatch.setenv("PLAYWRIGHT_BROWSERS_PATH", "/shared-browsers")
    monkeypatch.setenv("GIT_DIR", "/foreign/.git")
    monkeypatch.setenv("GIT_WORK_TREE", "/foreign")
    monkeypatch.setenv("PYTHONPYCACHEPREFIX", "/foreign-bytecode")
    env = bootstrap.isolated_env(tmp_path)
    assert "PYTEST_ADDOPTS" not in env and "UV_PROJECT" not in env and "NODE_OPTIONS" not in env
    assert env["UV_PROJECT_ENVIRONMENT"] == str(tmp_path / ".venv")
    assert env["PLAYWRIGHT_BROWSERS_PATH"] == str(tmp_path / ".venv/playwright")
    assert not any(k.startswith("GIT_") for k in env)
    assert env["PYTHONPYCACHEPREFIX"] != "/foreign-bytecode"
    assert Path(env["PYTHONPYCACHEPREFIX"]).is_dir()


def test_frontend_lock_check_detects_compatible_but_unlocked_version(tmp_path):
    packages = {"": {"version": "1"}, "node_modules/example": {"version": "1.2.3", "integrity": "hash"},
                "node_modules/optional": {"version": "2.0.0", "optional": True}}
    module = tmp_path / "node_modules/example"
    module.mkdir(parents=True)
    (tmp_path / "package-lock.json").write_text(json.dumps({"packages": packages}))
    hidden = tmp_path / "node_modules/.package-lock.json"
    hidden.write_text(json.dumps({"packages": {"node_modules/example": packages["node_modules/example"]}}))
    (module / "package.json").write_text(json.dumps({"version": "1.2.3"}))
    assert support.npm_lock_errors(tmp_path) == []
    (module / "package.json").write_text(json.dumps({"version": "1.2.4"}))
    assert "installed version differs" in support.npm_lock_errors(tmp_path)[0]
    hidden.write_text(json.dumps({"packages": {}}))
    assert "required locked dependency missing" in support.npm_lock_errors(tmp_path)[0]


def init_source(root):
    for file in ["pyproject.toml", "uv.lock", "apps/web/package.json", "apps/web/package-lock.json", *bootstrap.PINS.values()]:
        target = root / file
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("source\n")
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    subprocess.run(["git", "add", "."], cwd=root, check=True)
    subprocess.run(["git", "-c", "user.name=QA Control", "-c", "user.email=qa@example.invalid",
                    "commit", "-qm", "synthetic control"], cwd=root, check=True)


def test_source_change_invalidates_run_and_preserves_artifact_hashes(tmp_path, monkeypatch):
    init_source(tmp_path)
    before = support.source_state(tmp_path)
    (tmp_path / "uv.lock").write_text("changed\n")
    assert not support.same_source(before, support.source_state(tmp_path))
    (tmp_path / "uv.lock").write_text("source\n")
    commands = [
        {"name": "mutate", "command": [sys.executable, "-c", "from pathlib import Path; Path('uv.lock').write_text('changed')"], "cwd": tmp_path, "needs": ()},
        {"name": "must-not-run", "command": [sys.executable, "-c", "raise SystemExit(99)"], "cwd": tmp_path, "needs": ()},
    ]
    monkeypatch.setattr(qa, "plan", lambda *a, **k: commands)
    monkeypatch.setattr(qa, "verified_dependencies", lambda root: {"root": str(root)})
    code, run = qa.execute(tmp_path, fast=True, port=None)
    manifest = json.loads((run / "manifest.json").read_text())
    assert code == 1 and manifest["result"]["source_unchanged"] is False
    assert manifest["checks"][1]["status"] == "missing"
    assert "source changed" in manifest["checks"][1]["reason"]
    assert manifest["source_changes"]["changed"] == ["uv.lock"]
    assert manifest["initial_source"]["revision"] == before["revision"]
    for path, digest in manifest["artifacts"].items():
        assert support.sha256(run / path) == digest
    assert (run / "manifest.sha256").read_text().startswith(support.sha256(run / "manifest.json"))


def test_generation_comparison_rejects_missing_changed_extra_and_empty_outputs(tmp_path):
    a, b = tmp_path / "expected", tmp_path / "actual"
    a.mkdir()
    b.mkdir()
    helper = ROOT / "tools/dev/qa_support.py"

    def compare():
        return subprocess.run([sys.executable, str(helper), "compare-tree", str(a), str(b)], capture_output=True)

    assert compare().returncode == 1
    (a / "x").write_text("source")
    (b / "x").write_text("source")
    assert compare().returncode == 0
    (b / "x").write_text("stale")
    assert compare().returncode == 1
    (b / "x").unlink()
    assert compare().returncode == 1
    (b / "x").write_text("source")
    (b / "extra").write_text("unexpected")
    assert compare().returncode == 1


def test_reports_reject_empty_skipped_and_updated_baseline_evidence(tmp_path):
    junit = tmp_path / "pytest.xml"
    junit.write_text('<testsuites><testsuite><testcase name="passed"/></testsuite></testsuites>')
    assert support.report_errors("check-pytest", junit) == []
    junit.write_text('<testsuites><testsuite><testcase name="skipped"><skipped/></testcase></testsuite></testsuites>')
    assert support.report_errors("check-pytest", junit) == ["pytest report contains skipped"]
    junit.write_text("<testsuites/>")
    assert support.report_errors("check-pytest", junit)
    vitest = tmp_path / "vitest.json"
    report = {"numTotalTests": 1, "numPassedTests": 1, "success": True}
    vitest.write_text(json.dumps(report))
    assert support.report_errors("check-vitest", vitest) == []
    vitest.write_text(json.dumps(dict(report, snapshot={"updated": 1})))
    assert support.report_errors("check-vitest", vitest)


def test_full_plan_runs_all_playwright_and_checks_generated_outputs(tmp_path):
    steps = qa.plan(ROOT, tmp_path, fast=False, port=18765)
    by_name = {s["name"]: s for s in steps}
    assert {"pytest", "vitest", "ruff", "python-lock", "typescript-build", "schema-consistency",
            "types-consistency", "build-consistency", "playwright", "playwright-evidence", "automated-rubric",
            "ticket-validation", "event-demo", "battery-demo", "battery-demo-evidence",
            "history-demo", "history-demo-evidence", "history-browser-fixture", "maintenance-demo",
            "maintenance-demo-evidence", "maintenance-browser-fixture"} <= by_name.keys()
    browser = by_name["playwright"]["command"]
    assert "--grep" not in browser and "--update-snapshots" not in browser
    config = (tmp_path / "playwright.config.ts").read_text()
    assert str(tmp_path / "sessions") in config and '"updateSnapshots": "none"' in config
    assert '"forbidOnly": true' in config and "18765" in config
    assert "--automated-only" in by_name["automated-rubric"]["command"]
    assert not any("comprehension.json" in arg for s in steps for arg in s["command"])
    assert by_name["event-demo"]["needs"] == ("python-lock",)
    assert by_name["battery-demo"]["needs"] == ("python-lock",)
    assert by_name["battery-demo-evidence"]["needs"] == ("battery-demo",)
    assert by_name["history-demo"]["needs"] == ("python-lock",)
    assert by_name["history-demo-evidence"]["needs"] == ("history-demo",)
    assert by_name["history-browser-fixture"]["needs"] == ("history-demo-evidence",)
    assert "history-browser-fixture" in by_name["playwright"]["needs"]
    assert by_name["maintenance-demo"]["needs"] == ("python-lock",)
    assert by_name["maintenance-demo-evidence"]["needs"] == ("maintenance-demo",)
    assert by_name["maintenance-browser-fixture"]["needs"] == ("maintenance-demo-evidence", "history-browser-fixture")
    assert "maintenance-browser-fixture" in by_name["playwright"]["needs"]
    fast = {s["name"] for s in qa.plan(ROOT, tmp_path, fast=True, port=0)}
    assert "ticket-validation" in fast and "event-demo" not in fast
    assert "battery-demo" not in fast and "battery-demo-evidence" not in fast
    assert "history-demo" not in fast and "history-demo-evidence" not in fast
    assert "maintenance-demo" not in fast and "maintenance-demo-evidence" not in fast


@pytest.fixture(scope="module")
def battery_demo(tmp_path_factory):
    from scripts.demo_battery_case import demonstrate
    out = tmp_path_factory.mktemp("battery-demo-controls") / "demo"
    demonstrate(out)
    return out


def test_actual_battery_demo_has_bound_complete_evidence(battery_demo):
    assert support.battery_demo_errors(battery_demo) == []


@pytest.fixture(scope="module")
def history_demo(tmp_path_factory):
    from scripts.demo_drive_history import demonstrate
    out = tmp_path_factory.mktemp("history-demo-controls") / "demo"
    assert demonstrate(out)["passed"]
    return out


def test_actual_history_demo_has_bound_complete_evidence(history_demo):
    report = support.history_demo_report(history_demo)
    assert report["errors"] == [] and report["history_demo_evidence_complete"] is True
    assert report["artifacts"]["result.json"] == support.sha256(history_demo / "result.json")


@pytest.mark.parametrize("mutation", ["missing-result", "false-check", "truthy-check", "missing-raw", "changed-comparison",
                                    "empty-artifacts", "health-claim", "missing-assignment-rebound", "missing-backup-rebound",
                                    "changed-raw-reference", "changed-oracle-rebound", "missing-archive-raw-rebound"])
def test_history_demo_rejects_missing_false_or_rebound_evidence(tmp_path, history_demo, mutation):
    folder = tmp_path / "demo"; shutil.copytree(history_demo, folder)
    path = folder / "result.json"; result = json.loads(path.read_bytes())
    if mutation == "missing-result":
        path.unlink()
    elif mutation in ("false-check", "truthy-check"):
        result["checks"]["driving_mix_changes_unmatched_only"] = False if mutation == "false-check" else 1
    elif mutation == "missing-raw":
        (folder / "restored/history-reference-1.jsonl").unlink()
    elif mutation == "changed-comparison":
        (folder / "comparison.json").write_text("{}")
    elif mutation == "empty-artifacts":
        result["artifacts"] = {}
    elif mutation == "health-claim":
        result["health_claim_allowed"] = True
    elif mutation == "changed-raw-reference":
        result["raw_sha256"]["history-reference-1"] = "f" * 64
    else:
        if mutation == "missing-assignment-rebound":
            assignment = next((folder / "sessions/drive-history").glob("ha-*.history.json")).name
            for prefix in ("sessions", "restored"):
                (folder / prefix / "drive-history" / assignment).unlink()
        elif mutation == "missing-backup-rebound":
            (folder / "backup.tar.gz").unlink()
        elif mutation == "missing-archive-raw-rebound":
            archive = folder / "backup.tar.gz"
            with tarfile.open(archive, "r:gz") as tar:
                members = {member.name: tar.extractfile(member).read() for member in tar.getmembers()}
            missing = "sessions/history-reference-1.jsonl"
            del members[missing]
            manifest = json.loads(members["manifest.json"]); del manifest["files"][missing]
            members["manifest.json"] = json.dumps(manifest).encode()
            with tarfile.open(archive, "w:gz") as tar:
                for name, data in members.items():
                    entry = tarfile.TarInfo(name); entry.size = len(data)
                    tar.addfile(entry, io.BytesIO(data))
        else:
            (folder / "controls.json").write_text("{}")
        result["artifacts"] = {p: h for p, h in support.tree_hashes(folder).items() if p != "result.json"}
    if mutation != "missing-result":
        path.write_text(json.dumps(result))
    assert support.history_demo_report(folder)["errors"]


def test_history_browser_seed_has_only_verified_raw_and_never_overwrites(tmp_path, history_demo):
    destination = tmp_path / "browser-sessions"; destination.mkdir()
    support.seed_history_browser(history_demo, destination)
    assert len(list(destination.iterdir())) == 8
    for path in destination.iterdir():
        assert path.suffix == ".jsonl" and path.read_bytes() == (history_demo / "sessions" / path.name).read_bytes()
    with pytest.raises(ValueError, match="empty"):
        support.seed_history_browser(history_demo, destination)


@pytest.mark.parametrize("mutation", ["missing-result", "false-check", "truthy-check", "missing-raw",
                                    "changed-evidence", "empty-artifacts", "changed-raw-reference",
                                    "missing-derived-rebound", "unsupported-health", "missing-backup-rebound"])
def test_battery_demo_rejects_missing_false_or_changed_evidence(tmp_path, battery_demo, mutation):
    folder = tmp_path / "demo"
    shutil.copytree(battery_demo, folder)
    target = folder / "result.json"
    result = json.loads(target.read_text())
    if mutation == "missing-result":
        target.unlink()
    elif mutation in ("false-check", "truthy-check"):
        result["checks"]["restored_raw_matches"] = False if mutation == "false-check" else 1
    elif mutation == "missing-raw":
        (folder / "restored/ar07-symptom.jsonl").unlink()
    elif mutation == "changed-evidence":
        next((folder / "sessions/case-battery").glob("*.json")).write_text("{}")
    elif mutation == "empty-artifacts":
        result["artifacts"] = {}
    elif mutation == "changed-raw-reference":
        result["raw_sha256"]["ar07-comparison"] = "0" * 64
    elif mutation == "unsupported-health":
        result["health_claim_allowed"] = True
    else:
        if mutation == "missing-derived-rebound":
            for prefix in ("sessions", "restored"):
                shutil.rmtree(folder / prefix / "derived")
        else:
            (folder / "backup.tar.gz").unlink()
        result["artifacts"] = {p: h for p, h in support.tree_hashes(folder).items() if p != "result.json"}
    if mutation != "missing-result":
        target.write_text(json.dumps(result))
    assert support.battery_demo_errors(folder)


@pytest.fixture(scope="module")
def maintenance_demo(tmp_path_factory):
    from scripts.demo_maintenance_history import demonstrate
    out = tmp_path_factory.mktemp("maintenance-demo-controls") / "demo"
    assert demonstrate(out)["passed"]
    return out


def test_actual_maintenance_demo_has_bound_complete_evidence(maintenance_demo):
    report = support.maintenance_demo_report(maintenance_demo)
    assert report["errors"] == [] and report["maintenance_demo_evidence_complete"] is True
    assert report["artifacts"]["result.json"] == support.sha256(maintenance_demo / "result.json")


@pytest.mark.parametrize("mutation", ["truthy-check", "causal-claim", "missing-head-rebound", "missing-reservation-rebound",
                                    "projection-rebound", "missing-archive-head-rebound"])
def test_maintenance_demo_rejects_invalid_or_rebound_history(tmp_path, maintenance_demo, mutation):
    folder = tmp_path / "demo"
    shutil.copytree(maintenance_demo, folder)
    path = folder / "result.json"
    result = json.loads(path.read_bytes())
    if mutation == "truthy-check":
        result["checks"]["stale_head_rejected"] = 1
    elif mutation == "causal-claim":
        result["causal_claim_allowed"] = True
    elif mutation in ("missing-head-rebound", "missing-reservation-rebound"):
        pattern, subdir = ("*.head.maintenance.json", "maintenance") if mutation == "missing-head-rebound" else ("ht-*.history.json", "drive-history")
        name = next((folder / "sessions" / subdir).glob(pattern)).name
        for prefix in ("sessions", "restored"):
            (folder / prefix / subdir / name).unlink()
    elif mutation == "projection-rebound":
        view_path = folder / "view.json"
        view = json.loads(view_path.read_bytes())
        view["ledger"]["items"] = []
        view_path.write_text(json.dumps(view))
    else:
        archive = folder / "backup.tar.gz"
        with tarfile.open(archive, "r:gz") as tar:
            members = {member.name: tar.extractfile(member).read() for member in tar.getmembers()}
        missing = next(name for name in members if ".head.maintenance.json" in name)
        del members[missing]
        manifest = json.loads(members["manifest.json"])
        del manifest["files"][missing]
        members["manifest.json"] = json.dumps(manifest).encode()
        with tarfile.open(archive, "w:gz") as tar:
            for name, data in members.items():
                entry = tarfile.TarInfo(name)
                entry.size = len(data)
                tar.addfile(entry, io.BytesIO(data))
    if mutation.endswith("rebound"):
        result["artifacts"] = {p: h for p, h in support.tree_hashes(folder).items() if p != "result.json"}
    path.write_text(json.dumps(result))
    assert support.maintenance_demo_report(folder)["errors"]


def test_maintenance_browser_seed_preserves_other_drives_and_never_overwrites(tmp_path, maintenance_demo):
    destination = tmp_path / "browser-sessions"
    destination.mkdir()
    (destination / "existing.jsonl").write_bytes(b"existing history fixture")
    support.seed_maintenance_browser(maintenance_demo, destination)
    assert len(list(destination.iterdir())) == 9
    assert (destination / "existing.jsonl").read_bytes() == b"existing history fixture"
    with pytest.raises(ValueError, match="destination already exists"):
        support.seed_maintenance_browser(maintenance_demo, destination)


@pytest.fixture(scope="module")
def investigation_demo(tmp_path_factory):
    from scripts.demo_investigation_case import demonstrate
    folder = tmp_path_factory.mktemp("investigation-qa") / "demo"
    assert demonstrate(folder)["passed"]
    return folder


def test_actual_investigation_demo_binds_graph_and_browser_inputs(tmp_path, investigation_demo):
    report = support.investigation_demo_report(investigation_demo)
    assert report["errors"] == [] and report["investigation_demo_evidence_complete"] is True
    destination = tmp_path / "sessions"
    destination.mkdir()
    unrelated = destination / "other.jsonl"
    unrelated.write_text("preserved")
    support.seed_investigation_browser(investigation_demo, destination)
    assert unrelated.read_text() == "preserved"
    assert len(support.investigation_browser_inputs(report["artifacts"])) == 6
    assert not (destination / "investigations").exists()
    assert not (destination / "maintenance").exists()
    assert not (destination / "drive-history").exists()
    with pytest.raises(ValueError, match="already exists"):
        support.seed_investigation_browser(investigation_demo, destination)


@pytest.mark.parametrize("mutation", ["missing-check", "integer-check", "unbound", "context", "selected-revision", "chain", "archive", "claim", "empty-initial-context", "missing-drift-head"])
def test_investigation_validator_rejects_rebound_or_incomplete_evidence(tmp_path, investigation_demo, mutation):
    folder = tmp_path / "demo"
    shutil.copytree(investigation_demo, folder)
    result = json.loads((folder / "result.json").read_text())
    if mutation == "missing-check":
        result["checks"].pop("stale_case_head_rejected")
    elif mutation == "integer-check":
        result["checks"]["stale_case_head_rejected"] = 1
    elif mutation == "claim":
        result["execution_allowed"] = True
    elif mutation == "archive":
        (folder / "backup.tar.gz").write_bytes(b"not an archive")
    elif mutation == "empty-initial-context":
        for name in ("first", "second"):
            path = folder / (name + ".json")
            value = json.loads(path.read_text())
            value["context"]["evidence"] = []
            path.write_text(json.dumps(value))
    elif mutation == "missing-drift-head":
        path = folder / "drift.json"
        value = json.loads(path.read_text())
        value["context"]["current_head"] = None
        path.write_text(json.dumps(value))
    elif mutation in ("context", "selected-revision", "chain"):
        path = folder / "latest.json"
        value = json.loads(path.read_text())
        if mutation == "context":
            value["context"]["captured_head_id"] = "mh-" + "0" * 64
        elif mutation == "selected-revision":
            value["selected_revision_id"] = value["ledger"]["revisions"][0]["revision_id"]
        else:
            value["ledger"]["revisions"].pop(0)
        path.write_text(json.dumps(value))
    else:
        (folder / "first.json").unlink()
    if mutation != "unbound":
        result["artifacts"] = {p: h for p, h in support.tree_hashes(folder).items() if p != "result.json"}
    (folder / "result.json").write_text(json.dumps(result))
    assert support.investigation_demo_report(folder)["errors"]


@pytest.mark.parametrize("kind", ["battery", "history", "maintenance", "investigation"])
@pytest.mark.parametrize("mutation", ["none", "missing-result", "delete-after-validation", "alter-after-validation",
                                    "delete-before-handoff", "alter-before-handoff", "validator-log-before-handoff",
                                    "delete-log-after-handoff", "alter-log-after-handoff", "alter-browser-source"])
def test_full_gate_binds_demo_evidence_through_final_acceptance(tmp_path, monkeypatch, battery_demo, history_demo, maintenance_demo, investigation_demo, mutation, kind):
    init_source(tmp_path)

    def steps(root, run, **kwargs):
        seed = "import shutil,sys; shutil.copytree(sys.argv[1],sys.argv[2])"
        result = [{"name": f"{k}-demo", "command": [sys.executable, "-c", seed, str(source), str(run / f"{k}-demo")],
                   "cwd": root, "needs": ()} for k, source in (("battery", battery_demo), ("history", history_demo), ("maintenance", maintenance_demo), ("investigation", investigation_demo))]
        remove = {"name": "remove-result", "command": [sys.executable, "-c",
                  f"from pathlib import Path; Path('{kind}-demo/result.json').unlink()"], "cwd": run, "needs": ()}
        if mutation == "missing-result":
            result.append(remove)
        for k in ("battery", "history", "maintenance", "investigation"):
            result.append({"name": f"{k}-demo-evidence", "command": [sys.executable, str(ROOT / "tools/dev/qa_support.py"),
                           f"check-{k}-demo", str(run / f"{k}-demo")], "cwd": root, "needs": (f"{k}-demo",)})
        (run / "sessions").mkdir()
        result.append({"name": "history-browser-fixture", "command": [sys.executable, str(ROOT / "tools/dev/qa_support.py"),
                       "seed-history-browser", str(run / "history-demo"), str(run / "sessions")],
                       "cwd": root, "needs": ("history-demo-evidence",)})
        result.append({"name": "maintenance-browser-fixture", "command": [sys.executable, str(ROOT / "tools/dev/qa_support.py"),
                       "seed-maintenance-browser", str(run / "maintenance-demo"), str(run / "sessions")],
                       "cwd": root, "needs": ("maintenance-demo-evidence", "history-browser-fixture")})
        result.append({"name": "investigation-browser-fixture", "command": [sys.executable, str(ROOT / "tools/dev/qa_support.py"),
                       "seed-investigation-browser", str(run / "investigation-demo"), str(run / "sessions")],
                       "cwd": root, "needs": ("investigation-demo-evidence", "maintenance-browser-fixture")})
        if mutation == "delete-after-validation":
            result.append(remove)
        elif mutation == "alter-after-validation":
            result.append({"name": "alter-evidence", "command": [sys.executable, "-c",
                           f"from pathlib import Path; Path('{kind}-demo/backup.tar.gz').write_bytes(b'changed')"],
                           "cwd": run, "needs": ()})
        elif mutation in ("delete-log-after-handoff", "alter-log-after-handoff"):
            action = "unlink()" if mutation.startswith("delete") else "write_text('altered command log')"
            result.append({"name": "late-log-change", "command": [sys.executable, "-c",
                           f"from pathlib import Path; next(Path('logs').glob('*-{kind}-demo-evidence.log')).{action}"],
                           "cwd": run, "needs": ()})
        elif mutation == "alter-browser-source":
            source = {"maintenance": "maintenance-before-1", "investigation": "investigation-before"}.get(kind, "history-reference-1")
            result.append({"name": "late-browser-change", "command": [sys.executable, "-c",
                           f"from pathlib import Path; Path('sessions/{source}.jsonl').write_bytes(b'changed')"],
                           "cwd": run, "needs": ()})
        return result

    monkeypatch.setattr(qa, "plan", steps)
    monkeypatch.setattr(qa, "verified_dependencies", lambda root: {"root": str(root)})
    execute_command = qa.run_command

    def with_handoff_fault(name, *args, **kwargs):
        check = execute_command(name, *args, **kwargs)
        if name == f"{kind}-demo-evidence" and mutation.endswith("before-handoff"):
            target = Path(check["log"]).parent.parent / f"{kind}-demo/result.json"
            if mutation == "delete-before-handoff":
                target.unlink()
            elif mutation == "validator-log-before-handoff":
                with Path(check["log"]).open("a") as stream:
                    stream.write("changed validator log\n")
            else:
                target.write_text("{}")
        return check

    monkeypatch.setattr(qa, "run_command", with_handoff_fault)
    code, run = qa.execute(tmp_path, fast=False, port=None)
    manifest = json.loads((run / "manifest.json").read_text())
    assert (code == 0) is (mutation == "none")
    assert manifest["result"]["full_automated_acceptance"] is (mutation == "none")
    # Even a failed final binding preserves the surviving artifact hashes and logs.
    assert manifest["artifacts"]
    if mutation != "none":
        expected_check = ("command-log-binding" if mutation.endswith("log-after-handoff") else
                          (f"{kind}-browser-binding" if kind in ("maintenance", "investigation") else "history-browser-binding") if mutation == "alter-browser-source" else f"{kind}-demo-binding")
        assert any(c["name"] == expected_check and c["status"] == "failed" for c in manifest["checks"])


@pytest.mark.parametrize("mutation", ["none", "missing-sweeps", "freshness", "sweep-reference", "exchange-reference", "missing-events"])
def test_battery_demo_replay_equality_includes_sweeps_freshness_and_references(battery_demo, mutation):
    from scripts.demo_battery_case import replay_evidence_matches
    from toyotascan.contracts import BatterySweep, Measurement, SessionEvent, load_profile
    from toyotascan.recording import read_session
    from toyotascan.recording.replay import ReplaySession
    recording = read_session(battery_demo / "sessions/ar07-comparison.jsonl")
    profile = load_profile(ROOT / "profiles/simulation/camry-hybrid-2010-topology.sim.json")
    replayed = [r for _, r in ReplaySession(recording, profile).timeline()]
    if mutation == "missing-sweeps":
        replayed = [r for r in replayed if not isinstance(r, BatterySweep)]
    elif mutation == "missing-events":
        replayed = [r for r in replayed if not isinstance(r, SessionEvent) or r.kind == "event_window"]
    elif mutation != "none":
        changes = {"freshness": {"freshness_deadline_ms": 1}, "sweep-reference": {"sweep_id": None},
                   "exchange-reference": {"exchange_seq": None}}
        replayed = [r.model_copy(update=changes[mutation]) if isinstance(r, Measurement) else r for r in replayed]
    assert replay_evidence_matches(recording, replayed) is (mutation == "none")


@pytest.fixture
def browser_report(tmp_path):
    rubric = json.loads((ROOT / "apps/web/e2e/rubric/rubric.json").read_text())
    ids = [c["id"] for c in rubric["criteria"] if c["id"] != "U1"]
    report = {"suites": [{"specs": [{"title": " ".join(ids) + " synthetic control",
                                    "tests": [{"status": "expected", "results": [{"status": "passed"}]}]}]}]}
    path = tmp_path / "report.json"
    path.write_text(json.dumps(report))
    return path, report


def score(path, *args):
    return subprocess.run(["node", str(ROOT / "apps/web/scripts/rubric-score.mjs"), str(path), *args],
                          capture_output=True, text=True)


def test_rubric_automated_success_explicitly_excludes_u1_and_full_requires_it(browser_report, tmp_path):
    path, _ = browser_report
    output = tmp_path / "scorecard.md"
    result = score(path, "--automated-only", "--output", str(output))
    assert result.returncode == 0 and "Automated result: PASS" in output.read_text()
    assert "separate reviewed evidence" in result.stdout
    assert score(path).returncode == 1
    assert score(path, str(tmp_path / "missing-comprehension.json")).returncode != 0


@pytest.mark.parametrize("mutation", ["expected-but-failed", "unexpected-but-passed", "skipped", "flaky", "missing-criterion", "report-error", "untagged-failure"])
def test_rubric_deliberate_failures_are_nonzero(browser_report, mutation):
    path, report = browser_report
    spec = report["suites"][0]["specs"][0]
    result = spec["tests"][0]
    if mutation == "expected-but-failed":
        result["results"][-1]["status"] = "failed"
    elif mutation == "unexpected-but-passed":
        result["status"] = "unexpected"
    elif mutation == "skipped":
        result.update(status="skipped", results=[{"status": "skipped"}])
    elif mutation == "flaky":
        result.update(status="flaky", results=[{"status": "failed"}, {"status": "passed"}])
    elif mutation == "missing-criterion":
        spec["title"] = spec["title"].replace("E1 ", "")
    elif mutation == "report-error":
        report["errors"] = [{"message": "browser setup failed"}]
    elif mutation == "untagged-failure":
        report["suites"][0]["specs"].append({"title": "uncategorized regression", "tests": [{"status": "unexpected", "results": [{"status": "failed"}]}]})
    path.write_text(json.dumps(report))
    result = score(path, "--automated-only")
    assert result.returncode == 1 and "Automated result: FAIL" in result.stdout


def test_rubric_run_preserves_child_failure_without_a_shell_pipeline(tmp_path):
    script = tmp_path / "apps/web/scripts/rubric-score.mjs"
    script.parent.mkdir(parents=True)
    shutil.copyfile(ROOT / "apps/web/scripts/rubric-score.mjs", script)
    fake_python = tmp_path / ".venv/bin/python"
    fake_python.parent.mkdir(parents=True)
    fake_python.write_text("#!/bin/sh\nexit 37\n")
    fake_python.chmod(0o755)
    result = subprocess.run(["node", str(script), "--run"], capture_output=True)
    assert result.returncode == 37


def test_type_generator_refuses_to_remove_unrelated_files(tmp_path):
    out = tmp_path / "precious"
    out.mkdir()
    target = out / "keep.txt"
    target.write_text("keep me")
    result = subprocess.run(["node", "scripts/gen-types.mjs", "--out", str(out)],
                            cwd=ROOT / "apps/web", capture_output=True, text=True)
    assert result.returncode != 0
    assert target.read_text() == "keep me"


def commit_source(root, message="reviewed fixture"):
    subprocess.run(["git", "add", "-A"], cwd=root, check=True)
    subprocess.run(["git", "-c", "user.name=QA Control", "-c", "user.email=qa@example.invalid",
                    "commit", "-qm", message], cwd=root, check=True)


def test_ambient_git_variables_cannot_bind_a_foreign_revision(tmp_path, monkeypatch):
    local, foreign = tmp_path / "local", tmp_path / "foreign"
    init_source(local)
    init_source(foreign)
    (foreign / "uv.lock").write_text("foreign source")
    commit_source(foreign)
    before = support.source_state(local)
    monkeypatch.setenv("GIT_DIR", str(foreign / ".git"))
    monkeypatch.setenv("GIT_WORK_TREE", str(foreign))
    monkeypatch.setenv("GIT_INDEX_FILE", str(foreign / ".git/index"))
    monkeypatch.setenv("GIT_CONFIG_COUNT", "1")
    monkeypatch.setenv("GIT_CONFIG_KEY_0", "core.worktree")
    monkeypatch.setenv("GIT_CONFIG_VALUE_0", str(foreign))
    assert support.source_state(local) == before
    with pytest.raises(RuntimeError, match="toplevel"):
        support.source_state(local / "apps/web")


def test_ignored_executable_and_env_inputs_are_rejected_without_reading_contents(tmp_path):
    init_source(tmp_path)
    ignored = [".env.local", "tests/conftest.py", "src/unreviewed.py", "apps/web/src/unreviewed.ts"]
    (tmp_path / ".gitignore").write_text("\n".join(ignored) + "\n")
    commit_source(tmp_path)
    for name in ignored:
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("private input must not appear in evidence")
    state = support.source_state(tmp_path)
    assert not state["clean"]
    assert state["binding_errors"] == [f"ignored execution input: {name}" for name in sorted(ignored)]
    assert "private input" not in json.dumps(state)
    assert not support.outcome("fast", state, state, [{"required": True, "status": "passed"}])["status"] == "passed"


def test_ignored_runtime_build_and_dependency_files_are_outside_source_inventory(tmp_path):
    init_source(tmp_path)
    (tmp_path / ".gitignore").write_text(".venv/\nnode_modules/\n__pycache__/\ndist/\nbuild/\noutput/\nsessions/\n")
    commit_source(tmp_path)
    before = support.source_state(tmp_path)
    for name in (".venv/pkg.py", "apps/web/node_modules/pkg/index.js", "tests/__pycache__/test_x.pyc",
                 "apps/web/dist/code.js", "build/runner.py", "output/demos/example.py", "sessions/example.py"):
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("runtime")
    assert support.source_state(tmp_path) == before


def test_runtime_names_inside_source_and_tests_do_not_exempt_executable_inputs(tmp_path):
    init_source(tmp_path)
    (tmp_path / ".gitignore").write_text("private/\noutput/\n")
    commit_source(tmp_path)
    names = ["tests/private/conftest.py", "src/output/hooks.py"]
    for name in names:
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("raise RuntimeError('unreviewed executable')\n")
    assert support.source_state(tmp_path)["binding_errors"] == [
        f"ignored execution input: {name}" for name in sorted(names)]


def seed_dependencies(root):
    init_source(root)
    (root / ".gitignore").write_text(".venv/\nnode_modules/\n")
    commit_source(root, "isolated dependency directories")
    python = root / ".venv/bin/python"
    python.parent.mkdir(parents=True)
    interpreter = Path(getattr(sys, "_base_executable", sys.executable)).resolve()
    python.symlink_to(interpreter)
    (python.parent / "python3").symlink_to("python")
    package = root / ".venv/lib/python/site-packages/example/__init__.py"
    package.parent.mkdir(parents=True)
    package.write_text("VERSION = '1.0'\n")
    (root / ".venv/lib64").symlink_to("lib", target_is_directory=True)
    module = root / "apps/web/node_modules/example/index.js"
    module.parent.mkdir(parents=True)
    module.write_text("export const version = '1.0';\n")
    binary = root / "apps/web/node_modules/.bin/example"
    binary.parent.mkdir()
    binary.symlink_to("../example/index.js")
    stamp = {"root": str(root), "dependencies": bootstrap.dependency_hashes(root),
             "installed": support.dependency_snapshot(root)}
    (root / ".venv/toyotascan-bootstrap.json").write_text(json.dumps(stamp))
    return stamp


@pytest.mark.parametrize("relative", ["apps/web/node_modules/example/index.js",
                                      ".venv/lib/python/site-packages/example/__init__.py"])
def test_installed_content_changes_invalidate_bootstrap_even_without_metadata_changes(tmp_path, relative):
    stamp = seed_dependencies(tmp_path)
    assert bootstrap.verified_dependencies(tmp_path) == stamp["installed"]
    (tmp_path / relative).write_text("modified executable bytes; same version metadata")
    with pytest.raises(RuntimeError, match="bytes or paths"):
        bootstrap.verified_dependencies(tmp_path)


def test_dependency_snapshot_allows_own_bin_links_and_pinned_python_but_not_foreign_links(tmp_path):
    local, foreign = tmp_path / "local", tmp_path / "foreign"
    seed_dependencies(local)
    foreign.mkdir()
    (foreign / "index.js").write_text("export const version = '1.0';\n")
    package = local / "apps/web/node_modules/example"
    shutil.rmtree(package)
    package.symlink_to(foreign, target_is_directory=True)
    with pytest.raises(ValueError, match="leaves its local installation"):
        support.dependency_snapshot(local)
    assert "symlink" in support.npm_lock_errors(local / "apps/web")[0]


def test_foreign_python_alias_is_not_allowed_even_if_it_reaches_the_same_interpreter(tmp_path):
    seed_dependencies(tmp_path)
    foreign = tmp_path / "foreign-python"
    foreign.symlink_to(Path(getattr(sys, "_base_executable", sys.executable)).resolve())
    python = tmp_path / ".venv/bin/python"
    python.unlink()
    python.symlink_to(foreign)
    with pytest.raises(ValueError, match="leaves its local installation"):
        support.dependency_snapshot(tmp_path)


def test_dependency_bytecode_and_runtime_caches_do_not_invalidate_content_stamp(tmp_path):
    stamp = seed_dependencies(tmp_path)
    for name in (".venv/lib/python/site-packages/example/__pycache__/example.pyc",
                 ".venv/uv-cache/cache", "apps/web/node_modules/.vite/results.json"):
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("runtime")
    assert bootstrap.verified_dependencies(tmp_path) == stamp["installed"]


def test_doctor_rejects_mutated_dependencies_before_executing_local_tools(tmp_path, monkeypatch):
    seed_dependencies(tmp_path)
    (tmp_path / ".venv/lib/python/site-packages/example/__init__.py").write_text("changed")
    monkeypatch.setattr(bootstrap, "capture", lambda *a: pytest.fail("unverified tool executed"))
    assert any("bytes or paths" in error for error in bootstrap.doctor(tmp_path, browser=False))


@pytest.mark.parametrize("variant", ["root", "nested", "dangling", "ancestor"])
def test_generated_and_artifact_trees_reject_all_symlink_forms(tmp_path, variant):
    expected = tmp_path / "expected"
    expected.mkdir()
    (expected / "result.json").write_text("evidence")
    actual = tmp_path / "actual"
    if variant == "root":
        actual.symlink_to(expected, target_is_directory=True)
    elif variant == "ancestor":
        actual.symlink_to(expected, target_is_directory=True)
        actual = actual / "subtree"
    else:
        actual.mkdir()
        (actual / "result.json").symlink_to(expected / ("result.json" if variant == "nested" else "absent"))
    with pytest.raises(ValueError, match="symlink"):
        support.tree_hashes(actual)


def test_runtime_scratch_links_are_not_published_but_scratch_root_links_are_rejected(tmp_path):
    scratch = tmp_path / "pytest-tmp"
    scratch.mkdir()
    (scratch / "fixture-link").symlink_to("absent")
    (tmp_path / "report.json").write_text("report")
    assert list(support.tree_hashes(tmp_path, exclude=("pytest-tmp",))) == ["report.json"]
    shutil.rmtree(scratch)
    scratch.symlink_to("absent", target_is_directory=True)
    with pytest.raises(ValueError, match="symlink"):
        support.tree_hashes(tmp_path, exclude=("pytest-tmp",))


def test_symlinked_artifact_is_a_failed_gate_with_a_preserved_manifest(tmp_path, monkeypatch):
    init_source(tmp_path)
    monkeypatch.setattr(qa, "verified_dependencies", lambda root: {"root": str(root)})

    def steps(root, run, **kwargs):
        script = "from pathlib import Path; Path(" + repr(str(run / "shot.png")) + ").symlink_to('absent')"
        return [{"name": "create-link", "command": [sys.executable, "-c", script], "cwd": root, "needs": ()}]

    monkeypatch.setattr(qa, "plan", steps)
    code, run = qa.execute(tmp_path, fast=True, port=None)
    manifest = json.loads((run / "manifest.json").read_text())
    assert code == 1 and manifest["result"]["status"] == "failed"
    assert any(c["name"] == "artifact-binding" and c["status"] == "failed" for c in manifest["checks"])


def test_qa_rejects_dependency_mutation_between_checks(tmp_path, monkeypatch):
    init_source(tmp_path)
    current = {"digest": "bootstrap"}
    monkeypatch.setattr(qa, "verified_dependencies", lambda root: dict(current))

    def steps(root, run, **kwargs):
        return [{"name": name, "command": [sys.executable, "-c", "pass"], "cwd": root, "needs": ()}
                for name in ("first", "must-not-run")]

    original = support.run_command

    def mutate(*args, **kwargs):
        result = original(*args, **kwargs)
        current["digest"] = "changed"
        return result

    monkeypatch.setattr(qa, "plan", steps)
    monkeypatch.setattr(qa, "run_command", mutate)
    code, run = qa.execute(tmp_path, fast=True, port=None)
    manifest = json.loads((run / "manifest.json").read_text())
    assert code == 1
    assert manifest["checks"][1]["status"] == "missing"
    assert "dependencies changed" in manifest["checks"][1]["reason"]


def test_inventory_follows_current_reviewed_source_and_allows_committed_test_deletion(tmp_path):
    init_source(tmp_path)
    tests = tmp_path / "tests"
    tests.mkdir()
    for name in ("test_kept.py", "test_removed.py"):
        (tests / name).write_text("def test_example(): pass\n")
    commit_source(tmp_path, "two reviewed tests")
    assert len(support.source_state(tmp_path)["test_inventory"]["pytest"]) == 2
    (tests / "test_removed.py").unlink()
    commit_source(tmp_path, "reviewed test removal")
    state = support.source_state(tmp_path)
    assert state["clean"] and state["test_inventory"]["pytest"] == ["tests/test_kept.py"]
    report = tmp_path / "result.xml"
    report.write_text('<testsuites><testsuite><testcase name="example" file="tests/test_kept.py"/></testsuite></testsuites>')
    assert support.report_errors("check-pytest", report, inventory=state["test_inventory"], root=tmp_path) == []
    inventory_file = tmp_path / "inventory.json"
    inventory_file.write_text(json.dumps({**state["test_inventory"], "pytest": []}))
    result = subprocess.run([sys.executable, str(ROOT / "tools/dev/qa_support.py"), "check-pytest", str(report),
                             "--inventory", str(inventory_file), "--root", str(tmp_path)], capture_output=True, text=True)
    assert result.returncode == 1 and "cannot narrow reviewed scope" in result.stdout


@pytest.mark.parametrize("kind", ["pytest", "vitest", "playwright"])
def test_reports_must_cover_every_current_source_test_file(tmp_path, kind):
    files = {"pytest": ["tests/test_one.py", "tests/test_two.py"],
             "vitest": ["apps/web/src/one.test.ts", "apps/web/src/two.test.ts"],
             "playwright": ["apps/web/e2e/one.spec.ts", "apps/web/e2e/two.spec.ts"]}
    report = tmp_path / "report"

    def write(names):
        if kind == "pytest":
            report.write_text('<testsuites><testsuite>' + ''.join(
                f'<testcase name="pass" file="{name}"/>' for name in names) + '</testsuite></testsuites>')
        elif kind == "vitest":
            report.write_text(json.dumps({"numTotalTests": len(names), "numPassedTests": len(names), "success": True,
                                          "testResults": [{"name": str(tmp_path / name)} for name in names]}))
        else:
            report.write_text(json.dumps({"suites": [{"specs": [{"file": Path(name).name,
                "tests": [{"status": "expected", "results": [{"status": "passed"}]}]} for name in names]}]}))

    write(files[kind][:1])
    assert support.report_errors("check-" + kind, report, inventory=files, root=tmp_path) == [
        f"source-reviewed test file absent from report: {files[kind][1]}"]
    write(files[kind])
    assert support.report_errors("check-" + kind, report, inventory=files, root=tmp_path) == []


def test_playwright_clears_inherited_filters_while_preserving_reviewed_projects(tmp_path):
    web = tmp_path / "apps/web"
    tests = web / "e2e"
    tests.mkdir(parents=True)
    (web / "playwright.config.ts").write_text(
        "export default {grep: /NEVER/, grepInvert: /.*/, testIgnore: ['**/*'], "
        "fullyParallel: true, shard: {current: 1, total: 2}, "
        "projects: [{name: 'reviewed-project', grep: /NEVER/, grepInvert: /.*/, testIgnore: ['**/*']}]};\n")
    test_module = ROOT / "apps/web/node_modules/@playwright/test/index.js"
    (tests / "one.spec.ts").write_text("const {test}=require(" + json.dumps(str(test_module)) + ");\n"
                                     "test('included by QA', () => {});\n"
                                     "test('also included despite inherited shard', () => {});\n")
    run = tmp_path / "run"
    run.mkdir()
    config = qa.playwright_config(tmp_path, run, 18104)
    env = bootstrap.isolated_env(ROOT)
    env["PLAYWRIGHT_TRANSFORM_CACHE_DIR"] = str(tmp_path / "transform-cache")
    result = subprocess.run(["node", str(ROOT / "apps/web/node_modules/@playwright/test/cli.js"),
                             "test", "--list", "--config", str(config)], cwd=web, env=env, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr + result.stdout
    assert "[reviewed-project]" in result.stdout and "included by QA" in result.stdout
    assert "also included despite inherited shard" in result.stdout


def poisoned_bytecode(source, body, *, prefix=None):
    filename = f"{source.stem}.{sys.implementation.cache_tag}.pyc"
    path = (Path(prefix) / str(source.parent).lstrip("/") / filename if prefix else
            source.parent / "__pycache__" / filename)
    path.parent.mkdir(parents=True, exist_ok=True)
    stat = source.stat()
    header = importlib.util.MAGIC_NUMBER + struct.pack("<III", 0, int(stat.st_mtime), stat.st_size)
    path.write_bytes(header + marshal.dumps(compile(body, str(source), "exec")))


def test_fresh_python_cache_does_not_consume_altered_dependency_bytecode(tmp_path):
    stamp = seed_dependencies(tmp_path)
    source = tmp_path / ".venv/lib/python/site-packages/example/__init__.py"
    poisoned_bytecode(source, "VERSION = 'poisoned bytecode'\n")
    assert bootstrap.verified_dependencies(tmp_path) == stamp["installed"]  # ignored cache is not installed source
    code = "import sys; sys.path.insert(0, " + repr(str(source.parent.parent)) + "); import example; print(example.VERSION)"
    ordinary = {k: v for k, v in os.environ.items() if not k.startswith("PYTHON")}
    bad = subprocess.run([sys.executable, "-c", code], env=ordinary, capture_output=True, text=True, check=True)
    assert bad.stdout.strip() == "poisoned bytecode"  # prove the original counterexample is executable
    safe = subprocess.run([sys.executable, "-c", code], env=bootstrap.isolated_env(tmp_path),
                          capture_output=True, text=True, check=True)
    assert safe.stdout.strip() == "1.0"


def test_dev_starts_local_imports_with_fresh_cache_despite_ambient_prefix(tmp_path):
    shutil.copyfile(ROOT / "dev", tmp_path / "dev")
    tools = tmp_path / "tools/dev"
    tools.mkdir(parents=True)
    (tools / "qa.py").write_text("import bootstrap; print(bootstrap.VALUE)\n")
    source = tools / "bootstrap.py"
    source.write_text("VALUE = 'reviewed source'\n")
    poisoned_bytecode(source, "VALUE = 'poisoned bytecode'\n")
    ambient = tmp_path / "ambient-cache"
    poisoned_bytecode(source, "VALUE = 'poisoned ambient bytecode'\n", prefix=ambient)
    env = {**os.environ, "PYTHONPYCACHEPREFIX": str(ambient)}
    result = subprocess.run([sys.executable, str(tmp_path / "dev"), "check"], env=env,
                            capture_output=True, text=True, check=True)
    assert result.stdout.strip() == "reviewed source"


@pytest.mark.parametrize("script", ["qa.py", "bootstrap.py"])
def test_direct_tool_scripts_guard_local_imports_before_reading_cached_helpers(tmp_path, script):
    tools = tmp_path / "tools/dev"
    tools.mkdir(parents=True)
    for name in ("qa.py", "bootstrap.py", "qa_support.py"):
        shutil.copyfile(ROOT / "tools/dev" / name, tools / name)
    for name in ("bootstrap.py", "qa_support.py"):
        poisoned_bytecode(tools / name, "raise RuntimeError('unbound helper bytecode executed')\n")
    env = {k: v for k, v in os.environ.items() if not k.startswith("PYTHON")}
    result = subprocess.run([sys.executable, str(tools / script), "--help"], env=env, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert "usage:" in result.stdout


def test_qa_config_rehomes_vite_cache_and_disables_vitest_module_reuse(tmp_path):
    steps = {s["name"]: s for s in qa.plan(ROOT, tmp_path, fast=True, port=0)}
    command = steps["vitest"]["command"]
    assert "--no-fsModuleCache" in command and "--no-cache" in command
    assert command[command.index("--configLoader") + 1] == "runner"
    assert steps["typescript-build"]["command"][steps["typescript-build"]["command"].index("--configLoader") + 1] == "runner"
    config = (tmp_path / "vite.config.ts").read_text()
    assert str(tmp_path / "vite-cache") in config and "fsModuleCache: false" in config
