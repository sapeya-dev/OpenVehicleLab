# AR11 maintenance and repair history

Accepted offline milestone on the AR10 foundation. All controls and available
vehicles are synthetic. Owner/mechanic assertions do not establish vehicle health,
repair causation, compatibility, capacity or remaining life. The acquisition
owner and reviewed read-only request policy remain unchanged.

## Contract and provenance

`maintenance_records.py` is the authoritative version-one contract. The preserved
contributor prototype at `ae530af` was reviewed, not merged. Its owner/mechanic
terminology and explicit supersession idea inform this implementation. Independent
controls demonstrated tail edits/deletion, competing corrections, unhashed links
and retroactive date-based regrouping in that prototype. AR11 instead requires a
verified complete ledger and an explicit reviewed group transition.

An observation records source, actor, description, component labels, optional
odometer/quantities, optional expected-change hypothesis and typed evidence links.
Occurrence is unknown, a calendar date with no inferred timezone, or an aware
instant preserved to nanoseconds. Server entry time and monotonic ledger sequence
are separate. Entry time uses the local computer clock; it is not independently
attested. An absent quantity is not recorded; unknown is an explicit null value
with unit; measured/estimated values are finite. Odometer is nonnegative km/mi.

Corrections replace the complete observation and cite the exact active revision.
Retractions cite that same active revision and a reason. Both append immutable
entries. Competing, stale, foreign, cyclic and resurrection edits fail. Effective
views retain retracted items visibly; their current_entry_id/revision_ids include
the retraction while observation retains the last complete observation. Audit
views expose every original revision.
Routine/backdated observations never regroup recordings or recompute old results.

## Persistence and concurrency

`MaintenanceStore(sessions_dir, history_store=...)` shares the *same instance* of
AR10 HistoryStore and its reentrant process/thread lock with the runtime/backup.
`read(vehicle_ref, expected_head_id=None)` verifies the entire ledger under that
lock. `append(vehicle_ref, expected_head_id, *, operation, actor, recorded_utc,
observation=None, target_entry_id=None, reason=None, transition=None)` verifies the
expected head, folds all prior operations and returns the new MaintenanceLedger.

Pure helpers in `maintenance.py`: `entry_bytes(entry)` canonical persisted bytes,
`head_for(vehicle_ref, entries)` and `project(head, entries)` returning a validated
MaintenanceLedger. The head binds each exact entry byte hash, full content ID,
count and tip. Entries bind sequence, vehicle, previous entry and previous head.
The store exposes `committed_files()` as a dict of maintenance basenames to exact
validated snapshot bytes under lock for backup, and `vehicles()` for catalogue
discovery. Vehicle filenames use the full SHA-256 of the pseudonym.

Files reside in `sessions/maintenance/`: `mv-{vehiclehash}.head.maintenance.json`
and `mv-{vehiclehash}.{entry_id}.maintenance.json`. Before the first entry, publish
a durable empty head. Write/fsync the immutable entry, stage/fsync the new head,
atomically replace the head, then fsync the directory. The head alone publishes
visibility. Unreferenced files are never auto-promoted. Missing head with existing
entry files is corruption. Read exactly the bytes that were validated. Maximum
2,000 entries per vehicle; no automatic pruning. A coherent rollback of the entire
ledger and head is undetectable without an independently retained checkpoint;
this is not a tamper-proof or externally notarized log.

## API and workspace

All routes inherit existing local API authentication. Prefix `/api/v1/maintenance`:

* `GET /catalogue` → MaintenanceCatalogue, typed exact-hash evidence and anchors.
* `GET /vehicles/{vehicle_ref}` → MaintenanceView (ledger plus current link status).
* `POST /vehicles/{vehicle_ref}/entries` with MaintenanceMutation → MaintenanceView.
* `POST /vehicles/{vehicle_ref}/transitions/preview` with TransitionRequest → TransitionPreview.
* `POST /vehicles/{vehicle_ref}/transitions` with TransitionAccept → MaintenanceView.
* `GET /context?kind=baseline|comparison&ref_id=...` → MaintenanceContext.

Evidence selections are recording/case/baseline/comparison IDs and expected exact
byte hashes, resolved server-side to synthetic evidence of the same vehicle.
There are no arbitrary paths, network URLs or executable attachments. Current
missing/changed evidence is disclosed separately without removing historical
links. A stale expected head produces HTTP 409; invalid evidence/history produces
422; an unknown vehicle/result produces 404. Active/replayed recordings are not
eligible mutation evidence or anchors. POST returns the complete verified view.

Workspace: vehicle selector, owner/mechanic detail views, effective/audit timeline,
entry editor, reasoned correction/retraction and preview/accept transition. Dates
do not imply a within-day order. Async responses and previews must be discarded
when vehicle, selected result or form inputs change. Drive History shows current
maintenance context separately from immutable accepted numerical results.

