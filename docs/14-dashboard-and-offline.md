# Dashboard preview and offline completion (P3, B10–B17)

This records the third slice: the work that finishes everything on the roadmap that does not need the WiCAN Pro or the car. It covers backend gap closure, the rule engine (B14), session tools (B16), the dashboard (B10–B13, B15) and offline packaging (B17). Everything still runs against the original simulator; no profile permits vehicle acquisition.

## Backend gap closure

| Area | What changed | Where |
| --- | --- | --- |
| Power state | After 8 consecutive unanswered periodic reads spanning at least two ECUs (or all active ECUs if fewer), the coordinator emits `vehicle_unresponsive`. It cancels pending jobs, marks signals stale and closes the epoch, but keeps the adapter link. It then probes one periodic query every 5 s; the first good answer emits `vehicle_responsive` and opens a new epoch. A link loss while waiting goes through the normal reconnect path. | `session/coordinator.py` |
| Identity check | Each new epoch runs the profile's `identity_checks` (mode 09 PID 04 calibration IDs). On a mismatch or no answer, the ECU drops to generic mode: every query to it outside services 01/02/03/07/09/0A is disabled through `QueryScheduler.restrict`. The coordinator emits `identity_checked` or `identity_mismatch`. | coordinator, `diagnostics/scheduler.py`, `contracts/profile.py` |
| Recording failure | A sink raising `RecordingFailed` (for example disk full) is removed. The session emits `recording_failed` and stops: acquisition never continues without its evidence. The writer refuses to write a clean footer after a failed write, so the file reads as `unterminated`. | coordinator, `recording/session_file.py` |
| Readiness and identity codecs | Mode 01 PID 01 → `MonitorStatusReport` (MIL, stored count, spark/compression monitor names). Mode 09 PID 04 → `IdentityReport(calibration_id)`. Mode 09 PID 02 → `IdentityReport(vin)`, with an alphanumeric check. | `diagnostics/obd.py`, `pipeline/normalize.py` |
| 29-bit routes | The policy emits `ATCP<priority>`, `ATSH<24 bits>` and `ATCRA<29-bit id>` and allows those patterns only. The ELM transport switches to 8-hex header parsing. | `policy/request.py`, `diagnostics/elm.py` |
| VIN privacy | The footer records `identifiers_recorded`; `SessionRecording.contains_vin` checks header, footer and records. | `recording/session_file.py` |

New simulator scenarios (18 in total):

| Scenario | Fault |
| --- | --- |
| `overheat` | Coolant climbs to about 112 °C with the engine kept running |
| `ignition_off` | All ECUs silent from 25 s to 40 s; the adapter stays connected |
| `unknown_calibration` | The battery ECU reports `SIMCAL-HV-9999` |
| `reversed_current` | Current is reported with the opposite sign |
| `swapped_blocks` | Blocks 9 and 10 are swapped. The rules cannot detect this without a reference; it is documented as a limit |
| `sensor_discontinuity` | TB2 jumps +25 °C for 6 s |
| `readiness_incomplete` | Catalyst and EVAP monitors are not complete |

The simulation profile is now version 0.3.0. It adds `obd.monitor_status`, `ident.calibration_engine`, `ident.calibration_hv`, `ident.vin` and two identity checks. The identities are invented (see [licensing](15-licensing-and-data.md)).

## B14: rule engine (`analysis/rules.py`)

Rules are reviewed data in `profiles/rules/*.rules.json`, not code. Each rule records:

- id and version;
- basis: `illustrative`, `oem`, `observed`, `user` or `vehicle_reported`;
- source text;
- signals;
- raise and clear thresholds (hysteresis is enforced by the schema);
- persistence;
- an explanation template filled with context values (current, SOC, coolant, rpm, lowest block).

Supported kinds: `threshold`, `context_state`, `sweep_spread` (complete sweeps only), `channel_spread`, `step_change`, `current_soc_consistency` (integrated amp-hours against the SOC trend), `dtc_present` and `mil_on`.

