"""Stdlib integration tests: python3 -m unittest tests.test_dev_tickets -v.

Every test creates an independent Git repository and sibling worktrees. No real
project coordination state, environments, sessions or ports are shared.
"""
import importlib.util
from contextlib import redirect_stdout
import io
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock


SCRIPT = Path(__file__).resolve().parents[1] / "tools/dev/tickets.py"
spec = importlib.util.spec_from_file_location("dev_tickets_under_test", SCRIPT)
tickets_module = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = tickets_module
spec.loader.exec_module(tickets_module)


def ticket_text(ticket_id="task-a", owner="alice", deps="[]", status="open", title="Implement task"):
    return (f"---\nid: {ticket_id}\nstatus: {status}\ndeps: {deps}\nlinks: []\n"
            f"created: 2026-11-29T12:00:00+00:00\ntype: task\npriority: 1\nassignee: {owner}\n"
            f"---\n# {title}\n\n## Allowed paths\n\nsrc/example.py\n\n## Acceptance\n\nComplete the task.\n")


class TicketIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="toyotascan-ticket-test-")
        self.addCleanup(self.temporary.cleanup)
        self.parent = Path(self.temporary.name)
        self.root = self.parent / "integration"
        self.root.mkdir()
        self.git("init", "-q", "-b", "integration")
        self.git("config", "user.name", "Ticket Test")
        self.git("config", "user.email", "ticket-test@example.invalid")
        (self.root / ".tickets").mkdir()
        self.write_ticket("task-a", owner="alice")
        self.write_ticket("task-b", owner="bob")
        self.write_ticket("task-c", owner="charlie", deps="[task-a]")
        self.git("add", ".tickets")
        self.git("commit", "-qm", "test ticket fixture")
        self.base = self.git("rev-parse", "HEAD").stdout.strip()
        self.worker = self.parent / "worker-a"
        self.git("worktree", "add", "-q", "-b", "work/a", str(self.worker), "HEAD")

    def git(self, *arguments, root=None, check=True):
        return subprocess.run(["git", "-C", str(root or self.root), *arguments],
                              capture_output=True, text=True, check=check)

    def write_ticket(self, ticket_id, **kwargs):
        (self.root / ".tickets" / f"{ticket_id}.md").write_text(ticket_text(ticket_id, **kwargs))

    def invoke(self, *arguments, repo=None, success=True):
        result = subprocess.run([sys.executable, str(SCRIPT), "--repo", str(repo or self.root), *arguments],
                                capture_output=True, text=True, timeout=30)
        if success:
            self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        else:
            self.assertNotEqual(result.returncode, 0, result.stdout)
            self.assertNotIn("Traceback", result.stderr)
        return result

    def result(self, *arguments, **kwargs):
        return json.loads(self.invoke(*arguments, **kwargs).stdout)

    def register(self, ticket="task-a", owner="alice", path=None, **kwargs):
        return self.result("worktree", "register", ticket, "--path", str(path or self.worker),
                           "--owner", owner, "--base", self.base, **kwargs)

    def claim(self, **kwargs):
        return self.result("claim", "task-a", "--owner", "alice", repo=self.worker, **kwargs)

    def state(self):
        return json.loads((self.root / ".git/toyotascan-coordination/state.json").read_text())

    def test_validate_and_dependency_discovery(self):
        self.assertEqual(self.result("validate")["tickets"], 3)
        self.assertEqual([item["id"] for item in self.result("ready", "--json")], ["task-a", "task-b"])
        blocked = self.result("blocked", "--json")
        self.assertEqual(blocked[0]["blockers"], ["task-a"])
        self.assertEqual(len(self.result("list", "--json")), 3)

    def test_invalid_frontmatter_references_and_cycle_detection(self):
        original = (self.root / ".tickets/task-a.md").read_text()
        variants = [original.replace("priority: 1", "priority: -1"),
                    original.replace("status: open", "status: done"),
                    original.replace("deps: []", "deps: [missing]"),
                    original.replace("deps: []", "deps: [task-b, task-b]"),
                    original.replace("deps: []", "deps: [../outside]"),
                    original.replace("id: task-a", "id: ../outside"),
                    original.replace("id: task-a", "id: task-a\nid: task-b"),
                    original.replace("+00:00", ""),
                    original.replace("deps: []", "deps:\n  - task-b")]
        for variant in variants:
            with self.subTest(variant=variant):
                (self.root / ".tickets/task-a.md").write_text(variant)
                self.invoke("validate", success=False)
        self.write_ticket("task-a", deps="[task-c]")
        self.assertIn("dependency cycle", self.invoke("validate", success=False).stderr)
        self.write_ticket("task-a")
        for name, parent in (("task-a", "task-b"), ("task-b", "task-a")):
            path = self.root / ".tickets" / f"{name}.md"
            path.write_text(path.read_text().replace("links: []", f"links: []\nparent: {parent}"))
        self.assertIn("parent cycle", self.invoke("validate", success=False).stderr)

    def test_long_dependency_chain_does_not_recurse(self):
        graph = {}
        for index in range(2000):
            name = f"task-{index}"
            graph[name] = tickets_module.Ticket(name, {"deps": [f"task-{index + 1}"] if index < 1999 else []}, "", "", "")
        tickets_module.check_cycles(graph, "dependency")
        graph["task-1999"].fields["deps"] = ["task-0"]
        with self.assertRaises(tickets_module.TicketError):
            tickets_module.check_cycles(graph, "dependency")

    def test_ticket_and_output_path_escape_rejected(self):
        outside = self.parent / "outside.md"
        outside.write_text(ticket_text())
        (self.root / ".tickets/task-a.md").unlink()
        (self.root / ".tickets/task-a.md").symlink_to(outside)
        self.invoke("validate", success=False)
        (self.root / ".tickets/task-a.md").unlink()
        self.write_ticket("task-a")
        self.invoke("claim", "../outside", "--owner", "alice", repo=self.worker, success=False)
        self.invoke("tk", "close", "../outside", success=False)
        self.invoke("board", "--output", "output/../../escape.html", success=False)
        self.assertFalse((self.parent / "escape.html").exists())
        (self.root / "output").symlink_to(self.parent, target_is_directory=True)
        self.invoke("board", success=False)
        self.assertFalse((self.parent / "tickets/index.html").exists())
        self.assertEqual(outside.read_text(), ticket_text())

    def test_board_escapes_text_and_verifies_sources(self):
        self.write_ticket("task-a", owner='<img src=x onerror="bad()">', title="<script>bad()</script> & title")
        output = self.result("board")
        board = Path(output["board"])
        content = board.read_text()
        self.assertNotIn("<script>bad()", content)
        self.assertNotIn("<img src=x", content)
        self.assertIn("&lt;script&gt;bad()&lt;/script&gt;", content)
        self.assertIn("Content-Security-Policy", content)
        self.assertIn("sha256", content)
        self.assertIn("../../.tickets/task-a.md", content)
        self.assertTrue(self.result("board", "--check")["checked"])
        self.write_ticket("task-a", title="Changed title")
        self.invoke("board", "--check", success=False)

    def test_concurrent_subprocess_claims_have_one_winner(self):
        self.register()
        arguments = [sys.executable, str(SCRIPT), "--repo", str(self.worker), "claim", "task-a", "--owner", "alice"]
        barrier = "import os,sys; sys.stdin.buffer.read(1); os.execv(sys.argv[1], sys.argv[1:])"
        processes = [subprocess.Popen([sys.executable, "-c", barrier, *arguments], stdin=subprocess.PIPE,
                                      stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) for _ in range(8)]
        try:
            for process in processes:
                process.stdin.write("x")
                process.stdin.flush()
            results = [process.communicate(timeout=30) for process in processes]
        finally:
            for process in processes:
                if process.poll() is None:
                    process.kill()
                    process.communicate()
        winners = [json.loads(output) for process, (output, _) in zip(processes, results) if process.returncode == 0]
        self.assertEqual(len(winners), 1, results)
        self.assertEqual(sum(process.returncode != 0 for process in processes), 7)
        state = self.state()
        self.assertEqual(state["claims"]["task-a"]["claim_id"], winners[0]["claim_id"])
        self.assertNotIn(winners[0]["token"], json.dumps(state))
        self.assertNotIn("token_sha256", self.invoke("claims").stdout)
        self.assertNotIn(winners[0]["token"], self.invoke("board").stdout)
        # Main and sibling worktrees see the same ownership, independent of local status.
        self.assertEqual(self.result("claims"), self.result("claims", repo=self.worker))

    def test_token_and_worktree_identity_enforced(self):
        self.register()
        claim = self.claim()
        before = self.state()
        for command in ("heartbeat", "release"):
            self.invoke(command, "task-a", "--token", "wrong", repo=self.worker, success=False)
            self.invoke(command, "task-a", "--token", claim["token"], success=False)
        self.assertEqual(before, self.state())
        refreshed = self.result("heartbeat", "task-a", "--token", claim["token"], "--ttl", "7200", repo=self.worker)
        self.assertGreater(refreshed["expires_at"], claim["expires_at"])
        self.result("release", "task-a", "--token", claim["token"], repo=self.worker)
        self.assertEqual(self.result("claims"), {})
        self.assertEqual(self.state()["history"][-1]["event"], "release")
        self.assertIn("task-a", self.state()["registrations"])

    def test_random_bytes_that_encoded_as_an_option_roundtrip_through_token_cli(self):
        self.register()
        output = io.StringIO()
        # URL-safe base64 of these bytes starts with '-', which argparse treated
        # as an option instead of the issued token in an actual full QA run.
        with mock.patch.object(tickets_module.secrets, "token_bytes", return_value=b"\xfb" * 32), redirect_stdout(output):
            self.assertEqual(tickets_module.main(["--repo", str(self.worker), "claim", "task-a", "--owner", "alice"]), 0)
        issued = json.loads(output.getvalue())
        self.result("heartbeat", "task-a", "--token", issued["token"], repo=self.worker)
        self.result("release", "task-a", "--token", issued["token"], repo=self.worker)
        self.assertEqual(self.result("claims"), {})

    def test_expiration_never_steals_and_recovery_preserves_dirty_work(self):
        self.register()
        claim = self.result("claim", "task-a", "--owner", "alice", "--ttl", "1", repo=self.worker)
        unfinished = self.worker / "unfinished.txt"
        unfinished.write_text("keep my work\n")
        head = self.git("rev-parse", "HEAD", root=self.worker).stdout
        time.sleep(1.05)
        self.assertTrue(self.result("claims")["task-a"]["expired"])
        self.invoke("claim", "task-a", "--owner", "alice", repo=self.worker, success=False)
        self.invoke("heartbeat", "task-a", "--token", claim["token"], repo=self.worker, success=False)
        self.invoke("recover", "task-a", "--expect-claim", "stale", "--reason", "stopped", success=False)
        self.result("recover", "task-a", "--expect-claim", claim["claim_id"], "--reason", "worker stopped")
        self.assertEqual(unfinished.read_text(), "keep my work\n")
        self.assertEqual(self.git("rev-parse", "HEAD", root=self.worker).stdout, head)
        self.assertEqual(self.git("branch", "--show-current", root=self.worker).stdout.strip(), "work/a")
        newer = self.claim()
        self.invoke("recover", "task-a", "--expect-claim", claim["claim_id"], "--reason", "old observation", "--abandoned", success=False)
        self.assertEqual(self.state()["claims"]["task-a"]["claim_id"], newer["claim_id"])

    def test_exact_expiration_boundary_requires_recovery(self):
        self.register()
        claim = self.claim()
        worker = tickets_module.Repository(self.worker)
        authority = tickets_module.Repository(self.root)
        args = tickets_module.argparse.Namespace(ticket="task-a", token=claim["token"], ttl=3600,
                                                expect_claim=claim["claim_id"], reason="lease boundary", abandoned=False)
        with mock.patch.object(tickets_module.time, "time", return_value=claim["expires_at"]):
            self.assertTrue(tickets_module.public_claim(claim)["expired"])
            with self.assertRaisesRegex(tickets_module.TicketError, "expired"):
                tickets_module.heartbeat(worker, args)
            tickets_module.recover(authority, args)
        self.assertEqual(self.result("claims"), {})

    def test_expired_token_owner_may_release_but_assignment_still_controls_reclaim(self):
        self.register()
        claim = self.claim()
        args = tickets_module.argparse.Namespace(ticket="task-a", token=claim["token"])
        with mock.patch.object(tickets_module.time, "time", return_value=claim["expires_at"]):
            tickets_module.release(tickets_module.Repository(self.worker), args)
        self.assertTrue(self.result("history")[-1]["record"]["expired"])
        newer = self.claim()
        self.assertNotEqual(newer["claim_id"], claim["claim_id"])
        self.write_ticket("task-a", owner="bob")
        self.result("release", "task-a", "--token", newer["token"], repo=self.worker)
        self.invoke("claim", "task-a", "--owner", "alice", repo=self.worker, success=False)

    def test_process_exit_releases_lock_without_partial_state(self):
        self.register()
        before = self.state()
        child = ("import importlib.util,sys; "
                 "s=importlib.util.spec_from_file_location('ticket_child',sys.argv[1]); "
                 "m=importlib.util.module_from_spec(s);sys.modules[s.name]=m;s.loader.exec_module(m); "
                 "r=m.Repository(sys.argv[2]); "
                 "lock=r.locked();state=lock.__enter__();state['claims']['unfinished']={}; "
                 "print('locked',flush=True);sys.stdin.read()")
        process = subprocess.Popen([sys.executable, "-c", child, str(SCRIPT), str(self.root)],
                                   stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        try:
            self.assertEqual(process.stdout.readline().strip(), "locked")
            process.kill()
            process.communicate(timeout=10)
        finally:
            if process.poll() is None:
                process.kill()
                process.communicate()
        self.assertEqual(before, self.state())
        self.assertEqual(self.claim()["ticket"], "task-a")

    def test_sibling_claims_preserve_both_records(self):
        self.register()
        other = self.parent / "worker-b"
        self.git("worktree", "add", "-q", "-b", "work/b", str(other), "HEAD")
        self.register("task-b", "bob", other)
        processes = [subprocess.Popen([sys.executable, str(SCRIPT), "--repo", str(path), "claim", ticket_id, "--owner", owner],
                                      stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                     for path, ticket_id, owner in ((self.worker, "task-a", "alice"), (other, "task-b", "bob"))]
        try:
            for process in processes:
                output, error = process.communicate(timeout=30)
                self.assertEqual(process.returncode, 0, output + error)
        finally:
            for process in processes:
                if process.poll() is None:
                    process.kill()
                    process.communicate()
        self.assertEqual(set(self.result("claims")), {"task-a", "task-b"})

    def test_live_abandonment_requires_authority_and_explicit_flag(self):
        self.register()
        claim = self.claim()
        arguments = ("recover", "task-a", "--expect-claim", claim["claim_id"], "--reason", "worker handoff")
        self.invoke(*arguments, success=False)
        self.invoke(*arguments, "--abandoned", repo=self.worker, success=False)
        self.result(*arguments, "--abandoned")
        history = self.result("history")
        self.assertTrue(history[-1]["declared_abandoned"])
        self.assertEqual(history[-1]["reason"], "worker handoff")

    def test_registration_owner_and_authoritative_snapshot(self):
        self.invoke("claim", "task-a", "--owner", "alice", repo=self.worker, success=False)
        self.invoke("worktree", "register", "task-a", "--path", str(self.worker), "--owner", "mallory", "--base", self.base, success=False)
        self.register()
        self.invoke("claim", "task-a", "--owner", "mallory", repo=self.worker, success=False)
        self.invoke("claim", "task-a", "--owner", "alice", success=False)
        (self.worker / ".tickets/task-a.md").write_text(ticket_text(status="closed", owner="mallory"))
        claim = self.claim()  # stale local metadata cannot redefine authority
        self.result("release", "task-a", "--token", claim["token"], repo=self.worker)
        self.write_ticket("task-a", owner="alice", title="Changed scope")
        self.assertIn("changed since registration", self.invoke("claim", "task-a", "--owner", "alice", repo=self.worker, success=False).stderr)

    def test_authoritative_dependency_controls_claims(self):
        self.register("task-c", "charlie")
        self.invoke("claim", "task-c", "--owner", "charlie", repo=self.worker, success=False)
        self.write_ticket("task-a", status="closed")
        claim = self.result("claim", "task-c", "--owner", "charlie", repo=self.worker)
        self.assertEqual(claim["ticket"], "task-c")

    def test_branch_change_and_detached_head_rejected(self):
        self.register()
        self.git("switch", "-q", "-c", "wrong/branch", root=self.worker)
        self.invoke("claim", "task-a", "--owner", "alice", repo=self.worker, success=False)
        self.git("switch", "-q", "work/a", root=self.worker)
        self.git("switch", "--detach", "-q", root=self.worker)
        self.invoke("claim", "task-a", "--owner", "alice", repo=self.worker, success=False)

    def test_heartbeat_branch_switch_and_post_registration_symlink_rejected(self):
        self.register()
        claim = self.claim()
        self.git("switch", "-q", "-c", "wrong/branch", root=self.worker)
        self.invoke("heartbeat", "task-a", "--token", claim["token"], repo=self.worker, success=False)
        self.invoke("release", "task-a", "--token", claim["token"], repo=self.worker, success=False)
        self.git("switch", "-q", "work/a", root=self.worker)
        (self.worker / ".venv").symlink_to(self.parent, target_is_directory=True)
        self.invoke("heartbeat", "task-a", "--token", claim["token"], repo=self.worker, success=False)
        self.result("release", "task-a", "--token", claim["token"], repo=self.worker)
        self.invoke("claim", "task-a", "--owner", "alice", repo=self.worker, success=False)

    def test_worktree_create_safety_and_isolated_registration(self):
        existing = self.parent / "existing"
        existing.mkdir()
        marker = existing / "keep"
        marker.write_text("preserved")
        common = ("worktree", "create", "task-a", "--owner", "alice", "--base", self.base)
        self.invoke(*common, "--path", str(existing), "--branch", "new/branch", success=False)
        self.assertEqual(marker.read_text(), "preserved")
        self.invoke(*common, "--path", str(self.parent / "new-worker"), "--branch", "work/a", success=False)
        self.invoke(*common, "--path", str(self.root / "nested"), "--branch", "new/branch", success=False)
        self.assertFalse((self.root / "nested").exists())
        path = self.parent / "new-worker"
        registration = self.result(*common, "--path", str(path), "--branch", "new/branch")
        self.assertEqual(registration["branch"], "refs/heads/new/branch")
        self.assertEqual(registration["base"], self.base)
        for value in registration["paths"].values():
            self.assertTrue(Path(value).is_relative_to(path))
            self.assertFalse(Path(value).exists())
        self.assertEqual(self.git("branch", "--show-current").stdout.strip(), "integration")
        self.assertEqual(self.git("branch", "--show-current", root=self.worker).stdout.strip(), "work/a")

    def test_nested_git_worktree_roots_rejected_in_both_directions(self):
        nested = self.worker / "output/qa/nested"
        self.git("worktree", "add", "-q", "-b", "work/nested", str(nested), "HEAD")
        for ticket_id, owner, path in (("task-a", "alice", self.worker), ("task-b", "bob", nested)):
            result = self.invoke("worktree", "register", ticket_id, "--path", str(path), "--owner", owner,
                                 "--base", self.base, success=False)
            self.assertIn("overlaps an existing Git worktree", result.stderr)
        self.assertEqual(self.git("branch", "--show-current", root=nested).stdout.strip(), "work/nested")

    def test_root_nested_in_authority_rejected_and_later_nesting_blocks_claim(self):
        nested = self.root / "output/qa/nested"
        self.git("worktree", "add", "-q", "-b", "work/nested-main", str(nested), "HEAD")
        result = self.invoke("worktree", "register", "task-a", "--path", str(nested), "--owner", "alice",
                             "--base", self.base, success=False)
        self.assertIn("overlaps the integration worktree", result.stderr)
        self.register()
        child = self.worker / "sessions/nested"
        self.git("worktree", "add", "-q", "-b", "work/nested-worker", str(child), "HEAD")
        self.assertIn("overlaps", self.invoke("claim", "task-a", "--owner", "alice", repo=self.worker, success=False).stderr)

    def test_stale_registered_root_still_reserves_its_parent_and_children(self):
        original = self.parent / "box/worker"
        moved = self.parent / "moved-worker"
        self.git("worktree", "add", "-q", "-b", "work/moved", str(original), "HEAD")
        self.register(path=original)
        self.git("worktree", "move", str(original), str(moved))
        outer = self.parent / "box"
        self.git("worktree", "add", "-q", "-b", "work/outer", str(outer), "HEAD")
        result = self.invoke("worktree", "register", "task-b", "--path", str(outer), "--owner", "bob",
                             "--base", self.base, success=False)
        self.assertIn("overlaps registered task task-a", result.stderr)
        self.assertEqual(self.result("worktree", "list")["task-a"]["worktree"], str(original))

    def test_port_and_worktree_reservations_need_explicit_unregister(self):
        registration = self.register()
        other = self.parent / "worker-b"
        self.git("worktree", "add", "-q", "-b", "work/b", str(other), "HEAD")
        arguments = ("worktree", "register", "task-b", "--owner", "bob", "--base", self.base)
        self.invoke(*arguments, "--path", str(self.worker), success=False)
        self.invoke(*arguments, "--path", str(other), "--port", str(registration["port"]), success=False)
        second = self.result(*arguments, "--path", str(other))
        self.assertNotEqual(second["port"], registration["port"])
        claim = self.claim()
        unregister = ("worktree", "unregister", "task-a", "--expect-worktree", str(self.worker), "--reason", "done")
        self.invoke(*unregister, success=False)
        self.result("release", "task-a", "--token", claim["token"], repo=self.worker)
        self.invoke(*unregister, repo=self.worker, success=False)
        self.result(*unregister)
        self.assertTrue(self.worker.is_dir())
        self.assertEqual(self.git("rev-parse", "refs/heads/work/a").stdout.strip(), self.base)

    def test_symlinked_environment_and_busy_port_rejected(self):
        shared = self.parent / "shared-venv"
        shared.mkdir()
        (self.worker / ".venv").symlink_to(shared, target_is_directory=True)
        self.invoke("worktree", "register", "task-a", "--path", str(self.worker), "--owner", "alice", "--base", self.base, success=False)
        (self.worker / ".venv").unlink()
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            self.invoke("worktree", "register", "task-a", "--path", str(self.worker), "--owner", "alice", "--base", self.base,
                        "--port", str(listener.getsockname()[1]), success=False)

    def test_tk_writes_validated_sources_and_rejects_invalid_graph(self):
        self.invoke("tk", "show", "task-a")
        self.invoke("tk", "show", "ask-a", success=False)
        self.invoke("tk", "close", "task-a", repo=self.worker, success=False)
        self.invoke("tk", "close", "task-a")
        self.assertEqual(tickets_module.read_tickets(self.root)["task-a"].status, "closed")
        before = (self.root / ".tickets/task-a.md").read_bytes()
        self.invoke("tk", "dep", "task-a", "task-c", success=False)
        self.assertEqual((self.root / ".tickets/task-a.md").read_bytes(), before)
        created = self.invoke("tk", "create", "A new task", "--assignee", "alice").stdout.strip()
        self.assertIn(created, tickets_module.read_tickets(self.root))
        self.invoke("tk", "create", "Bad metadata", "--assignee", "alice\nstatus: closed", success=False)
        self.invoke("tk", "migrate-beads", success=False)

    def test_vendor_replacement_after_verification_cannot_replace_executed_bytes(self):
        vendor = self.parent / "snapshot/tools/vendor/ticket"
        vendor.mkdir(parents=True)
        for name in tickets_module.VENDOR_HASHES:
            (vendor / name).write_bytes((tickets_module.VENDOR / name).read_bytes())
        verify = tickets_module.verify_vendor
        execute = tickets_module.subprocess.run
        executed = []

        def verify_then_replace():
            verified = verify()
            replacement = vendor / "replacement"
            replacement.write_text("echo UNREVIEWED-SCRIPT\n")
            replacement.replace(vendor / "ticket")
            return verified

        def check_descriptor(command, *args, **kwargs):
            if command[0] == "bash":
                descriptor, = kwargs["pass_fds"]
                self.assertEqual(command[1], f"/dev/fd/{descriptor}")
                with self.assertRaises(OSError):
                    os.write(descriptor, b"replace script")
                self.assertEqual(os.fstat(descriptor).st_nlink, 0)
                self.assertEqual(tickets_module.digest(os.pread(descriptor, 100000, 0)), tickets_module.VENDOR_HASHES["ticket"])
                executed.append(True)
            return execute(command, *args, **kwargs)

        output = io.StringIO()
        with mock.patch.object(tickets_module, "VENDOR", vendor), \
                mock.patch.object(tickets_module, "verify_vendor", side_effect=verify_then_replace), \
                mock.patch.object(tickets_module.subprocess, "run", side_effect=check_descriptor), redirect_stdout(output):
            tickets_module.run_tk(tickets_module.Repository(self.root), tickets_module.argparse.Namespace(arguments=["show", "task-a"]))
        self.assertEqual(executed, [True])
        self.assertIn("id: task-a", output.getvalue())
        self.assertNotIn("UNREVIEWED-SCRIPT", output.getvalue())

    def test_mid_update_manual_edit_is_preserved_with_attempted_output(self):
        write = tickets_module.atomic_write
        edited = self.root / ".tickets/task-b.md"
        original = edited.read_text()

        def write_then_edit(path, *args, **kwargs):
            write(path, *args, **kwargs)
            if path == self.root / ".tickets/task-a.md":
                edited.write_text(original + "\nManual edit during multi-file update.\n")

        with mock.patch.object(tickets_module, "atomic_write", side_effect=write_then_edit):
            with self.assertRaisesRegex(tickets_module.TicketError, "Attempted output preserved"):
                tickets_module.run_tk(tickets_module.Repository(self.root),
                                      tickets_module.argparse.Namespace(arguments=["link", "task-a", "task-b"]))
        self.assertIn("Manual edit during multi-file update", edited.read_text())
        self.assertIn("links: []", edited.read_text())
        artifacts = list((self.root / ".git/toyotascan-coordination/conflicts").iterdir())
        self.assertEqual(len(artifacts), 1)
        artifact = artifacts[0]
        self.assertEqual((artifact / "original/task-b.md").read_text(), original)
        self.assertIn("links: [task-a]", (artifact / "attempted/task-b.md").read_text())
        manifest = json.loads((artifact / "manifest.json").read_text())
        self.assertEqual(manifest["applied_before_failure"], ["task-a.md"])
        self.assertIn("task-b.md", manifest["reason"])

    def test_corrupt_or_symlinked_coordination_state_fails_closed(self):
        self.register()
        state = self.root / ".git/toyotascan-coordination/state.json"
        state.write_text('{"schema":1,"claims":{}}')
        self.invoke("claims", success=False)
        self.assertEqual(state.read_text(), '{"schema":1,"claims":{}}')
        state.unlink()
        outside = self.parent / "state.json"
        outside.write_text("preserve")
        state.symlink_to(outside)
        self.invoke("claims", success=False)
        self.assertEqual(outside.read_text(), "preserve")


if __name__ == "__main__":
    unittest.main()
