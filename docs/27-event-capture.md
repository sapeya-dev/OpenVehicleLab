# Capture plans and recorded event investigations

AR05 and AR06 add a controlled way to collect an investigation's channels and preserve context around an event. The initial target remains a US-market 2010 Toyota Camry Hybrid, but all demonstrated signals, capture plans and triggers are synthetic. No WiCAN or vehicle measurement has been qualified.

## How it works

The session coordinator remains the only acquisition owner. A reviewed capture plan becomes scheduler subscriptions with required minimums, base rates and optional boost ceilings. Applying, boosting, replacing and clearing a plan produces audit records. Activation reports distinguish valid observations from request attempts, report missing intervals and connection epochs, and end the outgoing activation before replacement. Dynamic load or identity changes expose degradation rather than silently claiming the plan was met.

Event capture observes those existing records; it does not open a transport or issue extra requests. Its ring is capped at 25,000 records and 16 MiB, pending events at 16, and live completed history at 128. All finalized windows are recorded durably even after they leave live history. Duration retention includes freshness anchors and is also subject to the hard limits.

A manual mark uses the active plan's pre/post durations. The battery investigation plan additionally has an illustrative synthetic-only spread trigger: above 0.15 V for 1 s, reset below 0.08 V, with 60 s cooldown. It requires a complete, valid, coherent synthetic sweep and unique block positions. These are event-demo parameters, not Toyota battery-health limits. No automated vehicle trigger is enabled.

Disconnect, ignition-off/unresponsive state, epoch closure, stop, plan replacement and clear clip pending windows. New epochs start with empty prehistory. Buffer eviction and missing/invalid/stale inputs produce exclusions and partial coverage. Requested bounds stay visible even when captured bounds are smaller. Per-signal coverage uses the whole requested duration as its denominator; a partial interval is never renormalized to appear complete. Extrema use eligible original samples rather than chart downsampling.

## Evidence and cases

`event_window` session markers preserve window identity, trigger kind/rule, epoch, plan ID/version/hash, activation time, requested/captured bounds, eligible coverage, exclusions, extrema and exchange references. `EventEvidence` adds the hash of the exact recording snapshot and its integrity state after recording closes. Live responses deliberately have no final raw hash.

Case-event links are append-only sidecars under `case-events/`; event snapshots live under `events/`. Existing case-v1 bytes, IDs and hashes remain unchanged. A case window must be a nonempty subset of its event, with the same source and epoch. Readback checks role, source hash, identity and bounds. Original recordings remain untouched; immutable derived snapshots can coexist with later analysis versions.

Replay re-emits recorded event markers, retains original source identity and cannot mark or acquire new events. Backup includes raw files, cases, derived results, event snapshots and associations. It hashes the same temporary snapshot it archives. Restore validates checksums, filenames, destination conflicts, symlinks and bookmark fields before writing; it never silently pairs an archive's sidecars with a different existing raw file. Identical files can be restored idempotently. Validation is a preflight, not a multi-file transaction against power loss or concurrent external editors.

## Reproducible demonstration

```bash
./dev bootstrap
.venv/bin/python scripts/demo_event_case.py --out output/demos/my-event-demo
.venv/bin/toyotascan serve --sessions output/demos/my-event-demo/sessions
```

Choose a fresh output directory: the script refuses to overwrite a prior demonstration. It records a fixed-seed 300 s `full_trip` with three manual marks at 70, 145 and 295 s and one automatic spread event. The mark before disconnect and the mark before stop have partial post coverage. It saves a case comparing 50–60 s in epoch 1 with 250–260 s in epoch 2, replays the markers, then backs up and restores raw evidence and links. `result.json` records all event details, hashes and nine explicit pass/fail checks. Its case is software-test evidence, not a diagnosis.

For an interactive run, start a recorded simulation in **Sessions**, apply a capture plan, then mark an event. Wait for its post window or stop to inspect a partial result. Use **Drive review** on a finished recording to inspect events and attach comparison/symptom windows. Reopen the saved case to inspect its event provenance. A stopped/replay/stale session cannot accept a new mark.

## Contracts and endpoints

| API | Result |
| --- | --- |
| `GET /api/v1/capture-plans` | Reviewed plan definitions and profile compatibility problems |
| `POST /api/v1/sessions/{id}/capture-plan` | Apply `{plan_id}` to the named ready acquisition |
| `DELETE /api/v1/sessions/{id}/capture-plan` | Clear, close pending event windows and restore prior recording demand |
| `POST .../capture-plan/boost` | Bounded `{group, rate_hz, duration_s}` |
| `GET .../capture-status` | Activation status, planned rates, shortfalls and live event state |
| `POST .../events` | Mark `{label}`; requires recording, an active plan and open epoch |
| `GET .../events` | Pending/live windows, or immutable recorded/replayed event evidence |
| `POST /api/v1/cases` | Existing case request plus optional `events: {comparison: id, symptom: id}` |
| `GET /api/v1/cases/{id}/events` | Validated saved event associations |

All routes use the existing local token/host/origin guard. JSON Schemas and TypeScript types are generated from backend models. The complete integrated QA gate checks generated consistency, numerical/evidence controls, API lifecycle, replay/restore and browser tasks. Broader battery residual analysis, engine diagnostics, longitudinal baselines and repair workflows remain separate reviewed slices.
