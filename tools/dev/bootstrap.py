#!/usr/bin/env python3
"""Install the locked tools/dependencies in this worktree, or diagnose them.

Usage: python3 tools/dev/bootstrap.py [--doctor] [--skip-browser]
Python, Node and npm must match the checked-in pins; no global installs occur.
The only unlocked operation is obtaining the explicitly pinned uv wheel with pip.
Subsequent Python installs use uv.lock, and frontend installs use package-lock.json.
"""

from __future__ import annotations

import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
import fcntl
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

# Direct script execution must also avoid stale adjacent qa_support bytecode.
# dev supplies -X before interpreter startup; this guards local imports when a
# caller runs the script directly with the trusted host interpreter.
if __name__ == "__main__":
    _parent = Path(__file__).resolve().parents[2] / "output/qa"
    if any(p.is_symlink() for p in (_parent, *_parent.parents)):
        raise SystemExit("Python startup cache parent must not be a symlink")
    _parent.mkdir(parents=True, exist_ok=True)
    _startup_cache = tempfile.TemporaryDirectory(prefix=".python-startup-", dir=_parent)
    sys.pycache_prefix = _startup_cache.name

try:
    from .qa_support import dependency_snapshot, reject_symlink_path, source_state
except ImportError:
    from qa_support import dependency_snapshot, reject_symlink_path, source_state

ROOT = Path(__file__).resolve().parents[2]
PINS = {"python": ".python-version", "node": ".node-version", "npm": ".npm-version", "uv": ".uv-version"}
_python_caches = []  # keep private TemporaryDirectories alive through child execution


def pin(root: Path, name: str) -> str:
    return (root / PINS[name]).read_text().strip()


def executable(root: Path, name: str) -> Path:
    return root / ".venv" / ("Scripts" if os.name == "nt" else "bin") / name


def isolated_env(root: Path, *, pycache: Path | None = None) -> dict[str, str]:
    env = os.environ.copy()
    # Ambient selectors such as PYTEST_ADDOPTS=-k can silently omit required
    # checks; UV_PROJECT can redirect installs into another contributor's tree.
    for key in list(env):
        if key in {"VIRTUAL_ENV", "NODE_PATH", "NODE_OPTIONS", "NODE_COMPILE_CACHE", "RUBRIC_SHOTS"} or key.startswith(
            ("PYTHON", "GIT_", "UV_", "PYTEST_", "VITEST_", "COVERAGE_", "npm_config_", "NPM_CONFIG_", "PLAYWRIGHT_", "PW_TEST_", "PWTEST_", "HYPOTHESIS_")
        ):
            env.pop(key)
    if pycache is None:
        parent = root / "output/qa"
        reject_symlink_path(parent)
        parent.mkdir(parents=True, exist_ok=True)
        cache = tempfile.TemporaryDirectory(prefix=".python-child-", dir=parent)
        _python_caches.append(cache)
        pycache = Path(cache.name)
    else:
        reject_symlink_path(pycache)
        pycache.mkdir(mode=0o700)  # must be new, never reuse ignored executable caches
    env.update(
        PYTHONPYCACHEPREFIX=str(pycache), PYTHONNOUSERSITE="1", NODE_DISABLE_COMPILE_CACHE="1",
        PATH=str(executable(root, "python").parent) + os.pathsep + env.get("PATH", ""),
        UV_PROJECT_ENVIRONMENT=str(root / ".venv"),
        UV_CACHE_DIR=str(root / ".venv" / "uv-cache"),
        UV_PYTHON_DOWNLOADS="never",
        PLAYWRIGHT_BROWSERS_PATH=str(root / ".venv" / "playwright"),
        PLAYWRIGHT_TRANSFORM_CACHE_DIR=str(root / ".venv" / "playwright-cache"),
        npm_config_cache=str(root / ".venv" / "npm-cache"),
        PIP_CACHE_DIR=str(root / ".venv" / "pip-cache"),
        RUFF_CACHE_DIR=str(root / ".venv" / "ruff-cache"),
    )
    return env


@contextmanager
def worktree_lock(root: Path):
    """Bootstrap and QA cannot mutate/use one worktree environment concurrently."""
    path = root / ".venv/qa.lock"
    reject_symlink_path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError(f"Bootstrap or QA is already running in {root}") from None
        try:
            yield
        finally:
            fcntl.flock(lock, fcntl.LOCK_UN)


def dependency_hashes(root: Path) -> dict[str, str]:
    files = ["pyproject.toml", "uv.lock", "apps/web/package.json", "apps/web/package-lock.json", *PINS.values()]
    return {p: hashlib.sha256((root / p).read_bytes()).hexdigest() for p in files}


def capture(command: list[str], root: Path, env: dict[str, str]) -> str:
    result = subprocess.run(command, cwd=root, env=env, text=True, capture_output=True, check=True)
    return result.stdout.strip()


def verified_dependencies(root: Path) -> dict:
    """Require the installed bytes/paths captured after this worktree's bootstrap."""
    stamp_path = root / ".venv/toyotascan-bootstrap.json"
    reject_symlink_path(stamp_path)
    try:
        stamp = json.loads(stamp_path.read_text())
    except (OSError, ValueError):
        raise RuntimeError("bootstrap stamp missing or invalid; run bootstrap") from None
    if stamp.get("root") != str(root.resolve()) or stamp.get("dependencies") != dependency_hashes(root):
        raise RuntimeError("bootstrap stamp differs from this worktree/dependency locks; rerun bootstrap")
    actual = dependency_snapshot(root)
    if stamp.get("installed") != actual:
        raise RuntimeError("installed dependency bytes or paths differ from bootstrap; rerun bootstrap")
    return actual


