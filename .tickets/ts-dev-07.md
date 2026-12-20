---
id: ts-dev-07
status: closed
deps: [ts-dev-01]
links: [ts-dev-03]
created: 2026-11-30T01:32:00+00:00
type: task
priority: 1
assignee: qa-hardening-worker
---
# Harden QA source and artifact binding after independent review

## Allowed paths

dev; tools/dev/bootstrap.py; tools/dev/qa.py; tools/dev/qa_support.py; tests/test_dev_qa.py

## Acceptance

Ambient Git variables cannot select a foreign revision. Executable ignored source/config inputs are rejected or recorded. Dependency paths cannot silently point to another worktree, and installed content is tied to bootstrap and QA evidence. Reject symlinked artifact/build trees. Clear browser test selectors while preserving reviewed projects. Source-reviewed tests define scope; do not add arbitrary fixed historical test counts. Root reviews, integrates and reruns full QA.

## Final integration findings

The first integrated gate75afef6 passed backend and frontend units but failed dependency binding after Vitest created .vitest-cache; acceptance correctly remained false. Independent review also found unbound executable Python caches and inherited Playwright sharding. Extend this same task to fresh execution caches, explicit shard clearing and the dev launcher, with focused controls. Failed full-run evidence is retained at output/qa/2026-11-30T014945.408978Z-75afef628045-55802000/manifest.json.

## Reviewed implementation

Integrated bf3a6ce and d1c0b23 as 75afef6 and 92f8678. Independent QA-worker review identified cache/sharding findings; ticket-worker and root reviewed the final correction. Fifty QA controls passed in the worker, including executable poisoned-bytecode counterexamples and inherited Playwright sharding. Actual Vitest/build executions preserved dependency fingerprints. Root's complete 18-stage fast gate passed on bec1a91 (see ts-dev-03). The worker explicitly released its claim; its branch and evidence remain preserved. Full acceptance remains ts-dev-05.

## Notes

**2026-11-30T02:26:36Z**

Accepted in the complete clean-revision gate 585abb3663cefd51763938ca14f4f031b3bf3cd9. Source and dependency fingerprints stayed unchanged; all 1203 published artifact hashes and the manifest hash were independently verified. No inherited selection/sharding or executable-cache mismatch remained. Evidence: output/qa/2026-11-30T021348.318934Z-585abb3663ce-737d82cc/manifest.json.