**The assessment gate.** A `Finding` carries the rule's `proposed` state and a separate `assessment`. The assessment equals the proposal only when the rule's basis is not illustrative and every input is cross-validated vehicle data. Otherwise it stays `unknown` and `gate_reason` explains why. The model validator forbids an assessment based on an illustrative rule. Stale, missing or incomplete input turns an active finding `unknown` ("no current conclusion"). A DTC read with no answer keeps the last known state; it is never treated as "no codes".

The engine runs as a session sink (findings are recorded) and again during replay, where recorded findings are not trusted and the rules are re-evaluated. Tests check that replay reproduces the recorded findings exactly.

The demonstration rule set raises the expected finding in each fault scenario and nothing in `normal`. Its thresholds are invented and marked illustrative.

## B16: session tools

| Tool | Module | Notes |
| --- | --- | --- |
| SQLite index | `recording/index.py` | WAL. Tables: `sessions`, `samples`, `bookmarks`. Derived data, rebuilt from files when a file's size or mtime changes; bookmarks are user data |
| Summary and compare | `analysis/summary.py` | Per-signal statistics, gaps (freshness or epoch change), sweep reasons, DTC/readiness/identity and coverage per user area. Comparison can be limited to a condition, for example \|current\| < 10 A |
| Printable report | `analysis/report.py` | Self-contained, escaped HTML with a CSP of `default-src 'none'`. Shows mode banner, profile hash, decoder and rule-set versions, integrity, privacy, coverage, "no answer" versus "no codes", findings with basis and gate, sweeps, signal statistics, events, bookmarks and an optional comparison |
| Exports | `recording/export.py` | CSV (formula-injection guard on text cells), JSON (states mode and evidence) and a redacted session file. Redaction is on by default |
| Redaction | `recording/export.py` | Removes the VIN from header, identity reports, payload hex and adapter text, then fails closed if any form survives |
| Backup and restore | `recording/backup.py` | tar.gz with a SHA-256 manifest. Restore verifies everything before writing, rejects path traversal and never overwrites; bookmarks are merged |

New CLI commands: `report`, `export`, `redact`, `backup`, `restore`. New API routes:

- `/api/v1/live` (snapshot for page load);
- `/api/v1/rules`;
- `/sessions/{id}/summary`, `/report`, `/export`, `/bookmarks` (GET/POST/DELETE);
- `/api/v1/compare`.

Unredacted export of a session that contains a VIN is refused by the API and is CLI-only.

## Dashboard (`apps/web/`)

React 18, TypeScript and Vite, with uPlot for charts. Types for stream records are generated from `schemas/` (`npm run gen:types`).

| Tab | Content |
| --- | --- |
| Header (always visible) | Mode badge (SIMULATION / REPLAY / LIVE VEHICLE), connection, recording, data age, evidence note |
| Overview | Mode banner, key values with quality and evidence, attention items (findings with basis and why the assessment is withheld, incomplete sweeps, stale signals, vehicle not answering, identity mismatch, recording failure, missed stream batches), coverage per user area. Areas with no reviewed queries are shown as "Not available" with the reason. There is no health score |
| Engine | Coolant/intake, rpm and speed charts with a linked cursor, illustrative reference lines labelled as such, engine findings |
| Hybrid battery | 17-block bars (the lowest block is marked; a missing block is shown hatched "no data", never as zero), incomplete-sweep and topology-mismatch states, TB1–TB4 and intake, current (positive = discharge) and SOC labelled "charge level, not battery health", battery findings |
| Diagnostics | Read buttons for DTC, readiness/MIL, supported PIDs and VIN (disabled in replay, with the reason). DTC table per ECU distinguishes "not read", "no valid answer" and "answered: no codes". Readiness monitors, identity check results, supported PIDs. No clear action |
| Sessions | Start a simulation (scenario, speed, duration, record), stop, recorded list with replay. Per session: report, CSV/JSON/redacted session export, bookmarks, compare (optionally filtered by load), signal statistics |
| Connection & settings | °C/°F, system/light/dark, high contrast, engineering view (query ids, quality reasons, scheduler table, event log), backend/profile/rule-set facts. States that the WiCAN is not configured |
| Glance view | Four large values and the top attention item, for a mounted tablet |
| Signal drawer | Opens from any value: chart, quality and reason, evidence, ECU, query, rate, freshness deadline. Keyboard-trapped and closes with Escape |

