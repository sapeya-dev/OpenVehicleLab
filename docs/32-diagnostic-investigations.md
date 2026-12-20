# AR12 versioned diagnostic investigations

Accepted over synthetic evidence at `e5d4428`, building on accepted AR11. This bounded slice turns an existing saved
drive case into an investigation with an explicit question, competing hypotheses,
evidence interpretations, planned tests and reported outcomes. Source evidence,
operator interpretation and current availability remain separate. All inputs and
demonstrations are synthetic; plans cannot execute anything. No health, capacity,
remaining-life, compatibility or causal repair-success claim is enabled.

## Contract and scope

`investigation_records.py` defines version-one contracts. Preserve DiagnosticCase
v1 and its raw/event/battery sidecars byte-for-byte. A new investigation starts
from one exact saved legacy case; it never infers ancestry from a title or time.
The origin binds the legacy content ID and exact persisted file-byte SHA-256.
AR07's canonical case digest is a different domain from that file hash.

Each investigation has a server-generated `inv-` UUID identity, one fixed observed
configuration and optional explicitly selected AR10 history group. A group choice
does not assign or reassign raw recordings. Assigned evidence must match that
group. An ungrouped investigation requires unassigned sources and no known AR11
configuration boundary affecting them. Grouped evidence must obey the declared
era and cannot straddle or mix boundaries. Later assignments/transitions can
require review of current context without changing the saved scope or revision.

Evidence kinds are recording, legacy case, battery attachment, accepted baseline,
history comparison and maintenance entry. The server resolves each typed ID and
exact hash, then captures configuration, complete-recording time bounds, selected
connection-epoch spans and dependencies. A battery attachment uses its opaque
`case-<24 hex>.<24 hex>` filename stem; case ID alone is ambiguous. Never accept
paths, URLs or executable attachments. All newly selected recorded evidence must
match the investigation vehicle/configuration/group and come from a completed,
verified synthetic recording. Active/replayed recordings are excluded.

Raw recordings and legacy cases have no intrinsic history-group field. Their
selected investigation scope is explicit; the runtime checks current assignments
and complete-recording era boundaries against that scope. Battery reports are
reconstructed from exact raw bytes, including their numerical summaries and
legitimate display prefixes. History windows additionally bind the acquisition
fingerprint and absolute selected/full-recording bounds. A self-consistent content
seal alone is insufficient evidence of a correct derivation.

Maintenance entries are explicitly **vehicle-level reported context**, with no
invented observed configuration. They bind their exact canonical entry bytes and
must occur in the captured ledger prefix. Reject underlying linked evidence from
another observed configuration/group; unscoped assertions remain labelled as such.
The current view discloses later correction/retraction of a cited observation.

## Reasoning records

Evidence, hypotheses and tests have stable local IDs. A stance belongs to a
hypothesis/evidence pair: supporting, contradicting or neutral, with required
interpretation text. The same artifact may support one hypothesis and contradict
another. Duplicate artifacts never count as extra independent evidence. There is
no numerical confidence score or automatic diagnosis.

A hypothesis statement cannot change under a previously used local ID; add a
new hypothesis and withdraw the earlier one when reformulating it. A test's
content-sealed plan likewise cannot change under its existing test ID. Results
bind the exact plan ID, their reported author and occurrence precision (unknown,
date or aware instant). Planned tests have no result; reported tests have a
reported observation or inconclusive result; cancelled tests explicitly mean
not performed. A reported observation requires linked evidence. Store command-like
plan text as inert text, never as an execution request.

The case outcome is unresolved, inconclusive or an operator-reported conclusion.
An attributed conclusion requires linked evidence; it need not claim a performed
test. The workspace saves a plan before offering result entry against its seal.
Closing requires an explicit inconclusive outcome or reported conclusion; it does
not establish repair success. Reopening requires another attributed revision.
Preserve unresolved questions. Revisions are full snapshots, with actor, reason,
server entry time, sequence, predecessor revision and predecessor head. Removing
an item from a current draft leaves it in prior revisions. Across the complete
chain, an evidence ID can only identify the same captured artifact, a hypothesis
ID the same statement, and a test ID the same plan. Removed IDs cannot be rebound.
Changed interpretations/results are new attributed revisions of those records.

Limits per revision: 24 evidence items, 12 hypotheses, 12 tests and 12 unresolved
questions. Maximum 250 revisions per investigation; no automatic pruning. Earlier
revisions remain read-only. Dates and entry times do not order or merge revisions.

## Maintenance checkpoint and current context

