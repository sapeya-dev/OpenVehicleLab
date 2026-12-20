---
id: ts-research-01
status: in_progress
deps: []
links: []
created: 2026-12-20T10:56:00+00:00
type: task
priority: 2
assignee: integrator
writes: docs/06-roadmap-and-backlog.md; docs/22-advanced-research-roadmap.md; docs/39-diagnostic-capability-research.md; .tickets/ts-research-01.md
---
# Research broader vehicle diagnostics, code guidance, and service coverage

## Acceptance

Complete the research phase in [Diagnostic capability research](../docs/39-diagnostic-capability-research.md). Extend the source review with primary documentation and pinned projects. Produce a scoped coverage matrix for the existing Toyota target and two candidate variants, a small sourced DTC and troubleshooting example set, and decisions for code clearing, TPMS, keys, brake service, OEM programming, performance analysis, and local evidence tools through API/MCP. Every proposed addition needs a source, applicability, rights disposition, evidence level, and follow-up acceptance criteria.

## Review and handoff

Planning base is `098dda2`. Initial source review links and stage gates are in the research plan. The integration owner selects the study vehicles and assigns a technician reviewer and a non-author evidence reviewer. Research uses offline records, documented tools, and lawful service references. Hardware qualification and any service operation follow existing separate approval and review.

## Offline research handoff

The study proposes a 2010 Camry 2AR-FE automatic and a 2025 Explorer 2.3 L
in test group SFMXT02.34K2 as comparison subjects. The integration owner
should confirm access and assign the two reviewers before field work.
The ticket, both roadmap sections and the research report are the only
tracked changes to the planning baseline.

The report includes pinned source decisions, five code examples, a capability
matrix, a local MCP experiment, and ranked acceptance criteria. Run the two
examples in the report from the checkout root. The summary API matched 30
of 30 synthetic DTC reports. The one-case MCP client matched six records
and rejected a different case. An incomplete input failed the local check.
Early SDK trials exposed resource lookup differences under isolated uv
installation and a mismatch comparing independently generated recordings.
The final example imports the checkout and compares a single byte snapshot.

The focused pytest selection passed 92 tests on the research checkout with
locked development dependencies. It covered test_obd, test_api, test_b16,
test_power_identity, test_engine_investigation, test_evidence and
test_event_runtime. The cross-vehicle proposal awaits technician and
independent evidence review. Field access, OEM material rights, actual
vehicle coverage and production agent integration remain open.

Local run evidence is indexed by `output/qa/research01.OVf1XyAB/SHA256SUMS`
with SHA-256 `639d64e19168dfe21715d85edca25e1a0f98e7d9aaf166ced9d2b169f3976789`.
