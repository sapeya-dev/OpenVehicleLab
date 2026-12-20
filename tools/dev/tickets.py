#!/usr/bin/env python3
r"""Local tk tickets, offline board and POSIX worktree coordination (stdlib only).

Examples (run from the integration/main Git worktree):
  ./dev tickets validate
  ./dev tickets ready                 # discovery is not a claim
  ./dev tickets tk show ts-dev-02     # pinned upstream CLI
  ./dev board                        # output/tickets/index.html
  ./dev worktree register ts-dev-02 --path /path/to/worker --owner ticket-worker \
      --base BASE_REV --port 8121
  ./dev tickets --repo /path/to/worker claim ts-dev-02 --owner ticket-worker
  ./dev tickets --repo /path/to/worker heartbeat ts-dev-02 --token TOKEN
  ./dev tickets --repo /path/to/worker release ts-dev-02 --token TOKEN
  ./dev tickets claims
  ./dev recover ts-dev-02 --expect-claim CLAIM_ID --reason 'worker stopped'
  ./dev recover ts-dev-02 --expect-claim CLAIM_ID --abandoned --reason 'handoff'
  ./dev worktree create ID --path /new/sibling --branch dev/new-task \
      --base HEAD --owner NAME --port 8122
  ./dev worktree unregister ID --expect-worktree /path/to/worker --reason 'merged'

The main Git worktree is the integration authority. Only it registers workers,
recovers claims and changes tickets through tk. Registration snapshots its ticket
and assignee. Claims recheck that snapshot, current authoritative dependencies,
the registered worktree, branch and base ancestry. Separate checkouts' ticket
status is never a lock. Local read/discovery commands and the board use the
selected checkout's .tickets; claims always use the authority's .tickets.

Shared state is git-common-dir/toyotascan-coordination/state.json, protected by
flock and atomic replacement on a local filesystem. It contains token hashes,
never the returned bearer tokens. Save the token returned by claim. Expiration
does not release ownership; expired heartbeats fail. The token holder may
explicitly release an expired claim. A later claim still requires the current
authoritative assignment and registered scope. Authority recovery is explicit,
requires the observed claim ID, and archives the record. --abandoned is the
authority's explicit declaration that a still-live lease is abandoned. Release,
recovery and unregister never switch, reset, remove or edit worktrees/branches.
Ports stay reserved until unregister; a short bind check is not a running server.

Worktree helpers create no environment or dependency install. Registrations list
isolated .venv, apps/web/node_modules, sessions and output/qa paths for bootstrap.
They reject symlinked mutable paths, nested roots and reused branches/ports. Creation
requires a new sibling path and new branch; partial failures preserve both.

The tk adapter exposes reviewed built-ins only, fixes TICKETS_DIR, disables pager
execution, executes verified bytes through an unlinked read-only descriptor, and
uses a temporary ticket copy to validate mutations before replacing source files.
Adapter writes serialize under the shared lock. Hand editing remains supported,
but do not edit tickets while a tk mutation runs: per-file checks detect many
conflicts and preserve attempted output in git-common-dir/toyotascan-coordination/
conflicts, but they are not atomic compare-and-swap with an external editor.
Inspect the final Git diff and run validate before integration. This is local coordination, not a security
boundary against a user who can edit the Git directory directly.
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
import fcntl
import hashlib
import hmac
import html
import json
import math
import os
from pathlib import Path
import re
import secrets
import socket
import subprocess
import sys
import tempfile
import time
from urllib.parse import quote
import uuid

ID_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,79}\Z")
VENDOR = Path(__file__).resolve().parents[1] / "vendor" / "ticket"
VENDOR_HASHES = {
    "ticket": "408f2c113ecc3bc071507593a78386f1b4cc743be6491c9e9f2627efd4d9902b",
    "LICENSE": "06dcddbb6908a0c6dd4a9e8ec822eea41d5a460a53089fecccc8a68049e99241",
}
MAX_TTL = 7 * 24 * 3600


class TicketError(Exception):
    """A user-facing validation or coordination failure."""


def require(condition, message):
    if not condition:
        raise TicketError(message)


def valid_id(value):
    require(bool(ID_RE.fullmatch(value)), f"Invalid ticket ID: {value!r}")
    return value


def digest(data):
    return hashlib.sha256(data).hexdigest()


def clean_label(value, name):
    require(bool(value.strip()) and len(value) <= 500 and not any(ord(c) < 32 for c in value),
            f"{name} must be nonempty, single-line text (at most 500 characters)")
    return value


def git(root, *args, check=True):
    result = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True)
    if check and result.returncode:
        raise TicketError(result.stderr.strip() or f"git {' '.join(args)} failed")
    return result


def no_symlink(path, anchor):
    """Reject lexical escapes and every symlink below a trusted canonical anchor."""
    path, anchor = Path(path), Path(anchor)
    require(path.is_absolute() and anchor.is_absolute(), "Expected absolute paths")
    require(".." not in path.parts, f"Path escapes are not allowed: {path}")
    try:
        parts = path.relative_to(anchor).parts
    except ValueError as exc:
        raise TicketError(f"Path must be inside {anchor}: {path}") from exc
    current = anchor
    for part in parts:
        current /= part
        require(not current.is_symlink(), f"Symlink is not allowed: {current}")
    return path


@dataclass(frozen=True)
class Ticket:
    id: str
    fields: dict
    title: str
    body: str
    sha256: str

    @property
    def status(self):
        return self.fields["status"]

    @property
    def deps(self):
        return self.fields["deps"]


def parse_ticket(path):
    raw = path.read_bytes()
    require(len(raw) <= 1024 * 1024, f"Ticket is too large: {path.name}")
    lines = raw.decode("utf-8").splitlines()
    require(lines and lines[0] == "---", f"{path.name}: missing frontmatter")
    try:
        end = lines.index("---", 1)
    except ValueError as exc:
        raise TicketError(f"{path.name}: unclosed frontmatter") from exc
    fields = {}
    for line in lines[1:end]:
        if not line.strip() or line.startswith("#"):
            continue
        match = re.fullmatch(r"([a-z][a-z0-9_-]*):[ ]*(.*)", line)
        require(match is not None, f"{path.name}: expected flat tk frontmatter: {line!r}")
        key, value = match.groups()
        require(key not in fields, f"{path.name}: duplicate field {key}")
        fields[key] = value.strip()
    for key in ("id", "status", "deps", "links", "created", "type", "priority"):
        require(key in fields, f"{path.name}: missing {key}")
    ticket_id = valid_id(fields["id"])
    require(path.name == f"{ticket_id}.md", f"{path.name}: ID must match filename")
    require(fields["status"] in ("open", "in_progress", "closed"), f"{ticket_id}: invalid status")
    require(fields["type"] in ("bug", "feature", "task", "epic", "chore"), f"{ticket_id}: invalid type")
    require(fields["priority"] in tuple("01234"), f"{ticket_id}: priority must be 0..4")
    fields["priority"] = int(fields["priority"])
    try:
        created = datetime.fromisoformat(fields["created"].replace("Z", "+00:00"))
        require(created.tzinfo is not None, f"{ticket_id}: created must include timezone")
    except ValueError as exc:
        raise TicketError(f"{ticket_id}: invalid created timestamp") from exc
    for key in ("deps", "links"):
        value = fields[key]
        require(value.startswith("[") and value.endswith("]"), f"{ticket_id}: {key} must be an inline list")
        values = [item.strip() for item in value[1:-1].split(",")] if value[1:-1].strip() else []
        for item in values:
            valid_id(item)
        require(len(values) == len(set(values)), f"{ticket_id}: duplicate {key}")
        require(ticket_id not in values, f"{ticket_id}: self-reference in {key}")
        fields[key] = values
    if fields.get("parent"):
        valid_id(fields["parent"])
    body = "\n".join(lines[end + 1:])
    title = next((line[2:].strip() for line in lines[end + 1:] if line.startswith("# ")), "")
    require(bool(title), f"{ticket_id}: missing Markdown title")
    return Ticket(ticket_id, fields, title, body, digest(raw))


def check_cycles(tickets, field):
    # Iterative DFS: long, valid chains must not hit Python's recursion limit.
    complete = set()
    for start in tickets:
        if start in complete:
            continue
        route, positions, stack = [], {}, [(start, False)]
        while stack:
            node, leaving = stack.pop()
            if leaving:
                complete.add(node)
                positions.pop(node)
                route.pop()
            elif node in positions:
                raise TicketError(f"{field} cycle: {' -> '.join(route[positions[node]:] + [node])}")
            elif node not in complete:
                positions[node] = len(route)
                route.append(node)
                stack.append((node, True))
                targets = tickets[node].deps if field == "dependency" else ([tickets[node].fields["parent"]] if tickets[node].fields.get("parent") else [])
                stack.extend((target, False) for target in reversed(targets))


def read_tickets(root, directory=None):
    directory = directory or no_symlink(root / ".tickets", root)
    require(directory.is_dir(), f"No .tickets directory: {directory}")
    tickets = {}
    for path in sorted(directory.glob("*.md")):
        no_symlink(path, directory)
        require(path.is_file(), f"Ticket must be a regular file: {path}")
        ticket = parse_ticket(path)
        require(ticket.id not in tickets, f"Duplicate ticket: {ticket.id}")
        tickets[ticket.id] = ticket
    for ticket in tickets.values():
        references = ticket.deps + ticket.fields["links"]
        if ticket.fields.get("parent"):
            references += [ticket.fields["parent"]]
        for target in references:
            require(target in tickets, f"{ticket.id}: missing referenced ticket {target}")
    check_cycles(tickets, "dependency")
    check_cycles(tickets, "parent")
    return tickets


def blockers(ticket, tickets):
    return [dep for dep in ticket.deps if tickets[dep].status != "closed"]


def verify_vendor():
    verified = {}
    for name, expected in VENDOR_HASHES.items():
        path = no_symlink(VENDOR / name, VENDOR.parent.parent.parent)
        require(path.is_file(), f"Missing pinned upstream file: {path}")
        data = path.read_bytes()
        require(digest(data) == expected,
                f"Pinned upstream file failed SHA-256 verification: {path}")
        verified[name] = data
    return verified


@contextmanager
def script_descriptor(verified_bytes):
    """Execute the verified snapshot, never reopen the vendor pathname in Bash.

    Close the only writable descriptor, open the private snapshot read-only, and
    unlink it before exposing the descriptor to Bash. A later vendor replacement
    cannot change this inode. Like the shared Git directory, this is not a
    security boundary against a privileged process inspecting another process.
    """
    with tempfile.TemporaryDirectory(prefix="toyotascan-tk-script-") as temporary:
        path = Path(temporary) / "ticket"
        descriptor = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o400)
        with os.fdopen(descriptor, "wb") as output:
            output.write(verified_bytes)
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
        try:
            path.unlink()
            with os.fdopen(os.dup(descriptor), "rb") as snapshot:
                require(digest(snapshot.read()) == VENDOR_HASHES["ticket"], "Staged tk script failed verification")
            os.lseek(descriptor, 0, os.SEEK_SET)
            yield descriptor
        finally:
            os.close(descriptor)


class Repository:
    def __init__(self, path):
        self.root = Path(git(path, "rev-parse", "--show-toplevel").stdout.strip()).resolve()
        self.common = Path(git(self.root, "rev-parse", "--path-format=absolute", "--git-common-dir").stdout.strip()).resolve()
        worktrees = self.worktrees()
        require(worktrees and "bare" not in worktrees[0], "A non-bare main worktree is required")
        self.authority = Path(worktrees[0]["worktree"]).resolve()
        self.authority_branch = worktrees[0].get("branch", "")
        require(bool(self.authority_branch), "The integration worktree must have an attached branch")
        self.state_dir = no_symlink(self.common / "toyotascan-coordination", self.common)

    def worktrees(self):
        records, record = [], {}
        for field in git(self.root, "worktree", "list", "--porcelain", "-z").stdout.split("\0"):
            if not field:
                if record:
                    records.append(record)
                    record = {}
            else:
                key, _, value = field.partition(" ")
                record[key] = value
        if record:
            records.append(record)
        return records

    def authority_only(self):
        require(self.root == self.authority, "Only the main integration worktree may perform this operation")

    def identity(self, path):
        path = Path(path).resolve()
        matches = [entry for entry in self.worktrees() if Path(entry["worktree"]).resolve() == path]
        require(len(matches) == 1, f"Not a registered Git worktree: {path}")
        entry = matches[0]
        require("prunable" not in entry and path.is_dir(), f"Missing worktree; preserve/recover explicitly: {path}")
        require(bool(entry.get("branch")), f"Detached worktree cannot own a task: {path}")
        require(Path(git(path, "rev-parse", "--path-format=absolute", "--git-common-dir").stdout.strip()).resolve() == self.common,
                "Worktree belongs to a different repository")
        return {"worktree": str(path), "branch": entry["branch"], "head": entry["HEAD"]}

    @contextmanager
    def locked(self):
        self.state_dir.mkdir(mode=0o700, exist_ok=True)
        lock_path = no_symlink(self.state_dir / "lock", self.state_dir)
        descriptor = os.open(lock_path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX)
            state_path = no_symlink(self.state_dir / "state.json", self.state_dir)
            if state_path.exists():
                try:
                    state = json.loads(state_path.read_text())
                except (ValueError, UnicodeError) as exc:
                    raise TicketError("Invalid coordination state; preserve it for explicit repair") from exc
                validate_state(state)
                require(state["authority"] == {"worktree": str(self.authority), "branch": self.authority_branch},
                        "Integration identity changed; preserve state and reconcile explicitly")
            else:
                state = {"schema": 1, "authority": {"worktree": str(self.authority), "branch": self.authority_branch},
                         "claims": {}, "registrations": {}, "history": []}
            before = json.dumps(state, sort_keys=True)
            yield state
            if json.dumps(state, sort_keys=True) != before:
                validate_state(state)
                atomic_write(state_path, json.dumps(state, indent=2, sort_keys=True).encode() + b"\n", 0o600)
        finally:
            fcntl.flock(descriptor, fcntl.LOCK_UN)
            os.close(descriptor)


def validate_state(state):
    require(isinstance(state, dict) and state.get("schema") == 1, "Unsupported coordination state")
    require(isinstance(state.get("authority"), dict) and isinstance(state.get("claims"), dict)
            and isinstance(state.get("registrations"), dict) and isinstance(state.get("history"), list),
            "Invalid coordination state structure; preserve it for explicit repair")
    for ticket_id, registration in state["registrations"].items():
        valid_id(ticket_id)
        require(isinstance(registration, dict) and registration.get("ticket") == ticket_id,
                "Invalid registration record")
        for key in ("registration_id", "owner", "worktree", "branch", "base", "ticket_sha256"):
            require(isinstance(registration.get(key), str) and registration[key], f"Invalid registration {key}")
        require(isinstance(registration.get("port"), int) and 1024 <= registration["port"] <= 65535,
                "Invalid registered port")
        require(isinstance(registration.get("paths"), dict), "Invalid registered paths")
    for ticket_id, claim in state["claims"].items():
        valid_id(ticket_id)
        require(isinstance(claim, dict) and claim.get("ticket") == ticket_id, "Invalid claim record")
        for key in ("claim_id", "token_sha256", "registration_id", "owner", "worktree", "branch", "base"):
            require(isinstance(claim.get(key), str) and claim[key], f"Invalid claim {key}")
        for key in ("created_at", "heartbeat_at", "expires_at"):
            require(isinstance(claim.get(key), (int, float)) and math.isfinite(claim[key]), f"Invalid claim {key}")
        registration = state["registrations"].get(ticket_id)
        require(registration is not None and all(claim[key] == registration[key]
                for key in ("registration_id", "owner", "worktree", "branch", "base")),
                "Claim/registration identity mismatch; preserve state for explicit repair")


def atomic_write(path, data, mode=0o600):
    """Same-directory replace; fsync data and directory before reporting success."""
    descriptor, name = tempfile.mkstemp(prefix=".tickets-", dir=path.parent)
    try:
        with os.fdopen(descriptor, "wb") as output:
            os.fchmod(output.fileno(), mode)
            output.write(data)
            output.flush()
            os.fsync(output.fileno())
        os.replace(name, path)
        directory_fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(directory_fd)
        finally:
            os.close(directory_fd)
    finally:
        if os.path.exists(name):
            os.unlink(name)


def public_claim(claim, now=None):
    now = time.time() if now is None else now
    result = {key: value for key, value in claim.items() if key != "token_sha256"}
    result["expired"] = now >= claim["expires_at"]
    return result


def owned_claim(repo, state, ticket_id, token):
    valid_id(ticket_id)
    claim = state["claims"].get(ticket_id)
    require(claim is not None, f"No claim for {ticket_id}")
    require(hmac.compare_digest(claim["token_sha256"], digest(token.encode())), "Claim token does not match")
    current = repo.identity(repo.root)
    require(all(claim[key] == current[key] for key in ("worktree", "branch")),
            "Claim belongs to a different worktree or branch")
    return claim


def claim_ticket(repo, args):
    ticket_id = valid_id(args.ticket)
    clean_label(args.owner, "owner")
    require(1 <= args.ttl <= MAX_TTL, f"ttl must be 1..{MAX_TTL} seconds")
    with repo.locked() as state:
        existing = state["claims"].get(ticket_id)
        require(existing is None, f"{ticket_id} already has a claim (including expired claims; explicit token-holder release or authority recovery required)")
        registration = state["registrations"].get(ticket_id)
        require(registration is not None, "Integration owner must register this task/worktree before claiming")
        current = repo.identity(repo.root)
        require(registration["owner"] == args.owner, "Owner does not match registered task assignment")
        require(all(registration[key] == current[key] for key in ("worktree", "branch")),
                "Task is registered to a different worktree or branch")
        require_isolated_root(repo, repo.root, state, registered_ticket=ticket_id)
        require(git(repo.root, "merge-base", "--is-ancestor", registration["base"], current["head"], check=False).returncode == 0,
                "Worktree HEAD is no longer descended from the registered base")
        require(isolated_paths(repo.root) == registration["paths"], "Registered mutable paths changed")
        tickets = read_tickets(repo.authority)
        require(ticket_id in tickets, "Task no longer exists in integration tickets")
        ticket = tickets[ticket_id]
        require(ticket.sha256 == registration["ticket_sha256"],
                "Authoritative task changed since registration; integration owner must unregister/register it")
        require(ticket.fields.get("assignee") == args.owner, "Authoritative task assignee does not match owner")
        require(ticket.status != "closed", "Closed tasks cannot be claimed")
        require(not blockers(ticket, tickets), f"Task has unresolved dependencies: {', '.join(blockers(ticket, tickets))}")
        for other in state["claims"].values():
            require(other["worktree"] != current["worktree"] and other["branch"] != current["branch"],
                    "Worktree or branch already owns another task, including an expired claim")
        # Keep all 256 random bits while ensuring a generated value cannot be
        # mistaken for a CLI option when used as the documented --token TOKEN.
        now, token = time.time(), secrets.token_hex(32)
        claim = {key: registration[key] for key in ("ticket", "owner", "registration_id", "worktree", "branch", "base")}
        claim.update(claim_id=uuid.uuid4().hex, token_sha256=digest(token.encode()), head=current["head"],
                     created_at=now, heartbeat_at=now, expires_at=now + args.ttl)
        state["claims"][ticket_id] = claim
    return {**public_claim(claim), "token": token}


def heartbeat(repo, args):
    require(1 <= args.ttl <= MAX_TTL, f"ttl must be 1..{MAX_TTL} seconds")
    with repo.locked() as state:
        claim = owned_claim(repo, state, args.ticket, args.token)
        now = time.time()
        require(now < claim["expires_at"], "Claim expired; release explicitly or request integration-owner recovery")
        current = repo.identity(repo.root)
        require_isolated_root(repo, repo.root, state, registered_ticket=args.ticket)
        require(git(repo.root, "merge-base", "--is-ancestor", claim["base"], current["head"], check=False).returncode == 0,
                "Worktree HEAD is no longer descended from the registered base")
        isolated_paths(repo.root)
        claim.update(heartbeat_at=now, expires_at=now + args.ttl, head=current["head"])
    return public_claim(claim)


def release(repo, args):
    with repo.locked() as state:
        claim = owned_claim(repo, state, args.ticket, args.token)
        state["history"].append({"event": "release", "at": time.time(), "record": public_claim(claim)})
        del state["claims"][args.ticket]
    return {"released": args.ticket, "preserved_worktree": claim["worktree"], "preserved_branch": claim["branch"]}


def recover(repo, args):
    repo.authority_only()
    clean_label(args.reason, "reason")
    valid_id(args.ticket)
    with repo.locked() as state:
        claim = state["claims"].get(args.ticket)
        require(claim is not None, f"No claim for {args.ticket}")
        require(claim["claim_id"] == args.expect_claim, "Claim changed; inspect it before explicit recovery")
        require(time.time() >= claim["expires_at"] or args.abandoned,
                "Claim has not expired; use --abandoned only after explicitly establishing abandonment")
        state["history"].append({"event": "recover", "at": time.time(), "reason": args.reason,
                                 "declared_abandoned": args.abandoned, "record": public_claim(claim)})
        del state["claims"][args.ticket]
    return {"recovered": args.ticket, "preserved_worktree": claim["worktree"], "preserved_branch": claim["branch"]}


def isolated_paths(path):
    paths = {"venv": path / ".venv", "frontend_dependencies": path / "apps/web/node_modules",
             "sessions": path / "sessions", "qa_output": path / "output/qa"}
    for target in paths.values():
        no_symlink(target, path)
        require(not target.exists() or target.is_dir(), f"Mutable path must be a directory: {target}")
    return {key: str(value) for key, value in paths.items()}


def choose_port(requested, registrations):
    reserved = {record["port"] for record in registrations.values()}
    candidates = [requested] if requested is not None else range(8100, 9000)
    for port in candidates:
        require(1024 <= port <= 65535, "port must be 1024..65535")
        if port in reserved:
            if requested is not None:
                raise TicketError(f"Port {port} is already registered")
            continue
        with socket.socket() as probe:
            try:
                probe.bind(("127.0.0.1", port))
            except OSError:
                if requested is not None:
                    raise TicketError(f"Port {port} is currently in use") from None
                continue
        return port
    raise TicketError("No free worktree port in 8100..8999")


def require_isolated_root(repo, path, state, *, create=False, registered_ticket=None):
    """Neither a parent nor a child of any other Git/registered worktree is safe."""
    def overlaps(other):
        return path.is_relative_to(other) or other.is_relative_to(path)

    require(not overlaps(repo.authority), "Worker root overlaps the integration worktree")
    for entry in repo.worktrees():
        other = Path(entry["worktree"]).resolve()
        if not create and other == path:
            continue  # registering/checking this existing Git worktree itself
        require(not overlaps(other), f"Worker root overlaps an existing Git worktree: {other}")
    for ticket_id, record in state["registrations"].items():
        other = Path(record["worktree"]).resolve()
        if ticket_id == registered_ticket and other == path:
            continue
        require(not overlaps(other), f"Worker root overlaps registered task {ticket_id}: {other}")


def registration_inputs(repo, args, state, *, create=False):
    repo.authority_only()
    ticket_id = valid_id(args.ticket)
    clean_label(args.owner, "owner")
    tickets = read_tickets(repo.authority)
    require(ticket_id in tickets, f"Unknown task: {ticket_id}")
    ticket = tickets[ticket_id]
    require(ticket.status != "closed", "Cannot register a closed task")
    require(ticket.fields.get("assignee") == args.owner, "Owner must match authoritative ticket assignee")
    require(ticket_id not in state["registrations"], "Task already registered; explicit unregister is required")
    base = git(repo.root, "rev-parse", "--verify", "--end-of-options", f"{args.base}^{{commit}}").stdout.strip()
    path = Path(os.path.abspath(args.path))
    require(".." not in Path(args.path).parts, "Use a canonical worktree path without '..'")
    no_symlink(path, Path(path.anchor))
    require_isolated_root(repo, path, state, create=create)
    port = choose_port(args.port, state["registrations"])
    return ticket, base, path, port


def register_worktree(repo, args, create=False):
    with repo.locked() as state:
        ticket, base, path, port = registration_inputs(repo, args, state, create=create)
        if create:
            require(path.parent == repo.authority.parent, "New worktree must be a sibling of the integration worktree")
            require(not path.exists(), "New worktree path already exists; it will not be touched")
            git(repo.root, "check-ref-format", "--branch", args.branch)
            require(git(repo.root, "show-ref", "--verify", "--quiet", f"refs/heads/{args.branch}", check=False).returncode == 1,
                    "Branch already exists; choose a new task branch")
            # Never --force, switch, reset, remove, prune, or reuse a branch.
            result = git(repo.root, "worktree", "add", "-b", args.branch, "--", str(path), base, check=False)
            require(result.returncode == 0, f"Creation failed; any partial worktree/branch is preserved: {result.stderr.strip()}")
        identity = repo.identity(path)
        require(git(path, "merge-base", "--is-ancestor", base, identity["head"], check=False).returncode == 0,
                "Requested base is not an ancestor of the worktree HEAD")
        require(all(record["branch"] != identity["branch"] for record in state["registrations"].values()),
                "Branch is already registered for another task")
        registration = {"ticket": ticket.id, "registration_id": uuid.uuid4().hex,
                        "owner": args.owner, "base": base, **identity, "port": port,
                        "paths": isolated_paths(path), "ticket_sha256": ticket.sha256, "registered_at": time.time()}
        state["registrations"][ticket.id] = registration
    return registration


def unregister_worktree(repo, args):
    repo.authority_only()
    valid_id(args.ticket)
    clean_label(args.reason, "reason")
    with repo.locked() as state:
        require(args.ticket not in state["claims"], "Release or explicitly recover the claim before unregistering")
        registration = state["registrations"].get(args.ticket)
        require(registration is not None, "Task is not registered")
        require(registration["worktree"] == str(Path(args.expect_worktree).resolve()), "Registered worktree changed")
        state["history"].append({"event": "unregister", "at": time.time(), "reason": args.reason, "record": registration})
        del state["registrations"][args.ticket]
    return {"unregistered": args.ticket, "preserved_worktree": registration["worktree"], "preserved_branch": registration["branch"]}


def render_board(repo, tickets, claims, destination):
    escape = html.escape
    groups = {"Ready": [], "In progress": [], "Blocked": [], "Closed": []}
    for ticket in sorted(tickets.values(), key=lambda item: (item.fields["priority"], item.id)):
        unresolved = blockers(ticket, tickets)
        group = "Closed" if ticket.status == "closed" else "Blocked" if unresolved else "In progress" if ticket.status == "in_progress" else "Ready"
        link = quote(os.path.relpath(repo.root / ".tickets" / f"{ticket.id}.md", destination.parent), safe="/")
        claim = claims.get(ticket.id)
        ownership = "Unclaimed"
        if claim:
            ownership = f"Claimed by {claim['owner']} ({'expired; recovery required' if claim['expired'] else 'active'})"
        groups[group].append(f'<article><h3><a href="{escape(link, quote=True)}">{escape(ticket.id)}</a> · P{ticket.fields["priority"]}</h3>'
            f'<p class="title">{escape(ticket.title)}</p><p>Assignee: {escape(ticket.fields.get("assignee", "unassigned"))}</p>'
            f'<p>{escape(ownership)}</p><p>Dependencies: {escape(", ".join(ticket.deps) or "none")}</p>'
            f'<p>Unresolved: {escape(", ".join(unresolved) or "none")}</p>'
            f'<details><summary>Ticket text</summary><pre>{escape(ticket.body)}</pre></details></article>')
    columns = "".join(f'<section><h2>{label} ({len(cards)})</h2>{"".join(cards)}</section>' for label, cards in groups.items())
    provenance = {"source": str(repo.root / ".tickets"), "revision": git(repo.root, "rev-parse", "HEAD").stdout.strip(),
                  "sha256": {ticket.id: ticket.sha256 for ticket in tickets.values()}}
    return ('<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">'
            '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; style-src \'unsafe-inline\'; base-uri \'none\'; form-action \'none\'">'
            '<title>ToyotaScan local task board</title><style>body{font:16px system-ui;background:#f4f6f8;color:#17232d;margin:2rem}'
            'main{display:grid;grid-template-columns:repeat(auto-fit,minmax(260px,1fr));gap:1rem}article{background:white;border:1px solid #ccd4dc;border-radius:8px;padding:1rem;margin:1rem 0}'
            'h3{font-size:1rem}a{color:#125a86}.title{font-weight:600}pre{white-space:pre-wrap;overflow-wrap:anywhere;font-size:.85rem}p{overflow-wrap:anywhere}</style>'
            '<h1>ToyotaScan local task board</h1><p>Generated from Markdown tickets. This offline snapshot is not a lock. Refresh with <code>./dev board</code>; inspect live ownership with <code>./dev tickets claims</code>.</p>'
            f'<main>{columns}</main><details><summary>Source revision and SHA-256 hashes</summary><pre>{escape(json.dumps(provenance, indent=2, sort_keys=True))}</pre></details></html>\n').encode()


def board(repo, args):
    destination = Path(args.output)
    if not destination.is_absolute():
        destination = repo.root / destination
    no_symlink(repo.root / "output", repo.root)
    no_symlink(destination, repo.root / "output")
    require(destination.suffix == ".html", "Board output must be an .html file under this checkout's output/")
    tickets = read_tickets(repo.root)
    with repo.locked() as state:
        claims = {key: public_claim(value) for key, value in state["claims"].items()}
    data = render_board(repo, tickets, claims, destination)
    if args.check:
        require(destination.is_file() and destination.read_bytes() == data, "Board differs from current tickets, revision or claims; regenerate it")
    else:
        destination.parent.mkdir(parents=True, exist_ok=True)
        atomic_write(destination, data, 0o644)
    return {"board": str(destination), "sha256": digest(data), "tickets": len(tickets), "checked": args.check}


def tk_arguments(arguments):
    """Constrain upstream IDs/options before any shell code reads a path."""
    require(bool(arguments), "Use: tickets tk help")
    command, *rest = arguments
    single = {"show", "start", "close", "reopen", "add-note"}
    read_only = {"show", "ls", "list", "ready", "blocked", "closed", "help"}
    allowed = single | read_only | {"create", "status", "dep", "undep", "link", "unlink"}
    require(command in allowed, f"Unsupported tk adapter command: {command}; edit Markdown directly when necessary")
    if command in single:
        require(bool(rest), f"{command} requires an exact ticket ID")
        valid_id(rest[0])
        if command != "add-note":
            require(len(rest) == 1, f"{command} requires one exact ID")
    elif command == "status":
        require(len(rest) == 2 and rest[1] in ("open", "in_progress", "closed"), "Use status ID open|in_progress|closed")
        valid_id(rest[0])
    elif command == "dep" and rest and rest[0] in ("tree", "cycle"):
        if rest[0] == "cycle":
            require(rest == ["cycle"], "Use dep cycle")
        else:
            ids = [item for item in rest[1:] if item != "--full"]
            require(len(ids) == 1, "Use dep tree [--full] ID")
            valid_id(ids[0])
        return False
    elif command in ("dep", "undep", "link", "unlink"):
        require(len(rest) >= 2 and (command == "link" or len(rest) == 2), f"{command} requires exact IDs")
        for item in rest:
            valid_id(item)
    elif command == "create":
        # Upstream accepts flat unquoted metadata; prohibit multiline injection.
        options = {"-d", "--description", "--design", "--acceptance", "-p", "--priority", "-t", "--type",
                   "-a", "--assignee", "--external-ref", "--parent", "--tags"}
        index, titles = 0, 0
        while index < len(rest):
            item = rest[index]
            if item.startswith("-"):
                require(item in options and index + 1 < len(rest), f"Invalid create option: {item}")
                value = rest[index + 1]
                if item not in ("-d", "--description", "--design", "--acceptance"):
                    clean_label(value, item)
                if item == "--parent":
                    valid_id(value)
                index += 2
            else:
                clean_label(item, "title")
                titles += 1
                require(titles <= 1, "Quote the ticket title as one argument")
                index += 1
    return command not in read_only


def preserve_ticket_attempt(repo, original, staging, arguments, applied, reason):
    """Keep originals and proposed output for review; never auto-merge a conflict."""
    directory = no_symlink(repo.state_dir / "conflicts", repo.state_dir)
    directory.mkdir(mode=0o700, exist_ok=True)
    artifact = directory / uuid.uuid4().hex
    artifact.mkdir(mode=0o700)
    for label in ("original", "attempted"):
        (artifact / label).mkdir(mode=0o700)
    for name, raw in original.items():
        atomic_write(artifact / "original" / name, raw)
    attempted = {path.name: path.read_bytes() for path in staging.glob("*.md")}
    for name, raw in attempted.items():
        atomic_write(artifact / "attempted" / name, raw)
    metadata = {"arguments": arguments, "reason": reason, "applied_before_failure": applied,
                "original_sha256": {name: digest(raw) for name, raw in original.items()},
                "attempted_sha256": {name: digest(raw) for name, raw in attempted.items()}}
    atomic_write(artifact / "manifest.json", json.dumps(metadata, indent=2, sort_keys=True).encode() + b"\n")
    return artifact


def unchanged_ticket(repo, name, expected):
    destination = no_symlink(repo.root / ".tickets" / name, repo.root)
    if expected is None:
        require(not destination.exists(), f"Generated ticket ID collided with an existing file: {name}")
    else:
        require(destination.is_file() and destination.read_bytes() == expected,
                f"Source ticket changed after staging: {name}")
    return destination


def run_tk(repo, args):
    vendor_bytes = verify_vendor()["ticket"]
    mutating = tk_arguments(args.arguments)
    if mutating:
        repo.authority_only()
    tickets = read_tickets(repo.root)
    command, *rest = args.arguments
    exact_ids = []
    if command in ("show", "start", "close", "reopen", "status", "add-note"):
        exact_ids = rest[:1]
    elif command in ("dep", "undep", "link", "unlink"):
        exact_ids = [value for value in rest[1:] if value != "--full"] if rest[0] == "tree" else [] if rest == ["cycle"] else rest
    elif command == "create" and "--parent" in rest:
        exact_ids = [rest[rest.index("--parent") + 1]]
    for ticket_id in exact_ids:
        require(ticket_id in tickets, f"Exact ticket ID not found: {ticket_id}")
    environment = os.environ.copy()
    environment.update(TICKET_PAGER="", PAGER="", LC_ALL="C")
    environment.pop("BASH_ENV", None)
    environment.pop("ENV", None)
    # Validate mutations in an isolated copy. Failed tk or invalid output never
    # overwrites a source ticket. The shared lock serializes adapter writes.
    with repo.locked(), tempfile.TemporaryDirectory(prefix="toyotascan-tk-") as temporary:
        staging = Path(temporary) / ".tickets"
        staging.mkdir()
        original = {}
        for path in (repo.root / ".tickets").glob("*.md"):
            original[path.name] = path.read_bytes()
            (staging / path.name).write_bytes(original[path.name])
        environment["TICKETS_DIR"] = str(staging)
        with script_descriptor(vendor_bytes) as script_fd:
            result = subprocess.run(["bash", f"/dev/fd/{script_fd}", *args.arguments], cwd=repo.root, env=environment,
                                    text=True, capture_output=True, pass_fds=(script_fd,))
        require(result.returncode == 0, result.stderr.strip() or f"tk failed with exit {result.returncode}")
        read_tickets(repo.root, staging)
        if mutating:
            applied = []
            try:
                for name, raw in original.items():
                    unchanged_ticket(repo, name, raw)
                updates = [(path.name, path.read_bytes()) for path in sorted(staging.glob("*.md"))
                           if original.get(path.name) != path.read_bytes()]
                for name, data in updates:
                    # This narrows the external-editor race; it is not CAS.
                    destination = unchanged_ticket(repo, name, original.get(name))
                    atomic_write(destination, data, 0o644)
                    applied.append(name)
            except (TicketError, OSError) as exc:
                try:
                    artifact = preserve_ticket_attempt(repo, original, staging, args.arguments, applied, str(exc))
                    detail = f"Attempted output preserved for review: {artifact}"
                except (TicketError, OSError) as preservation_error:
                    detail = f"Could not preserve attempted output: {preservation_error}"
                raise TicketError(f"{exc}. Inspect the Git diff before retrying. {detail}") from exc
    sys.stdout.write(result.stdout)
    if result.stderr:
        sys.stderr.write(result.stderr)


def parser():
    result = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    result.add_argument("--repo", default=os.getcwd(), help="selected Git worktree (default: current directory)")
    commands = result.add_subparsers(dest="command")
    for name in ("validate", "list", "ready", "blocked"):
        command = commands.add_parser(name)
        command.add_argument("--json", action="store_true")
    commands.add_parser("claims", help="live shared claim records; no bearer tokens")
    commands.add_parser("history", help="archived release/recovery/registration records")
    tk = commands.add_parser("tk", help="reviewed, pinned tk commands; mutations require the integration worktree")
    tk.add_argument("arguments", nargs=argparse.REMAINDER)
    command = commands.add_parser("board", help="generate/check an offline board from this checkout's tickets")
    command.add_argument("--output", default="output/tickets/index.html")
    command.add_argument("--check", action="store_true")
    command = commands.add_parser("claim", help="claim a registered, ready task; returns a bearer token once")
    command.add_argument("ticket")
    command.add_argument("--owner", required=True)
    command.add_argument("--ttl", type=int, default=3600)
    for name in ("release", "heartbeat"):
        command = commands.add_parser(name)
        command.add_argument("ticket")
        command.add_argument("--token", required=True)
        if name == "heartbeat":
            command.add_argument("--ttl", type=int, default=3600)
    command = commands.add_parser("recover", help="authority-only explicit stale or abandoned claim recovery")
    command.add_argument("ticket")
    command.add_argument("--expect-claim", required=True)
    command.add_argument("--reason", required=True)
    command.add_argument("--abandoned", action="store_true")
    worktree = commands.add_parser("worktree")
    operations = worktree.add_subparsers(dest="operation", required=True)
    operations.add_parser("list")
    for name in ("register", "create"):
        command = operations.add_parser(name)
        command.add_argument("ticket")
        command.add_argument("--path", required=True)
        command.add_argument("--owner", required=True)
        command.add_argument("--base", required=True)
        command.add_argument("--port", type=int)
        if name == "create":
            command.add_argument("--branch", required=True)
    command = operations.add_parser("unregister")
    command.add_argument("ticket")
    command.add_argument("--expect-worktree", required=True)
    command.add_argument("--reason", required=True)
    return result


def main(argv=None):
    args = parser().parse_args(argv)
    try:
        repo = Repository(args.repo)
        command = args.command or "list"
        if command in ("validate", "list", "ready", "blocked"):
            tickets = read_tickets(repo.root)
            if command == "validate":
                verify_vendor()
                output = {"valid": True, "tickets": len(tickets), "vendor_verified": True}
            else:
                output = []
                for ticket in sorted(tickets.values(), key=lambda item: (item.fields["priority"], item.id)):
                    unresolved = blockers(ticket, tickets)
                    if command != "list" and (ticket.status == "closed" or bool(unresolved) != (command == "blocked")):
                        continue
                    output.append({"id": ticket.id, "title": ticket.title, "status": ticket.status,
                                   "priority": ticket.fields["priority"], "blockers": unresolved})
                if not getattr(args, "json", False):
                    for item in output:
                        print(f"{item['id']} [P{item['priority']}][{item['status']}] {item['title']}" +
                              (f" <- {', '.join(item['blockers'])}" if item["blockers"] else ""))
                    return 0
        elif command == "tk":
            run_tk(repo, args)
            return 0
        elif command in ("claims", "history"):
            with repo.locked() as state:
                output = ({key: public_claim(value) for key, value in state["claims"].items()} if command == "claims" else state["history"])
        elif command == "worktree":
            if args.operation == "list":
                with repo.locked() as state:
                    output = state["registrations"]
            elif args.operation == "unregister":
                output = unregister_worktree(repo, args)
            else:
                output = register_worktree(repo, args, args.operation == "create")
        else:
            output = {"board": board, "claim": claim_ticket, "heartbeat": heartbeat, "release": release, "recover": recover}[command](repo, args)
        print(json.dumps(output, indent=2, sort_keys=True))
        return 0
    except (TicketError, OSError, UnicodeError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