Every revision captures a complete verified `MaintenanceHead`, including its
entry references/count/tip. Empty genesis explicitly means verified empty at
capture. The runtime reconstructs the referenced historical prefix with AR11
`project`; it never treats an old captured head as today's current head. Every
later investigation revision requires a maintenance checkpoint that extends the
previous prefix, including a same-head checkpoint. A rollback, divergence or
corrupt/missing nonempty prefix is not an ordinary maintenance update.

Create checks the reviewed maintenance head. Update checks both expected
investigation head and expected maintenance head under the same exact
`HistoryStore` instance/lock. Conflicts return 409 without implicit retry/merge.
Existing exact evidence snapshots can be carried forward when sources become
missing, changed or incompatible, allowing an inconclusive result about lost
evidence. The server must reuse the earlier snapshot, never silently rebind it.
New links require fresh validation; a changed artifact requires a new local ID.

Current maintenance status, source availability and scope warnings are a separate
view envelope. Historical revision integrity does not imply current source
availability. Valid later appends are `extended`; unavailable/corrupt/rolled-back
history blocks new saves until repaired. Prior revisions remain readable whenever
their own complete investigation chain is valid. Preserve current-context errors
visibly without hiding or recalculating the saved reasoning.
The mandatory origin has availability ID `$origin`, which cannot collide with a
user evidence ID. Report it even when the origin is not also an evidence item.

## Store contract and recovery

`InvestigationStore(sessions_dir, history_store=...)` must share the **same
HistoryStore instance** as the runtime/maintenance store. Files are under
`sessions/investigations/`: `<investigation_id>.head.investigation.json` and
`<investigation_id>.<revision_id>.investigation.json`. Canonical bytes are sorted,
compact ASCII JSON plus newline. A sealed head binds the full ordered revision
list and exact bytes, count and tip. Revisions bind their predecessor revision
and head. Revalidate nested models, seals, references, stable scope/origin/entity
identities and checkpoint extensions at every complete-chain read.

Pure helpers in `investigations.py`: `revision_bytes(revision)`,
`head_for(investigation_id, revisions)` and `project(head, revisions)` returning a
validated `InvestigationLedger`. Store API:

* `read(investigation_id, expected_head_id=None)` returns a complete verified ledger;
  an unknown well-formed identity raises FileNotFoundError. Append may use virtual
  genesis internally for first publication.
* `append(investigation_id, expected_head_id, *, scope, origin, maintenance_checkpoint,
  content, actor, reason, recorded_utc)` returns the newly verified ledger.
* `investigation_ids()` returns verified registered identities, including empty
  genesis heads; the runtime omits empty unpublished investigations from its index.
* `committed_files()` returns `{basename: exact_bytes}` under the shared lock.

Pure projection must verify each embedded maintenance-entry artifact's canonical
byte hash and membership, sequence and predecessor linkage in the revision's
captured head. Runtime separately verifies that head against the complete external
maintenance prefix. Entity-ID reuse checks span all revisions, including removed
items, so carrying a historical link back into a later draft cannot rebind it.

Persist/fsync genesis before the first immutable revision, then publish/fsync the
new head by atomic replacement. The head alone grants visibility. Retain orphan
revisions after failure but never auto-promote or back them up. Missing heads with
revision files fail closed. Backup includes only committed snapshots. Validate
the complete investigation chain, historical maintenance prefixes and mandatory
artifact dependencies in a private staged archive graph before restoration.
An archive must contain restorable exact dependencies; unavailable or changed
dependencies prevent claiming a complete restorable backup. Existing different
heads are conflicts, never implicit rewinds or fast-forwards. Publish evidence and
maintenance prerequisites before investigation revisions, and investigation heads
last. Old archives without investigations remain supported. Whole-state coherent
rollback still needs an independently retained checkpoint to detect.

## API and workspace

Authentication and local-origin guards are inherited. Prefix `/api/v1/investigations`:

* `GET /catalogue` → InvestigationCatalogue: eligible legacy origins, typed evidence,
  declared groups, verified current maintenance heads and excluded-item reasons.
* `GET /` (without trailing slash in the registered route) → InvestigationIndex.
* `POST /` with InvestigationCreate → InvestigationView (201).
* `GET /{id}` → InvestigationView selecting the latest committed revision.
* `GET /{id}/revisions/{revision_id}` → InvestigationView selecting that exact revision.
* `POST /{id}/revisions` with InvestigationUpdate → InvestigationView (201).

