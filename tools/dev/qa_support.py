"""Small QA primitives; command failures and missing evidence are never passes."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import time
import xml.etree.ElementTree as ET


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def reject_symlink_path(path: Path) -> None:
    """Reject links in the path itself or its parents, including dangling links."""
    for part in (path.absolute(), *path.absolute().parents):
        if part.is_symlink():
            raise ValueError(f"symlink path is not admissible evidence: {part}")


def _file_hash(path: Path) -> str:
    value = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            value.update(chunk)
    return value.hexdigest()


def sha256(path: Path) -> str:
    reject_symlink_path(path)
    return _file_hash(path)


def tree_hashes(path: Path, pattern: str = "*", *, exclude: tuple[str, ...] = ()) -> dict[str, str]:
    reject_symlink_path(path)
    result = {}
    if not path.exists():
        return result
    if not path.is_dir():
        raise ValueError(f"expected an evidence directory: {path}")
    for directory, dirs, files in os.walk(path, followlinks=False):
        base = Path(directory)
        for name in sorted(dirs + files):
            target = base / name
            rel = target.relative_to(path)
            reject_symlink_path(target)
            if rel.as_posix() in exclude and name in dirs:
                dirs.remove(name)  # scratch trees are not published artifacts
            elif target.is_file() and rel.match(pattern):
                result[rel.as_posix()] = _file_hash(target)
            elif not target.is_file() and not target.is_dir():
                raise ValueError(f"non-file evidence: {target}")
    return dict(sorted(result.items()))


_ROOT_RUNTIME = {".venv", "node_modules", ".pytest_cache", ".ruff_cache", ".hypothesis", ".codex", ".claude",
                 "dist", "build", "output", "sessions", "captures", "private"}
_WEB_RUNTIME = {"node_modules", "dist", "build", "test-results", "playwright-report", "coverage", ".vite", ".cache"}
_SOURCE_ROOTS = {"src", "tests", "tools", "scripts", "schemas", "profiles"}


def ignored_execution_inputs(names: set[str]) -> list[str]:
    found = []
    for name in names:
        p = Path(name)
        runtime = (p.parts[0] in _ROOT_RUNTIME or p.parts[0].endswith(".egg-info")
                   or len(p.parts) > 2 and p.parts[:2] == ("apps", "web") and p.parts[2] in _WEB_RUNTIME
                   or len(p.parts) > 1 and p.parts[0] == "src" and p.parts[1].endswith(".egg-info"))
        if runtime or "__pycache__" in p.parts or p.suffix in (".pyc", ".pyo"):
            continue
        source = p.parts[0] in _SOURCE_ROOTS or p.parts[:2] == ("apps", "web")
        config = p.name.startswith(".env") or p.name in (".npmrc", ".yarnrc", "pytest.ini", "conftest.py")
        executable = len(p.parts) == 1 and p.suffix in {".py", ".js", ".mjs", ".cjs", ".ts", ".sh", ".toml", ".json", ".yaml", ".yml", ".ini", ".cfg"}
        if source or config or executable:
            found.append(name)
    return sorted(found)


def test_inventory(names) -> dict[str, list[str]]:
    """Current source defines scope; reviewed deletions need no historical waiver."""
    return {
        "pytest": sorted(p for p in names if p.startswith("tests/") and
                         (Path(p).match("test_*.py") or Path(p).match("*_test.py"))),
        "vitest": sorted(p for p in names if p.startswith("apps/web/src/") and
                         any(p.endswith(s) for s in (".test.ts", ".test.tsx", ".test.js", ".test.jsx"))),
        "playwright": sorted(p for p in names if p.startswith("apps/web/e2e/") and
                             any(p.endswith(s) for s in (".spec.ts", ".spec.tsx", ".spec.js", ".test.ts"))),
    }


def differences(expected: dict, actual: dict) -> dict[str, list[str]]:
    return {
        "missing": sorted(expected.keys() - actual.keys()),
        "unexpected": sorted(actual.keys() - expected.keys()),
        "changed": sorted(p for p in expected.keys() & actual.keys() if expected[p] != actual[p]),
    }


def source_state(root: Path) -> dict:
    reject_symlink_path(root)
    root = root.resolve()
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}

    def git(*args: str) -> bytes:
        return subprocess.check_output(["git", *args], cwd=root, env=env)

    top = Path(git("rev-parse", "--show-toplevel").decode().strip()).resolve()
    if top != root:
        raise RuntimeError(f"Git toplevel differs from execution root: {top} != {root}")

    names = set(git("ls-files", "--cached", "--others", "--exclude-standard", "-z").decode().split("\0")) - {""}
    # Output is never source, including during the initial rollout before .gitignore
    # includes this path. Tracked files are still protected, even under output/qa.
    tracked = set(git("ls-files", "-z").decode().split("\0"))
    names = {p for p in names if p in tracked or not p.startswith("output/qa/")}
    ignored = set(git("ls-files", "--others", "--ignored", "--exclude-standard", "-z").decode().split("\0")) - {""}
    forbidden = ignored_execution_inputs(ignored)
    errors = [f"ignored execution input: {name}" for name in forbidden]
    hashes = {p: sha256(root / p) if (root / p).exists() or (root / p).is_symlink() else "missing"
              for p in sorted(names)}
    status = git("status", "--porcelain=v1", "--untracked-files=all").decode()
    status = "\n".join(line for line in status.splitlines()
                       if not (line.startswith("?? output/qa/")))
    return {"revision": git("rev-parse", "HEAD").decode().strip(),
            "branch": git("branch", "--show-current").decode().strip(),
            "status": status, "clean": not status and not errors, "binding_errors": errors,
            "test_inventory": test_inventory(names),
            "files": hashes,
            "sha256": hashlib.sha256(json.dumps(hashes, sort_keys=True).encode()).hexdigest()}


def same_source(before: dict, after: dict) -> bool:
    return (before["revision"], before["sha256"], before["status"], before.get("binding_errors")) == (
        after["revision"], after["sha256"], after["status"], after.get("binding_errors"))


def _dependency_excluded(relative: Path, kind: str) -> bool:
    if "__pycache__" in relative.parts or relative.suffix in (".pyc", ".pyo"):
        return True
    if kind == "python":
        return (relative.parts[0] in {"uv-cache", "npm-cache", "pip-cache", "ruff-cache", "playwright-cache"}
                or len(relative.parts) == 1 and (relative.name in {"qa.lock", ".lock", "toyotascan-bootstrap.json"}
                    or relative.name.startswith("bootstrap-") and relative.suffix == ".log"))
    return relative.parts[0] in {".vite", ".vite-temp", ".cache"}


def _interpreter_link(path: Path, directory: Path, interpreter: Path) -> bool:
    """Only the venv's Python aliases may reach the pinned system interpreter."""
    seen = set()
    current = path
    while current.is_symlink():
        if current in seen or current.parent != directory / "bin" or not current.name.startswith("python"):
            return False
        seen.add(current)
        target = Path(os.path.abspath(current.parent / os.readlink(current)))
        if not target.is_relative_to(directory):
            return target.parent.resolve() == interpreter.parent and target.resolve(strict=True) == interpreter
        current = target
    return current.resolve(strict=True) == interpreter


