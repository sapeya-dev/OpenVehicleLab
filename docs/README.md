# Documentation

New here? Start with the [project README](../README.md), then try [Drive review](25-drive-review-and-cases.md). To help, read the [contributing guide](../CONTRIBUTING.md).

Many of these pages are working records. They use task numbers such as B07 or AR10, which are defined in the [core roadmap](06-roadmap-and-backlog.md) and the [advanced roadmap](22-advanced-research-roadmap.md). Links into `output/` point to test evidence kept on the maintainer's computer, so they don't open on GitHub.

## Use the dashboard

| Document | What it covers |
| --- | --- |
| [Drive review and cases](25-drive-review-and-cases.md) | Review a whole drive, compare two moments and save a case |
| [Event capture](27-event-capture.md) | Keep the seconds before and after something happens |
| [Battery investigation](28-battery-investigation.md) | Compare battery blocks over time with load, charge and temperature |
| [Engine operation](34-engine-operation.md) | Review warm-up, engine speed and hybrid READY state |
| [Drive history](30-drive-history.md) | Compare later drives with a reference under similar conditions |
| [Maintenance history](31-maintenance-history.md) | Log service work and keep corrections visible |
| [Investigations](32-diagnostic-investigations.md) | Track competing explanations and the evidence for each |
| [Workspace](33-unified-workspace.md) | Follow one question through all of its saved evidence |
| [Recorded vehicle readings](36-recorded-vehicle.md) | Review a saved recording from a parked car, and its limits |
| [Recording monitor](37-recording-monitor.md) | Follow files written by a separate recorder |
| [Command line](command-line.md) | Simulate, inspect, export, redact and back up recordings |

## Contribute

| Document | What it covers |
| --- | --- |
| [Help validate a vehicle feature](40-community-validation.md) | Share a useful observation safely, with or without code |
| [Vehicle coverage study](39-diagnostic-capability-research.md) | Vehicles and fault codes where evidence would help most |
| [Collaboration and QA](26-collaboration-and-qa.md) | Maintainer workflow: tickets, claims, worktrees and test evidence |
| [UX rubric](24-ux-rubric.md) | Agent-based validation: weighted rubric, automated browser checks, naive-reader comprehension rounds, findings and scores |

## Understand the design

| Document | What it covers |
| --- | --- |
| [Project plan](01-project-plan.md) | Product objective, scope, delivery strategy, resources, and success criteria |
| [Requirements and interface](03-requirements-and-ux.md) | Dashboard tabs, live charts, health colors, diagnostic workflows, and tablet behavior |
| [Architecture](04-architecture.md) | Local backend, transport adapters, profiles, scheduler, storage, APIs, and deployment |
| [Architecture extensions](21-advanced-architecture.md) | Evidence, trips, history, cases, import, analysis jobs and service separation |
| [Battery monitoring](05-battery-monitoring.md) | Battery blocks, temperatures, resistance, health indicators, and measurement limits |
| [Decisions and risks](08-decisions-and-risks.md) | Accepted direction, proposed engineering decisions, open choices, and mitigations |
| [Licensing and data review](15-licensing-and-data.md) | Dependency licenses, reference-only material and privacy handling (B34) |

## Roadmap and validation

| Document | What it covers |
| --- | --- |
| [Roadmap and backlog](06-roadmap-and-backlog.md) | Development phases, dependencies, release gates, and implementation tasks |
| [Advanced roadmap](22-advanced-research-roadmap.md) | Additional delivery tracks, 30 tasks, qualification gates and next implementation slice |
| [Validation and hardware](07-validation-and-hardware.md) | Work before the scanner arrives and the later vehicle validation procedure |
| [Gate reviews](16-gate-reviews.md) | G1/G2 independent review: verdicts, defects found and fixed, notes for hardware qualification |
| [Next session](10-next-session.md) | A precise starting point for development |

## Research

