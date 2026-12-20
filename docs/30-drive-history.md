# AR10 longitudinal baselines and drive history

Status: accepted at clean tested revision `4bcf22c`; full integration acceptance
is recorded below. All demonstrations and supported inputs are
synthetic. Accepted AR07 evidence is the input foundation; this milestone does
not establish Camry compatibility or battery health, capacity, remaining life,
causation, or permission to operate a vehicle service function.

## Scope and reviewed reuse

The contributor-owned `ar/a2-capture-history` branch is pinned for review at
`ae530af6170d29c7e4f87ee320d26f3fcf13febd`. Its AR10 (`2bfb094`) and AR11
(`63dfc81`) prototypes supplied useful ideas: explicit reference acceptance,
condition bins, separate unmatched results, and visible configuration groups.
No wholesale merge is authorized. AR12–AR15 and subsequent capture/service
features remain outside this slice; the contributor worktree is preserved.

Independent executable counterexamples reproduced target-dependent weights
changing a result from 12 to 28 mV solely through a 90/10 versus 10/90 time mix,
duplicate recording rows changing reference medians without changing reference
counts, baseline IDs omitting values, reference/self/proposed comparisons,
missing partition bypass, overextended freshness, and undetected history-tail
edits. The implementation therefore uses reviewed AR07 alignment and a new
immutable history contract. The prototype is design input, not accepted code.

## Frozen method: longitudinal-residual-1

The measurement is each block's relative voltage residual from the pack median,
in mV, under observed direction/current/SOC/temperature cells defined by AR07.
This is a descriptive comparison of observations, not a health score.

1. The operator declares an unchanged configuration group with a label,
   rationale and name. Its immutable ID binds the exact vehicle pseudonym,
   profile, decoder and observed calibrations. Absence of calibration evidence
   is not evidence that the physical configuration was unchanged. A source's
   first accepted acquisition-fingerprint assignment to a group is immutable.
2. Accept 3–12 distinct, complete, verified source recordings, one selected
   single-epoch window per source. Exact configuration, method, block identities
   and manual group must match. Neither source IDs, raw hashes nor canonical
   acquisition fingerprints may repeat. Whole recording intervals must not
   overlap, even when the selected windows do not overlap.
3. Before examining any target, freeze the intersection of condition cells
   having at least 1 second of eligible evidence in **every** reference. Give
   each retained cell equal weight, `1 / number_of_cells`. Every reference must
   contribute at least 5 matched seconds and 10% of its full requested scope.
4. For each block, compute a duration-weighted mean inside each cell, then the
   fixed weighted sum across cells for each recording. The reference center is
   the equal mean of these recording scores. Report sample standard deviation
   (`n−1`), min/max, and linear type-7 quartiles across complete recording scores.
   These describe recording variability; they are neither confidence intervals
   nor proof of statistical independence. Do not pool cell standard deviations.
5. Targets must occur after **all** reference recording ends, have distinct
   acquisition identities and nonoverlapping whole recording intervals, and
   match the exact configuration/manual group. Every frozen cell must contain
   at least 1 second, with at least 5 seconds and 10% full-scope support overall.
   A target missing support remains in the saved run with explicit reasons and
   absent matched values. Never renormalize weights onto its remaining cells.
6. Report target score minus reference center. Separately show unmatched
   duration-weighted means across all eligible AR07 cells, with an equal mean
   of reference recording means. The two measures have different estimands;
   driving mix may change the unmatched result with no matched change.

Full requested scope is always the coverage denominator, including gaps and
unclassified time. Display truncation never truncates numerical input. No
interpolation across gaps, epochs or drives is permitted. Appending or reordering
targets cannot change earlier target values or the accepted baseline.

## Identity, chronology and immutable persistence

Canonical acquisition fingerprints ignore relabelable session/sweep IDs and
derived/user annotations while retaining acquisition data, timing, epochs and
configuration. Compression and JSON whitespace do not create new acquisitions.
This detects copied acquisition evidence, not forged clocks/data or physical
independence. UTC origins are parsed at integer nanosecond precision and added
to original monotonic bounds; absolute nanoseconds travel as decimal strings
to avoid JavaScript number rounding. Declared source clocks are not verified
against an external clock.

`HistoryWindow` embeds an AR07 report, its raw byte hash, acquisition fingerprint,
full recording bounds, selected bounds, epoch and manual partition. Baseline
IDs hash the complete accepted payload, including inputs, frozen support,
weights, results, policy, operator, rationale and acceptance time. Comparison
IDs bind the baseline snapshot, ordered targets, exclusions and results.
Saved evidence is immutable. Raw recordings are never rewritten. A new baseline
is a new explicit acceptance; it does not silently replace an old baseline.