## Configuration transition

A transition requires a currently active observation marked `reported_change`,
exact expected ledger head, existing source group, unassigned after-anchor,
explicit aware effective boundary, actor, rationale and label. The boundary is
an operator declaration separate from date-only/unknown occurrence. A preview
binds these inputs, full old/new group, exact raw anchor, impacts on existing
results/assignments and warnings. Acceptance explicitly acknowledges preservation
of historical results. Recompute the preview against current state before commit;
any changed head, raw bytes, assignments or impacts rejects the stale preview.

Persist a conservative `ht-{new-group-digest}.history.json` reservation containing
the reviewed preview before the new group, then publish the transition entry/head.
A reserved group cannot be used until its exact preview is committed in the
vehicle ledger. A crash can leave a visible pending declaration, which is not a
usable accepted group. Reservations are immutable and included in backup/restore,
even when publication was interrupted before the group itself. The committed
entry retains the explicit preservation acknowledgement. Never rewrite
the origin of a reserved group: its content includes
`maintenance_transition_required: true`, so a missing reservation fails closed.
Legacy AR10 partitions omit this field entirely, retaining their exact original
content IDs and serialization. A reservation always requires its exact source
group; only its new target may be absent after an interrupted first publication.
Never rewrite
old groups, source assignments, cases, baselines or comparisons. Anchor assignment
occurs only when AR10 normally accepts a result. One outgoing transition per
group; one vehicle chain whose next source is the previous new group, with
strictly increasing boundaries and no cycles/forks. New
analysis cannot straddle a known vehicle boundary, mix eras, or use a group
outside its declared interval, including through an unrelated manually made
group. Old saved results remain readable; context discloses conflicts introduced
by a later/backdated declaration. A later correction/retraction of the triggering
observation does not invalidate the committed transition: validate its active
revision at the time it was accepted and show the later disposition separately.

## Recovery and acceptance

Backup captures only committed maintenance files under the shared history lock.
Restore verifies full ledger/head/link and group graphs in private staging before
publication. Write prerequisite raw/AR10 evidence before entries and heads last.
An existing different head is a restore conflict, never an implicit rewind. Older
backups without maintenance remain supported. Raw recordings are never modified.

Acceptance requires synthetic demo controls for backdating, immutable correction
and retraction, explicit transition, stale preview/head rejection, preserved old
results and backup/restore, plus independent corruption/race/recovery review and
one clean revision through the complete locked QA gate. The accepted revision and
its evidence are recorded below.

## Review dispositions

The preserved prototype's `history.py` hash was
`bc5fcd895487900e13ad8575d1e65c38d7b81b3d63bbe682450f187fee61fc5c`.
Independent executed controls reproduced tail edits/deletion, competing
corrections, timezone-sensitive date regrouping and insufficient link validation.
The [retained prototype controls](../output/qa/ar11-reviews/independent/prototype-controls/result.json)
record the counterexamples. Contributor source remains untouched.

Non-author contract review and the read-only DeepSeek worker prompted explicit
checks for complete preview metadata, persisted acceptance acknowledgement,
nanosecond/calendar overflow, one vehicle transition chain and conservative
pending-group reservations. Complete ledger semantics are verified by `project`
and the store at every read/write/backup boundary; a bare transport model is not
treated as verified evidence. All AR10 publication paths consult the ledger, so
an unrelated manual group cannot bypass a declared era. Historic reads retain
their original inputs and outputs.

The independent controls additionally exercise process contention, interrupted
entry/head publication, stale previews, corrections of historical transition
triggers, active replay exclusion, missing/changed evidence, archive graph
preflight, head-last restoration and conflicting destination heads. QA adversaries
alter rebound snapshots and command logs to test rejection through final binding.
The [review copy manifest](../output/qa/ar11-reviews/independent/copies.json) and
[source binding](../output/qa/ar11-reviews/review-source-binding.json) preserve the
review artifacts and identify the exact implementation inspected. Full integrated
acceptance is recorded separately below.

The first full-gate candidate, `b0124f8`, passed Python/frontend checks and all
demonstrations but exceeded the existing 90-second limit in both maintenance
browser workflows after earlier tests populated the recording store. Remaining
checks were explicitly stopped; the [failed run and missing-check status](../output/qa/2026-12-01T021037.100290Z-b0124f883b29-247d227c/manifest.json)
remain retained. Verified vehicle lookup had been rebuilding the entire raw
catalogue on every read/edit. The corrected path validates stored identity and
the complete ledger, and resolves each selected evidence link afresh without
analysing unrelated recording payloads. Raw-only discovery retains its original
eligibility checks. Both workflows then passed against all 49 copied raw files
under the unchanged limit; [focused evidence](../output/qa/ar11-performance/browser-loaded-store/result.json)
is separate from final integrated acceptance. No large-history scale claim is
made; AR19 remains future work.