def dependency_snapshot(root: Path, *, required: bool = True) -> dict:
    """Bind local installed bytes/paths, not registry authenticity.

    The baseline is taken after locked installers finish. Runtime caches and
    generated bytecode are excluded; executable dependency trees are not.
    """
    reject_symlink_path(root)
    root = root.resolve()
    interpreter = Path(getattr(sys, "_base_executable", sys.executable)).resolve(strict=True)
    result = {"format_version": 1, "root": str(root),
              "interpreter": {"path": str(interpreter), "sha256": _file_hash(interpreter)}}
    for kind, directory in (("python", root / ".venv"), ("frontend", root / "apps/web/node_modules")):
        reject_symlink_path(directory)
        if not directory.is_dir():
            if required or directory.exists():
                raise ValueError(f"local dependency directory missing or invalid: {directory}")
            result[kind] = None
            continue
        entries = {}
        for base, dirs, files in os.walk(directory, followlinks=False):
            base = Path(base)
            for name in sorted(dirs + files):
                path = base / name
                rel = path.relative_to(directory)
                if _dependency_excluded(rel, kind):
                    if path.is_symlink():
                        raise ValueError(f"dependency cache/bytecode must not be a symlink: {path}")
                    if name in dirs:
                        dirs.remove(name)
                    continue
                if path.is_symlink():
                    target = path.resolve(strict=True)
                    lexical_target = Path(os.path.abspath(path.parent / os.readlink(path)))
                    own = target.is_relative_to(directory) and lexical_target.is_relative_to(directory)
                    if own and _dependency_excluded(target.relative_to(directory), kind):
                        raise ValueError(f"dependency link targets an unbound cache: {path}")
                    if not own and not (kind == "python" and _interpreter_link(path, directory, interpreter)):
                        raise ValueError(f"dependency symlink leaves its local installation: {path}")
                    entries[rel.as_posix()] = ["link", os.readlink(path), str(target),
                                               _file_hash(target) if target.is_file() else "directory"]
                elif path.is_file():
                    entries[rel.as_posix()] = ["file", path.stat().st_mode & 0o777, _file_hash(path)]
                elif not path.is_dir():
                    raise ValueError(f"invalid dependency entry: {path}")
        result[kind] = {"path": str(directory), "entries": len(entries),
                        "sha256": hashlib.sha256(json.dumps(entries, sort_keys=True).encode()).hexdigest()}
    return result


def stop_process(process: subprocess.Popen) -> None:
    """Terminate the entire browser/server process group on timeout/interruption."""
    if process.poll() is not None:
        return
    if os.name == "posix":
        os.killpg(process.pid, signal.SIGTERM)
    else:
        process.terminate()
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        if os.name == "posix":
            os.killpg(process.pid, signal.SIGKILL)
        else:
            process.kill()
        process.wait()


def run_command(name: str, command: list[str], *, cwd: Path, env: dict[str, str], log: Path,
                timeout: float = 1200) -> dict:
    started = time.monotonic()
    result = {"name": name, "required": True, "command": command, "cwd": str(cwd),
              "started_utc": utc_now(), "log": str(log), "exit_code": None}
    reject_symlink_path(log)
    log.parent.mkdir(parents=True, exist_ok=True)
    with log.open("w") as stream:
        stream.write(json.dumps({"command": command, "cwd": str(cwd)}) + "\n")
        stream.flush()
        try:
            process = subprocess.Popen(command, cwd=cwd, env=env, stdout=stream, stderr=subprocess.STDOUT,
                                       start_new_session=os.name == "posix")
            try:
                result["exit_code"] = process.wait(timeout=timeout)
                result["status"] = "passed" if result["exit_code"] == 0 else "failed"
            except subprocess.TimeoutExpired:
                stop_process(process)
                result.update(status="timeout", exit_code=process.returncode, reason=f"exceeded {timeout}s")
            except KeyboardInterrupt:
                stop_process(process)
                result.update(status="interrupted", exit_code=process.returncode)
        except OSError as exc:
            result.update(status="missing", reason=str(exc))
        result["duration_s"] = round(time.monotonic() - started, 3)
        result["finished_utc"] = utc_now()
        stream.write("\n" + json.dumps(result, sort_keys=True) + "\n")
    result["log_sha256"] = sha256(log)
    return result


def outcome(mode: str, before: dict, after: dict, checks: list[dict]) -> dict:
    passed = bool(checks) and all(c["status"] == "passed" for c in checks if c["required"])
    unchanged = same_source(before, after)
    clean = before["clean"] and after["clean"]
    passed = passed and unchanged and (mode == "fast" or clean) and not (
        before.get("binding_errors") or after.get("binding_errors"))
    return {"status": "passed" if passed else "failed", "source_unchanged": unchanged,
            "full_automated_acceptance": passed and mode == "full" and clean,
            "scope": "automated checks only; U1 comprehension requires separate reviewed evidence"}