Reopening a saved result recomputes the method from its embedded evidence; it
does **not** revalidate the current raw files. The stored raw hash and integrity
describe the snapshot at analysis time, even if the original file later becomes
unavailable. New analysis and the reproducibility demonstration verify exact raw
bytes again. The UI discloses this distinction in provenance. Group creation's
anchor is a one-time configuration probe; the declaration stores the complete
configuration and operator statement, while accepted windows retain exact source
provenance. It does not claim an audit of the anchor recording itself. API
acknowledgments enforce the observed-reference and unchanged-group declarations;
saved accepted status, reference statement, group declaration, operator and time
retain that meaning rather than recording a separate checkbox interaction log.

The store persists partitions, first source assignments, baselines and runs as
separate sidecars, with exclusive atomic publication and process-safe locking.
Reads validate IDs and recompute method outputs from embedded immutable inputs.
Backup, restore and linked history reads share the same lock. Restore validates
the archive's history graph before touching the destination, checks all existing
destinations, and atomically publishes complete files in dependency order: raw
data, declarations, assignments, baselines, then comparisons. It rejects
conflicts; an interrupted restore can be retried without a truncated destination
poisoning recovery. An interrupted acceptance may leave a conservative source
assignment reservation, but cannot silently assign it to another group.
Current hardware acquisition remains owned by the existing single coordinator.

## API and collaboration boundary

All routes inherit existing authenticated `/api/v1` protection and use recorded
sources only. Unknown/current/replay-active source guards remain in force.

| Route under `/api/v1/drive-history` | Contract |
| --- | --- |
| `GET /catalogue` | `HistoryCatalogue`: eligible epoch scopes, exact identities, prior group assignments, excluded-source reasons, groups |
| `GET` | `HistoryIndex`: saved baseline/run summaries |
| `POST /partitions` | `HistoryPartitionRequest` → immutable `HistoryPartition` |
| `POST /baselines` | `HistoryBaselineRequest` → `AcceptedBaseline` |
| `GET /baselines/{id}` | accepted baseline |
| `POST /baselines/{id}/comparisons` | `HistoryComparisonRequest` → immutable `HistoryComparison` |
| `GET /comparisons/{id}` | saved comparison including baseline snapshot |

Creating a group uses an exact-hash source anchor. Accepting references requires
an observed-reference acknowledgment; adding targets requires an unchanged
configuration acknowledgment. These record operator declarations, not proof.
The backend derives evidence from bytes, never from client-provided metrics.
Incompatible identities/configurations are rejected; insufficient target support
is retained as explicit abstention. Candidate failures do not hide valid sources.

Parent owns contracts, persistence, APIs, demo and gate integration. Isolated
workers own method implementation, the desktop/tablet history view, and
independent adversarial controls. No worker edits a sibling worktree. Contracts
and generated types precede dependent changes; atomic claims and repository
tickets record ownership. Non-author review is mandatory for method/store/gate
changes, followed by one clean locked integration QA run.

## Desktop/tablet workflow

Open **Drive history**. Declare an unchanged configuration group using a
recorded epoch, a label, an operator name and the reason for grouping the data.
Select one epoch/window from each of at least three distinct recordings, name
the reference, give its rationale and explicitly accept it as observed evidence.
The backend refuses incompatible recordings or insufficient shared reference
support rather than silently dropping a selected recording.

Choose later recordings from the same group and save a comparison. Reopen it
from the saved-comparison selector. Pick a block and recording to inspect
matched and unmatched changes, the reference range and middle 50%, time coverage,
missing conditions, exact values and provenance. Points do not interpolate
between drives. An unsupported target remains selectable with an absent matched
value. Blue/purple distinguish measures; they do not encode battery health.
Tablet block selectors have at least 44 × 44 CSS-pixel targets and scroll within
the chart when needed. A keyboard-accessible block selector reaches every block.

## Reproducible synthetic demonstration

Use a fresh output directory after the repository bootstrap:

```bash
.venv/bin/python scripts/demo_drive_history.py --out output/history-demo
.venv/bin/toyotascan serve --sessions output/history-demo/sessions
```

Open **Drive history**, then the saved comparison. The demo invents coherent
synthetic block observations and reanalyses them from preserved raw files. It is
not an adapter capture or evidence of a vehicle protocol. Existing event and
battery replay controls remain separate required stages in the full QA gate.

