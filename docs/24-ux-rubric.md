# UX and feature rubric (agentic validation)

**Status (2026-11-29):** the owner chose agent-based validation for now ([decision D23](08-decisions-and-risks.md)). This rubric replaces the G3 owner walkthrough as the gate measure. A person can still do the walkthrough later, and its kit stays in the [dashboard notes](14-dashboard-and-offline.md#owner-walkthrough-kit-g3); it is no longer a blocker.

The rubric is one machine-readable file, `apps/web/e2e/rubric/rubric.json`. Every criterion has a method, a threshold and a critical flag. The checks live in `apps/web/e2e/rubric/`, and the scorecard script maps test results back to criteria.

**Pass rule:** every critical criterion passes, and the weighted score is at least 90%.

## How to run

```bash
npm --prefix apps/web run build
npm --prefix apps/web run rubric          # all browser checks, then the scorecard (output/rubric/scorecard.md)
npm --prefix apps/web run rubric:shots    # recapture the comprehension screenshots
# give the screenshots and questions to fresh agents (see Comprehension), save their answers, then:
npm --prefix apps/web run rubric:grade    # writes output/rubric/comprehension/comprehension.json, used by the scorecard
```

## Dimensions and criteria

| Dimension | Weight | Criteria | What it protects |
| --- | --- | --- | --- |
| T Truthfulness and interpretation | 30 | T1–T9, all critical | Mode always visible; no live claim, health score or SOC-as-health; stale values never read as current; findings show their basis and withheld assessment; no ranking from bad sweeps; each scenario's designed condition surfaces; no false alarms |
| E Task efficiency | 15 | E1–E6 | Attention on the first screen; block problem located in ≤ 2 interactions; explanation inline; bookmark and compare in ≤ 8; export in ≤ 2; every item links to its area |
| A Accessibility | 15 | A1 (critical) – A5 | axe-core WCAG 2.2 AA in light, dark and high contrast; keyboard and visible focus; reduced motion; 200% text; text equivalents |
| R Responsive and touch | 8 | R1–R3 | 320–1920 px without overflow; 44 px touch targets; phone landscape |
| P Performance | 8 | P1–P5 | First render < 1 s; bundle < 200 KB gzipped; no long tasks; bounded memory over 20 virtual minutes; fresh data age |
| S Resilience | 8 | S1 and S3 (critical), S2 | Stream loss shown and recovered; reload restores the picture; missed batches disclosed |
| D Data features | 8 | D1 and D6 (critical), D2–D5 | Redacted exports; complete report; bookmarks; readable compare; replay fidelity; honest fault-code flow |
| C Content clarity | 8 | C1–C5 | No internal ids or raw reason codes; units everywhere; the °F setting applies everywhere; empty states explain themselves |
| X Security | (in T/D) | X1 (critical) | Nothing leaves the computer; strict CSP |
| U Comprehension | gate | U1 (critical) | A naive reader interprets the screens correctly |

### Ground truth by scenario (T8)

Ground truth comes from each scenario's design in `simulator/scenarios.py`, not from the app's output.

| Scenario | Expected on screen |
| --- | --- |
| `normal` | Complete sweep, no attention items |
| `cold_start` | "Engine warming up" (informational) |
| `hot` | Coolant reading current; no alarm |
| `block_deviation` | Block spread item naming block 9 |
| `missing_block_15` | Sweep incomplete, block 15 |
| `wrong_topology_14` | 14 blocks reported versus 17 expected |
| `stale_thermal` | Temperature signals not current |
| `disconnect` | Reconnecting state; values not current |
| `stored_dtcs` | Codes after "Read fault codes"; stored-codes item |
| `elm_adversarial` | Incomplete sweeps shown as incomplete (ELM framing) |
| `overheat` | "Coolant temperature high" |
| `ignition_off` | "Vehicle not answering" |
| `unknown_calibration` | Identity mismatch; generic mode |
| `reversed_current` | "Current sign and SOC disagree" |
| `swapped_blocks` | Lowest block shown at position 10 |
| `sensor_discontinuity` | Sensor step on TB2 |
| `readiness_incomplete` | Monitors "not complete" after reading |
| `truncated_reply` | Incomplete sweeps shown |

## Comprehension (U1): the agent stand-in for the owner walkthrough

1. `npm run rubric:shots` captures eleven screens across ten scenarios into `output/rubric/shots/`, with `questions.json`.
2. Fresh agents with different personas (non-technical owner, hurried owner, careful DIY owner) answer from the images alone. They are told to read only the screenshots and the questions: no code, docs or answer key.
3. `scripts/comprehension-grade.mjs` grades the answers against `e2e/rubric/comprehension-key.json`. Multiple-choice answers must match. Free-text answers must match a pattern and must not match a forbidden reading (for example, SOC described as health). Questions on live versus simulation, stale versus current, and SOC versus health are critical.
4. Each agent's free-text notes on what confused it are treated as findings, the same way the failing checks are.

**Limits.** An agent reading a screenshot is not a person using the app. It cannot show that someone notices a change at a glance, misreads under stress, or understands the domain, and it reads small print more patiently than a hurried owner would. Multiple-choice options also give cues, which is why round 2 moved to open questions. Treat U1 as a strong screen-level check, not as proof of human understanding.

## Results log

### Rubric runs (weighted score; critical criteria not passing)

| Run | Build | Score | Result |
| --- | --- | --- | --- |
| Baseline | Before any rubric fixes | 71.9% | FAIL: A1, D6, U1 (U1 not yet run) |
| 2 | Harness and first product fixes | 88.6% | FAIL: A1, U1 |
| 3 | After accessibility, layout and wording fixes | 95.1% | FAIL: T1 (replay mode check), U1; P1 slow once |
| 4 | Comprehension round 1 fixes | 97.0% | FAIL: A1 (regression: a missing space in the battery temperature buttons' accessible names) |
| Final | All fixes below (round 3 fixes included) | 100.0% | **PASS**: all critical criteria pass; 80 browser checks pass, plus 211 Python and 20 frontend unit tests |

### Comprehension rounds (U1)

| Round | Questions | Result | What changed afterwards |
| --- | --- | --- | --- |
| 1 | 20 multiple choice × 3 agents | 60/60, 0 critical errors | Multiple choice cues the answer, so round 2 moved to open questions. Agent notes led to F1–F11 below |
| 2 | 22 (13 open) × 3 agents | 66/66, 0 critical errors (after fixing a grader pattern that marked "not how healthy it is" as a health claim) | Notes led to twelve wording and labelling fixes |
| 3 | Same 22 × 3 fresh agents | 66/66, 0 critical errors | Notes led to a server bug fix, a chart bug fix and a sweep display fix |

Round 3 ran on the build before its own fixes. Those fixes (stream batching, chart ordering, sweep display, wording) are covered by regression tests and the final rubric run; the recaptured screens were checked by eye, but no fourth agent round was run.

The answers, screenshots and grades for each round are kept in `output/rubric/comprehension/round*/` (git-ignored).

### Findings fixed

These were found by the rubric checks, by viewing the screenshots, or from the comprehension agents' notes, and each one changed the product:

| Area | Finding | Fix |
| --- | --- | --- |
| Truth | Stopped temperature signals ("missing", not "stale") raised no attention item | The item counts stale and missing signals: "N signals not current" (amber) |
| Truth | `elm_adversarial` ran with direct framing from the UI, so its adapter faults never happened | The server picks ELM framing when a scenario has adapter faults |
| Truth | During a disconnect the spread KPI still said "Complete sweep", and the reconnecting badge was green | Disconnect, epoch close and vehicle silence mark the sweep stale; the badge is amber |
| Truth | The data-age badge said "Data: just now" (green) while every reading was stale | Badge reads "No current readings" or "Some readings not current", amber; T4 checks it |
| Truth | No attention item named a lost connection | "Connection lost — reconnecting" item |
| Truth | Replayed values were labelled "Current", and the coverage panel said "current" | "Recorded value" (blue) and "recorded"; the header says "Recorded data" |
| Truth | "File integrity: verified" could read as "the data is accurate" | "File check: unaltered since recording (this says nothing about accuracy)" |
| Truth | **Server:** records left over from a session that just ended were sent under the next session's id, so a chart showed a point from the old clock | The stream sends one batch per session (regression test `test_flush_never_labels_old_records_with_the_new_session`) |
| Truth | Single-signal charts drew a line back across the chart when points arrived out of order; history from an ended session could merge into the new one | Charts sort single series; late history for another session is ignored (unit test) |
| Truth | A new battery sweep replaced the drawn pack before its blocks arrived, briefly showing blocks as "no data" | The previous sweep stays until the new one's blocks are in (unit test) |
| Content | Raw ids (`hv_battery.…`), reason codes (`no_response`), "degC" and Python list text appeared in prose | Plain names and reasons everywhere outside the engineering view; °F applies to differences too |
| Content | "Intake air" meant two different sensors on two tabs | "Engine intake air" and "Battery intake" |
| Content | Backlog ids such as "(B22)" in the coverage panel | Plain reasons |
| Content | "Not read this session" did not say the state was unknown; "generic mode" was unexplained | Both explained in place |
| Content | The connection-lost text promised last values, but the tiles show dashes | Wording matches what the tiles show |
| Content | Coverage said "Waiting for data" when car-specific readings were switched off by an identity mismatch | "Switched off: identity mismatch" |
| Visual | Battery temperature tiles had no status badge; charts kept looking current after signals stopped | Badges on every tile; lines visibly end where readings stopped |
| Visual | The chart legend showed "t: —" and blank values when not pointing at the chart | Readouts appear only while hovering or focusing the chart |
| Visual | The "Read fault codes" button looked like the selected tab; the "Not confirmed" chip and basis line were easy to skim past | Accent-coloured primary buttons; amber chip; larger basis text |
| Visual | A large gap between values and units on KPI tiles; a link broke mid-word | Removed the minimum value width; links no longer wrap mid-word |
| Accessibility | axe: accessible names did not contain the visible text; low amber contrast in light mode | Names start with the visible text; darker amber |
| Layout | The attention list was below the fold on phones; the header took 57% of a landscape phone screen | Attention above the KPIs; compact landscape header |
| Performance | A reload took 1.2–3.4 s to show data | Immutable, gzipped assets |

### Open notes (not fixed)

- Rule explanations written for mechanics ("verify the current sign convention and decoder") give an owner nothing to act on. Owners and mechanics have equal priority (D21), so an owner-level sentence per rule is a content task for the rules file.
- Fault codes are listed without meanings. Code descriptions need a licensed or self-written source ([licensing notes](15-licensing-and-data.md)).
- Agents noticed that values differ between tabs captured seconds apart. That is expected for live data, but a timestamp on each KPI would remove the doubt.
- "SOC", "ECU" and "PID" are used without explanation outside the engineering view.