def npm_lock_errors(web: Path) -> list[str]:
    """Compare installed versions with exact lock entries, not just semver ranges.

    npm ls separately rejects missing mandatory dependencies. Platform-specific
    optional packages may be absent and npm's hidden install lock records those
    actually installed by npm ci. We also read each installed package's metadata
    so a stale hidden lock cannot bless a different version.
    """
    # Even a metadata-only diagnostic may not read a package in another checkout.
    try:
        reject_symlink_path(web / "node_modules")
        for p in (web / "node_modules").rglob("*"):
            if p.is_symlink() and not p.resolve(strict=True).is_relative_to(web / "node_modules"):
                return [f"dependency symlink leaves its local installation: {p}"]
    except (OSError, ValueError, RuntimeError) as exc:
        return [str(exc)]
    expected = json.loads((web / "package-lock.json").read_text())["packages"]
    installed = json.loads((web / "node_modules/.package-lock.json").read_text())["packages"]
    errors = []
    for path, entry in installed.items():
        if not path.startswith("node_modules/") or ".." in Path(path).parts:
            errors.append(f"invalid installed package path: {path}")
            continue
        actual = json.loads((web / path / "package.json").read_text())
        if path not in expected or expected[path].get("version") != entry.get("version") or entry.get("version") != actual.get("version"):
            errors.append(f"installed version differs from package-lock.json: {path}")
        if path in expected and entry.get("integrity") != expected[path].get("integrity"):
            errors.append(f"installed lock integrity differs from package-lock.json: {path}")
    for path, entry in expected.items():
        if path and path not in installed and not entry.get("optional"):
            errors.append(f"required locked dependency missing: {path}")
    return errors


def report_errors(kind: str, path: Path, *, inventory: dict | None = None, root: Path | None = None) -> list[str]:
    """A successful process still needs a nonempty report with no omitted tests."""
    reject_symlink_path(path)
    observed = set()

    def source_file(name: str, base: Path | None = None):
        if root is not None and name:
            p = Path(name)
            resolved = (p if p.is_absolute() else (base or root) / p).resolve()
            if resolved.is_relative_to(root.resolve()):
                observed.add(resolved.relative_to(root.resolve()).as_posix())

    errors = []
    if kind == "check-pytest":
        tree = ET.parse(path)
        cases = tree.findall(".//testcase")
        if not cases:
            return ["pytest report has no test cases"]
        errors.extend(f"pytest report contains {tag}" for tag in ("failure", "error", "skipped") if tree.findall(f".//{tag}"))
        for case in cases:
            source_file(case.get("file", ""))
    elif kind == "check-vitest":
        report = json.loads(path.read_text())
        total, passed = report.get("numTotalTests", 0), report.get("numPassedTests", 0)
        if not report.get("success") or total <= 0 or total != passed:
            errors.append("Vitest report does not show every test passing")
        for key in ("numFailedTests", "numPendingTests", "numTodoTests", "numPendingTestSuites", "numFailedTestSuites"):
            if report.get(key, 0):
                errors.append(f"Vitest {key}={report[key]}")
        if any(report.get("snapshot", {}).get(key, 0) for key in ("added", "updated", "filesRemoved", "unmatched")):
            errors.append("Vitest snapshots were changed or did not match")
        for test in report.get("testResults", []):
            source_file(test.get("name", ""), root / "apps/web" if root else None)
    else:
        report = json.loads(path.read_text())
        count = 0

        def visit(suite):
            nonlocal count
            for spec in suite.get("specs", []):
                source_file(spec.get("file", suite.get("file", "")), root / "apps/web/e2e" if root else None)
                for test in spec.get("tests", []):
                    count += 1
                    if test.get("status") != "expected" or not test.get("results") or any(
                            r.get("status") != "passed" for r in test["results"]):
                        errors.append("Playwright report contains an omitted or non-passing test")
            for child in suite.get("suites", []):
                visit(child)

        visit(report)
        if not count or report.get("errors"):
            errors.append("Playwright report is empty or has runner errors")
    if inventory is not None:
        expected = set(inventory[kind.removeprefix("check-")])
        errors.extend(f"source-reviewed test file absent from report: {name}" for name in sorted(expected - observed))
        errors.extend(f"report contains a test outside source inventory: {name}" for name in sorted(observed - expected))
    return errors


def battery_demo_report(folder: Path) -> dict:
    """Validate retained bytes and return their hashes, including result.json.

    Reading a second pathname after validation must not silently replace the
    snapshot that passed. All JSON parsing and hashes below use these same bytes.
    """
    required_checks = {
        "replay_preserves_measurements_sweeps_and_events", "original_raw_unchanged",
        "existing_case_bytes_unchanged", "condition_support_available", "invented_block_difference_visible",
        "derived_result_reproducible", "restored_raw_matches", "restored_case_matches",
        "restored_battery_evidence_matches", "restored_reanalysis_matches", "restored_event_associations_match",
        "health_claims_disabled",
    }
    try:
        from toyotascan.evidence.battery_records import BatteryCaseEvidence, battery_digest
        from toyotascan.evidence.battery_store import validate_battery_case
        from toyotascan.evidence.cases import DiagnosticCase

        # tree_hashes supplies a link-checked inventory. The retained reads are
        # the evidence snapshot; later additions/deletions fail final binding.
        snapshot = {p: (folder / p).read_bytes() for p in tree_hashes(folder)}
        bound = {p: hashlib.sha256(data).hexdigest() for p, data in snapshot.items()}
        actual = {p: h for p, h in bound.items() if p != "result.json"}
        result = json.loads(snapshot["result.json"])
        if (result.get("format") != "toyotascan.battery-demo" or result.get("source_kind") != "synthetic"
                or result.get("health_claim_allowed") is not False):
            raise ValueError("invalid battery demonstration identity or claim scope")
        checks = result.get("checks", {})
        if not isinstance(checks, dict) or set(checks) != required_checks or any(v is not True for v in checks.values()):
            raise ValueError("battery demonstration has missing, false or non-boolean checks")
        if not actual or result.get("artifacts") != actual:
            raise ValueError("battery demonstration artifacts are missing, changed or unbound")
        case_id, evidence_sha = result["case_id"], result["evidence_sha256"]
        if not re.fullmatch(r"case-[a-f0-9]{24}", case_id) or not re.fullmatch(r"[a-f0-9]{64}", evidence_sha):
            raise ValueError("invalid battery demonstration case/evidence identity")
        raw = result["raw_sha256"]
        if set(raw) != {"ar07-comparison", "ar07-symptom"}:
            raise ValueError("battery demonstration requires both source recordings")
        if not snapshot.get("backup.tar.gz"):
            raise ValueError("battery demonstration backup is absent")
        for sid, digest in raw.items():
            for prefix in ("sessions", "restored"):
                if actual.get(f"{prefix}/{sid}.jsonl") != digest:
                    raise ValueError("battery demonstration raw hash differs from the result")
        for prefix in ("sessions", "restored"):
            for subfolder in ("derived", "events", "case-events"):
                if not any(p.startswith(f"{prefix}/{subfolder}/") for p in actual):
                    raise ValueError(f"battery demonstration {prefix}/{subfolder} evidence is absent")
            case = DiagnosticCase.model_validate_json(snapshot[f"{prefix}/cases/{case_id}.case.json"])
            if case.case_id != case_id or "case-" + battery_digest(case.model_copy(update={"case_id": "pending"}))[:24] != case_id:
                raise ValueError("battery demonstration case content hash differs")
            attachment = f"{prefix}/case-battery/{case_id}.{evidence_sha[:24]}.battery-case.json"
            evidence = BatteryCaseEvidence.model_validate_json(snapshot[attachment])
            validate_battery_case(case, evidence)
            if (battery_digest(evidence) != evidence_sha
                    or evidence.assessment.model_dump(mode="json") != result["assessment"]
                    or any(w.raw_sha256 != raw[w.spec.session_id] for w in case.windows)):
                raise ValueError("battery demonstration evidence differs from the referenced case/result")
        original = {p.removeprefix("sessions/"): h for p, h in actual.items() if p.startswith("sessions/")}
        restored = {p.removeprefix("restored/"): h for p, h in actual.items() if p.startswith("restored/")}
        if original != restored:
            raise ValueError("battery demonstration restored files differ from original evidence")
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
        return {"errors": [str(exc)], "battery_demo_evidence_complete": False, "artifacts": {}}
    return {"errors": [], "battery_demo_evidence_complete": True, "artifacts": bound}