Data handling (`src/store.ts`): a value that is not valid is drawn as a gap, never as zero or a held value. A batch sequence gap, `dropped_batches`, an epoch change, a disconnect or a silent vehicle breaks every line. History is seeded from `/samples` buckets; empty spans stay gaps. A page reload starts from `/api/v1/live`.

## B17: offline packaging

`npm --prefix apps/web run build` writes the dashboard into `src/toyotascan/web/`, which is package data. `toyotascan serve` then serves it from the same loopback origin.

- **Token.** The index page receives the per-process token in a `<meta>` tag. Static assets need no token, but every request still passes the Host/Origin check.
- **Content security policy.** `script-src 'self'`, `connect-src 'self'`, `frame-ancestors 'none'`, `base-uri 'none'`, `form-action 'none'`.
- **No internet.** The built bundle references no external URL.
- **No build.** If the UI has not been built, `/` explains how to build it (503).

A bug found here: the venv's uvicorn had no WebSocket implementation, so the live stream only ever worked under the test client. `websockets` is now a declared dependency.

## Validation record

| Check | Result (2026-11-29) |
| --- | --- |
| Python tests | 211 passed (`.venv/bin/pytest`), including the gate-review and rubric regressions in `tests/test_gate_review.py` |
| Frontend unit tests | 20 passed (`npm --prefix apps/web test`): sequence gaps, gap drawing, epoch breaks, session reset, stale events, history seeding and late history, sweep completeness and sweeps spanning batches, stale sweeps, attention ordering, plain language, unit conversion |
| Type check and build | `tsc --noEmit` clean; the Vite build has no external URLs |
| Browser checks (Playwright, real server) | 80 passed (`npm --prefix apps/web run rubric`; scorecard PASS, 100%): the G3 tasks, walkthrough, touch, layout, keyboard, replay and security checks, plus the [UX rubric](24-ux-rubric.md) checks |
| G3 task 1: source mode and attention item | Automated: SIMULATION badge and banner, block-spread attention item visible, no health score |
| G3 task 2: missing block | Automated: incomplete-sweep notice names block 15; the block button reads "no valid value" |
| G3 task 3: amber state explained | Automated: explanation names the lowest block, basis "illustrative threshold (not a manufacturer limit)", assessment withheld because the data is synthetic |
| G3 tasks 4–5: bookmark, compare, export | Automated: bookmark added, comparison table shows block 09, CSV download is `-redacted.csv` and contains findings |
| Diagnostics, replay and keyboard | Automated: P0128 and MIL shown, "Answered: no codes" for others; replay disables reads with the reason; arrow-key tabs; drawer closes with Escape |
| Layout | Automated at 390, 768, 1280 and 1600 px, light and dark: no horizontal overflow, no clipped values or badges. Screenshots are in `output/previews/` (git-ignored) |
| Touch layout acceptance | Automated (`e2e/touch.spec.ts`) on emulated touch devices with a coarse pointer: tablet portrait 810×1080, tablet landscape 1080×810, phone 393×852. Every control on every tab offers at least 44×44 px; inline text links are exempt. Tap interactions (tabs, block selection, drawer open/close) work, with no overflow. The review found 30–38 px battery block buttons, 36 px number inputs and a 43 px radio label; all are fixed. Blocks now break into balanced rows (17, 9+8 or 6+6+5) depending on panel width |
| Timed walkthrough, unfamiliar scenarios | Automated (`e2e/walkthrough.spec.ts`), using scenarios the other checks never use. Results are below. Machine times only show the answer is on screen; they do not measure human understanding |
| **G3 validation (agent-based, D23)** | The owner chose agent-based validation for now. The [UX rubric](24-ux-rubric.md) passes, including the naive-reader comprehension gate. A human walkthrough is optional; the [kit](#owner-walkthrough-kit-g3) remains for that and for the physical tablet look |

### Walkthrough on unfamiliar scenarios (2026-11-29)

| Task (target) | Scenario | Interactions from the Overview | What the interface shows | Result |
| --- | --- | --- | --- | --- |
| 1. Source mode and attention item (10 s) | `ignition_off` | 0 | SIMULATION badge; attention item "Vehicle not answering"; values read "Stale — no recent value", never "Current"; no "LIVE VEHICLE" anywhere | Pass |
| 1b. Attention item | `unknown_calibration` | 0 | "ECU identity does not match the profile", naming `SIMCAL-HV-9999` and generic mode | Pass |
| 2. Locate a battery block problem (15 s) | `wrong_topology_14` | 1 ("View battery") | "Topology mismatch — not shown as a pack: ECU reported 14 blocks but this profile expects 17"; no spread or ranking | Pass |
| 3. Explain an amber state (30 s) | `sensor_discontinuity` | 0 | "TB2 changed by +25 degC between consecutive samples"; basis "illustrative threshold (not a manufacturer limit)"; assessment withheld (synthetic data) | Pass |
| 4. Compare a bookmarked event (60 s) | `overheat` vs `normal` | 6 | Bookmark saved; comparison shows the coolant mean difference with the correct sign | Pass |
| 5. Export the selected session (60 s) | `reversed_current` | 2 | Redacted JSON states `source_mode: simulation` and "not vehicle evidence" | Pass |
| Interpretation: SOC versus health | `normal` | 0 | "Charge level, not battery health" on Overview and Battery | Pass |

### Owner walkthrough kit (G3)

Optional since D23: agent-based rubric validation stands in for it. A person still adds what agents cannot: noticing changes at a glance, reading under time pressure, and how a physical tablet looks.

**Setup**

1. `toyotascan serve` on the PC, then open the printed URL.
2. Physical tablet (Android), without LAN mode:
   - Enable USB debugging and connect the tablet by USB.
   - Run `adb reverse tcp:8765 tcp:8765`.
   - Open `http://127.0.0.1:8765` in the tablet's browser.

   The tablet's own loopback is forwarded to the PC, so the loopback-only Host check (D15) still holds. An iPad has no equivalent, so its review waits for B29 (tablet LAN mode).
3. In Sessions, start each scenario below without reading its description first. No automated check uses these six.

**Tasks.** Start each task from the Overview and time it with a stopwatch.

| Task (target) | Scenario | Question to answer | Time | Errors or confusion |
| --- | --- | --- | --- | --- |
| 1. Source mode and attention item (10 s) | `stale_thermal` (wait 30 s) | Is this real vehicle data? What needs attention? Are the temperatures current? | | |
| 1b. Same | `disconnect` (watch 15–35 s) | What happened to the connection, and are the values still current? | | |
| 2. Locate a battery block problem (15 s) | `truncated_reply` | Which sweeps are incomplete, and is any block ranked from them? | | |
| 3. Explain an amber state (30 s) | `cold_start` | Why is the coolant flagged, and is it a fault? | | |
| 4. Compare a bookmarked event (60 s) | `readiness_incomplete` vs `normal` | Bookmark a moment, then find what differs | | |
| 5. Export the selected session (60 s) | any of the above | Export it and say whether the file contains the VIN | | |
| Trust check | `swapped_blocks` | Does the dashboard let you tell that two blocks are swapped? (Correct answer: no, not without a reference; it must not claim to.) | | |

Record the results in the validation record above. Also record the physical tablet observations: legibility at arm's length, tap accuracy and glare in dark mode. Then change "Owner walkthrough (G3)" to done, with the date.

## Known limits

- `swapped_blocks` is undetectable without a reference; block identity has to come from a validated decoder.
- The rule thresholds are illustrative. No assessment can become anything but `unknown` until a validated rule set exists and the inputs are cross-validated.
- Tablet LAN use (B29) remains out of scope; the server refuses non-loopback binding.
- One session at a time per backend process.