def doctor(root: Path, *, browser: bool = True) -> list[str]:
    """Read-only checks. The QA runner additionally checks uv's full locked environment."""
    errors = []
    env = isolated_env(root)
    try:
        errors.extend(source_state(root)["binding_errors"])
        verified_dependencies(root)
    except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError) as exc:
        errors.append(str(exc))
    if errors:
        return errors  # do not execute a foreign or modified local toolchain
    for name, command in {
        "python": [str(executable(root, "python")), "-c", "import platform; print(platform.python_version())"],
        "node": ["node", "--version"],
        "npm": ["npm", "--version"],
        "uv": [str(executable(root, "uv")), "--version"],
    }.items():
        try:
            actual = capture(command, root, env).removeprefix("v").removeprefix("uv ").split()[0]
            if actual != pin(root, name):
                errors.append(f"{name}: expected {pin(root, name)}, found {actual}")
        except (OSError, subprocess.CalledProcessError) as exc:
            errors.append(f"{name}: unavailable ({exc})")
    try:
        location = capture([str(executable(root, "python")), "-c",
                            "import toyotascan; print(toyotascan.__file__)"], root, env)
        if not Path(location).resolve().is_relative_to(root / "src"):
            errors.append(f"editable Python installation points outside this worktree: {location}")
    except (OSError, subprocess.CalledProcessError) as exc:
        errors.append(f"Python package import failed: {exc}")
    if browser:
        script = ("const {chromium}=require('@playwright/test'); "
                  "if(!require('node:fs').existsSync(chromium.executablePath())) process.exit(1)")
        try:
            capture(["node", "-e", script], root / "apps/web", env)
        except (OSError, subprocess.CalledProcessError):
            errors.append("worktree Chromium missing; run bootstrap without --skip-browser")
    return errors


def install(*, skip_browser: bool) -> int:
    if ".".join(map(str, sys.version_info[:3])) != pin(ROOT, "python"):
        print(f"Use Python {pin(ROOT, 'python')} to bootstrap; current interpreter is {sys.version.split()[0]}", file=sys.stderr)
        return 1
    problems = source_state(ROOT)["binding_errors"]
    if problems:
        raise RuntimeError("; ".join(problems))
    # Inspect nested links before an installer can touch shared/foreign files.
    dependency_snapshot(ROOT, required=False)
    env = isolated_env(ROOT)
    for name in ("node", "npm"):
        try:
            version = capture([name, "--version"], ROOT, env).removeprefix("v")
        except (OSError, subprocess.CalledProcessError) as exc:
            print(f"{name} is required: {exc}", file=sys.stderr)
            return 1
        if version != pin(ROOT, name):
            print(f"Install {name} {pin(ROOT, name)}; found {version}", file=sys.stderr)
            return 1
    if not executable(ROOT, "python").exists():
        subprocess.run([sys.executable, "-m", "venv", str(ROOT / ".venv")], check=True)
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S.%fZ")
    log_path = ROOT / ".venv" / f"bootstrap-{timestamp}.log"
    commands = []
    uv = executable(ROOT, "uv")
    try:
        uv_version = capture([str(uv), "--version"], ROOT, env).removeprefix("uv ").split()[0]
    except (OSError, subprocess.CalledProcessError):
        uv_version = None
    if uv_version != pin(ROOT, "uv"):
        commands.append(([str(executable(ROOT, "python")), "-m", "ensurepip", "--upgrade"], ROOT))
        commands.append(([str(executable(ROOT, "python")), "-m", "pip", "install",
                          "--disable-pip-version-check", f"uv=={pin(ROOT, 'uv')}"], ROOT))
    commands.extend([
        ([str(uv), "sync", "--locked", "--reinstall", "--extra", "dev", "--python", pin(ROOT, "python")], ROOT),
        (["npm", "ci", "--no-audit", "--no-fund"], ROOT / "apps/web"),
    ])
    if not skip_browser:
        commands.append((["node", "node_modules/@playwright/test/cli.js", "install", "chromium"], ROOT / "apps/web"))
    with log_path.open("w") as log:
        for command, cwd in commands:
            print(f"Running: {' '.join(command)}", flush=True)
            log.write(json.dumps({"command": command, "cwd": str(cwd)}) + "\n")
            log.flush()
            result = subprocess.run(command, cwd=cwd, env=env, stdout=log, stderr=subprocess.STDOUT)
            log.write(f"\nexit_code={result.returncode}\n")
            if result.returncode:
                print(f"Bootstrap failed ({result.returncode}); log: {log_path}", file=sys.stderr)
                return result.returncode
    stamp = {"root": str(ROOT), "dependencies": dependency_hashes(ROOT), "log": str(log_path), "created": timestamp,
             "installed": dependency_snapshot(ROOT),
             "binding_scope": "local contents after locked installers; not independent registry authentication"}
    (ROOT / ".venv/toyotascan-bootstrap.json").write_text(json.dumps(stamp, indent=2) + "\n")
    errors = doctor(ROOT, browser=not skip_browser)
    print("\n".join(errors) if errors else f"Environment ready: {ROOT}\nBootstrap log: {log_path}")
    return int(bool(errors))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--doctor", action="store_true", help="check only; never install or refresh a lock")
    parser.add_argument("--skip-browser", action="store_true", help="prepare/check fast QA only")
    args = parser.parse_args(argv)
    if args.doctor:
        errors = doctor(ROOT, browser=not args.skip_browser)
        print("\n".join(errors) if errors else f"Environment ready: {ROOT}")
        return int(bool(errors))
    try:
        with worktree_lock(ROOT):
            return install(skip_browser=args.skip_browser)
    except (ValueError, RuntimeError, OSError, subprocess.CalledProcessError) as exc:
        print(f"Bootstrap failed: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