def battery_demo_errors(folder: Path) -> list[str]:
    return battery_demo_report(folder)["errors"]


def history_demo_report(folder: Path) -> dict:
    """Rebuild the synthetic history from retained bytes and bind that snapshot."""
    import tempfile
    import tarfile
    required_checks = {
        "three_distinct_reference_recordings", "reference_center_20_mv", "recording_variability_2_mv",
        "frozen_equal_two_cell_weights", "driving_mix_changes_unmatched_only",
        "observed_shift_retained_without_health_claim", "missing_cell_abstains_without_reweighting",
        "coverage_uses_full_requested_scope", "incompatible_vehicle_rejected",
        "immutable_partition_reassignment_rejected", "reference_as_target_rejected",
        "target_reordering_preserves_complete_evidence", "adding_targets_preserves_prior_values",
        "raw_sources_unchanged", "backup_restores_exact_history", "restored_raw_reproduces_complete_evidence",
    }
    try:
        from toyotascan.evidence.longitudinal import accept_baseline, compare_history
        from toyotascan.evidence.longitudinal_records import AcceptedBaseline, HistoryComparison, HistorySelection
        from toyotascan.evidence.longitudinal_store import HistoryStore, make_history_window
        from toyotascan.recording.backup import restore_backup

        snapshot = {p: (folder / p).read_bytes() for p in tree_hashes(folder)}
        bound = {p: hashlib.sha256(data).hexdigest() for p, data in snapshot.items()}
        actual = {p: h for p, h in bound.items() if p != "result.json"}
        result = json.loads(snapshot["result.json"])
        if (result.get("format") != "toyotascan.drive-history-demo" or result.get("format_version") != 1
                or result.get("source_kind") != "synthetic" or result.get("health_claim_allowed") is not False
                or result.get("passed") is not True or result.get("method_version") != "longitudinal-residual-1"):
            raise ValueError("invalid history demonstration identity or claim scope")
        checks = result.get("checks")
        if not isinstance(checks, dict) or set(checks) != required_checks or any(v is not True for v in checks.values()):
            raise ValueError("history demonstration has missing, false or non-boolean checks")
        if not actual or result.get("artifacts") != actual:
            raise ValueError("history demonstration artifacts are missing, changed or unbound")
        baseline = AcceptedBaseline.model_validate_json(snapshot["baseline.json"])
        comparison = HistoryComparison.model_validate_json(snapshot["comparison.json"])
        if (baseline.baseline_id != result["baseline_id"] or comparison.comparison_id != result["comparison_id"]
                or comparison.baseline != baseline):
            raise ValueError("history demonstration identities differ from saved evidence")
        raw = result["raw_sha256"]
        if set(raw) != {"history-reference-1", "history-reference-2", "history-reference-3",
                        "history-low-load-mix", "history-high-load-mix", "history-observed-shift",
                        "history-missing-cell", "history-other-vehicle"}:
            raise ValueError("history demonstration is missing a required source drive")
        for sid, digest in raw.items():
            if any(actual.get(f"{prefix}/{sid}.jsonl") != digest for prefix in ("sessions", "restored")):
                raise ValueError("history source hashes differ from the declared snapshots")
        original = {p.removeprefix("sessions/"): h for p, h in actual.items()
                    if p.startswith("sessions/") and not p.endswith("/.write.lock")}
        restored = {p.removeprefix("restored/"): h for p, h in actual.items()
                    if p.startswith("restored/") and not p.endswith("/.write.lock")}
        if original != restored:
            raise ValueError("restored history evidence differs from its original files")
        # Every reanalysis below reads the retained snapshot, never a fresh
        # pathname in the mutable demo directory after the validation boundary.
        with tempfile.TemporaryDirectory(prefix="toyotascan-history-check-") as directory:
            root = Path(directory)
            for name, data in snapshot.items():
                path = root / name; path.parent.mkdir(parents=True, exist_ok=True); path.write_bytes(data)
            for prefix in ("sessions", "restored"):
                store = HistoryStore(root / prefix)
                if store.read_baseline(baseline.baseline_id) != baseline or store.read_comparison(comparison.comparison_id) != comparison:
                    raise ValueError("history store differs from the reported evidence")
                def rebuild(window):
                    sid = window.report.source.session_id
                    if raw[sid] != window.report.source.sha256:
                        raise ValueError("history evidence references a different raw hash")
                    return make_history_window(root / prefix / f"{sid}.jsonl",
                                               HistorySelection(scope=window.report.scope, expected_sha256=raw[sid]), baseline.partition)
                refs = tuple(rebuild(w) for w in baseline.references)
                recomputed = accept_baseline(baseline.partition, refs, title=baseline.title, accepted_by=baseline.accepted_by,
                                             rationale=baseline.rationale, accepted_utc=baseline.accepted_utc)
                rerun = compare_history(recomputed, tuple(rebuild(t.window) for t in comparison.targets), title=comparison.title,
                                        created_by=comparison.created_by, created_utc=comparison.created_utc)
                if recomputed != baseline or rerun != comparison:
                    raise ValueError("history results cannot be reproduced from their bound raw evidence")
            restore_backup(root / "backup.tar.gz", root / "archive-restored")
            archived = {p: h for p, h in tree_hashes(root / "archive-restored").items() if not p.endswith("/.write.lock")}
            if archived != original:
                raise ValueError("archived raw recordings or linked history files differ from the original snapshot")
            if HistoryStore(root / "archive-restored").read_comparison(comparison.comparison_id) != comparison:
                raise ValueError("archived history differs from the reported comparison")
        block = next(b for b in baseline.blocks if b.block == 9)
        rows = [next(b for b in t.blocks if b.block == 9) for t in comparison.targets]
        close = lambda a, b: a is not None and abs(a - b) < 1e-8
        if (len(rows) != 4 or len(baseline.references) != 3 or len(baseline.cells) != 2
                or any(c.weight != 0.5 for c in baseline.cells) or not close(block.center_mv, 20)
                or not close(block.sample_sd_mv, 2) or not close(rows[0].unmatched_delta_mv, -8)
                or not close(rows[1].unmatched_delta_mv, 8)
                or not all(close(r.matched_delta_mv, expected) for r, expected in zip(rows[:3], (0, 0, 8)))
                or rows[3].matched_delta_mv is not None or not comparison.targets[3].absence_reasons):
            raise ValueError("history comparison fails the independent hand-calculated mix/absence oracle")
        controls = json.loads(snapshot["controls.json"])
        if controls != {"block": 9, "reference_center_mv": 20, "reference_sample_sd_mv": 2,
                        "expected_matched_delta_mv": [0, 0, 8, None], "actual": [r.model_dump(mode="json") for r in rows]}:
            raise ValueError("history control table differs from the independent oracle")
    except (OSError, ValueError, TypeError, KeyError, AttributeError, StopIteration, tarfile.TarError) as exc:
        return {"errors": [str(exc)], "history_demo_evidence_complete": False, "artifacts": {}}
    return {"errors": [], "history_demo_evidence_complete": True, "artifacts": bound}


