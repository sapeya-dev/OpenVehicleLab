# Battery investigation workspace (AR07)

This milestone adds offline battery investigation to recorded drives and saved cases. It uses the accepted event/case foundation. The contributor prototype at `7ecfbcc` is a source of reviewed ideas; unrelated AR work is not integrated. Physical vehicle qualification, SOH/capacity, individual module measurements and laboratory resistance are outside this milestone's claims.

## Frozen implementation contract

`battery_records.py` defines immutable, finite, versioned models. All scopes are half-open intervals in one session and connection epoch. The full requested duration is every coverage denominator. Computations use original eligible intervals; bounded chart output explicitly reports truncation and never bridges gaps. Every report carries the exact raw snapshot hash, integrity, source mode, configuration and method version.

The engine exports:

```python
investigate_battery(path: Path, scope: BatteryScope, expected_sha256: str | None = None,
                    *, max_intervals: int = 2000) -> BatteryInvestigation
compare_battery(comparison: BatteryInvestigation, symptom: BatteryInvestigation) -> BatteryComparison
```

The first method requires explicit synthetic provenance and synthetic atomic sweeps, exact positions for the reviewed 17-block simulation profile, consistent timestamps, finite canonical units and shortest-input freshness. A short response span alone cannot establish ECU snapshot atomicity. Invalid or unsupported inputs yield explicit exclusions/absences or reject a corrupt/incompatible source. Nothing is silently repaired.

Residuals compare each block with the median of its own coherent sweep. Means and load-response fits use eligible duration, with charging, discharging and rest separated. Load-response cohorts additionally separate SOC and thermal bands, require enough eligible duration and current variation, and disclose fit error and limitations. They are relative exploratory responses, never internal resistance or health. No outlier-to-failed-block classifier is added. Thermal spread and battery-minus-intake have distinct coverage because their required channels differ.

Case comparison matches direction/current/SOC/temperature bands and uses the smaller eligible duration in each shared stratum. It reports common support and each window's supported fraction; insufficient support produces reasons and no comparative values. These coarse bands are exploratory conditioning, not proof that all confounding is removed or calibrated statistical confidence.

### Method parameters and interpretation

Version `battery-investigation-1` uses the following software eligibility parameters. They were chosen for controlled synthetic investigation; they are not Toyota limits.

| Parameter | Value / behavior |
| --- | --- |
| Direction and current bands | Rest within ±2 A; separate charge/discharge, magnitude bands 2–10, 10–30 and 30+ A |
| Context bands | SOC in 10 percentage-point bands; mean TB1–TB4 temperature in 5 °C bands |
| Residual summary | At least 1 eligible second; duration-weighted mean and observed extrema |
| Relative response fit | At least 10 eligible seconds, 15 A current range and 25 A² duration-weighted current variance within one direction/SOC/temperature cohort |
| Fit disclosure | Slope in mV/A, eligible time, current range and fit RMSE; no confidence percentage or internal-resistance claim |
| Comparable case windows | Each shared stratum has at least 1 second; total common support at least 5 seconds and at least 10% of each requested window |
| Display limit | Default 2,000 original intervals per series; API maximum 4,000. Truncated prefixes are disclosed; all original eligible intervals still feed calculations. Select a shorter window for more chart detail. |

Each held voltage interval ends at the shortest block freshness deadline, next observation, recording break or requested/epoch boundary. Same-time orphan blocks, duplicate positions, inconsistent exchanges/timestamps and unqualified atomicity are excluded. The 250 ms span check is only an additional consistency/rejection control after synthetic atomicity is established. A single-response transport alone never qualifies a real ECU snapshot.

The heatmap shows signed deviation from that sweep's median using blue/purple colors and exact cursor values. It cannot identify a failed block: if most blocks move together, the reference moves too. Charge/discharge, SOC and thermal matching reduce some condition differences but do not establish causation or a healthy reference pack.

## API and UI integration

All routes use the existing local authentication and source-recording guard. There is no new acquisition path.

| Route | Contract |
| --- | --- |
| `GET /api/v1/sessions/{id}/battery-investigation?connection_epoch=1&start_ns=0&end_ns=10000000000&expected_sha256=...` | `BatteryInvestigation`; epoch required; start/end may be omitted together to select the complete epoch. Optional expected hash binds a previously loaded drive. Reject running/stale/replay IDs as acquisition sources. |
| `POST /api/v1/cases/{id}/battery-investigation` with `{}` | Compute both existing case windows against their saved raw hashes, compare, persist and return `BatteryCaseEvidence`. Requires compatible configurations; no replacement of existing case bytes. |
| `GET /api/v1/cases/{id}/battery-investigation` | `{analyses: BatteryCaseEvidence[]}`; validate stored hashes, source/window associations and case identity. |

Reports are attached as immutable `case-battery/*.battery-case.json` sidecars and included in backups. No case-v1 schema/ID migration is needed. The dashboard lives within Drive review: choose the connection epoch or an event interval, inspect synchronized residual/voltage/current/SOC/thermal charts, and analyze an existing comparison/symptom case. Owner explanations and mechanic details use the same evidence. Selection, color legends, gaps, chart truncation and absent calculations must remain clear on laptop/tablet and to keyboard users.

Saved attachments retain the source snapshot and method used when computed. Reopening verifies their content digest and association with the saved case; computing again also requires the present raw files to match the case's original hashes. An attachment is historical evidence, not a claim that the car or source files are currently unchanged.

## Reproducible demonstration