404 denotes unknown identities, 409 stale heads/active acquisition, and 422 invalid
evidence/content. No mutation accepts a caller timestamp or arbitrary snapshot.
Create allocates a new investigation identity and has no request-id deduplication.
After a lost create response, inspect the library before manually retrying;
automatic retry is disabled. Revision updates always require both reviewed heads.
Known-investigation reads/edits do not rebuild unrelated raw catalogues. Starting
from a saved drive case offers a bounded path into the new Investigations tab;
its battery/history/maintenance artifacts can be selected explicitly as evidence.
Owner and mechanic detail levels share facts. Historical revisions are read-only;
late responses cannot populate another selected investigation or revision. Changes
are saved as a new revision with author and reason. Do not create a Run Test action.

## Acceptance

Use isolated tickets/worktrees and non-author evidence/recovery review. The
synthetic demonstration must cover competing hypotheses, contradiction,
not-performed and inconclusive outcomes, later maintenance corrections/retractions/
transitions, unchanged legacy bytes and old revisions, stale heads, scope isolation
and exact backup/restore. Independent controls must challenge invalid chains,
entity rebinding, historical-prefix loss, broken dependencies, publication crashes,
conflicting restores and inert plan text. Add real desktop/tablet mutation flows
and bind their raw inputs through one complete clean locked QA run. Development
and failed runs are retained separately from the accepted integration below.

## Accepted integration — 2026-12-01 UTC

Clean tested revision: `e5d4428cf1247be5b737659b0d73bafa24b5a500`.
All **33 stages** of the locked integration gate passed: **1,096 pytest tests
plus 9 subtests**, **69 Vitest tests**, and **92 Playwright tests**, with no
failures, skips or retries. Generated schemas, TypeScript contracts and packaged
assets matched their sources; installed dependencies and tracked source remained
unchanged throughout the run.

The [accepted manifest](../output/qa/2026-12-01T191604.128103Z-e5d4428cf124-924945b9/manifest.json)
has SHA-256 `048454ba125a5310b53dd34540a5effd166d8247bf93184277e5ca4f30cd4b72`.
The integration owner independently rehashed all **1,585 published artifacts**
and all 33 command logs; see the
[artifact verification](../output/qa/ar12-reviews/accepted-artifact-verification.json).
The separate [independent final audit](../../TOYOTO_SCAN-investigation-qa/output/qa/ar12-final-gate-audit-e5d4428/final-audit.json)
has SHA-256 `592137305dec26aa82a76ab14817268677653907ad1349453a44aa3c56e390a1`.
It also verified all five demo archive/original/restored file maps, 22 browser
seed bindings, 378 source files, dependency inventories, six review bindings and
released coordination state. The [17-check investigation demo](../output/qa/2026-12-01T191604.128103Z-e5d4428cf124-924945b9/investigation-demo/result.json)
retains contradictory interpretations, inconclusive and not-performed results,
later maintenance corrections/retractions/transitions, prior revision bytes and
an exact restored view. Real desktop/tablet browser flows create their own
investigations from raw and legacy inputs.

Independent review led to three evidence/recovery corrections: reconstruct
battery/history numerical evidence from exact raw data; resolve operator-chosen
recording filenames by unique header identity; and reconstruct selected
maintenance transition anchor epochs, fingerprints and nanosecond bounds.
Adversarial controls retain prior reasoning while disclosing broken current
evidence, reject new invalid links and reject unrestorable graphs before
publication. QA review additionally closed missing-origin/current-head false
passes in the demonstration validator.

The [earlier integration run](../output/qa/2026-12-01T190144.155849Z-c7d4aa971a6f-94554bc9/manifest.json)
is **not accepted**. It exposed changed keyboard adjacency between Drive review
and Drive history. The run was stopped after the new investigation and maintenance
flows completed, retaining its failed trace and explicit interrupted/missing
stage statuses. Moving Investigations after Maintenance restored the established
navigation. Both focused history flows then passed, followed by the complete
clean gate above. Tests and baselines were not weakened.

All six AR12 tickets are closed. Three implementation/review worktrees, their
branches and failed-run evidence remain preserved; claims and registrations were
explicitly released. The unrelated contributor remains clean at `ae530af`.
Acceptance documentation and ticket closure are metadata after the tested source
revision, not a claim of another full run on the closure commit.

This accepts bounded AR12 automated synthetic behavior. Fresh U1 comprehension,
physical tablet ergonomics, WiCAN/vehicle qualification, health/capacity/remaining
life assessment, causal repair evaluation, customer isolation and agent/vehicle
execution remain outside this acceptance. The next recommended goal is bounded
AR13: connect drive, battery, history, maintenance and investigation views into
one owner/mechanic workspace with explicit scope and missing-data states.
