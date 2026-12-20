# Whole-drive evidence and initial diagnostic cases

This implementation completes the bounded drive/case slice described in [the advanced roadmap](22-advanced-research-roadmap.md). It extends the existing AR01–AR04 foundation with a dashboard workflow, explicit synthetic READY observations, a battery-deviation example and persistent diagnostic cases. It establishes software behavior over simulation and recordings; it establishes no Toyota compatibility or automotive diagnostic accuracy.

## Use the dashboard

Run `toyotascan serve` with the installed development environment. In **Sessions**, choose `full_trip`, a duration of **300 seconds**, recording enabled, and **20×** speed. Wait until the session finishes. Open **Drive review**, select that recording and choose **Analyze drive**.

The page shows eligible coverage, a duration-weighted coolant mean, time with the engine stopped while explicit READY is observed, separate context tracks and battery/current charts. A gap is drawn as unobserved time. State colors identify context; they are not diagnostic health colors. Expand Calculation evidence to inspect methods, coverage, exclusions and raw-file hashes.

For the original demonstration case:

1. Select connection epoch **1**, start **35 s**, end **45 s**, role **Comparison**, and label it “Normal synthetic comparison.” Attach the window.
2. Select epoch **2**, start **275 s**, end **285 s**, role **Symptom**, and label it “Invented block-9 deviation.” Attach that window.
3. Enter a case title, complaint, working hypothesis and proposed next test. Save the diagnostic case.
4. Inspect both window summaries, the common-current comparison and the aligned trace overlay. Reload the page and reopen the saved case to verify persistence.

The simulator introduces a −0.40 V offset on block 9 between 240 and 295 seconds. This is an invented voltage event, not a modeled failed battery or service threshold. The two example windows have comparable current bands; SOC and temperature remain visible limitations. “Comparison” is an operator-selected evidence role, not an automatic healthy baseline.

Alternatively, create a deterministic saved example in a **new** directory:

```bash
.venv/bin/python scripts/demo_drive_case.py output/previews/drive-slice-demo
.venv/bin/toyotascan serve --sessions output/previews/drive-slice-demo
```

The script creates the original recording, its derived manifest and a saved case. It refuses to reuse an existing destination. Open **Drive review**, analyze the saved drive and open “Synthetic whole-drive battery investigation.” The seed-1 example has an approximately **0.389 V** matched spread difference; this is a property of the invented event, not a diagnostic limit.

## Calculation and evidence contract

Raw session format v1 remains unchanged. Derived manifests are v2 and contain profile/calibration configuration identity, raw-file hashes, software and method versions, session/epoch boundaries, context intervals, features, uncertainty and exclusions. Existing v1 derivations are retained; reanalysis creates a separate v2 artifact from the original recordings.

Hashing and parsing use the same captured byte snapshot. Case-window and chart reads must match the derivation's raw hash. Window references include the preceding observations that can anchor held values at the window start, plus observations within the half-open interval.

Each signal uses its latest earlier valid sample, only inside its own session and connection epoch, until its next observation, freshness deadline or terminal event. Invalid observations end a hold. Means weight eligible duration. Integrals cover eligible held intervals and do not assert unknown total-trip energy or capacity. The old summary's low-current filter now also respects epochs, invalidation and causal timing.

Any-signal coverage means that at least one valid signal was fresh during the interval. It is not complete-system coverage. Each derived feature reports its own eligibility and exclusions. Context occurrence duration is distinct from the time over which that context could be assessed.

Trip wall-time bounds include recorded unobserved time after a final disconnect. A recording that stops while disconnected retains that tail as a missing interval and in the coverage denominator; no context interval or held value extends into it. Files whose recorded bounds overlap are rejected even if their eligible measurement intervals do not overlap.

READY is supplied through **invented simulation-only identifier `22 FD04`**, independent of RPM. Recordings without that observation have unknown vehicle power. ECU responsiveness is a separate context dimension, and rotation alone does not establish combustion or propulsion. The simulation profile remains ineligible for live use.

Battery aggregates require unique complete positions, the earliest contributing freshness deadline and atomic synthetic snapshots. A real vehicle's snapshot semantics remain unqualified; a complete-looking array alone cannot enable this analysis. Missing or unsupported evidence produces absent results, rather than a healthy zero.

A trip rejects duplicate identities, overlapping unaligned recordings, mixed configurations and mid-recording calibration changes. Corrupt/hash-mismatched files are refused. An unterminated recording may be analyzed only over its available evidence, with an explicit limitation. Clock timestamps are normalized to aware UTC; the session header supplies the wall-time mapping. Arbitrary device-clock correction/import remains future work.

## Case and comparison scope

The initial case captures a complaint, hypothesis, proposed next test, unresolved outcome, one symptom window and one comparison window. Each window belongs to exactly one session/epoch and references the source file, derivation hash, relevant exchanges and method. Windows cannot overlap or silently mix vehicle configurations. This is the first case workflow, not the full AR12 workshop/repair-history system.

