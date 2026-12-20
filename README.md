# OpenVehicleLab

OpenVehicleLab is a local vehicle diagnostics dashboard for owners and independent mechanics. Try a simulated drive, review recorded signals and fault codes, or compare evidence from different drives. The first research vehicle is a **US-market 2010 Toyota Camry Hybrid** with a WiCAN Pro adapter.

**Help expand vehicle coverage.** Share a de-identified observation for one feature, check a manufacturer reference or reproduce an example offline. The study tracks each vehicle variant and operation separately. [Contribution guide](docs/40-community-validation.md) · [Vehicle coverage study](docs/39-diagnostic-capability-research.md#vehicle-coverage)

The Python package and command are still named `toyotascan`. [Run it offline](#run-it-offline)

## Project background

This repository contains the research and development plan and the original offline foundation (roadmap B01–B17 and B34): contracts, request policy, an original simulator with 19 scenarios, ELM327-style framing, a central scheduler, generic OBD codecs, power-state and identity handling, session recording and replay, a rule engine with an assessment gate, reports, redacted exports, backup, a local API and a React dashboard served from it. A separate parked test verified four generic readings over WiCAN Pro. The dashboard can now [review the saved capture](docs/36-recorded-vehicle.md). The [recording monitor](docs/37-recording-monitor.md) follows a separate recorder's files. Dashboard vehicle acquisition remains disabled. Initial research was checked on **2026-11-28**; the expanded platform research is dated **2026-11-29, Pacific/Honolulu**.

The expanded direction serves **owners and independent mechanics equally**. Start with the [advanced research brief](docs/17-expanded-platform-research.md): whole-drive analysis, condition-matched history, diagnostic cases, repair verification, external measurements, an evidence-linked assistant, and research into customization and authorized key services. The package includes 15 pinned repository reviews, 42 proposed capabilities, 18 planned experiments and five executed synthetic method demonstrations. Advanced implementation is tracked separately as AR01–AR30; development can continue while the WiCAN Pro is unpowered.

The first advanced slice, **AR01–AR04 plus initial diagnostic cases**, runs offline. **Drive review** shows whole-drive context, gaps, duration-weighted summaries and paired evidence windows, with immutable saved cases. The [implementation and demo guide](docs/25-drive-review-and-cases.md) explains the synthetic example and its limits.

The next slice adds **AR05 capture plans and AR06 event windows**: bounded pre/post context, explicit missing coverage, recorded event-to-case links and backup/replay preservation. Local Markdown tickets, isolated worker claims and locked QA support collaborative development. See [event capture](docs/27-event-capture.md), [contributing](CONTRIBUTING.md) and the [collaboration/QA guide](docs/26-collaboration-and-qa.md).

**AR07 battery investigation** adds a block residual heatmap, synchronized voltage/current/SOC/temperature charts, duration-weighted method details and saved comparisons under shared driving conditions. Coverage, gaps and insufficient evidence remain visible. The [battery workspace guide](docs/28-battery-investigation.md) covers the workflow and reproducible replay/restore demonstration. These are synthetic research results, not battery-health, capacity or remaining-life measurements.

**AR08 engine operation and warm-up** adds an on-demand review of hybrid READY, engine rotation, RPM and coolant readings from synthetic recordings. Open **Drive review**, analyze a recorded drive, then choose **Analyze engine**. See the [engine guide](docs/34-engine-operation.md) and [cross-make WiCAN Pro software review](docs/35-wican-projects.md).

**AR10 Drive history** adds explicit acceptance of several reference recordings, fixed-condition comparisons with later drives, block trends, visible missing support, and immutable saved results. Declared configuration groups keep incompatible recordings separate. The [history guide](docs/30-drive-history.md) explains the method, desktop/tablet workflow, synthetic driving-mix controls and restore demonstration.

**AR11 Maintenance** adds owner/mechanic service observations with linked evidence, occurrence precision, measured/estimated/unknown quantities, and an immutable correction/retraction audit. Configuration changes require preview and explicit acceptance of a new group; prior results remain available with separate current context. The [maintenance guide](docs/31-maintenance-history.md) records the workflow, integrity/recovery limits and acceptance evidence. Demonstrations remain synthetic and do not establish a repair effect.

**AR12 Investigations**, accepted over synthetic recordings at `e5d4428`, adds questions, competing hypotheses, supporting/contradicting/neutral evidence, recorded test plans and explicit inconclusive outcomes. Each attributed revision preserves its exact evidence and maintenance checkpoint; current changes appear separately. Start from a saved Drive review case or the Investigations tab. The [investigation guide](docs/32-diagnostic-investigations.md) explains immutable history, recovery and the 33-stage acceptance. Plans cannot execute actions.

**AR13 Workspace**, accepted over synthetic evidence at `d6b33ff`, connects a saved investigation revision with its exact drive
windows, battery analysis, observed references, history comparisons and maintenance
reports. Open a saved revision in Investigations and choose **Explore this revision
in Workspace**, or select an investigation in the Workspace tab. Owner and mechanic
views share the same evidence; unavailable sources remain explicit. **Return to
pinned revision** restores the original question and revision. See the
[workspace guide](docs/33-unified-workspace.md) for scope and validation.

## Read the plan

| Document | Purpose |
| --- | --- |
| [Project plan](docs/01-project-plan.md) | Product objective, scope, delivery strategy, resources, and success criteria |
| [Research findings](docs/02-research-findings.md) | WiCAN feasibility, Toyota evidence, open-source comparisons, and unresolved research |
| [Requirements and interface](docs/03-requirements-and-ux.md) | Dashboard tabs, live charts, health colors, diagnostic workflows, and tablet behavior |
| [Architecture](docs/04-architecture.md) | Local backend, transport adapters, profiles, scheduler, storage, APIs, and deployment |
| [Battery monitoring](docs/05-battery-monitoring.md) | Battery blocks, temperatures, resistance, health indicators, and measurement limits |
| [Roadmap and backlog](docs/06-roadmap-and-backlog.md) | Development phases, dependencies, release gates, and implementation tasks |
| [Validation and hardware](docs/07-validation-and-hardware.md) | Work before the scanner arrives and the later vehicle validation procedure |
| [Decisions and risks](docs/08-decisions-and-risks.md) | Accepted direction, proposed engineering decisions, open choices, and mitigations |
| [Sources](docs/09-sources.md) | Primary documentation, repositories, licenses, and pinned research revisions |
| [Next session](docs/10-next-session.md) | A precise starting point for development |
| [Planning validation](docs/11-planning-validation.md) | Checks completed on the documents, research records and synthetic design concept |
| [P1 implementation notes](docs/12-p1-implementation.md) | Contracts, policy, simulator and recording (B01–B04) |
| [Acquisition foundation notes](docs/13-acquisition-foundation.md) | ELM framing, scheduler, OBD codecs, replay and local API (B05–B09) |
| [Dashboard and offline completion](docs/14-dashboard-and-offline.md) | Power state, identity checks, rules, reports, exports, dashboard, packaging and the validation record (B10–B17) |
| [Licensing and data review](docs/15-licensing-and-data.md) | Dependency licenses, reference-only material and privacy handling (B34) |
| [Gate reviews](docs/16-gate-reviews.md) | G1/G2 independent review: verdicts, defects found and fixed, notes for hardware qualification |
| [Expanded research brief](docs/17-expanded-platform-research.md) | Platform direction, major findings, priorities and gaps in the current implementation |
| [Tool and project landscape](docs/18-tools-and-project-landscape.md) | Professional workflows, 15 GitHub projects and build/integrate/defer decisions |
| [Advanced diagnostic methods](docs/19-drive-and-diagnostic-methods.md) | Whole-drive context, engine/battery analysis, longitudinal comparisons and synthetic experiments |
| [Cases, services and agent](docs/20-workflows-services-and-agent.md) | Owner/mechanic workflows, settings, legitimate key-service research and assistant scope |
| [Architecture extensions](docs/21-advanced-architecture.md) | Evidence, trips, history, cases, import, analysis jobs and service separation |
| [Advanced roadmap](docs/22-advanced-research-roadmap.md) | Additional delivery tracks, 30 tasks, qualification gates and next implementation slice |
| [Expanded sources](docs/23-expanded-research-sources.md) | Dated references, evidence limits and research-package validation |
| [UX rubric](docs/24-ux-rubric.md) | Agent-based validation: weighted rubric, automated browser checks, naive-reader comprehension rounds, findings and scores |
| [Drive review and cases](docs/25-drive-review-and-cases.md) | AR01–AR04, reproducible evidence, whole-drive timeline and initial saved-case workflow |
| [Collaboration and QA](docs/26-collaboration-and-qa.md) | Local tickets/board, atomic claims, isolated worktrees, recovery and revision-linked QA |
| [Event capture](docs/27-event-capture.md) | AR05/AR06 capture plans, event evidence, cases and reproducible replay/restore demo |
| [Battery investigation](docs/28-battery-investigation.md) | AR07 block heatmaps, synchronized traces, conditioned comparison, immutable evidence and method controls |
| [Drive history](docs/30-drive-history.md) | AR10 observed references, fixed-condition trends, uncertainty, immutable results and multi-drive controls |
| [Maintenance history](docs/31-maintenance-history.md) | AR11 service observations, immutable audit, explicit configuration transitions and recovery controls |
| [Diagnostic investigations](docs/32-diagnostic-investigations.md) | AR12 versioned reasoning, exact evidence, recorded plans/outcomes and restoration |
| [Unified diagnostic workspace](docs/33-unified-workspace.md) | AR13 pinned navigation, scoped charts and owner/mechanic evidence drill-down |

Machine-readable planning aids are in [docs/planning](docs/planning): the feature inventory, research query candidates, source revisions, a non-executable vehicle profile draft, and a synthetic telemetry example. The [expanded research records](docs/research/README.md) add capability/experiment ledgers, repository snapshots and method results. These are planning inputs, not supported vehicle definitions.

## Run it offline

Reproducible development uses Python 3.12.3, Node 22.23.1, npm 10.9.8 and uv 0.9.11 (checked-in version pins are authoritative). Use a POSIX environment, including WSL for Windows. Everything runs against an original simulator; no profile allows contact with a vehicle.

```bash
./dev bootstrap                                  # locked dependencies and local browser
./dev doctor
.venv/bin/toyotascan serve                         # dashboard + API on http://127.0.0.1:8765/ (loopback only)
```

Open the printed address, go to **Sessions**, pick a scenario (for example `block_deviation` or `missing_block_15`) and start it. The built dashboard is committed under `src/toyotascan/web/`; rebuild it after changing `apps/web/`:

```bash
npm --prefix apps/web ci
npm --prefix apps/web run build                    # type-check, then write src/toyotascan/web/
```

For the whole-drive example, run `full_trip` for **300 seconds at 20×**, with recording enabled. Open **Drive review** after it finishes. Compare **35–45 s in epoch 1** with **275–285 s in epoch 2** to investigate the invented battery deviation and save a diagnostic case.

Command line tools:

```bash
.venv/bin/toyotascan scenarios                     # list simulator scenarios
.venv/bin/toyotascan simulate --scenario stored_dtcs --framing elm --scan-at 5 --out sessions/demo.jsonl.gz
.venv/bin/toyotascan inspect sessions/demo.jsonl.gz
.venv/bin/toyotascan report sessions/demo.jsonl.gz --out reports/demo.html
.venv/bin/toyotascan export sessions/demo.jsonl.gz --format csv --out exports/demo.csv   # redacted by default
.venv/bin/toyotascan redact sessions/demo.jsonl.gz --out shared/demo-redacted.jsonl.gz
.venv/bin/toyotascan backup --sessions sessions --out backups/sessions.tar.gz
.venv/bin/toyotascan restore backups/sessions.tar.gz --sessions restored/
.venv/bin/toyotascan trip sessions/a.jsonl.gz sessions/b.jsonl.gz --out sessions/derived   # trip context and coverage (AR01–AR04)
.venv/bin/toyotascan battery-pack sessions/a.jsonl.gz --epoch 1 --out battery.json       # offline AR07 evidence; new output only
.venv/bin/toyotascan emulator --port 35000         # ELM-style TCP emulator (loopback)
.venv/bin/python scripts/demo_drive_history.py --out output/history-demo  # fresh synthetic history and restored evidence
.venv/bin/toyotascan serve --sessions output/history-demo/sessions        # open Drive history and its saved comparison
.venv/bin/python scripts/demo_maintenance_history.py --out output/maintenance-demo  # new directory; synthetic audit and two eras
.venv/bin/toyotascan serve --sessions output/maintenance-demo/sessions                # open Maintenance and Drive history
.venv/bin/python scripts/demo_investigation_case.py --out output/investigation-demo  # new directory; synthetic reasoning and restoration
.venv/bin/toyotascan serve --sessions output/investigation-demo/sessions              # open Investigations
```

Development and QA:

```bash
./dev tickets ready
./dev board                                       # open output/tickets/index.html
./dev check                                       # fast automated suite and consistency checks
./dev qa                                          # full suite, clean revision required
.venv/bin/python scripts/demo_event_case.py --out output/demos/my-event-demo
.venv/bin/python scripts/demo_battery_case.py --out output/demos/my-battery-demo
```

Each QA run writes a manifest, command logs and hashed artifacts under `output/qa/`. Automated UX criteria and separate U1 comprehension evidence are distinguished; see the [QA guide](docs/26-collaboration-and-qa.md).

For scripts, the API token is printed by `serve` (`X-ToyotaScan-Token` header). During frontend development run `npm --prefix apps/web run dev` and open `http://localhost:5173/?token=<token>` with `toyotascan serve --allow-origin http://localhost:5173`.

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

`sessions/` is git-ignored because real sessions can contain identifying data.

## Recommended direction

The interface is React/TypeScript served by a local Python/FastAPI backend. The backend owns the WiCAN connection, schedules diagnostic requests, preserves raw replies, applies validated decoders, and streams normalized measurements to the browser. Start with ELM-compatible TCP access; keep firmware-specific HTTP, USB, and raw CAN adapters behind the same interface.

Implement simulation and replay first. A demonstrable interface, decoder tests, recording, exports, and connection-failure behavior can be developed without a scanner. Only real captures and reference comparisons can establish vehicle compatibility.

The battery target is **17 monitored blocks covering 34 physical NiMH modules**, with each block representing two modules. Toyota's original-generation documentation specifies a 244.8 V pack; the 2010 repair-manual description identifies the block grouping. Individual module or cell voltage is not promised through the diagnostic port. See the [battery evidence and limits](docs/05-battery-monitoring.md).

Two research findings shape the implementation:

- WiCAN Pro's current manual describes **6.x beta firmware**; the documented stable release is **4.52**. These API families must be handled separately. [Manufacturer documentation](https://docs.meatpi.com/wican-pro/)
- Open-source Camry Hybrid definitions provide useful leads, but the inspected battery queries are scoped to **2012–2017**, and some fields need investigation. They are not a validated 2010 profile. [Pinned signal definitions](https://github.com/OBDb/Toyota-Camry-Hybrid/blob/58cbfd444bbf1fe6733c13dbe50e7fc82d19b95d/signalsets/v3/default.json)

The first vehicle release will perform diagnostic reads. Later service controls require their own documented procedures and validation. Techstream provides a feature and comparison reference; complete Techstream parity is not a release promise.

## License

ToyotaScan is available under the [MIT License](LICENSE). The bundled dashboard dependencies retain their [third-party notices](THIRD_PARTY_NOTICES).
