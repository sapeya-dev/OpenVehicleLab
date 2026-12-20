---
id: ts-dev-03
status: closed
deps: [ts-dev-01]
links: []
created: 2026-11-30T01:07:02.648722+00:00
type: task
priority: 1
assignee: qa-worker
---
# Reproducible environments and reliable QA evidence

## Allowed paths

tools/dev/qa.py; tools/dev/bootstrap.py; pyproject.toml; uv.lock; tool version files; apps/web/package.json; apps/web/scripts/rubric-score.mjs; apps/web/scripts/gen-types.mjs; tests/test_dev_qa.py; tests/test_evidence_properties.py

## Acceptance

Lock dependencies; bootstrap isolated environments; fast/full QA must preserve failures and report revision, commands and hashes; validate schema/type/build consistency and add meaningful Hypothesis controls.

## Review and evidence

Non-author review required. Record executed commands, result artifacts, implementation revision and integration disposition. Initial assignments are made by the integration owner while atomic claim tooling is being implemented.

## Implementation evidence

Initial worker fec2be6 integrated as e9e9368; independent review led to ts-dev-07. The integrated fast gate passed all 18 stages on clean bec1a912fb16e6b6a7a6902501beba21044f0aa6: 399 pytest tests and 9 subtests, 25 Vitest tests, locks, vendor/ticket validation, schema/type/build comparisons, unchanged source and installed dependencies. Evidence: output/qa/2026-11-30T020607.782684Z-bec1a912fb16-4705d07d/manifest.json, SHA-256 4b346e52bc00f8d9f255ebd2bd4ccaf531f6c5d609b1bf637e0a8486f9818aa6. Full acceptance remains ts-dev-05.

## Notes

**2026-11-30T02:26:35Z**

Accepted on 585abb3663cefd51763938ca14f4f031b3bf3cd9: all 22 full-QA stages passed, including 404 pytest tests and 9 subtests, 25 Vitest tests, 84 browser tests, generated contracts and packaged-build consistency. Fast gate separately passed all 18 stages. Full evidence: output/qa/2026-11-30T021348.318934Z-585abb3663ce-737d82cc/manifest.json.
