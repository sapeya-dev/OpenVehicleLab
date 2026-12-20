#!/usr/bin/env python3
"""Run fast or complete automated QA with immutable per-run evidence.

`dev check` / --fast omits browsers. `dev qa` requires a clean identified revision
for full automated acceptance. Both return nonzero for failures or missing checks.
Run bootstrap first. Generated source artifacts are compared, never refreshed.
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shlex
import socket
import sys
import tempfile
import uuid

if __name__ == "__main__":
    _parent = Path(__file__).resolve().parents[2] / "output/qa"
    if any(p.is_symlink() for p in (_parent, *_parent.parents)):
        raise SystemExit("Python startup cache parent must not be a symlink")
    _parent.mkdir(parents=True, exist_ok=True)
    _startup_cache = tempfile.TemporaryDirectory(prefix=".python-startup-", dir=_parent)
    sys.pycache_prefix = _startup_cache.name

try:
    from .bootstrap import ROOT, dependency_hashes, executable, isolated_env, verified_dependencies, worktree_lock
    from .qa_support import differences, investigation_browser_inputs, outcome, reject_symlink_path, run_command, same_source, sha256, source_state, tree_hashes, utc_now, validated_demo_artifacts
except ImportError:  # direct script execution by dev
    from bootstrap import ROOT, dependency_hashes, executable, isolated_env, verified_dependencies, worktree_lock
    from qa_support import differences, investigation_browser_inputs, outcome, reject_symlink_path, run_command, same_source, sha256, source_state, tree_hashes, utc_now, validated_demo_artifacts


def available_port(requested: int | None) -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", requested or 0))
        return sock.getsockname()[1]


def playwright_config(root: Path, run: Path, port: int) -> Path:
    path = run / "playwright.config.ts"
    reject_symlink_path(path)
    command = shlex.join([str(executable(root, "toyotascan")), "serve", "--port", str(port),
                          "--sessions", str(run / "sessions")])
    reject_symlink_path(run / "sessions")
    (run / "sessions").mkdir()
    config = {
        "testDir": str(root / "apps/web/e2e"), "outputDir": str(run / "playwright-results"),
        "forbidOnly": True, "retries": 0, "updateSnapshots": "none", "workers": 1, "shard": None,
        "reporter": [["list"], ["json", {"outputFile": str(run / "playwright.json")}]],
        "webServer": {"command": command, "cwd": str(root), "url": f"http://127.0.0.1:{port}/",
                      "reuseExistingServer": False, "timeout": 30000},
    }
    path.write_text("import base from " + json.dumps(str(root / "apps/web/playwright.config.ts")) + ";\n"
                    "const selectors = {grep: /.*/, grepInvert: [], testIgnore: []};\n"
                    "const projects = base.projects?.map(project => ({...project, ...selectors}));\n"
                    "export default {...base, ..." + json.dumps(config) + ", ...selectors, "
                    "...(projects ? {projects} : {}), use: {...base.use, baseURL: "
                    + json.dumps(f"http://127.0.0.1:{port}") + "}};\n")
    return path


def vite_config(root: Path, run: Path) -> Path:
    """Use reviewed source configuration with fresh, run-owned executable caches."""
    path = run / "vite.config.ts"
    reject_symlink_path(path)
    path.write_text("import base from " + json.dumps(str(root / "apps/web/vite.config.ts")) + ";\n"
                    "export default async env => {\n"
                    "  const config = await (typeof base === 'function' ? base(env) : base);\n"
                    "  return {...config, cacheDir: " + json.dumps(str(run / "vite-cache")) + ",\n"
                    "    test: {...config.test, fsModuleCache: false, cache: false}};\n};\n")
    return path


def plan(root: Path, run: Path, *, fast: bool, port: int) -> list[dict]:
    py, uv = str(executable(root, "python")), str(executable(root, "uv"))
    web = root / "apps/web"
    helper = str(root / "tools/dev/qa_support.py")
    vite = vite_config(root, run)
    steps = []

    def add(name, command, cwd=root, needs=()):
        steps.append({"name": name, "command": list(map(str, command)), "cwd": cwd, "needs": needs})

    add("environment", [py, root / "tools/dev/bootstrap.py", "--doctor", *(["--skip-browser"] if fast else [])])
    add("ticket-validation", [py, root / "tools/dev/tickets.py", "validate"], needs=("environment",))
    add("python-lock", [uv, "sync", "--locked", "--extra", "dev", "--check", "--offline"], needs=("environment",))
    add("python-versions", [py, "-c", "import importlib.metadata as m,json; print(json.dumps(sorted((d.metadata['Name'],d.version) for d in m.distributions()),indent=2))"])
    add("frontend-lock", [py, helper, "check-npm", web], needs=("environment",))
    add("frontend-versions", ["npm", "ls", "--all", "--json"], web, needs=("frontend-lock",))
    add("tool-versions", [py, "-c", "import platform,subprocess,json; print(platform.platform()); "
                         "[print(json.dumps({'command':c,'version':subprocess.check_output(c,text=True).strip()})) "
                         "for c in [['python','--version'],['node','--version'],['npm','--version'],['uv','--version']]]"])
    add("ruff", [py, "-m", "ruff", "check", "src", "tests", "tools", "scripts"], needs=("python-lock",))
    add("pytest", [py, "-m", "pytest", "--junitxml", run / "pytest.xml", "--basetemp", run / "pytest-tmp",
                   "-o", "junit_family=legacy",
                   "--hypothesis-seed=20261129", "--cov=toyotascan", "--cov-report", f"json:{run / 'coverage.json'}"],
        needs=("python-lock",))
    inventory_args = ["--inventory", run / "test-inventory.json", "--root", root]
    add("pytest-evidence", [py, helper, "check-pytest", run / "pytest.xml", *inventory_args], needs=("pytest",))
    add("vitest", ["npm", "run", "test", "--", "--reporter=default", "--reporter=json",
                   "--config", vite, "--configLoader", "runner", "--no-fsModuleCache", "--no-cache",
                   f"--outputFile={run / 'vitest.json'}"], web, needs=("frontend-versions",))
    add("vitest-evidence", [py, helper, "check-vitest", run / "vitest.json", *inventory_args], needs=("vitest",))
    add("schema-generate", [py, "-m", "toyotascan.cli", "export-schemas", run / "generated/schemas"], needs=("python-lock",))
    add("schema-consistency", [py, helper, "compare-tree", root / "schemas", run / "generated/schemas", "--pattern", "*.schema.json"], needs=("schema-generate",))
    add("types-generate", ["node", "scripts/gen-types.mjs", "--schemas", run / "generated/schemas", "--out", run / "generated/types"], web,
        needs=("schema-generate", "frontend-versions"))
    add("types-consistency", [py, helper, "compare-tree", web / "src/generated", run / "generated/types", "--pattern", "*.ts"], needs=("types-generate",))
    add("typescript-build", ["npm", "run", "build", "--", "--config", vite, "--configLoader", "runner",
                             "--outDir", run / "generated/web"], web, needs=("frontend-versions",))
    add("build-consistency", [py, helper, "compare-tree", root / "src/toyotascan/web", run / "generated/web"], needs=("typescript-build",))
    if not fast:
        add("event-demo", [py, root / "scripts/demo_event_case.py", "--out", run / "event-demo"], needs=("python-lock",))
        add("battery-demo", [py, root / "scripts/demo_battery_case.py", "--out", run / "battery-demo"], needs=("python-lock",))
        add("battery-demo-evidence", [py, helper, "check-battery-demo", run / "battery-demo"], needs=("battery-demo",))
        add("history-demo", [py, root / "scripts/demo_drive_history.py", "--out", run / "history-demo"], needs=("python-lock",))
        add("history-demo-evidence", [py, helper, "check-history-demo", run / "history-demo"], needs=("history-demo",))
        add("maintenance-demo", [py, root / "scripts/demo_maintenance_history.py", "--out", run / "maintenance-demo"], needs=("python-lock",))
        add("maintenance-demo-evidence", [py, helper, "check-maintenance-demo", run / "maintenance-demo"], needs=("maintenance-demo",))
        add("investigation-demo", [py, root / "scripts/demo_investigation_case.py", "--out", run / "investigation-demo"], needs=("python-lock",))
        add("investigation-demo-evidence", [py, helper, "check-investigation-demo", run / "investigation-demo"], needs=("investigation-demo",))
        config = playwright_config(root, run, port)
        add("history-browser-fixture", [py, helper, "seed-history-browser", run / "history-demo", run / "sessions"],
            needs=("history-demo-evidence",))
        add("maintenance-browser-fixture", [py, helper, "seed-maintenance-browser", run / "maintenance-demo", run / "sessions"],
            needs=("maintenance-demo-evidence", "history-browser-fixture"))
        add("investigation-browser-fixture", [py, helper, "seed-investigation-browser", run / "investigation-demo", run / "sessions"],
            needs=("investigation-demo-evidence", "maintenance-browser-fixture"))
        add("playwright", ["node", "node_modules/@playwright/test/cli.js", "test", "--config", config], web,
            needs=("environment", "python-lock", "typescript-build", "build-consistency", "history-browser-fixture", "maintenance-browser-fixture", "investigation-browser-fixture"))
        add("playwright-evidence", [py, helper, "check-playwright", run / "playwright.json", *inventory_args], needs=("playwright",))
        # Score even a failed browser report: its missing/failing criteria remain evidence.
        add("automated-rubric", ["node", "scripts/rubric-score.mjs", run / "playwright.json", "--automated-only",
                                 "--output", run / "scorecard.md"], web, needs=("frontend-versions",))
    return steps


def execute(root: Path, *, fast: bool, port: int | None, timeout: float = 1200) -> tuple[int, Path]:
    before = source_state(root)
    run_id = utc_now().replace(":", "").replace("+0000", "Z") + "-" + before["revision"][:12] + "-" + uuid.uuid4().hex[:8]
    run = root / "output/qa" / run_id
    reject_symlink_path(run)
    run.mkdir(parents=True)
    manifest = {"format_version": 1, "run_id": run_id, "mode": "fast" if fast else "full", "worktree": str(root),
                "started_utc": utc_now(), "initial_source": before, "checks": [],
                "comprehension_u1": {"status": "not_run", "required_for": "separate reviewed UX acceptance",
                                     "reason": "No historical or private comprehension results are implicitly consumed."}}
    env = isolated_env(root, pycache=run / "python-cache")
    env.update(COVERAGE_FILE=str(run / ".coverage"), HYPOTHESIS_STORAGE_DIRECTORY=str(run / "hypothesis"),
               PLAYWRIGHT_TRANSFORM_CACHE_DIR=str(run / "playwright-cache"),
               TOYOTASCAN_QA_PREVIEWS=str(run / "previews"), CI="1")
    checks = manifest["checks"]
    (run / "previews").mkdir()
    interrupted = False
    demo_artifacts = {}
    try:
        if before.get("binding_errors"):
            raise RuntimeError("; ".join(before["binding_errors"]))
        manifest["dependency_inputs"] = dependency_hashes(root)
        manifest["initial_dependencies"] = verified_dependencies(root)
        (run / "test-inventory.json").write_text(json.dumps(before["test_inventory"], indent=2) + "\n")
        port = available_port(port) if not fast else (port or 0)
        manifest["port"] = port
        env["TOYOTASCAN_E2E_PORT"] = str(port)
        steps = plan(root, run, fast=fast, port=port)
        for index, step in enumerate(steps):
            state = source_state(root)
            reason = None
            if interrupted:
                reason = "run interrupted"
            elif not same_source(before, state):
                reason = "source changed during QA; restart on one identified revision"
            elif state.get("binding_errors"):
                reason = "; ".join(state["binding_errors"])
            elif verified_dependencies(root) != manifest["initial_dependencies"]:
                reason = "installed dependencies changed during QA"
            else:
                failed_dependencies = [n for n in step["needs"] if not any(c["name"] == n and c["status"] == "passed" for c in checks)]
                if failed_dependencies:
                    reason = "prerequisites did not pass: " + ", ".join(failed_dependencies)
            if reason:
                checks.append({"name": step["name"], "required": True, "command": step["command"],
                               "cwd": str(step["cwd"]), "status": "missing", "exit_code": None, "reason": reason})
            else:
                print(f"[{index + 1}/{len(steps)}] {step['name']}", flush=True)
                result = run_command(step["name"], step["command"], cwd=step["cwd"], env=env,
                                     log=run / "logs" / f"{index + 1:02d}-{step['name']}.log", timeout=timeout)
                checks.append(result)
                if step["name"] in ("battery-demo-evidence", "history-demo-evidence", "maintenance-demo-evidence", "investigation-demo-evidence") and result["status"] == "passed":
                    kind = step["name"].removesuffix("-demo-evidence")
                    demo_artifacts[kind] = validated_demo_artifacts(result, kind=kind)
                    manifest[f"{kind}_demo_artifacts"] = demo_artifacts[kind]
                print(f"  {result['status']} ({result['duration_s']}s)", flush=True)
                interrupted = result["status"] == "interrupted"
            # Write intermediate state so a machine crash leaves a visibly incomplete run.
            reject_symlink_path(run / "manifest.json")
            (run / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    except (OSError, ValueError, RuntimeError) as exc:
        checks.append({"name": "runner", "required": True, "status": "failed", "reason": str(exc), "exit_code": None})
    except KeyboardInterrupt:
        checks.append({"name": "runner", "required": True, "status": "interrupted", "exit_code": None})
    finally:
        try:
            after = source_state(root)
        except (OSError, ValueError, RuntimeError) as exc:
            after = {**before, "clean": False, "binding_errors": [str(exc)]}
            checks.append({"name": "source-binding", "required": True, "status": "failed", "reason": str(exc)})
        try:
            manifest["final_dependencies"] = verified_dependencies(root)
            if manifest.get("initial_dependencies") != manifest["final_dependencies"]:
                raise RuntimeError("installed dependencies changed during QA")
        except (OSError, ValueError, RuntimeError) as exc:
            checks.append({"name": "dependency-binding", "required": True, "status": "failed", "reason": str(exc)})
        manifest.update(final_source=after, finished_utc=utc_now(), source_changes=differences(before["files"], after["files"]))
        try:
            # Test fixtures and Hypothesis scratch state are runtime trees.
            # Published outputs/logs/recordings always reject every link.
            manifest["artifacts"] = {p: h for p, h in tree_hashes(
                run, exclude=("pytest-tmp", "hypothesis")).items()
                if p not in ("manifest.json", "manifest.sha256")}
        except (OSError, ValueError, RuntimeError) as exc:
            manifest["artifacts"] = {}
            checks.append({"name": "artifact-binding", "required": True, "status": "failed", "reason": str(exc)})
        log_errors = []
        for check in checks:
            if "log" not in check:
                continue
            try:
                relative = Path(check["log"]).relative_to(run).as_posix()
                if not check.get("log_sha256") or manifest["artifacts"].get(relative) != check["log_sha256"]:
                    log_errors.append(check["name"])
            except ValueError:
                log_errors.append(check["name"])
        if log_errors:
            checks.append({"name": "command-log-binding", "required": True, "status": "failed",
                           "reason": "executed command logs missing or changed before final acceptance: " + ", ".join(log_errors)})
        if not fast:
            for kind in ("battery", "history", "maintenance", "investigation"):
                prefix = f"{kind}-demo/"
                final_demo = {p.removeprefix(prefix): h for p, h in manifest["artifacts"].items() if p.startswith(prefix)}
                if not demo_artifacts.get(kind) or final_demo != demo_artifacts[kind]:
                    checks.append({"name": f"{kind}-demo-binding", "required": True, "status": "failed",
                                   "reason": f"validated {kind} demonstration evidence is missing or changed before final acceptance"})
            browser_raw = {name: digest for name, digest in demo_artifacts.get("history", {}).items()
                           if name.startswith("sessions/") and Path(name).suffix == ".jsonl"}
            if len(browser_raw) != 8 or any(manifest["artifacts"].get(name) != digest for name, digest in browser_raw.items()):
                checks.append({"name": "history-browser-binding", "required": True, "status": "failed",
                               "reason": "browser source recordings differ from the validated history demonstration"})
            maintenance_raw = {name: digest for name, digest in demo_artifacts.get("maintenance", {}).items()
                               if name.startswith("sessions/") and Path(name).suffix == ".jsonl"}
            if len(maintenance_raw) != 8 or any(manifest["artifacts"].get(name) != digest for name, digest in maintenance_raw.items()):
                checks.append({"name": "maintenance-browser-binding", "required": True, "status": "failed",
                               "reason": "browser source recordings differ from the validated maintenance demonstration"})
            investigation_inputs = investigation_browser_inputs(demo_artifacts.get("investigation", {}))
            if len(investigation_inputs) != 6 or any(manifest["artifacts"].get(name) != digest for name, digest in investigation_inputs.items()):
                checks.append({"name": "investigation-browser-binding", "required": True, "status": "failed",
                               "reason": "browser raw/legacy inputs differ from the validated investigation demonstration"})
        manifest["result"] = outcome(manifest["mode"], before, after, checks)
        if not fast and not before["clean"]:
            manifest["result"]["reason"] = "Full automated acceptance requires an initially clean integration revision."
        if not same_source(before, after):
            manifest["result"]["reason"] = "Source or revision changed during QA."
        # Hash every generated output, trace, screenshot and command log. The manifest
        # has a detached hash to avoid a self-referential checksum.
        target = run / "manifest.json"
        reject_symlink_path(target)
        reject_symlink_path(run / "manifest.sha256")
        target.write_text(json.dumps(manifest, indent=2) + "\n")
        (run / "manifest.sha256").write_text(f"{sha256(target)}  manifest.json\n")
    return int(manifest["result"]["status"] != "passed"), run


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fast", action="store_true")
    parser.add_argument("--port", type=int, default=os.environ.get("TOYOTASCAN_E2E_PORT"), help="reserved worker port; otherwise choose an unused local port")
    parser.add_argument("--timeout", type=float, default=1200, help="maximum seconds per command")
    args = parser.parse_args(argv)
    if args.port is not None and not 1 <= args.port <= 65535:
        parser.error("port must be in 1..65535")
    if args.timeout <= 0:
        parser.error("timeout must be positive")
    try:
        with worktree_lock(ROOT):
            code, run = execute(ROOT, fast=args.fast, port=args.port, timeout=args.timeout)
    except (ValueError, RuntimeError, OSError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    print(f"QA {'passed' if code == 0 else 'failed'}; evidence: {run / 'manifest.json'}")
    return code


if __name__ == "__main__":
    raise SystemExit(main())
