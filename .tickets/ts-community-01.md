---
id: ts-community-01
status: in_progress
deps: []
links: [ts-research-01]
created: 2026-12-20T11:00:00+00:00
type: task
priority: 2
assignee: integrator
writes: README.md; CONTRIBUTING.md; docs/40-community-validation.md; .github/ISSUE_TEMPLATE/vehicle-observation.md; .tickets/ts-community-01.md
---
# Invite vehicle-specific evidence for OpenVehicleLab

## Scope

Public baseline `bca3b9f`. Use OpenVehicleLab for the repository and preserve
the ToyotaScan package and CLI names. Give vehicle owners, technicians and
developers an offline path to contribute without project hardware access.

## Acceptance and review

Link a public observation template, an offline example, and a review process
from the project entry points. Explain how the proposed architecture handles
vehicle variants, individual features, conflicting reports, and limited access
to third-party sources. Require independent validation for any future
compatibility change. The integration owner reviews the contributor workflow
and selects reviewers for vehicle-specific submissions.

## Handoff

The public proposal adds the two entry points, contributor guide and issue
template above. The separate research ticket covers the two roadmap sections
and source study. On the public checkout, the guide reproduced both scenarios
with verified integrity. The embedded API and MCP experiments passed, as did
the 92-test selection in ts-research-01. Local links and ticket references
resolved. Logs for the guide and tests are in output/qa/guide.log and
output/qa/pr.xml in the documentation checkout. The maintainer should review
the public template, privacy instructions and promotion criteria before merge.