| Block 9 control | Matched change | Unmatched change |
| --- | ---: | ---: |
| Mostly low-current driving | 0 mV | −8 mV |
| Mostly higher-current driving | 0 mV | +8 mV |
| Invented shift within both fixed cells | +8 mV | +8 mV |
| Missing one mandatory reference cell | Absent | −10 mV |

Three reference scores are 18, 20 and 22 mV: center 20, sample SD 2. All four
targets retain their full 10-second denominators. The missing-cell target has
100% time in an available reference cell, but still lacks the other mandatory
cell; time coverage alone does not establish support. Sixteen controls include
configuration/self/partition rejection, target order/appending invariance,
unchanged raw bytes, exact restoration and raw reanalysis equality.

The full gate validates retained artifact bytes, independently checks these
numbers, re-derives the result, verifies every archive-restored file, and seeds
the browser with eight raw recordings only. Browser tests create declarations
and results through real authenticated APIs. Log deletion/change after validator
handoff and altered browser inputs invalidate final acceptance.

## Review and acceptance evidence

Independent reviews and executable controls led to these corrections:

- Reference-only weights and one vote per distinct recording replaced the
  prototype's target-dependent weighting and duplicate votes.
- Restore now shares the history lock, preflights the linked graph, and publishes
  complete files in dependency order. Tests pause publication, compete from
  another reader/backup, interrupt writes and retry restoration.
- The demo gate compares the actual archive's complete restored file map, so a
  rehashed archive missing a source or unused declaration cannot pass.
- Final QA binds command logs after validator handoff and every seeded browser
  source to the validated demo snapshot.
- Active replay source identity is guarded explicitly. Full recording bounds
  include durable event markers while duplicate-acquisition fingerprints ignore
  user/derived annotations.
- Tablet target sizes and saved-source provenance wording were reviewed from
  real desktop/tablet screenshots; physical-device ergonomics remain untested.

Focused worker checks and prototype review artifacts are distinct from the
complete integration acceptance below.

## Accepted integration — 2026-11-30 UTC

The complete `./dev qa` gate passed on clean revision
`4bcf22cec4973a4c6a5858e25776e0935360c127` of
`integration/collaboration-events`. All **27 required stages passed** with
unchanged source and installed dependencies: **740 pytest tests plus nine
subtests, 44 Vitest tests and 88 Playwright tests**, with no failures, skips or
flaky browser results. Schema/type/build comparisons, event and battery replay
controls, the 16-check multi-drive history demonstration, restored-archive
validation and the automated UX rubric passed.

The [full manifest](../output/qa/2026-11-30T210818.093727Z-4bcf22cec497-3edb25e7/manifest.json)
has SHA-256 `3213ec79ed1e7726cea10b2776cd48a92e02048b8fd1d51692160e63b67e3c68`.
The integrator independently rehashed **1,347 artifacts**, including every command
log, both validated demo snapshots and all eight original browser recordings.
The [verification record](../output/qa/ar10-reviews/accepted-artifact-verification.json),
[history result](../output/qa/2026-11-30T210818.093727Z-4bcf22cec497-3edb25e7/history-demo/result.json)
and [browser report](../output/qa/2026-11-30T210818.093727Z-4bcf22cec497-3edb25e7/playwright.json)
retain exact evidence. Desktop/tablet screenshots are under that run's `previews/`.

Three isolated workers contributed the method, history interface and independent
controls. Non-author evidence includes 55 focused method tests, 94 independent
controls and a separate 35-test gate review. The [review-copy manifest](../output/qa/ar10-reviews/independent/copies.json)
binds 30 retained files to the original worker artifacts, including pre-fix
counterexamples. The final independent restore review's five source hashes
[match the integrated files](../output/qa/ar10-reviews/review-source-binding.json).
The contributor-owned prototype remains unchanged at `ae530af`; unrelated
features were not merged. All six tickets are closed and claims/registrations
released; worker branches/worktrees are preserved.

This acceptance entry and ticket closure are metadata after the tested revision;
they do not claim another full run on the later metadata commit. Fresh U1
comprehension remains `not_run`. Physical tablet ergonomics, WiCAN/vehicle
qualification, battery-health validation and large-history performance/retention
benchmarks (AR19) remain separate work. Catalogue discovery currently scans
recorded files; this milestone does not claim scale results. No health, capacity,
remaining-life, causation or real-vehicle compatibility claim is enabled.
