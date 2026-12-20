# Next development session

The original offline foundation is complete: roadmap B01–B17 and the B34 licensing review. A synthetic vehicle drives the full path from policy through framing, scheduling, decoding, rules, recording and replay to the dashboard served by `toyotascan serve`. The owner has now expanded the goal to a complete diagnostic platform for owners and independent mechanics equally. Read the [expanded research brief](17-expanded-platform-research.md) and [AR roadmap](22-advanced-research-roadmap.md) alongside the existing [dashboard notes](14-dashboard-and-offline.md).

## Next independent engineering work

AR01–AR04 and the initial persistent diagnostic-case workflow are complete over offline evidence. Start with the [drive review and cases guide](25-drive-review-and-cases.md): the `full_trip` example covers cold start, explicit READY with a stopped engine, changing load, a connection gap and a second epoch. Its normal comparison and invented battery-deviation windows can be attached to a saved case. No automotive health or compatibility claim is enabled.

AR05/AR06 now include capture-plan audits, bounded event windows and event-to-case evidence. Start with [contributing](../CONTRIBUTING.md), `./dev tickets ready`, and the [event demonstration](27-event-capture.md). Check the clean-revision QA manifest before treating an integration as accepted; failed or incomplete worker runs are not a release gate.

AR07 adds [battery investigations](28-battery-investigation.md): block residuals, exploratory load response, separate thermal coverage, synchronized plots and immutable case comparisons. Its acceptance record distinguishes focused checks from the final integrated gate. All methods remain synthetic research; no battery-health, capacity or remaining-life claim is enabled.

AR10 now implements [longitudinal baselines and drive history](30-drive-history.md), with explicit observed-reference acceptance, fixed reference-only conditions/weights, descriptive recording variability, strict source/configuration/manual-group isolation, and visible abstention. Its synthetic demonstration separates changed driving mix from a matched change and reproduces saved evidence after restoration. Check its acceptance entry before treating the integration as accepted; hardware compatibility and battery health remain unqualified.

**AR11 maintenance and repair history is accepted** at clean revision `06e76c6`.
Its [guide and acceptance record](31-maintenance-history.md) covers evidence-linked
observations, occurrence versus entry time, quantity basis, immutable corrections
and retractions, and explicit configuration transitions that preserve old results.
All 30 QA stages passed; the independent audit rehashed 1,493 artifacts. All six
AR11 tickets are closed, with worker claims/registrations released and worktrees
preserved. The contributor prototype informed reviewed ideas without a wholesale
merge; its branch remains untouched.

**AR12 versioned diagnostic investigations is accepted** at clean revision
`e5d4428`. The [guide and acceptance record](32-diagnostic-investigations.md)
covers competing hypotheses, all three evidence stances, recorded test plans,
inconclusive/not-performed outcomes, immutable revisions, exact evidence and
captured maintenance checkpoints. Later context never rewrites prior reasoning.
All 33 gate stages passed: 1,096 Python tests plus 9 subtests, 69 frontend tests,
and 92 browser tests. An independent audit verified all 1,585 published artifacts.
All six AR12 tickets are closed; claims/registrations are released and all
worktrees are preserved. The earlier navigation failure remains recorded.

**AR13 unified diagnostic workspace is accepted** at clean tested revision
`d6b33ff`. The [workspace guide and acceptance record](33-unified-workspace.md)
cover exact question/revision/source navigation, scoped drive charts, six evidence
kinds, owner/mechanic views, explicit current context and historical return.
All 33 gate stages passed: 1,184 Python tests plus 9 subtests, 87 frontend tests,
and 94 browser tests. Parent and independent audit verified all 1,627 artifacts.
The retained first full-run timeout led to on-demand evidence catalogue loading;
large-store controls preserve all 159 recordings and the original 90-second limit.
All six AR13 tickets are closed; claims/registrations released and worktrees kept.

The [bounded AR08 engine investigation](34-engine-operation.md) covers recorded
coolant and RPM, READY state, time coverage and gaps in one connection epoch.
Calculated load, fueling and combustion are unavailable. Check its acceptance
record before relying on this build. The [WiCAN software review](35-wican-projects.md)
identifies independent transport tests and trip-analysis examples. A future
offline test could exercise HTTP responses from a local fixture once the
firmware interface is known. Keep EX05 open until hardware checks take place.

Vehicle qualification, causal repair-effect reports, customer isolation and
agent/vehicle execution remain separate. The single read-only acquisition owner,
record-only plans and disabled vehicle-health claims remain unchanged.

The [five arithmetic experiments](research/method-feasibility-results.json) define initial negative controls. The [42-capability inventory](research/advanced-capabilities.csv) and [18-experiment ledger](research/experiments.csv) specify later validation. Agent implementation follows evidence contracts and has no vehicle-execution tools. This work can proceed while hardware and optional human feedback are pending.

## Before hardware: owner actions

1. **G3 is validated by agents (optional human check).** The owner chose agent-based validation (D23). The [UX rubric](24-ux-rubric.md) and its naive-reader comprehension rounds stand in for the walkthrough. Run the complete automated suite after UI changes with `./dev qa`; conduct and record a separate fresh U1 comprehension round when claiming broader UX acceptance. The automated gate does not consume stale or private prior U1 results.
   - Optional: the [owner walkthrough kit](14-dashboard-and-offline.md#owner-walkthrough-kit-g3) still works if a person wants to try it, including the `adb reverse` setup for a physical Android tablet. Touch targets have passed only on emulated devices, and the agents cannot judge glare or arm's-length legibility.
   - Plan a human check before the first vehicle release (G6).
2. **Read the G1/G2 gate record.** See [gate reviews](16-gate-reviews.md): verdicts, the eight fixed defects and the notes carried into hardware qualification (D20).
3. **Pre-hardware facts.** Resolve the host OS, the battery replacement history, and access to an independent reference tool and the 2010 repair information.
4. **License decision.** Keep the project private or choose a license ([B34 review](15-licensing-and-data.md)).

## When the WiCAN arrives (H1, B18)

- Record the SKU, hardware revision, firmware and settings (B18).
- Write a **qualification profile** containing only generic reads with reviewed routes. Creating it is a deliberate review step; none exists yet. Then point `ElmTransport` + `TcpStream` at the adapter and record every session.
- The coordinator already handles what the first car sessions will exercise:
  - ignition off (`vehicle_unresponsive`/`vehicle_responsive`);
  - identity mismatch (generic mode);
  - adapter errors;
  - reconnects;
  - recording failure.
- Compare its event log with what happened at the car.
- Check the gate-review notes on the real adapter. Confirm that an interrupt byte stops a running command, and that `ATI` answers with a stable identity. Decide whether to keep echo off.

## Rules that still apply

- Do not promote planning examples or simulator identifiers into a vehicle profile. The simulator's `7E6/7EE` route, `22 FD01–FD04` identifiers (including READY), `SIMCAL-*` calibration IDs and `SYNTHVN0000000001` VIN are invented.
- Enhanced addresses and formulas remain candidates until cross-validated. The 2012–2017 OBDb battery entries are not 2010 support, and firmware 6 API routes are not a stable 4.52 contract.
- The demonstration rule thresholds are illustrative. A validated rule set needs a sourced basis per threshold, and inputs must be cross-validated before any assessment can leave `unknown`.
