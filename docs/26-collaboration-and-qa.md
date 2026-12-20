# Repository-local collaboration and QA

The repository owns tickets, implementation contracts and review history. No hosted tracker is required. The generated HTML board is a read-only view of Markdown tickets and current local claims, not a second source of status.

## Ticket source and pinned tool

`.tickets/*.md` uses `open`, `in_progress` and `closed`, numeric priority, exact IDs, dependencies, assignee, allowed paths, acceptance and review evidence. The wrapper validates IDs, references and dependency cycles. Its board distinguishes ready, blocked, in-progress and closed work, and displays active/expired claims.

The small MIT [wedow/ticket](https://github.com/wedow/ticket/tree/266b9d38d5090f1af4e5184afd21b183b3bbe878) shell tool is vendored unchanged at v0.3.2, revision `266b9d38d5090f1af4e5184afd21b183b3bbe878`. [UPSTREAM.json](../tools/vendor/ticket/UPSTREAM.json) pins source URLs and SHA-256; [REVIEW.md](../tools/vendor/ticket/REVIEW.md) records review. Use the repository wrapper, which verifies pinned bytes, constrains commands to exact IDs and validates staged edits. Upstream help also describes commands the wrapper intentionally does not expose.

```bash
./dev tickets validate
./dev tickets ready
./dev tickets blocked
./dev tickets tk create "Add a bounded diagnostic control" -t task -p 1 -a worker-a
./dev tickets tk show EXACT_ID
./dev tickets tk dep EXACT_ID DEPENDENCY_ID
./dev tickets tk start EXACT_ID
./dev tickets tk add-note EXACT_ID "Implementation revision, checks and review disposition"
./dev tickets tk close EXACT_ID
./dev board
```

Open `output/tickets/index.html` locally. The board contains escaped text and no remote scripts. Commit ticket edits alongside meaningful work. Supported mutations use a shared lock; arbitrary simultaneous text-editor writes cannot participate in that advisory lock. Finish editing before running a mutation and inspect its diff. Multi-ticket writes are validated as a batch but are not a filesystem transaction across a crash; retain Git history and review partial edits after interruption.

## Work assignment and parallel agents

Keep the main integration worktree on a stable branch. The registry binds its path and branch; it deliberately refuses to silently adopt a different integration identity. Assign a bounded task, acceptance, allowed paths, base revision and non-author reviewer before implementation. Change contracts before starting dependent work. Separate backend, frontend and QA/tool tasks where their write sets do not overlap.

From the integration checkout:

```bash
./dev worktree create EXACT_ID --path /absolute/sibling-worktree \
  --branch dev/task-name --owner worker-a --base HEAD
# For a previously created, isolated Git worktree:
./dev worktree register EXACT_ID --path /absolute/sibling-worktree \
  --owner worker-a --base BASE_COMMIT
./dev worktree list
```

The registration records owner, branch, base, ticket hash, reserved localhost port and absolute paths for `.venv`, `node_modules`, sessions and QA output. Use the assigned port. Do not share editable Python installations, dependencies, server processes or mutable output. Registration reserves a port in the local registry; it cannot prevent an unrelated OS process from binding that port later. QA reports an occupied port rather than attaching to an unknown server.

In the worker checkout:

```bash
./dev bootstrap
./dev claim EXACT_ID --owner worker-a              # save the returned token privately
./dev tickets heartbeat EXACT_ID --token TOKEN
./dev check
./dev release EXACT_ID --token TOKEN
```

Claims live under the Git common directory in `toyotascan-coordination/state.json`, outside committed tickets. `flock`, same-directory replacement and fsync serialize claims and preserve state. Claims bind the assigned owner, branch, worktree, base and authoritative ticket bytes. An outdated worker checkout cannot overrule a reassigned main-worktree ticket. Editing the authoritative ticket after registration requires explicit release/unregister/re-register before a new claim.

The initial ticket/QA workers were assigned manually while their own coordination tool was being built; registration and claims were then exercised on those worktrees. Subsequent dashboard and QA-hardening tasks were created and claimed through the completed tool before implementation. This is recorded as a bootstrap sequence, not retrospective proof that an unavailable lock existed earlier.

Workers commit only allowed paths and report their commit, tested commands, output locations and remaining risks. The integrator reviews diffs, incorporates selected commits, regenerates shared contracts/build output and runs full QA. Read-only reviewers use their own task scope and do not fix the author's files. `deepseek-worker` can provide bounded independent analysis; its response is not execution evidence and it may not launch agents.

## Abandoned work and recovery

Expiration does not transfer ownership. Inspect the branch, worktree, outstanding process and changes, then recover the exact claim from the integration checkout:

```bash
./dev tickets claims
./dev recover EXACT_ID --expect-claim CLAIM_ID --reason "Worker exited; changes preserved"
# Before expiry, only after establishing abandonment:
./dev recover EXACT_ID --expect-claim CLAIM_ID --reason "Worker terminated" --abandoned
./dev worktree unregister EXACT_ID --expect-worktree /absolute/sibling-worktree \
  --reason "Reviewed handoff retained on its branch"
```

The claim-ID comparison prevents recovery of a newer owner's claim. Recovery archives ownership/reason and never deletes files or branches. A token holder may explicitly release even an expired claim; reclaiming still requires the unchanged assignment and registration. Reassign only after preserving/reviewing abandoned changes. A new clone starts with tickets and Git history but no local leases; leases are machine-local coordination, not a distributed lock. Do not place this registry on a filesystem whose flock/atomic-rename semantics are unknown.

## QA commands and evidence

| Command | Scope |
| --- | --- |
| `./dev bootstrap` | Exact runtime pins, locked Python/npm installation, local Chromium |
| `./dev doctor` | Runtime/install/checkout identity checks |
| `./dev check` | Environment/locks, Ruff, all pytest and Vitest, schema/type/build consistency |
| `./dev qa` | Fast checks plus event/battery replay/restore, multi-drive history and maintenance demos, bound evidence/restore validation, raw-only history/maintenance browser fixtures, all Playwright tasks and automated UX rubric |
| `./dev qa --port PORT` | Same full gate using an assigned worker port |

Every run writes a unique `output/qa/<UTC>-<revision>-<id>/` directory: manifest, source/dependency identity, command arguments, exit codes, logs, pytest XML/coverage, Vitest JSON, generated comparison artifacts, browser report/traces/screenshots and scorecard when applicable. Artifacts are hashed; the manifest has a detached SHA-256. Failure, timeout, missing command, skipped prerequisite, absent report and changed source remain failures. A dirty fast run can support iteration but cannot be full acceptance. Any source or revision change during QA invalidates that run.

Bootstrap and QA share a per-worktree lock. Ambient test selectors and foreign dependency settings are scrubbed. Browser output and session storage are unique to the run; no existing server is reused. QA builds into the run directory and compares bytes to committed assets. Do not refresh screenshots or numeric baselines to make the gate pass.

Source and installed dependency bytes are checked throughout the run. The launcher and child commands use fresh Python bytecode caches; Vite uses a fresh run-owned cache and Vitest module-cache reuse is disabled. Browser filters and inherited sharding are cleared while preserving reviewed projects. These controls bind repository and dependency inputs under a trusted host interpreter and operating system; they do not attest the host itself.

U1 naive-reader comprehension is explicitly `not_run` in the automated manifest. Historical/private comprehension JSON is not silently reused. The automated rubric covers machine-testable criteria; a separate reviewed comprehension round is needed when claiming that broader UX gate. Physical tablet ergonomics and vehicle compatibility still need their own evidence.

Property-based controls in `test_evidence_properties.py` vary sample partitions, missing intervals, epochs and common-support strata. Ticket tests exercise concurrent claims, wrong tokens, stale registration, explicit recovery and preserved branches. QA tests inject command failures, timeouts, missing/skipped reports, source changes and generated mismatches. The purpose is to challenge important invariants, not mirror every implementation line.

## Review dispositions in this goal

Independent capture review found seven timing/lifecycle/evidence defects; follow-up review found a slow-query retry ceiling that shortened the reviewed period. The fixes preserve deadlines/backoff, reserve required minima, isolate activation accounting, bind mutations to a ready session, close writers before terminal status and keep failure retry periods within the cap.

Independent event review found epoch-recovery readback, duration precision, association validation and backup snapshot/conflict/symlink defects. Follow-up controls cover each, including malformed bookmark preflight. Ticket review addressed pinned-byte execution and nested worktree isolation; arbitrary editor concurrency remains an explicitly documented advisory-lock limit. QA review prompted stronger Git/environment, executable-input, dependency-content and artifact binding. Final acceptance is the clean-revision manifest produced after all integrations; individual worker runs do not substitute for it.

The complete browser preflight also exposed status reads blocking stream delivery behind paced acquisition waits. The acquisition owner now publishes coherent snapshots; API/stream readers do not take its lock. Controls hold a real transaction and recording close deliberately, verify responsive status/stream reads, and preserve footer cleanup when reporting fails. The reconnecting screenshot is captured from an actual observed outage and checked again after capture.

## Accepted integration — 2026-11-30 UTC

The complete `./dev qa` gate passed on clean revision `585abb3663cefd51763938ca14f4f031b3bf3cd9` of `integration/collaboration-events`. All 22 required stages passed with unchanged source and installed dependencies: 404 pytest tests plus nine subtests, 25 Vitest tests, 84 Playwright tests with zero skips/failures/flaky results, schema/type/build comparisons, the nine-check event/replay/restore demo and the automated UX rubric.

The [full manifest](../output/qa/2026-11-30T021348.318934Z-585abb3663ce-737d82cc/manifest.json) has SHA-256 `bf6a69d0e03bb65c50247a82374404294e1589b4fe9c60660a379d1a7dd71deb`. The integrator independently rehashed its 1,203 recorded artifacts after completion. The [demo result](../output/qa/2026-11-30T021348.318934Z-585abb3663ce-737d82cc/event-demo/result.json) records preserved raw data, three manual events, one automatic event, replay identity and restored case/event links. The [browser report](../output/qa/2026-11-30T021348.318934Z-585abb3663ce-737d82cc/playwright.json) and fresh screenshots are retained in the same run directory.

`./dev check` also passed all 18 fast stages on `bec1a912fb16e6b6a7a6902501beba21044f0aa6`; its [manifest](../output/qa/2026-11-30T020607.782684Z-bec1a912fb16-4705d07d/manifest.json) correctly does not claim full acceptance. Failed development runs and the failed browser preflight remain preserved as review evidence.

Three independent implementation workers used isolated branches, with non-author review and explicit claim release. Ticketing, QA, capture-plan hardening, the event dashboard and responsive status publication are integrated. The previous drive/case slice and the unrelated AR worktree remain preserved. Regenerate the [local board](../output/tickets/index.html) with `./dev board`.

This acceptance entry and ticket closure are metadata recorded after the tested revision; they do not claim another full run on the later metadata commit. U1 comprehension remains `not_run`, and physical tablet ergonomics, WiCAN commissioning and real-vehicle qualification remain separate gates. Event triggers and data in this acceptance are synthetic; the read-only acquisition policy and disabled health claims remain in force.

The later [AR07 acceptance record](28-battery-investigation.md#accepted-integration--2026-11-30-utc) documents the 24-stage gate with battery evidence, independent review corrections and its own clean tested revision. The historical 22-stage acceptance above remains unchanged.

AR10 extends the full gate to 27 stages. Its history validator retains one byte
snapshot, re-derives results, checks the independent driving-mix oracle, and
compares every archive-restored file with the original snapshot. Only the eight
verified synthetic raw recordings seed the browser store; the real UI creates
its configuration group, reference and comparison through authenticated APIs.
Final acceptance checks every executed command log against its recorded digest,
both demonstration trees against the validator's retained hashes, and browser
source files against the original demo hashes. Missing or changed evidence after
validator handoff fails the gate. The [AR10 record](30-drive-history.md) retains
its separate clean revision and review evidence; earlier acceptance records are
historical and remain unchanged.

AR11 extends the full gate to 30 stages. The maintenance validator verifies the
complete ledger/head, correction/retraction relationships, both configuration
eras, current context, and backup restoration from a retained byte snapshot.
It rebuilds old/new numerical results from their exact raw evidence and checks
that future cross-boundary analysis is rejected. Eight separate maintenance
recordings seed the browser alongside the eight history drives. Final binding
retains all three validated demo trees, both browser fixture sets, and every
command log. The [AR11 guide](31-maintenance-history.md) carries its own acceptance
record; prior milestone evidence remains unchanged.

AR12 extends the full gate to 33 stages. Its investigation validator checks the
complete revision/head chain, exact linked graph, recorded plans and outcomes,
captured maintenance prefixes and separately reconstructed current context. The
17-check demonstration is restored into a private staging directory and compared
with retained bytes. The browser receives only two raw drives, two legacy cases
and their two battery attachments; it creates investigations through real local
APIs. All six inputs, all four validated demo trees, and every command log remain
bound through final acceptance. Negative controls reject missing origin context,
unavailable current heads disguised as valid context, and altered artifacts.
The [AR12 guide](32-diagnostic-investigations.md) records its acceptance separately.

AR12 is accepted at clean tested revision `e5d4428`: all 33 stages passed, with
1,096 Python tests plus 9 subtests, 69 Vitest tests and 92 browser tests. The
independent audit verified all 1,585 published artifact hashes and preserved
the earlier failed navigation run. All six AR12 tickets are closed and worker
claims/registrations released. Closure documentation is later metadata; it does
not claim a second full run on that metadata commit. U1 comprehension, physical
tablet ergonomics and vehicle qualification remain separate.


AR13 is accepted at clean tested revision `d6b33ff` through the unchanged
33-stage gate: 1,184 Python tests plus 9 subtests, 87 Vitest tests and 94 browser
tests. The independent audit verified all 1,627 artifacts, generated outputs,
review bindings and the real workspace fixture graphs. Existing demo seed
bindings remain intact; the browser creates its own six-kind investigations and
second-vehicle selection through authenticated APIs. Both historical return and
later context preserve the pinned revision.

The first full run remains failed: eager global catalogue scans blocked exact
saved navigation under the shared lock. On-demand catalogue loading, four request
regressions and independent review corrected the production behavior. The same
unchanged workflows passed in about 60 seconds each against a private copy of
the accumulated 159-recording store, with raw and prior immutable files preserved
and the original 90-second limit. The [workspace guide](33-unified-workspace.md)
retains all failed/focused/full evidence and the accepted manifest. All six AR13
tickets are closed; worker branches and worktrees remain preserved and claims
released. Closure metadata follows the tested source revision. Fresh U1 and
physical/hardware qualification remain separate.

## Shared work across Claude and Codex

Run `./dev team` in any updated Git worktree before choosing work, before edits and at handoff. Use `./dev team --json` for a structured snapshot or add `--all` to see completed work. The Git integration checkout is the sole claim authority. The local peer setting can be inspected or configured with Git.

```bash
git config --local --get toyotascan.peer
git config --local toyotascan.peer /absolute/path/to/external/project
./dev team --peer /absolute/path/to/external/project --all
```

On this WSL installation, the Git authority is `/var/opt/ToyotaScan-WSL/project`. The original folder `/var/opt/Toyota_Scan` has no Git metadata. Its `./team` shortcut invokes the same integration command. Its existing hardware tickets and files remain with their original owner. The dashboard reads that operator's `output/qual` folder passively. A missing directory is normal while idle. Neither agent may infer hardware availability from a software claim.

- **Git** marks integration tickets. **Peer** marks external tickets. **Shared** means identical bytes and identical unresolved dependencies. Different revisions of the same ID require manual reconciliation, including different closure states. Peer assignments are external even if no Git lease exists.
- Keep new work in the integration tracker. Give each ticket a distinct ID, assignee, base, reviewer, acceptance tests and allowed paths. For example, add `writes: src/toyotascan/example.py; tests/test_example.py` to its frontmatter before registration. Use semicolon-separated repository-relative file or directory paths. Directory names cover every descendant. Globs, braces and prose belong in the Markdown description. The command can also read simple legacy lists under Allowed paths. Review every unknown scope manually.
- Check possible overlaps with the other owner before editing. Registered or expired work stays reserved until the owner releases it or the integration owner explicitly recovers it. Edit authoritative ticket bytes after release and unregistration to avoid invalidating a reservation. During active work use the assigned branch and heartbeat. Record blockers at the next coordinated handoff. Leave other worktrees and evidence intact.
- At handoff record touched paths, revision, commands, results, evidence location, unresolved risks and next owner. Keep the claim token out of messages, files in Git, scripts and logs. For an existing external assignment, preserve original edits and arrange an explicit reviewed transfer into an isolated Git branch. Never copy over the other tree wholesale.

This command reports declared scopes and reservations. It cannot see unsaved edits or enforce exclusion across independent projects. A successful exit means the snapshot was readable. Warnings still require review. Both agents must rerun it to see subsequent changes. Missing or malformed configured peer data makes the command fail. No peer code runs and no tickets are synchronized automatically.
