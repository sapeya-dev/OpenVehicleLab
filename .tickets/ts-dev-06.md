---
id: ts-dev-06
status: closed
deps: [ts-dev-05]
links: []
created: 2026-11-30T01:07:02.648722+00:00
type: task
priority: 1
assignee: integrator
---
# Developer onboarding, reproducible demo and goal acceptance

## Allowed paths

README.md; CONTRIBUTING.md; docs/26-collaboration-and-qa.md; docs/27-event-capture.md; scripts/demo_event_case.py; .tickets/

## Acceptance

Document commands, ownership, claims/recovery, review and QA policy; provide deterministic manual/automatic event-to-case demo and truthful completion evidence.

## Review and evidence

Non-author review required. Record executed commands, result artifacts, implementation revision and integration disposition. Initial assignments are made by the integration owner while atomic claim tooling is being implemented.

## Notes

**2026-11-30T02:26:38Z**

Docs/demo independently reviewed and approved by ticket-worker; root verified full acceptance at 585abb3663cefd51763938ca14f4f031b3bf3cd9. Demo proves three manual events and one automatic event, replay identity, unchanged raw data and restored cases/events/links. Partial disconnect/stop clipping also verified against recorded boundary artifacts. See docs/26-collaboration-and-qa.md and docs/27-event-capture.md. U1 comprehension and real-vehicle qualification remain explicitly separate; no health claims enabled.
