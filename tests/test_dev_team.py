"""Exercise only temporary ticket sets and an independent Git registry."""
import json
from pathlib import Path
import subprocess
import sys

import pytest

from .test_dev_tickets import ticket_text

SCRIPT = Path(__file__).resolve().parents[1] / "tools/dev/team.py"


def write(root, key, writes=None, **fields):
    folder = root / ".tickets"
    folder.mkdir(exist_ok=True, parents=True)
    data = ticket_text(key, **fields)
    if writes is not None:
        data = data.replace("type: task", f"type: task\nwrites: {writes}")
    path = folder / (key + ".md")
    path.write_text(data)
    return path


@pytest.fixture
def projects(tmp_path):
    local, peer = tmp_path / "git", tmp_path / "peer"
    write(local, "task-a", "src/ui; docs/status.md")
    write(peer, "task-b", "src/ui/view.tsx; src/ui-other")
    write(peer, "task-c", deps="[task-b]")
    for args in (["init", "-q", "-b", "integration"], ["add", ".tickets"],
                 ["-c", "user.name=test", "-c", "user.email=test@localhost", "commit", "-qm", "initial"],
                 ["config", "--local", "toyotascan.peer", str(peer)]):
        subprocess.run(["git", *args], cwd=local, check=True)
    return local, peer


def run(root, *args):
    return subprocess.run([sys.executable, str(SCRIPT), *args], cwd=root, text=True, capture_output=True)


def test_peer_overlap_and_blockers(projects):
    local, peer = projects
    (peer / "dev").write_text("raise SystemExit()")
    before = {p: p.read_bytes() for p in peer.rglob("*") if p.is_file()}
    result = json.loads(run(local, "--json").stdout)
    assert result["warnings"] == ["git/task-a and peer/task-b overlap on src/ui/view.tsx"]
    assert result["tickets"][2]["blockers"] == ["task-b"]
    assert result["tickets"][2]["claim"] == "external"
    assert result["tickets"][0]["claim"] == "unclaimed"
    assert result["authority"] == str(local) and result["peer"] == str(peer)
    assert before == {p: p.read_bytes() for p in peer.rglob("*") if p.is_file()}
    assert "dashboard viewer only" in run(local).stdout


def test_drift_closed_and_identical(projects):
    local, peer = projects
    write(peer, "task-a", "src/ui; docs/status.md")
    assert json.loads(run(local, "--json").stdout)["tickets"][0]["key"] == "shared/task-a"
    write(peer, "task-a", status="closed")
    write(local, "done", status="closed")
    result = run(local)
    assert "differing ticket" in result.stdout and "peer/task-a" in result.stdout
    assert "git/done" not in result.stdout and "git/done" in run(local, "--all").stdout


@pytest.mark.parametrize("fault", ["missing", "broken", "link", "scope", "control", "self"])
def test_unreliable_peer_never_reports_success(projects, fault):
    local, peer = projects
    if fault == "broken":
        write(peer, "bad").write_text("private malformed text")
    elif fault == "link":
        (peer / ".tickets/link.md").symlink_to(local / ".tickets/task-a.md")
    elif fault == "scope":
        write(peer, "bad", "../escape")
    elif fault == "control":
        write(peer, "bad", title="\x1b[31mterminal")
    elif fault == "self":
        peer = local
    else:
        peer = local / "absent"
    result = run(local, "--json", "--peer", str(peer))
    assert result.returncode == 2 and not result.stdout and "private" not in result.stderr


def test_only_public_claim_state_at_expiry(projects, monkeypatch):
    monkeypatch.syspath_prepend(str(SCRIPT.parent))
    import team
    local, _ = projects
    tickets = team.read_tickets(local)
    reg = dict(owner="dev", branch="refs/heads/one", port=8100, ticket_sha256="changed")
    claim = dict(expires_at=20, token_sha256="private", worktree="private")
    for now, expected in [(19, "active"), (20, "expired")]:
        result = team.summarize(tickets, {}, {"task-a": claim}, {"task-a": reg}, now)
        assert "private" not in json.dumps(result)
        assert result["tickets"][0]["claim"] == expected
        assert any("changed since registration" in x for x in result["warnings"])
        assert any("explicit recovery" in x for x in result["warnings"]) == (expected == "expired")


def test_shared_dependency_is_evaluated_in_both_projects(projects):
    local, peer = projects
    write(local, "task-b", status="closed")
    write(local, "task-c", deps="[task-b]")
    write(local, "task-d").write_text(ticket_text("task-d").replace("src/example.py", "Code in src/ and tests"))
    result = json.loads(run(local, "--json").stdout)
    by_key = {x["key"]: x for x in result["tickets"]}
    assert by_key["git/task-c"]["blockers"] == []
    assert by_key["git/task-c"]["dependencies"] == by_key["peer/task-c"]["blockers"] == ["task-b"]
    assert any("task-d needs manual scope review" in x for x in result["warnings"])


def test_orphan_reservation_keeps_owner_and_expiry(projects, monkeypatch):
    monkeypatch.syspath_prepend(str(SCRIPT.parent))
    import team
    _, peer = projects
    reg = dict(owner="dev", branch="refs/heads/old", port=8101)
    result = team.summarize({}, team.read_tickets(peer), {"task-b": dict(expires_at=30)}, {"task-b": reg}, 30)
    assert any("expired reservation for dev on refs/heads/old port 8101" in x for x in result["warnings"])