def maintenance_demo_report(folder: Path) -> dict:
    """Validate the full retained ledger, both eras and raw-rebuilt numerical evidence."""
    import tempfile
    import tarfile
    required_checks = {
        "backdating_preserves_entry_sequence", "quantity_basis_and_unknown_retained", "immutable_original_entry_retained",
        "correction_targets_exact_revision", "retraction_preserves_audit", "stale_head_rejected",
        "preview_discloses_old_result_conflict", "transition_retains_acknowledgement",
        "saved_results_and_assignments_unchanged", "future_cross_boundary_analysis_rejected",
        "new_group_accepts_separate_reference", "later_trigger_retraction_preserves_transition",
        "old_result_has_separate_current_context", "raw_sources_unchanged", "backup_restores_exact_ledger",
        "backup_restores_both_eras",
    }
    try:
        from toyotascan.evidence.longitudinal import accept_baseline, compare_history
        from toyotascan.evidence.longitudinal_records import HistoryComparison, HistorySelection
        from toyotascan.evidence.longitudinal_store import make_history_window
        from toyotascan.evidence.maintenance_records import MaintenanceContext, MaintenanceView, TransitionPreview
        from toyotascan.evidence.maintenance_runtime import MaintenanceRuntime, guard_history_windows
        from toyotascan.recording.backup import restore_backup
        snapshot = {p: (folder / p).read_bytes() for p in tree_hashes(folder)}
        bound = {p: hashlib.sha256(data).hexdigest() for p, data in snapshot.items()}
        result = json.loads(snapshot["result.json"])
        if (result.get("format") != "toyotascan.maintenance-demo" or result.get("format_version") != 1
                or result.get("source_kind") != "synthetic" or result.get("health_claim_allowed") is not False
                or result.get("causal_claim_allowed") is not False or result.get("passed") is not True):
            raise ValueError("invalid maintenance demonstration identity or claim scope")
        checks = result.get("checks")
        if not isinstance(checks, dict) or set(checks) != required_checks or any(v is not True for v in checks.values()):
            raise ValueError("maintenance demonstration has missing, false or non-boolean checks")
        if result.get("artifacts") != {p: h for p, h in bound.items() if p != "result.json"}:
            raise ValueError("maintenance demonstration artifacts are missing, changed or unbound")
        raw = result["raw_sha256"]
        if set(raw) != {*(f"maintenance-before-{i}" for i in range(1, 4)), *(f"maintenance-after-{i}" for i in range(1, 6))}:
            raise ValueError("maintenance demonstration requires all eight synthetic drives")
        for sid, digest in raw.items():
            if any(bound.get(f"{prefix}/{sid}.jsonl") != digest for prefix in ("sessions", "restored")):
                raise ValueError("maintenance raw hashes differ from the declared snapshot")
        original = {p.removeprefix("sessions/"): h for p, h in bound.items() if p.startswith("sessions/") and not p.endswith("/.write.lock")}
        restored = {p.removeprefix("restored/"): h for p, h in bound.items() if p.startswith("restored/") and not p.endswith("/.write.lock")}
        if original != restored:
            raise ValueError("restored maintenance files differ")
        view = MaintenanceView.model_validate_json(snapshot["view.json"])
        preview = TransitionPreview.model_validate_json(snapshot["preview.json"])
        context = MaintenanceContext.model_validate_json(snapshot["context.json"])
        old = HistoryComparison.model_validate_json(snapshot["original-comparison.json"])
        new = HistoryComparison.model_validate_json(snapshot["new-comparison.json"])
        if (result["head_id"] != view.ledger.head.head_id or result["vehicle_ref"] != view.ledger.head.vehicle_ref
                or result["original_comparison_id"] != old.comparison_id or result["new_comparison_id"] != new.comparison_id):
            raise ValueError("reported maintenance identities differ")
        entries = view.ledger.entries
        if [e.operation for e in entries] != ["create", "create", "correct", "retract", "create", "transition", "retract"]:
            raise ValueError("required backdating/correction/retraction/transition sequence is absent")
        if (entries[0].observation.occurred.date != "2026-01-05"
                or entries[1].observation.occurred.instant_utc != "2026-01-01T12:00:00.000000001Z"
                or entries[2].target_entry_id != entries[0].entry_id or entries[3].target_entry_id != entries[2].entry_id
                or entries[5].transition != preview or entries[5].preserve_historical_results_acknowledged is not True
                or entries[6].target_entry_id != entries[4].entry_id
                or not any(i.ref_id == old.comparison_id for i in preview.impacts)):
            raise ValueError("maintenance demonstration does not retain the required historical relationships")
        if (entries[0].observation.odometer.basis != "estimated" or entries[1].observation.odometer.basis != "measured"
                or entries[0].observation.quantities[0].quantity.basis != "unknown"
                or entries[0].observation.quantities[0].quantity.value is not None):
            raise ValueError("maintenance quantity certainty differs")
        with tempfile.TemporaryDirectory(prefix="toyotascan-maintenance-check-") as directory:
            root = Path(directory)
            for name, data in snapshot.items():
                path = root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(data)
            restore_backup(root / "backup.tar.gz", root / "archive-restored")
            if {p: h for p, h in tree_hashes(root / "archive-restored").items() if not p.endswith("/.write.lock")} != original:
                raise ValueError("maintenance archive differs from original snapshot")
            for prefix in ("sessions", "restored", "archive-restored"):
                runtime = MaintenanceRuntime(root / prefix)
                if runtime.view(result["vehicle_ref"]) != view or runtime.context("comparison", old.comparison_id) != context:
                    raise ValueError("maintenance persisted projection/current context differs from validated view")
                if context.status != "review_required" or not any("later corrected or retracted" in w for w in context.warnings):
                    raise ValueError("later trigger retraction is not disclosed separately")
                for comparison in (old, new):
                    baseline = comparison.baseline
                    if runtime.history.read_comparison(comparison.comparison_id) != comparison:
                        raise ValueError("saved old/new comparison differs")
                    def rebuild(window):
                        sid = window.report.source.session_id
                        if raw[sid] != window.report.source.sha256:
                            raise ValueError("maintenance comparison references different raw bytes")
                        return make_history_window(root / prefix / f"{sid}.jsonl",
                            HistorySelection(scope=window.report.scope, expected_sha256=raw[sid]), baseline.partition)
                    recomputed = accept_baseline(baseline.partition, tuple(rebuild(w) for w in baseline.references),
                        title=baseline.title, accepted_by=baseline.accepted_by, rationale=baseline.rationale, accepted_utc=baseline.accepted_utc)
                    rerun = compare_history(recomputed, tuple(rebuild(t.window) for t in comparison.targets),
                        title=comparison.title, created_by=comparison.created_by, created_utc=comparison.created_utc)
                    if recomputed != baseline or rerun != comparison:
                        raise ValueError("maintenance comparison cannot be reproduced from retained raw evidence")
                try:
                    guard_history_windows(runtime.history, old.baseline.partition, (*old.baseline.references, *(t.window for t in old.targets)))
                except ValueError:
                    pass
                else:
                    raise ValueError("future reuse of old cross-boundary evidence was not rejected")
                guard_history_windows(runtime.history, new.baseline.partition, (*new.baseline.references, *(t.window for t in new.targets)))
    except (OSError, ValueError, TypeError, KeyError, AttributeError, StopIteration, RuntimeError, tarfile.TarError) as exc:
        return {"errors": [str(exc)], "maintenance_demo_evidence_complete": False, "artifacts": {}}
    return {"errors": [], "maintenance_demo_evidence_complete": True, "artifacts": bound}


