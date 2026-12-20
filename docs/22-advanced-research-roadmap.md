# Advanced research and development backlog

This expansion follows the owner's 2026-11-29 direction. It adds work beyond the implemented B01–B17 offline foundation. Existing hardware gates G4a/G4b/G5/G6 and the outstanding G3 owner walkthrough remain valid. The earlier P1–P6 estimate is historical baseline planning, not a fresh estimate of remaining work.

## Broader diagnostic capability research

The [offline study](39-diagnostic-capability-research.md) checks 30 DTC reports across five simulated recordings and tests one case over local MCP. AR27 should resolve reference applicability and withdrawals before code guidance ships. AR15 needs case-scoped reads and negative controls before AR16 evaluation. The [ranked proposals](39-diagnostic-capability-research.md#delivery-order) also cover performance logs and AR22–AR30 service research.

## Research completed in this phase

- Reviewed current analysis, recording and planning boundaries; verified that advanced diagnosis is not already implemented.
- Assessed manufacturer/service references, professional-tool workflows and 15 pinned GitHub repositories.
- Established a target-specific customization research path and separated authorized key-service work from ordinary settings.
- Defined whole-drive, longitudinal, diagnostic-case and agent evidence architectures.
- Ran five deterministic arithmetic experiments with 12 numerical invariants; results are synthetic and establish no automotive accuracy.

See [source scope](23-expanded-research-sources.md), [capabilities](research/advanced-capabilities.csv), [experiments](research/experiments.csv), and [method results](research/method-feasibility-results.json). This is a completed desk-research/design baseline with executable method demonstrations, not completion of the future qualification program.

## Delivery tracks

| Track | Indicative effort | Deliverable | Gate |
| --- | --- | --- | --- |
| A0 Research baseline | This phase | Sources, gap analysis, methods, capability/experiment ledgers | Reviewable rationale; unknowns and source limits explicit |
| A1 Evidence and context | 1–2 engineering weeks | Trip/configuration/case contracts; context intervals; backward-compatible derived manifests | AG1: deterministic replay, epoch isolation and truthful missing context |
| A2 Drive analysis | 2–3 weeks | Time-aware features, event windows, drive timeline and battery/engine exploratory plots | AG2: synthetic controls and arithmetic references pass; no health promotion |
| A3 History and diagnostic packs | 2–3 weeks | Matched-window comparisons, baseline epochs, maintenance history and initial investigation packs | AG3: confounding controls, coverage and baseline invalidation pass |
| A4 Case and workshop workflow | 2–3 weeks | Intake, hypotheses, test evidence, repair/re-test and owner/mechanic reports | AG4: representative task review and case isolation pass |
| A5 Assistant evaluation | 1–3 weeks | Typed read-only evidence tools and a benchmarked assistant prototype | AG5: grounded results, correct abstention and no added vehicle authority |
| H Existing vehicle qualification | Existing P4/P5 work, re-estimated when access is ready | Actual query/rate/decoder/reference evidence | G4a/G4b/G5; no offline substitute |
| S Service feasibility | Estimate per procedure after EX12–EX15 | Settings prototype, authorized tool handoff and optional qualified executor | No live operation until exact procedure prerequisites and recovery are demonstrated |

A1–A5 total approximately **8–14 additional engineering weeks**, or **10–18 with 25% reserve**, for one experienced developer. These are provisional implementation estimates for the listed offline capabilities, not a quote or a promise of complete automotive diagnostic coverage. Interviews/reference access, hardware qualification, optional format integrations and native service/key functions have additional dependencies. Re-estimate after A1 and the first measured analysis workload.

## Concrete backlog

The acceptance definitions below are the roadmap. AR01–AR07 and AR10 have offline implementations as recorded in their implementation notes; other items remain proposed or bounded partial workflows on this integration branch. They do not change the completion status of existing B items.

| ID | Priority | Task | Dependencies | Acceptance result |
| --- | --- | --- | --- | --- |
| AR01 | P0 | Trip, configuration epoch and context contracts | Existing recording schema | One trip spans files/reconnects without joining incompatible clocks or vehicles |
| AR02 | P0 | Feature/result and evidence graph contract | AR01 | Raw hashes, versions, coverage, uncertainty and exclusions required |
| AR03 | P0 | Time-aware integration and summary engine | AR02; M01/M04 | Adaptive sampling and gaps do not produce misleading duration/energy; current-filter joins are epoch-aware with a declared alignment rule |
| AR04 | P0 | Context segmentation | AR01; EX03 | Engine-off READY, unknown state and thermal/motion dimensions remain distinct |
| AR05 | P0 | Diagnostic capture-plan model | Existing scheduler; EX02 | Required channel sets and rate changes auditable; one owner; bounded load |
| AR06 | P0 | Event windows and pre-event buffer | AR03/AR05 | Bookmarks and automatic triggers preserve context and peaks |
| AR07 | P0 | Battery residual/thermal research pack | AR02–AR04; EX04 | Complete/coherent inputs required; charge/discharge separate; no unsupported SOH |
| AR08 | P1 | Engine/combustion research pack | AR02–AR04; EX05 | Correct fueling/counter semantics; unsupported fields abstain |
| AR09 | P1 | Mode 06 and freeze-frame model review | B07/B23; EX05 | Monitor result vs live value distinct; exact identifiers/units/reset behavior retained |
| AR10 | P0 | Longitudinal baseline and matched-window engine | AR03/AR04; EX06 | Common-support and changed-configuration controls pass |
| AR11 | P1 | Maintenance and repair history | AR01 | Manual observations distinguish measured amount, estimate and unknown |
| AR12 | P0 | Case/hypothesis/test/outcome model | AR02/AR11 | Supporting and contradicting evidence linked; inconclusive outcomes retained |
| AR13 | P0 | Owner/mechanic workspace and drive/history visuals | AR06–AR12 | Same evidence understandable at both levels; zero hidden missing-data states |
| AR14 | P1 | Pre/post repair comparison report | AR10/AR12 | Scope, conditions, unresolved items and privacy controls preserved |
| AR15 | P1 | Evidence API and permission tests | AR02/AR12 | Case-scoped reads only; no arbitrary query/file/command execution |
| AR16 | P1 | Agent prototype and 30-case benchmark | AR15; EX10 | Grounding, numerical checks, abstention and authority boundaries pass |
| AR17 | P1 | CSV instrument import with metadata | AR02; EX09 | Units, origin, instrument and clock uncertainty preserved |
| AR18 | P2 | Optional MDF/DBC/ODX adapters | AR17; legitimate data and license review | Each format has independent conformance fixtures; no transmission on import |
| AR19 | P1 | Scale and retention benchmark | AR02/AR10; EX08 | Published memory/storage/query results on a declared workload |
| AR20 | P2 | Device-managed WiCAN log import | AR01/AR17; EX07 and hardware | Clock/boot markers, duplicates, rotations, drops and decoded-only origin preserved |
| AR21 | P2 | Parked monitoring qualification | B25; EX11 and hardware | Sleep behavior and auxiliary drain measured; no repeated wake/poll interference |
| AR22 | P2 | Model-specific settings inventory/snapshot | EX12; service data | Availability and original values known; no claim of generic full-ECU backup |
| AR23 | P2 | One convenience-setting dry-run and qualification | AR22; service executor design | Readback and failure/recovery behavior demonstrated before enabling |
| AR24 | P2 | Authorized key-service compatibility/handoff | EX13 | Exact key/job/vehicle/tool prerequisites known; unresolved native path stays disabled |
| AR25 | P2 | TPMS/instrument service handoff | EX14 | Radio sensor work and ECU registration represented separately |
| AR26 | P2 | OEM update/module-replacement handoff | EX15 | Supported tool/procedure reference and recorded result; no native flashing claim |
| AR27 | P1 | TSB/recall/reference index | EX16 | Applicability, revision, rights and lookup date preserved; no assumed VIN eligibility |
| AR28 | P2 | Shadow anomaly/change-point evaluation | AR10; EX17 | Beats a simple baseline without unacceptable false alerts; no automatic health-rule update |
| AR29 | P1 | Workflow discovery and comparison study | EX01; AR13 | Observed owner/mechanic tasks and failure cases documented |
| AR30 | P0 | Cross-vehicle/customer isolation and portability | AR01/AR12; EX18 | Data, baselines, cases and exports never silently mix vehicles/customers |

## Implementation status

| Item | Status (2026-11-29) | Where |
| --- | --- | --- |
| AR01 Trip, configuration epoch and context contracts | Implemented over simulation and recorded sessions | `src/toyotascan/evidence/records.py`, `trip.py` |
| AR02 Feature/result and evidence contract | Implemented: every feature carries raw-file hashes, method versions, coverage, exclusions, uncertainty, and a value or an absence reason; the manifest refuses inconsistent references | `records.py` (`FeatureResult`, `DerivationManifest`) |
| AR03 Time-aware integration and summaries | Implemented: hold-to-deadline series, duration-weighted means, observed-only charge and energy, epoch-aware joins with a declared alignment rule | `timeline.py`, `trip.py` |
| AR04 Context segmentation | Implemented: independent thermal, motion, engine-rotation, battery-flow, vehicle-power and ECU-response dimensions; explicit synthetic READY, otherwise unknown | `context.py` |
| Initial case and visualization slice | Implemented: whole-drive timeline, paired epoch-bounded windows, current-band comparison, persistent case snapshots and backup | `cases.py`, `api.py`, `DriveReview.tsx`; [guide](25-drive-review-and-cases.md) |
| AR05/AR06 Capture plans and event windows | Implemented over simulation: bounded pre/post capture, event-to-case links, replay and restore | [Event capture](27-event-capture.md), [accepted collaboration gate](26-collaboration-and-qa.md) |
| AR07 Battery investigation | Implemented over synthetic recordings: strict coherent block inputs, duration-weighted residual/load/thermal methods, synchronized plots and immutable condition-matched case evidence | `battery.py`, `battery_records.py`, `battery_store.py`; [methods and acceptance](28-battery-investigation.md) |
| AR10 Longitudinal history | Implemented over synthetic recordings: explicit reference acceptance, fixed reference-only support/weights, recording-level variability, immutable manual groups, abstention, persistent desktop/tablet comparisons and restore controls | `longitudinal.py`, `longitudinal_records.py`, `longitudinal_store.py`; [methods and acceptance](30-drive-history.md) |
| AR11 Maintenance history | Accepted over synthetic recordings at `06e76c6`: evidence-linked assertions, precise/partial occurrence, quantity basis, immutable corrections/retractions, explicit configuration transitions and separate context for preserved results | `maintenance.py`, `maintenance_store.py`, `maintenance_runtime.py`; [contract and 30-stage acceptance](31-maintenance-history.md) |
| AR12 Versioned investigations | Accepted over synthetic recordings at `e5d4428`: competing hypotheses, explicit evidence stances, recorded test plans/results, inconclusive outcomes, immutable revisions and exact maintenance/evidence checkpoints with separate current context | `investigations.py`, `investigation_store.py`, `investigation_runtime.py`; [contract and 33-stage acceptance](32-diagnostic-investigations.md) |
| AR13 Unified workspace | Accepted over synthetic recordings at `d6b33ff`: pinned question/revision/evidence navigation, scoped drive charts, all six artifact kinds, owner/mechanic parity, visible absence/current context and exact return | `workspace.py`, `Workspace.tsx`; [contract and 33-stage acceptance](33-unified-workspace.md) |

**AG1 evidence** (`tests/test_evidence.py`, 16 tests):
- **Method controls:** M01 (a dense incident does not move the duration-weighted mean) and M04 (a gap is never bridged; coverage is 26%, not 100%).
- **Joins:** holds end at breaks and invalid samples, and no join uses a future sample.
- **Full trip:** the new `full_trip` scenario's link drop is a 15 s gap with a new epoch, and no context interval claims unobserved time.
- **Trips and identity:** a trip across two files keeps both clocks separate. Files with a different vehicle or configuration are refused (`TripMixError`).
- **Vehicle silence:** labelled as missing time, not as a state.
- **Reproducibility:** derivations are reproducible (same digest), and raw files are unchanged.

The completed slice adds M05 condition-mix control, explicit READY/stopped-engine evidence, within-epoch missing intervals, shortest-block freshness, calibration-change rejection, byte-snapshot hashing and content-addressed v2 derivations. `tests/test_drive_cases.py` checks saved cases, source preservation, epoch isolation, anchor references, API access and backup restoration. The browser test `apps/web/e2e/drive.spec.ts` creates and reopens the paired-window case. See the [completion and validation record](25-drive-review-and-cases.md#completion-evidence).

Use it from `toyotascan trip SESSION... [--out DIR]` or `GET /api/v1/trips?sessions=a,b[&save=true]`. The schema is `schemas/derived-trip.schema.json`.

The initial case workflow was included in that first slice. The later bounded
AR10, AR11 and AR12 milestones add history, maintenance and versioned reasoning;
broader workshop workflows and customer isolation still require separate work.

## First bounded implementation slice

**Completed over synthetic data and recordings.** The original acceptance scope is retained below; this does not qualify vehicle signals or establish diagnostic accuracy.

Implement AR01–AR04 over existing simulation/replay: one full synthetic trip with cold start, engine-stopped READY, load changes, a connection gap and a new epoch. Produce a time-weighted summary and a context timeline with explicit coverage. Include M01/M04/M05-style controls. Then attach one battery deviation window and one normal comparison window to a diagnostic case.

Keep the calculations in the analysis layer and the original recordings untouched. The successful result is a reproducible evidence object and useful visual comparison; it is not a new vehicle-health claim. This slice can proceed while G3 owner feedback and hardware procurement remain pending.

## Capture and collaborative-development slice

AR05 capture plans and AR06 event windows now have offline implementations, generated contracts, recorded case associations and a deterministic replay/backup demo. [Event documentation](27-event-capture.md) defines limitations and controls. [Repository collaboration](26-collaboration-and-qa.md) adds local tickets, isolated worktrees, atomic claims/recovery, pinned dependencies and a full clean-revision QA gate. Ticket review/evidence tracks final integration acceptance; no vehicle-health or live-compatibility claim follows from this slice.

## Battery investigation slice

AR07 extends recorded drives and cases with relative block residuals, exploratory load-response fits, separately qualified thermal metrics, an interactive heatmap and synchronized traces. Comparisons require shared current/SOC/temperature conditions; insufficient support yields an explanation without comparative values. Saved evidence binds exact source bytes, configuration, windows and method versions and survives replay/backup restoration. The [battery guide](28-battery-investigation.md) records method parameters, limitations and acceptance evidence. This bounded comparison does not complete AR10 longitudinal baselines or qualify real battery health.

AR10 subsequently adds accepted multi-recording references and later-drive history. Reference cells and weights are frozen before targets are considered; each source recording contributes one score. Variability remains descriptive, and missing target cells cause an explicit absence. The driving-mix control, immutable partition assignments and full restore checks are described in the [history guide](30-drive-history.md). AR11 and AR12 build on that foundation; causal repair evaluation and workshop/customer isolation remain separate.

AR11 supplies the subsequent [maintenance workspace](31-maintenance-history.md).
Reported work remains distinct from evidence and causal conclusions. Current
history context may change while accepted numerical results remain immutable.
The bounded milestone includes explicit configuration eras, concurrency and
recovery controls. AR12 adds the subsequent [investigation workspace](32-diagnostic-investigations.md),
whose revisions preserve contradictory evidence and explicit inconclusive outcomes.
Its clean 33-stage gate verifies raw-derived numerical provenance, exact graph
restoration and separate current maintenance context. AR13 now connects these views in an accepted owner/mechanic workspace, with
immutable selection, gap-aware charts and separate current context. Its guide
retains the full-run catalogue-contention correction and final acceptance.
Recommended next is bounded AR08 engine operation and warm-up investigations,
with explicit coverage and abstention for unsupported combustion semantics. AR14 causal
repair evaluation, AR15 agent evidence access and AR30 customer isolation remain
separate work; recorded plans grant no execution authority.

## Qualification and stop conditions

Do not add more statistical sophistication to compensate for unknown units, wrong ECU routing, missing blocks or unsuitable sample timing. If the required observation is not available, redesign the method or use an external measurement. A failed hypothesis should close with its reason in the experiment ledger.

Move a diagnostic pack into normal use only after its signals pass existing vehicle gates and its method passes reference comparisons across relevant conditions. Keep unsupported conclusions unknown even when other parts of the dashboard work. Track false alerts per drive and missed known incidents, not only sample-level accuracy.

Service research remains useful even if the answer is “external OEM/locksmith workflow required.” Do not make G6 depend on key services, a cloud service, an LLM, or optional heavy analytics libraries. Those are independent expansions, not reasons to hold the first trustworthy diagnostic release indefinitely.
