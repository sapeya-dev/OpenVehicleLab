"""Read-only cross-folder ticket and claim summary. Peer code is never executed."""
import argparse
from itertools import combinations
import json
from pathlib import Path, PurePosixPath
import re
import sys
import time

from tickets import Repository, TicketError, blockers, clean_label, git, read_tickets, require


def scope(ticket):
    """Use explicit writes, or only a simple list in older Allowed paths sections."""
    declared = ticket.fields.get("writes")
    if declared is None:
        match = re.search(r"^## Allowed paths\s+(.+?)(?=^## |\Z)", ticket.body, re.M | re.S)
        if not match:
            return []
        declared = match[1].strip()
    paths = []
    for entry in declared.split(";"):
        name = entry.strip().removesuffix("/")
        if not re.fullmatch(r"[a-zA-Z0-9_.-]+(?:/[a-zA-Z0-9_.-]+)*", name) or any(
                part in (".", "..") for part in name.split("/")):
            if "writes" in ticket.fields:
                raise TicketError("Invalid writes field")
            return []
        paths.append(name)
    return sorted(set(paths))


def overlap(first, second):
    return sorted({str(a if a.is_relative_to(b) else b)
                   for a in map(PurePosixPath, first) for b in map(PurePosixPath, second)
                   if a.is_relative_to(b) or b.is_relative_to(a)})


def summarize(local, peer, claims, registrations, now, include_closed=False):
    rows, warnings = [], []
    for key in sorted(set(local) | set(peer)):
        a, b = local.get(key), peer.get(key)
        identical = a and b and a.sha256 == b.sha256
        if identical and blockers(a, local) != blockers(b, peer):
            identical = False
            warnings.append(f"{key} has differing dependency blockers across folders")
        elif a and b and not identical:
            warnings.append(f"{key} has differing ticket text or status across folders")
        for source, ticket, tickets in (("shared" if identical else "git", a, local),
                                        ("peer", None if identical else b, peer)):
            if not ticket:
                continue
            external = source == "peer"
            claim = None if external else claims.get(key)
            reg = None if external else registrations.get(key)
            if not include_closed and ticket.status == "closed" and not reg and not (a and b and not identical):
                continue
            label = f"{source}/{key}"
            state = "external" if external else "unclaimed"
            if reg:
                state = "registered"
                if reg["ticket_sha256"] != ticket.sha256:
                    warnings.append(f"{label} changed since registration")
            if claim:
                state = "expired" if now >= claim["expires_at"] else "active"
                if state == "expired":
                    warnings.append(f"{label} expired, preserve work pending explicit recovery")
            if ticket.status == "closed" and reg:
                warnings.append(f"{label} closed with a retained registration")
            paths = scope(ticket)
            if not paths and (ticket.status != "closed" or reg):
                warnings.append(f"{label} needs manual scope review, overlap detection is incomplete")
            rows.append(dict(key=label, title=clean_label(ticket.title, "title"), status=ticket.status,
                             assignee=clean_label(ticket.fields.get("assignee") or "unassigned", "owner"),
                             dependencies=ticket.deps, blockers=blockers(ticket, tickets), writes=paths, claim=state,
                             owner=reg["owner"] if reg else None, branch=reg["branch"] if reg else None,
                             port=reg["port"] if reg else None))
    for orphan in sorted(set(registrations) - set(local)):
        reg, claim = registrations[orphan], claims.get(orphan)
        state = ("expired" if now >= claim["expires_at"] else "active") if claim else "registered"
        warnings.append(f"git/{orphan} has no authoritative ticket, preserve {state} reservation "
                        f"for {reg['owner']} on {reg['branch']} port {reg['port']}")
    pending = [r for r in rows if r["status"] != "closed" or r["branch"]]
    for left, right in combinations(pending, 2):
        paths = overlap(left["writes"], right["writes"])
        if paths:
            warnings.append(f"{left['key']} and {right['key']} overlap on {', '.join(paths)}")
    return {"tickets": rows, "warnings": warnings}


def snapshot(repo, directory, include_closed=False):
    peer = {}
    if directory is not None:
        path = Path(directory)
        require(path.is_absolute() and path.resolve() == path and path != repo.authority, "Invalid peer directory")
        peer = read_tickets(path)
    with repo.locked() as state:
        report = summarize(read_tickets(repo.authority), peer, state["claims"], state["registrations"], time.time(), include_closed)
    report.update(authority=str(repo.authority), peer=directory, acquisition="external owner only, dashboard viewer only")
    return report


def describe(report):
    print("Git claim authority", report["authority"])
    print("Peer tickets", report["peer"] or "not configured")
    print("Acquisition policy", report["acquisition"])
    print("Advisory snapshot. Unclaimed or expired work is never permission to take over.")
    for item in report["tickets"]:
        owner = item["owner"] or item["assignee"]
        job = f" {item['branch']} port {item['port']}" if item["branch"] else ""
        print(f"\n{item['key']} [{item['status']}, {item['claim']}] {owner}{job}")
        print(" ", item["title"])
        if item["dependencies"]:
            print("  Dependencies", ", ".join(item["dependencies"]))
        if item["blockers"]:
            print("  Blocked by", ", ".join(item["blockers"]))
        print("  Paths", ", ".join(item["writes"]) or "require manual review of Allowed paths")
    for message in report["warnings"]:
        print("REVIEW", message)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--peer", help="absolute path to a second project's ticket source")
    parser.add_argument("--all", action="store_true", help="also show completed work")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    try:
        repo = Repository(Path.cwd())
        directory = args.peer
        if directory is None:
            config = git(repo.authority, "config", "--local", "--get", "toyotascan.peer", check=False)
            require(config.returncode in (0, 1), "Cannot read peer setting")
            if config.returncode == 0:
                directory = config.stdout.strip()
        report = snapshot(repo, directory, args.all)
    except (OSError, TicketError, UnicodeError, RuntimeError, ValueError):
        print("Team snapshot unavailable. Check both ticket sets, peer path and registry before editing.", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        describe(report)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