def investigation_demo_report(folder: Path) -> dict:
    """Verify exact revisions, historical/current separation and restorable graph."""
    import tempfile
    import tarfile
    required_checks = {
        "all_evidence_stances_retained", "competing_explanations_retained", "planned_test_has_no_execution_authority",
        "result_binds_exact_prior_plan", "closed_outcome_explicitly_inconclusive", "unperformed_test_explicitly_recorded", "stale_case_head_rejected",
        "maintenance_extension_separate", "retracted_report_disclosed", "later_era_conflict_disclosed",
        "historical_revision_unchanged", "prior_revision_bytes_unchanged", "reopened_with_new_checkpoint",
        "carried_links_keep_exact_snapshot", "legacy_and_raw_bytes_unchanged", "restore_retains_exact_view",
        "restore_retains_legacy_and_raw_bytes",
    }
    try:
        from toyotascan.evidence.investigation_records import InvestigationUpdate, InvestigationView
        from toyotascan.evidence.investigations import head_for, project
        from toyotascan.evidence.investigation_runtime import InvestigationRuntime, validate_investigation_graph
        from toyotascan.recording.backup import restore_backup
        snapshot = {p: (folder / p).read_bytes() for p in tree_hashes(folder)}
        bound = {p: hashlib.sha256(data).hexdigest() for p, data in snapshot.items()}
        result = json.loads(snapshot["result.json"])
        if (result.get("format") != "toyotascan.investigation-demo" or result.get("format_version") != 1
                or result.get("source_kind") != "synthetic" or result.get("health_claim_allowed") is not False
                or result.get("causal_claim_allowed") is not False or result.get("execution_allowed") is not False
                or result.get("passed") is not True):
            raise ValueError("invalid investigation demonstration identity or claim scope")
        checks = result.get("checks")
        if not isinstance(checks, dict) or set(checks) != required_checks or any(v is not True for v in checks.values()):
            raise ValueError("investigation demonstration has missing, false or non-boolean checks")
        if result.get("artifacts") != {p: h for p, h in bound.items() if p != "result.json"}:
            raise ValueError("investigation demonstration artifacts are missing, changed or unbound")
        if set(result["raw_sha256"]) != {"investigation-before", "investigation-after"}:
            raise ValueError("investigation demonstration requires both synthetic drives")
        for sid, digest in result["raw_sha256"].items():
            if any(bound.get(f"{prefix}/{sid}.jsonl") != digest for prefix in ("sessions", "restored")):
                raise ValueError("investigation raw hashes differ from retained bytes")
        original = {p.removeprefix("sessions/"): h for p, h in bound.items() if p.startswith("sessions/") and not p.endswith("/.write.lock")}
        restored = {p.removeprefix("restored/"): h for p, h in bound.items() if p.startswith("restored/") and not p.endswith("/.write.lock")}
        if original != restored:
            raise ValueError("restored investigation dependency bytes differ")
        views = {name: InvestigationView.model_validate_json(snapshot[name + ".json"])
                 for name in ("first", "second", "historical", "drift", "latest")}
        first, second, latest = (views[n] for n in ("first", "second", "latest"))
        identity = result["investigation_id"]
        for name, count in (("first", 1), ("second", 2), ("historical", 2), ("drift", 2), ("latest", 3)):
            view = views[name]
            if (view.ledger != project(head_for(identity, latest.ledger.revisions[:count]), latest.ledger.revisions[:count])
                    or view.selected_revision_id != view.ledger.revisions[0 if name == "historical" else -1].revision_id):
                raise ValueError("saved investigation view differs from the complete immutable chain")
            selected = next(r for r in view.ledger.revisions if r.revision_id == view.selected_revision_id)
            if view.context.captured_head_id != selected.maintenance_checkpoint.head_id:
                raise ValueError("investigation context refers to another captured checkpoint")
        a, b, c = latest.ledger.revisions
        if (result["head_id"] != latest.ledger.head.head_id or result["vehicle_ref"] != a.scope.configuration.vehicle_ref
                or len(a.content.hypotheses) != 2 or {e.stance for e in a.content.hypotheses[0].evidence} != {"supporting", "contradicting", "neutral"}
                or a.content.tests[0].status != "planned" or a.content.tests[0].plan.execution_allowed is not False
                or b.content.tests[0].result.result != "inconclusive" or b.content.tests[0].result.plan_id != a.content.tests[0].plan.plan_id
                or a.content.tests[1].status != "planned" or b.content.tests[1].status != "cancelled"
                or b.content.tests[1].result.result != "not_performed" or b.content.tests[1].result.plan_id != a.content.tests[1].plan.plan_id
                or b.content.status != "closed" or b.content.outcome.disposition != "inconclusive"
                or c.content.status != "open" or c.content.outcome.disposition != "unresolved"
                or c.content.evidence != a.content.evidence or c.maintenance_checkpoint.count <= a.maintenance_checkpoint.count):
            raise ValueError("required competing reasoning, reported result or checkpoint extension is absent")
        if (views["drift"].context.maintenance_status != "extended"
                or {e.evidence_id: e.status for e in views["drift"].context.evidence}.get("service-note") != "retracted"
                or {e.evidence_id: e.status for e in views["drift"].context.evidence}.get("later-drive") != "incompatible"):
            raise ValueError("later maintenance/era context is not separately disclosed")
        with tempfile.TemporaryDirectory(prefix="toyotascan-investigation-check-") as temporary:
            root = Path(temporary)
            archive = root / "backup.tar.gz"
            archive.write_bytes(snapshot["backup.tar.gz"])
            staged = root / "sessions"
            restore_backup(archive, staged)
            archive_files = {p: h for p, h in tree_hashes(staged).items() if p != "drive-history/.write.lock"}
            if archive_files != original:
                raise ValueError("investigation archive differs from retained snapshot")
            validate_investigation_graph(staged)
            runtime = InvestigationRuntime(staged)
            if runtime.view(identity) != latest:
                raise ValueError("restored investigation current view differs")
            historical = runtime.view(identity, a.revision_id)
            if historical.context != views["historical"].context:
                raise ValueError("restored historical context differs")
            if runtime.view(identity, b.revision_id).context != views["drift"].context:
                raise ValueError("restored later context differs from the saved drift view")
            data = c.content.model_dump(mode="json")
            data["evidence"] = [dict(evidence_id=e.evidence_id, kind=e.artifact.kind, ref_id=e.artifact.ref_id,
                expected_sha256=e.artifact.sha256) for e in c.content.evidence]
            try:
                runtime.update(identity, InvestigationUpdate(expected_head_id=first.ledger.head.head_id,
                    expected_maintenance_head_id=latest.context.current_head.head_id, actor="QA", reason="Stale write control", draft=data))
            except RuntimeError:
                pass
            else:
                raise ValueError("stale investigation head was not rejected")
            # Decode the exact linked legacy inputs and battery sources again;
            # graph verification checks saved hashes, configuration and bounds.
            initial_ids = {"$origin", *(e.evidence_id for e in a.content.evidence)}
            if (len(first.context.evidence) != len(initial_ids)
                    or {e.evidence_id for e in first.context.evidence} != initial_ids
                    or not all(e.status == "verified" for e in first.context.evidence)
                    or first.context.current_head != a.maintenance_checkpoint
                    or first.context.maintenance_status != "current" or first.context.save_blocked_reason is not None
                    or first.context.warnings):
                raise ValueError("initial investigation was not fully verified")
            if second.context != first.context:
                raise ValueError("unchanged initial context unexpectedly differs")
    except (OSError, ValueError, TypeError, KeyError, IndexError, AttributeError, StopIteration, RuntimeError, tarfile.TarError) as exc:
        return {"errors": [str(exc)], "investigation_demo_evidence_complete": False, "artifacts": {}}
    return {"errors": [], "investigation_demo_evidence_complete": True, "artifacts": bound}


