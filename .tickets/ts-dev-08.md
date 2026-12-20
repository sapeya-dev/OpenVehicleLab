---
id: ts-dev-08
status: closed
deps: [ts-dev-01]
links: [ts-dev-05]
created: 2026-11-30T02:06:00+00:00
type: task
priority: 1
assignee: status-worker
---
# Keep live status publication responsive during acquisition waits

## Allowed paths

src/toyotascan/api/live.py; tests/test_api.py; tests/test_live_status.py; apps/web/e2e/rubric/shots.spec.ts

## Acceptance

Status reads and stream flushes must not wait for a paced acquisition transaction or sleep. Publish coherent connection, epoch, time, scheduler and capture status from the single acquisition owner; preserve terminal-state/recording ordering and existing mutation guards. Add a meaningful deterministic lock-held control and exercise real disconnect/recovery. Capture the actual reconnecting state in the comprehension harness without increasing timeouts to hide a missed outage. Non-author review and complete integrated QA required.

## Failure evidence

Browser preflight on d6a8aae: 83 passed, one failed (comprehension screenshot). The failed recording disconnects at 20.028 s and reconnects at 27.028 s, but an HTTP status request blocks 4.036 s and WebSocket delivery skips the outage. The flush loop calls status synchronously, which waits on the acquisition lock held during paced sleeps. Evidence: output/qa/browser-preflight-20261130T015424-5b1c99/playwright.json and its trace. Independent diagnosis by qa worker; no source changed during preflight.

## Reviewed implementation

Worker f27539a publishes complete status snapshots from the acquisition owner, allowing API and stream reads without that lock. Connection/state changes publish on the next stream flush. Root independently reviewed the code and requested a reporting-failure cleanup control, which confirms an error-ended recording still has its intact hashed footer. All 67 focused backend checks passed; the screenshot harness, T4 stale-value/disconnect test and T8 disconnect test passed in a fresh real browser (3 tests). Root visually verified the reconnecting screenshot. Worker evidence: /var/opt/TOYOTO_SCAN-status/output/qa/status-focused/pytest-accepted.xml and output/qa/status-browser-20261130T021107Z/playwright.json. Full acceptance remains ts-dev-05.

## Notes

**2026-11-30T02:26:36Z**

Accepted on 585abb3663cefd51763938ca14f4f031b3bf3cd9: deterministic status/stream/footer controls and all 84 browser tests passed, including the repaired comprehension screenshot and disconnect checks. Claim explicitly released; worker branch retained. Evidence: output/qa/2026-11-30T021348.318934Z-585abb3663ce-737d82cc/manifest.json.
