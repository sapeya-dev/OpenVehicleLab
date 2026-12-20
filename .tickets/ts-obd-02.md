---
id: ts-obd-02
status: closed
deps: [ts-obd-01]
links: []
created: 2026-12-20T03:16:40+00:00
type: task
priority: 1
assignee: monitor-worker
---
# Follow a single external qualification recorder from a viewer-only dashboard

## Allowed paths

Base 3b9316e. Integrator owns this ticket, docs/37-recording-monitor.md, README.md, src/toyotascan/evidence/monitor_records.py, src/toyotascan/cli.py, apps/web/scripts/gen-types.mjs, schemas/, apps/web/src/generated/ and src/toyotascan/web/. Worker owns src/toyotascan/api/app.py, src/toyotascan/evidence/monitor.py, tests/test_monitor.py, apps/web/src/{App.tsx,api.ts,monitor.css,views/Monitor.tsx,views/Monitor.test.tsx}. Read ts-obd-01 and docs/37 before implementation.

## Acceptance

Authorized viewer only. Follow external ts-hw-01 files with no vehicle, adapter, producer or profile changes. Opt-in authenticated read, bounded plain/gzip input, hash and epoch checks, no raw identifiers. Four engine Mode 01 traces, freshness, gaps, status, separate saved recording and simulation. Test malformed and interrupted input, recovery and responsive UI. No hardware pass or health claims.

## Review and evidence

Independent reviewer engine-review. Integrator verifies generated outputs and offline browser behavior. Full clean gate required for milestone acceptance. Preserve earlier AR08 failures.

## Handoff

Contract 4f64917, worker 4cb1e06, integrated 7e3873d and packaged cbcf69a. Independent review required fixes for connection boundaries, multiple responders, recovery events and errors accompanying successful payloads. Static re-review passed. The initial TypeScript build needed a nullable value check. Failure and browser evidence retained in the monitor worktree under output/qa/view. Claim and registration released, worktree preserved.

Clean combined source 6b32beb passed 100 focused Python tests plus 9 subtests, 95 frontend tests, lint, schema, type and packaged asset comparisons. An in-process emulator with socket access blocked produced all four channels in an open and sealed gzip recording using the external profile. Synthetic browser checks at 1420, 820 and 390 px covered stale removal and verified history. The installed app passed those widths, read-only operation, Windows HTTP 200 and source switching. All nine simulation source hashes remained intact.

Evidence in output/qa/monitor-6b32beb-1797737242 includes focused.log SHA-256 cfa10b6ebbe9d2ff5276b727ca389eac1fdc92db3bccae51d54c5bfe8b5e7fb9 and installed.log SHA-256 d7291c09639fe45dc08bf44b40f8c88f47435ba67a1289bad1005a5e2a8ff9cd. Only the external acquisition operator controls hardware. No device access or hardware qualification was attempted here. Next owner for ts-hw-01 remains external. Buffering, future profile changes and missing files can limit display. This feature does not close the AR08 integration gate.