The comparison computes duration-weighted spread within signed-current bands and gives shared bands equal weight. It reports the unmatched difference, matched difference, common bands and each window's common-support fraction. Both differences use intervals with eligible current and spread together. The UI separately shows paired coverage over the whole window and common support as a fraction of eligible paired time. No common support produces an absent matched result. This limited condition matching demonstrates the M05 control; it does not match temperature/SOC or establish a component diagnosis.

Charts use separate epoch series and explicit gaps. Display reduction preserves extrema and missing boundaries. Case overlays align to each selected window's start and use display-only interpolation between adjacent observed points; calculations retain the original eligible intervals. Horizontal alignment is not condition matching.

Cases and derivations are immutable snapshots addressed by their content. A new analysis or changed case content creates a different artifact; it never overwrites the original. Backups now include `cases/*.case.json` and `derived/*.derived.json` alongside raw sessions and bookmarks. Case files can contain private operator notes and should receive the same treatment as private recordings.

## Interfaces

| Interface | Result |
| --- | --- |
| `toyotascan trip SESSION... --out DIR` | Derive a trip and save a versioned, content-addressed sidecar |
| `GET /api/v1/trips?sessions=ID[,ID]` | Trip/context/features for finished recordings |
| `GET /api/v1/sessions/ID/drive-series` | Display traces with explicit epochs and raw-file identity |
| `POST /api/v1/cases` | Compute and save a case from two bounded window specifications |
| `GET /api/v1/cases` | Local case inventory |
| `GET /api/v1/cases/ID` | Validated stored case snapshot |

All API routes inherit the application's token and Host/Origin checks. No route accepts a filesystem path or vehicle command. Historical analysis reads recorded data; it does not start polling or change the live request policy. CLI recordings with operator-chosen filenames resolve by header identity; duplicate identities require resolution.

## Completion evidence

| Goal requirement | Authoritative implementation and validation |
| --- | --- |
| Trip/configuration/context contracts | `evidence/records.py`, `trip.py`; cross-file, duplicate, overlap, calibration and manifest-reference tests |
| Reproducible versioned evidence | Raw hashes, method versions and content-addressed derivations; unchanged-raw and repeat-digest tests |
| Time-weighted calculations and gaps | `evidence/timeline.py`; M01 density control, M04 gap control, invalidation and shortest-block-deadline tests |
| Epoch isolation and current alignment | Same-session/epoch holds, no future samples, legacy-filter regression and bounded-window rejection tests |
| Full synthetic trip | `full_trip`; cold start, explicit READY with stopped engine, changing current, disconnect/new epoch and injected block deviation |
| Useful visual comparison | Drive review timeline/charts and case overlay; browser workflow plus interpolation/gap unit test |
| Initial diagnostic case | Saved paired windows, hypotheses, next-test proposal, matched/current comparison and reopen/backup tests |
| Condition-mix control | M05: unchanged condition-specific behavior yields zero matched change despite a 0.12 V unmatched shift |
| No health or compatibility promotion | Synthetic labels and literal false health-claim fields; no live-enabled profile or added vehicle write path |

The validation record below reports executed checks; the broader EX01–EX18 research program remains pending where it needs participants, instruments or the car. Initial validation workload is a five-minute synthetic trip; long-term storage/performance qualification remains AR19.

## Validation record (2026-11-29)

- Backend: **247 passed** (`.venv/bin/pytest -o addopts='' -q`). This includes adaptive-sampling, missing-interval, condition-mix, epoch-isolation, trailing-disconnect, snapshot-hash, foreign-sweep rejection, case persistence and backup controls.
- Frontend unit tests: **21 passed** (`npm --prefix apps/web test`), including a comparison-overlay control that preserves missing boundaries.
- The deterministic demo script was executed. It produced a verified original recording, a versioned derivation and a saved case with one comparison window and one symptom window; the matched spread difference was **0.389083 V**, with both current-band common-support fractions equal to **1.0**.
- A bounded independent read-only worker reviewed the evidence calculations. Its findings were checked by the parent and addressed with code changes and regression tests. The worker report is not treated as test execution evidence.
- Production dashboard: TypeScript checking and Vite build passed; JSON Schemas and generated TypeScript contracts were refreshed.
- Browser regression: the complete run passed **80 of 81** checks. The remaining content check mistook the new `full_trip` scenario name for an internal reason code. After updating that scenario-name list, the failed check and the final drive/case workflow both passed (**2/2** targeted reruns). All 81 checks therefore have passing results; the entire suite was not repeated after the focused changes.
- The final drive workflow also checks Fahrenheit display, no serious/critical axe accessibility findings on the loaded case, the tablet viewport, case reopening after reload, and unchanged raw-file integrity. Desktop and tablet screenshots were inspected visually and are generated at `output/previews/drive-review-desktop.png` and `output/previews/drive-review-tablet.png`.

The local demo is in `output/previews/drive-slice-demo/`, with a raw recording, immutable derivation, saved case and `acceptance.json` containing the measured results and hashes. Preview outputs are git-ignored and can be regenerated with the script above. Validation is software-only; no WiCAN, vehicle, physical tablet or reference-instrument qualification was performed. The new workflow has not had a separate naive-reader comprehension round.
