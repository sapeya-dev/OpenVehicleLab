---
id: ts-obd-01
status: closed
deps: [ts-ar08-00]
links: []
created: 2026-12-20T02:57:00+00:00
type: task
priority: 1
assignee: field-worker
---
# Present the verified stationary Mode 01 capture in its own dashboard view

## Allowed paths

Base fa9c80a. Integrator owns this ticket, docs/36-recorded-vehicle.md, README.md, src/toyotascan/evidence/vehicle_records.py, src/toyotascan/cli.py, apps/web/scripts/gen-types.mjs, schemas/, apps/web/src/generated/ and src/toyotascan/web/. Field worker owns src/toyotascan/api/app.py, src/toyotascan/evidence/vehicle_snapshot.py, tests/test_vehicle_snapshot.py, apps/web/src/{App.tsx,api.ts,vehicle.css,views/VehicleReadings.tsx,views/VehicleReadings.test.tsx}. See ts-ar08-00 and the separate contract in docs/36-recorded-vehicle.md before implementation.

## Acceptance

Authenticated opt-in read of a local, hash-pinned stationary transcript. Derive four exact measurements and supported PIDs from the wire and preserve source times and both responder IDs. Fail closed for incomplete, corrupted, moving or ambiguous data. Recorded vehicle label and source remain distinct from synthetic sessions, exports and analysis. No profile activation, vehicle requests, health claims or personal recordings in Git. Test authorization, malformed inputs, source changes, SI and US temperature display, synthetic isolation and real dashboard behavior at desktop and tablet widths.

## Review and evidence

Independent evidence review by engine-review. Integrator checks generated contracts and installed assets. Preserve earlier AR08 failures and open catalogue work. No full milestone acceptance without clean integrated QA.

## Handoff

Contract b64d135. Worker 15531cb was independently reviewed, then integrated as 1a3a9e1. Packaged source 79d3222 passed 68 targeted Python tests and 92 frontend tests. Verified schema, generated types and app build comparisons. Installed browser checks passed at 1420, 820 and 390 pixels with temperature conversion, PID support, source switching and the original pinned recording. Command output is retained in output/qa/vehicle-79d3222-1797736294/focused.log with digest 3c08051aeaf73d09682d24c20fee20671eee7d678ff94bb24611b00f4d70e6a7. Original raw bytes and simulation files were unchanged.

Review fixes include paired responders, duplicate-key rejection, file link checks and suppression of simulator overlays. The first worker build ran before the stylesheet was present. The first parameter-guide browser selector also required a correction. Retained worker evidence is under output/qa/capture-checks. Worker claim and registration released. Scope is a local review feature only. No new milestone claimed. Full integration acceptance remains outstanding after earlier unrelated investigation and workspace timeouts on f102d99, tracked by ts-ar08-02.
