# ToyotaScan collaborative development

Use repository tickets in `.tickets/` as the task source. Read the ticket, its
dependencies and this file before changing code. The user and integration owner
set project scope; workers do not expand it or close unrelated roadmap items.

## Claude and Codex coordination

Run `./dev team` at startup, before editing and at handoff. The command reads
the Git integration tickets and claims plus configured external tickets.
Use `--all` for completed work and `--json` for automation. Read the ticket in
its owning folder. Check conflicts and manual scopes before choosing paths.
New assignments belong in the Git authority with an explicit `writes` field.
Unclaimed, external or expired work still needs an explicit handoff. Record
progress, revision, tests, blockers and next owner in the authoritative ticket.
See docs/26-collaboration-and-qa.md. Keep claim tokens private.

The external acquisition operator owns the WiCAN Pro. The dashboard is a
file viewer only. Neither a status report nor a claim permits adapter access.

## Ownership and isolation

- One implementation task, branch and worktree per worker. Never edit a sibling
  worktree, switch its branch, reset it, or remove another contributor's files.
- The integration owner assigns tasks and records the owner, base revision,
  allowed paths, acceptance criteria and reviewer in the ticket. Use the local
  claim commands once available; a ticket's Git status alone is not a lock.
- Each worktree uses its own virtual environment, frontend dependencies, server
  port, sessions and QA output. Never share an editable Python installation or
  mutable build/test directories between workers.
- Contract changes precede dependent implementation. The integration owner
  regenerates shared schemas, TypeScript contracts and packaged web assets.
- Workers may commit only their own permitted paths. Report the commit, changed
  files, checks actually executed, remaining risks and handoff notes. Only the
  integration owner incorporates commits into the integration branch.
- Require non-author review for evidence, acquisition, claims/coordination and QA
  gate changes. A worker's prose is not evidence that a command ran successfully.
- If blocked, report the dependency and preserve the branch. Release or recover
  task claims explicitly; expiration alone must not overwrite unfinished work.

## Verification and evidence

- Preserve raw recordings. Derived files and synthetic fixtures remain separate.
- Preserve the single acquisition owner and reviewed request policy. No live
  vehicle profile, service command or new vehicle-health claim is authorized.
- Run focused checks during development. Full integration QA runs against one
  identified, clean integration revision with locked dependencies. Preserve exit
  failures, missing-check status, command logs and artifact hashes.
- Test interval boundaries, invalid inputs, gaps, epochs, race conditions and
  recovery when relevant. Do not silently refresh visual or numerical baselines
  to make a failing check pass.
- Generated outputs are validated against their sources before integration.

## Secondary DeepSeek workers

`deepseek-worker "<bounded task>"` is a read-only worker for independent analysis,
review, diagnostics, research or test design. Default effort is high;
`DEEPSEEK_EFFORT=max` is available when needed. Workers must not launch other
agents. The parent retains scope, verification and integration authority. Never
read or print credentials; the worker resolves its own configured authentication.

## Latest accepted milestone

AR13 unified diagnostic workspace is accepted at clean tested revision
`d6b33ff`. See `docs/33-unified-workspace.md` for contracts, review fixes,
the retained failed run and complete 33-stage gate. All 1,627 published artifacts
were independently verified. Ticket/document closure follows the tested revision.
All six AR13 tickets are closed and worker claims/registrations released;
worktrees and review evidence are preserved. AR12 remains accepted at `e5d4428`, AR11 at `06e76c6`,
AR10 at `4bcf22c` and AR07 at `448844c`. All demonstrations remain synthetic; no vehicle-health,
capacity, remaining-life, compatibility or causal repair-success claims are enabled.

## Next recommended development goal

The authorized bounded AR13 goal is complete. Recommend bounded AR08 engine
operation and warm-up investigations: coolant/RPM/load context, hybrid engine-off
and unknown intervals, explicit duration/coverage, and abstention where fueling
or combustion semantics are unsupported. Define fresh contracts and local tickets
before parallel implementation. Preserve raw recordings, legacy cases, immutable
revisions and the single read-only acquisition owner. Planned tests remain records
only; causal repair reports and agent/vehicle execution stay separate. Do not
interpret low-rate OBD as proof of a combustion event or enable health claims.

The unrelated `ar/a2-capture-history` worktree remains owned by its contributor.
Pinned reference head reviewed for AR10 is `ae530af`; its prototype informed
design but was not merged wholesale. Preserve that worktree. Future contracts
precede parallel implementation; require independent review and one clean full
QA gate for each new milestone.