def investigation_browser_inputs(artifacts):
    """Only two raw drives and legacy cases/attachments; no saved reasoning."""
    return {name: digest for name, digest in artifacts.items() if name.startswith("sessions/")
            and (Path(name).suffix == ".jsonl" or name.startswith(("sessions/cases/", "sessions/case-battery/")))}


def seed_investigation_browser(folder: Path, destination: Path) -> None:
    report = investigation_demo_report(folder)
    if report["errors"]:
        raise ValueError("cannot seed investigation browser: " + "; ".join(report["errors"]))
    reject_symlink_path(destination)
    if not destination.is_dir():
        raise ValueError("investigation browser destination must exist")
    inputs = investigation_browser_inputs(report["artifacts"])
    if len(inputs) != 6:
        raise ValueError("investigation browser requires two drives, two cases and two battery attachments")
    retained = {}
    for name, digest in inputs.items():
        reject_symlink_path(folder / name)
        data = (folder / name).read_bytes()
        target = destination / name.removeprefix("sessions/")
        reject_symlink_path(target)
        if hashlib.sha256(data).hexdigest() != digest or target.exists():
            raise ValueError("investigation browser source changed or destination already exists")
        retained[target] = data
    for target, data in retained.items():
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("xb") as stream:
            stream.write(data)