The second candidate, `1e2f918`, passed 926 Python tests plus nine subtests,
56 frontend tests and 89 of 90 browser checks. Its [failed full gate](../output/qa/2026-12-01T023224.875060Z-1e2f918e60e6-2b212edd/manifest.json)
retains an E1 first-viewport failure. Independent inspection of the trace and raw
recording showed the synthetic battery finding clearing at 61.096979372 seconds
between its visibility assertion and position measurement. The test had waited
until 60 seconds at 20x speed. Both initial snapshots preceded the new session;
this failure did not justify an application-state change. A completed simulation
was also rejected as a fixture because ending its epoch withdraws active findings.
The corrected checks use the interior of the running load phase at 2x speed,
retain all viewport, restore and truth assertions, and require a nonempty set of
attention links for each E6 scenario. Related battery-finding and swapped-block
checks use the same interior phase. The [trace analysis](../output/qa/ar11-reviews/e1-trace-analysis.json)
preserves the diagnosis; neither failed gate is treated as acceptance.

## Try the maintenance workspace

Create a fresh synthetic demonstration directory, then serve its session store:

```bash
.venv/bin/python scripts/demo_maintenance_history.py --out output/maintenance-walkthrough
.venv/bin/toyotascan serve --sessions output/maintenance-walkthrough/sessions
```

Open the printed local address, choose **Maintenance**, and select
`maintenance-demo-vehicle`. **Current entries** shows effective observations;
**Audit history** retains the original, corrected and retracted records. Switch
between **Owner view** and **Mechanic view** for evidence detail. Use **New entry**
to record an observation with its occurrence precision, quantity basis and links;
corrections and retractions require a reason and append to the audit.

The demonstration already contains an explicit configuration transition and
separate references for its two eras. Open its saved results in **Drive history**
to see current maintenance context separately from the original numerical result.
For another declared change, record a reported configuration change, use
**Review a configuration transition**, inspect the preview and its affected
historical results, then explicitly accept preservation of that history.
An eligible unassigned recording is required as the new group's anchor.

## Accepted integration — 2026-12-01 UTC

The complete `./dev qa --timeout 1800` gate passed on clean revision
`06e76c61000ccedde1aff76a05daf2f593faa036` of `integration/collaboration-events`.
All **30 required stages** passed with unchanged source and installed dependency
bytes: **926 pytest tests plus nine subtests, 56 Vitest tests and 90 Playwright
tests**, with zero failures, skips or browser retries. Schema, TypeScript and
packaged asset comparisons, all demonstrations and the automated UX rubric passed.

The [full manifest](../output/qa/2026-12-01T025224.181659Z-06e76c61000c-7496fb7c/manifest.json)
has SHA-256
`e6f6c773f93061ab0bb4e74d4f7da0722a73bed0813383008e320e5e13d7a27c`.
The integrator and an independent reviewer each rehashed **1,493 artifacts**,
including every command log, the retained demo trees and the 16 raw recordings
used by the browser fixtures. The [integrator verification](../output/qa/ar11-reviews/accepted-artifact-verification.json)
and [independent final audit](../output/qa/ar11-reviews/final-audit/final-audit.json)
bind that manifest, test counts and reviewed source. The independent audit also
checked 347 source files and all 89 retained review copies; its SHA-256 is
`00370c92c12a8fd827df7593ddb507fbe22b8c3fe5f3e0a8dfee3dfb60c7b016`.

The [16-control maintenance demonstration](../output/qa/2026-12-01T025224.181659Z-06e76c61000c-7496fb7c/maintenance-demo/result.json)
retains backdated entries, corrections/retractions, stale-head rejection,
explicit transition acknowledgement, unchanged original results/assignments,
future boundary rejection, separate new references and exact restoration of both
eras. The [browser report](../output/qa/2026-12-01T025224.181659Z-06e76c61000c-7496fb7c/playwright.json)
contains the real desktop/tablet workflows. Fresh [desktop audit](../output/qa/2026-12-01T025224.181659Z-06e76c61000c-7496fb7c/previews/maintenance-desktop-audit.png)
and [tablet transition](../output/qa/2026-12-01T025224.181659Z-06e76c61000c-7496fb7c/previews/maintenance-tablet-transition.png)
captures were also visually inspected.

All six AR11 tickets are closed. Worker claims and registrations are released;
their branches, worktrees, raw recordings and review evidence remain preserved.
The unrelated contributor remains at `ae530af`. This acceptance entry and ticket
closure are metadata recorded after the tested revision; they do not claim a
second full gate on the closure commit. U1 comprehension remains `not_run`;
physical tablet ergonomics, WiCAN commissioning and real Camry qualification
remain separate. No health, capacity, remaining-life or causal repair-success
claim is enabled. AR12 versioned diagnostic investigations are the recommended
next bounded goal.