```bash
./dev bootstrap
.venv/bin/python scripts/demo_battery_case.py --out output/demos/my-battery-case
.venv/bin/toyotascan serve --sessions output/demos/my-battery-case/sessions
```

Choose a fresh output directory. The script records two fixed-seed 140 s synthetic sessions with wall origins ten minutes apart: ordinary behavior and an invented block deviation. Each has a manual event at 80 s. The saved case compares 55–105 s inside those recorded event windows, preserving all source and case hashes. It creates a battery attachment, replays complete measurements/sweeps/events, backs up, restores and reanalyzes. Replay equality preserves each record type's order and all fields except the intentional replay source-mode label. Re-normalization may emit exchange-derived records before a same-time event, so cross-type emission order is not an equality claim. `result.json` contains twelve explicit checks and hashes of all demonstration artifacts. It proves software reproducibility, not automotive diagnostic accuracy.

In **Drive review**, load a recorded session, choose an epoch or an event interval, and request its battery investigation. Select a block and move the shared cursor across the heatmap and charts; gaps remain empty. Save the comparison/symptom windows as a case, compute its battery comparison, and reopen the case to inspect the saved evidence. The analysis is on demand and does not change acquisition rates.

For JSON-only use, `toyotascan battery-pack RECORDING --epoch 1 --out NEW_FILE.json` analyzes one complete epoch; optional `--start-ns` and `--end-ns` select a window. It refuses to overwrite an existing output. The full `./dev qa` gate runs both event and battery demonstrations in fresh directories. A separate battery-evidence stage requires every named check to be literally true, validates source/case/attachment references and artifact hashes, and retains that exact artifact snapshot through final acceptance.

## Review and acceptance

Local tickets `ts-ar07-00` through `ts-ar07-05` own contracts, numerical methods, API/store, UI, independent controls and final acceptance. Independent prototype review identified sample-density bias, insufficient block/atomicity validation, parse/rehash races and conflated thermal coverage. The integrated implementation addresses these with retained source snapshots, coherent synthetic sweeps, duration weighting, separate eligible intervals and explicit abstention. The 43 method/property tests, eight runtime controls and 74 independently authored adversarial controls are included in full QA.

Review also corrected case-switch display provenance, missing demonstration-artifact checks, incomplete replay equality and a validator-to-runner handoff race. An acceptance run exposed a pre-existing claim token that could begin with a CLI option marker; new tokens preserve 256 random bits using hex, and existing token verification remains compatible. Browser integration distinguished the battery scope label from the event notice and made the E1 layout test wait for its rendered finding without changing its viewport limits. [Independent review records](../output/qa/ar07-reviews/independent/copies.json) preserve the executed counterexamples, approvals and UI handoffs with hashes.

## Accepted integration — 2026-11-30 UTC

The complete `./dev qa` gate passed on clean revision `448844c4eceaf9b6ea46fcf49a1e39bc133cd6aa` of `integration/collaboration-events`. All **24 required stages** passed: **553 pytest tests plus nine subtests, 35 Vitest tests and 86 Playwright tests**, schema/type/build comparisons, both demonstrations and the automated UX rubric. Browser results contain zero failures, skips or flaky results. Source and installed dependencies remained unchanged.

The [full manifest](../output/qa/2026-11-30T094447.446902Z-448844c4ecea-5f6ed32f/manifest.json) has SHA-256 `aeef4bf8faf0e123630d980ae1362d3cb8e9365c966b8bdd04348b7a314359f7`. The integrator independently rehashed all **1,252 recorded artifacts**; [verification record](../output/qa/ar07-reviews/accepted-artifact-verification.json). [Desktop](../output/qa/2026-11-30T094447.446902Z-448844c4ecea-5f6ed32f/previews/battery-investigation-desktop.png) and [tablet](../output/qa/2026-11-30T094447.446902Z-448844c4ecea-5f6ed32f/previews/battery-case-tablet.png) screenshots accompany the [browser report](../output/qa/2026-11-30T094447.446902Z-448844c4ecea-5f6ed32f/playwright.json).

All twelve [battery demonstration checks](../output/qa/2026-11-30T094447.446902Z-448844c4ecea-5f6ed32f/battery-demo/result.json) passed, alongside the nine-check event demonstration. The battery comparison has 49.286864345 s of common support across three matched condition bands, covering 98.57372869% of each requested 50 s window. The invented block response is visible, raw/case bytes remain unchanged, full replay evidence is preserved under the declared ordering rule, and restored analysis and event links match. These are reproducibility results for synthetic inputs.

Earlier acceptance attempts remain preserved: the [interrupted gate-review run](../output/qa/2026-11-30T091708.584180Z-f2d39f5285a8-0fc60faa/manifest.json), the [claim-token failure](../output/qa/2026-11-30T092313.057688Z-1c36342aabde-1f8469d0/manifest.json), and the [two browser integration failures](../output/qa/2026-11-30T092800.967580Z-b8300025d301-7b022e9b/manifest.json). Corrections were reviewed and tested before the accepted run; no failed result or numerical/visual baseline was silently replaced.

All six milestone tickets are closed. Workers released claims and the integrator closed registrations while preserving branches/worktrees and excluding unrelated contributor work. Acceptance notes and ticket closure are metadata recorded after the tested revision; they do not imply a second full run on the metadata commit. U1 comprehension remains **`not_run`**. Physical tablet ergonomics, WiCAN commissioning and 2010 Camry signal qualification remain separate gates; no battery-health, capacity, remaining-life or live-vehicle compatibility claim is enabled. The proposed next bounded slice is [AR10 longitudinal baselines](10-next-session.md).