def seed_maintenance_browser(folder: Path, destination: Path) -> None:
    report = maintenance_demo_report(folder)
    if report["errors"]:
        raise ValueError("cannot seed maintenance browser: " + "; ".join(report["errors"]))
    reject_symlink_path(destination)
    if not destination.is_dir():
        raise ValueError("maintenance browser destination must exist")
    raw = {name: digest for name, digest in report["artifacts"].items() if name.startswith("sessions/") and Path(name).suffix == ".jsonl"}
    if len(raw) != 8:
        raise ValueError("maintenance browser requires eight drives")
    retained = {}
    for name, digest in raw.items():
        reject_symlink_path(folder / name)
        data = (folder / name).read_bytes()
        target = destination / Path(name).name
        reject_symlink_path(target)
        if hashlib.sha256(data).hexdigest() != digest or target.exists():
            raise ValueError("maintenance browser source changed or destination already exists")
        retained[target] = data
    for target, data in retained.items():
        with target.open("xb") as stream:
            stream.write(data)


def seed_history_browser(folder: Path, destination: Path) -> None:
    """Copy only verified synthetic raw drives to a fresh run-owned browser store."""
    report = history_demo_report(folder)
    if report["errors"]:
        raise ValueError("cannot seed browser history: " + "; ".join(report["errors"]))
    reject_symlink_path(destination)
    if not destination.is_dir() or any(destination.iterdir()):
        raise ValueError("history browser destination must be an existing empty directory")
    pending = {}
    for name, expected in report["artifacts"].items():
        if name.startswith("sessions/") and Path(name).suffix == ".jsonl":
            source = folder / name
            reject_symlink_path(source)
            data = source.read_bytes()
            if hashlib.sha256(data).hexdigest() != expected:
                raise ValueError("history source changed after validation")
            pending[Path(name).name] = data
    if len(pending) != 8:
        raise ValueError("history browser fixture requires all eight synthetic drives")
    for name, data in pending.items():
        with (destination / name).open("xb") as stream:
            stream.write(data)


def validated_demo_artifacts(check: dict, *, kind: str = "battery") -> dict[str, str]:
    """Retain the validator's snapshot from its bound command log, never rehash a new tree."""
    path = Path(check["log"])
    reject_symlink_path(path)
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != check["log_sha256"]:
        raise ValueError(f"{kind} validator log changed before handoff")
    # run_command writes one command header, child JSON, then its status footer.
    _, separator, body = data.decode().partition("\n")
    if not separator:
        raise ValueError(f"{kind} validator log has no report")
    report, _ = json.JSONDecoder().raw_decode(body.lstrip())
    if not isinstance(report, dict):
        raise ValueError(f"{kind} validator report is not an object")
    artifacts = report.get("artifacts")
    if (kind not in ("battery", "history", "maintenance", "investigation") or report.get(f"{kind}_demo_evidence_complete") is not True or report.get("errors") != []
            or not isinstance(artifacts, dict) or "result.json" not in artifacts
            or any(not isinstance(p, str) or Path(p).is_absolute() or ".." in Path(p).parts
                   or not isinstance(h, str) or not re.fullmatch(r"[a-f0-9]{64}", h) for p, h in artifacts.items())):
        raise ValueError(f"{kind} validator did not return a complete bound snapshot")
    return artifacts


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("operation", choices=["compare-tree", "check-npm", "check-pytest", "check-vitest", "check-playwright", "check-battery-demo", "check-history-demo", "check-maintenance-demo", "check-investigation-demo", "seed-history-browser", "seed-maintenance-browser", "seed-investigation-browser"])
    parser.add_argument("expected", type=Path)
    parser.add_argument("actual", type=Path, nargs="?")
    parser.add_argument("--pattern", default="*")
    parser.add_argument("--inventory", type=Path)
    parser.add_argument("--root", type=Path)
    args = parser.parse_args()
    if args.operation in ("seed-history-browser", "seed-maintenance-browser", "seed-investigation-browser"):
        if args.actual is None:
            parser.error("seed-history-browser requires a destination")
        try:
            {"seed-history-browser": seed_history_browser, "seed-maintenance-browser": seed_maintenance_browser,
             "seed-investigation-browser": seed_investigation_browser}[args.operation](args.expected, args.actual)
            print(json.dumps({"synthetic_recordings_seeded": 2 if args.operation == "seed-investigation-browser" else 8}))
            return 0
        except (OSError, ValueError) as exc:
            print(json.dumps({"error": str(exc)}))
            return 1
    if args.operation in ("check-battery-demo", "check-history-demo", "check-maintenance-demo", "check-investigation-demo"):
        report = {"check-battery-demo": battery_demo_report, "check-history-demo": history_demo_report,
                  "check-maintenance-demo": maintenance_demo_report, "check-investigation-demo": investigation_demo_report}[args.operation](args.expected)
        print(json.dumps(report, indent=2))
        return int(bool(report["errors"]))
    if args.operation == "check-npm":
        errors = npm_lock_errors(args.expected)
        print(json.dumps({"errors": errors, "locked_versions_match": not errors}, indent=2))
        return int(bool(errors))
    if args.operation in ("check-pytest", "check-vitest", "check-playwright"):
        if args.inventory and not args.root:
            parser.error("--inventory requires --root")
        inventory = json.loads(args.inventory.read_text()) if args.inventory else None
        if inventory is not None and inventory != source_state(args.root)["test_inventory"]:
            errors = ["test inventory differs from current source; it cannot narrow reviewed scope"]
        else:
            errors = report_errors(args.operation, args.expected, inventory=inventory, root=args.root)
        print(json.dumps({"errors": errors, "all_tests_reported_passing": not errors}, indent=2))
        return int(bool(errors))
    if args.actual is None:
        parser.error("compare-tree requires expected and actual directories")
    expected, actual = tree_hashes(args.expected, args.pattern), tree_hashes(args.actual, args.pattern)
    diff = differences(expected, actual)
    print(json.dumps({"expected": expected, "actual": actual, "differences": diff}, indent=2))
    # Two absent/empty trees must not masquerade as successful generation.
    return int(not expected or not actual or any(diff.values()))


if __name__ == "__main__":
    raise SystemExit(main())
