---
id: ts-team-01
status: closed
deps: [ts-dev-02]
links: [ts-obd-02]
created: 2026-12-20T03:22:30+00:00
type: task
priority: 1
assignee: team-worker
writes: dev; tools/dev/team.py; tests/test_dev_team.py; AGENTS.md; CLAUDE.md; docs/26-collaboration-and-qa.md
---
# Give Claude and Codex one local coordination view and claim authority

## Allowed paths

Base 4f64917. Worker owns dev, tools/dev/team.py and tests/test_dev_team.py. Integrator owns this ticket, AGENTS.md, CLAUDE.md and docs/26-collaboration-and-qa.md. Install the same orientation pointers in the original non-Git project at the user's request. Preserve its existing work and tickets.

## Acceptance

A shared status command shows both ticket sets, assignees, dependencies, live and expired claim status, overlapping declared paths and ticket drift. Keep one Git claim authority. Never mirror claims or silently override the original client's hardware work. Both agent entry points must explain coordination, handoff, private tokens, one acquisition owner and viewer-only scope. Users can run from either folder. Check JSON, invalid inputs and overlapping scopes, including stale claims. No hardware access or changes to claim semantics.

## Review and evidence

Independent reviewer engine-review. Integrator runs focused tests and checks the installed command from both folders. Documentation and ticket closure follow tested source. No milestone claim.

## Handoff

Worker 07dc737 integrated a56f5f6. Shared instructions 6b32beb. Released the claim and registration, retained the worktree. Independent review identified blocker differences between otherwise identical tickets, incomplete legacy scopes and orphaned reservations. Fixed all three, added tests and obtained static re-review. Retained existing AR08 registrations and ticket bytes. Their legacy path scopes require manual review, particularly src/toyotascan/evidence/api.py shared by ts-ar08-01 and ts-ar08-02.

Worker output/qa/coord/test2.log records 39 focused tests and 9 subtests. Clean combined revision 6b32beb passed the 100-test Python selection plus 9 subtests, all 95 frontend tests, lint and generated comparisons. See ts-obd-02 for the command log locations and hashes. Installed matching instructions and a read-only team shortcut in the original non-Git project. Compared the two JSON snapshots byte for byte. The Git authority holds the only claim registry. Neither ticket texts nor running agent conversations are synchronized. The next integration owner should check the shared report before assigning a task and keep the external hardware work separate.