| Document | What it covers |
| --- | --- |
| [Research findings](02-research-findings.md) | WiCAN feasibility, Toyota evidence, open-source comparisons, and unresolved research |
| [Expanded research brief](17-expanded-platform-research.md) | Platform direction, major findings, priorities and gaps in the current implementation |
| [Tool and project landscape](18-tools-and-project-landscape.md) | Professional workflows, 15 GitHub projects and build/integrate/defer decisions |
| [Advanced diagnostic methods](19-drive-and-diagnostic-methods.md) | Whole-drive context, engine/battery analysis, longitudinal comparisons and synthetic experiments |
| [Cases, services and agent](20-workflows-services-and-agent.md) | Owner/mechanic workflows, settings, legitimate key-service research and assistant scope |
| [WiCAN Pro software](35-wican-projects.md) | Other projects that work with the adapter |
| [Sources](09-sources.md) | Primary documentation, repositories, licenses, and pinned research revisions |
| [Expanded sources](23-expanded-research-sources.md) | Dated references, evidence limits and research-package validation |

## Implementation records

| Document | What it covers |
| --- | --- |
| [Planning validation](11-planning-validation.md) | Checks completed on the documents, research records and synthetic design concept |
| [P1 implementation notes](12-p1-implementation.md) | Contracts, policy, simulator and recording (B01–B04) |
| [Acquisition foundation notes](13-acquisition-foundation.md) | ELM framing, scheduler, OBD codecs, replay and local API (B05–B09) |
| [Dashboard and offline completion](14-dashboard-and-offline.md) | Power state, identity checks, rules, reports, exports, dashboard, packaging and the validation record (B10–B17) |

The [planning data](planning/README.md) and [research records](research/README.md) are machine-readable inputs. They do not define supported vehicles.

## Source layout

| Path | Contents |
| --- | --- |
| `src/toyotascan/contracts/` | Measurement, exchange, sweep, DTC/PID report, event and vehicle-profile contracts with a typed decoder model |
| `src/toyotascan/policy/` | Exact-request policy: read services only, reviewed ELM settings and ECU routes only, sealed approvals |
| `src/toyotascan/diagnostics/` | Clocks, transport interface, ELM parser/transport, central scheduler, generic OBD codecs |
| `src/toyotascan/simulator/` | Original vehicle model, synthetic ECUs, ELM emulator (in memory and TCP), 19 scenarios |
| `src/toyotascan/pipeline/` | Shared decoding, normalization, sweep completeness and freshness tracking |
| `src/toyotascan/session/` | Acquisition session coordinator (epochs, reconnect, vehicle power state, identity checks) and the simulation wrapper |
| `src/toyotascan/evidence/` | Derived trips, configuration epochs, context, time-aware features, battery investigations and immutable diagnostic cases; raw files are only read |
| `src/toyotascan/analysis/` | Rule engine with the assessment gate, session summaries and comparison, printable report |
| `src/toyotascan/recording/` | JSONL session format with hash footer, crash-tolerant reader, replay, raw-text verification, SQLite index, exports, redaction, backup |
| `src/toyotascan/api/` | FastAPI app, live hub, WebSocket stream, UI serving and loopback launcher |
| `src/toyotascan/web/` | Built dashboard (generated from `apps/web/`) |
| `apps/web/` | React/TypeScript/Vite dashboard source, unit tests and Playwright task checks |
| `profiles/rules/` | Demonstration rule set with illustrative thresholds |
| `profiles/simulation/` | Simulation-only profile with the 17-block/TB1–TB4/intake target topology and invented battery identifiers |
| `schemas/` | Generated JSON Schemas for the contracts (`toyotascan export-schemas schemas`) |

## Key technical constraints

The battery target is **17 monitored blocks covering 34 physical NiMH modules**, with each block representing two modules. Toyota's original-generation documentation specifies a 244.8 V pack; the 2010 repair-manual description identifies the block grouping. Individual module or cell voltage is not promised through the diagnostic port. See the [battery evidence and limits](05-battery-monitoring.md).

- WiCAN Pro's current manual describes **6.x beta firmware**; the documented stable release is **4.52**. These API families must be handled separately. [Manufacturer documentation](https://docs.meatpi.com/wican-pro/)
- Open-source Camry Hybrid definitions provide useful leads, but the inspected battery queries are scoped to **2012–2017**, and some fields need investigation. They are not a validated 2010 profile. [Pinned signal definitions](https://github.com/OBDb/Toyota-Camry-Hybrid/blob/58cbfd444bbf1fe6733c13dbe50e7fc82d19b95d/signalsets/v3/default.json)

The first vehicle release will perform diagnostic reads. Later service controls require their own documented procedures and validation. Techstream provides a feature and comparison reference; complete Techstream parity is not a release promise.
