# Local dashboard architecture

The 2026-11-29 [architecture extension](21-advanced-architecture.md) adds proposed trip/context, longitudinal evidence, case/repair and assistant contracts over this foundation. It retains the existing single acquisition owner and current read-only policy. Advanced work is tracked separately in [AR01–AR30](22-advanced-research-roadmap.md).

## Proposed stack and deployment

Use **React and TypeScript** for the UI, **Vite** for asset builds, **Python with FastAPI** for the local service, and **SQLite** for session metadata and indexed measurements. Serve built UI assets from the local service so normal use needs one process and one origin. Pin supported dependency versions during implementation, after confirming the host OS.

This choice favors Python's diagnostic/data tooling and a flexible chart interface. The official projects document the relevant UI, API and embedded-storage capabilities: [React](https://react.dev/), [Vite](https://vite.dev/guide/), [FastAPI](https://fastapi.tiangolo.com/), [SQLite](https://www.sqlite.org/whentouse.html). The choice is proposed architecture, not a hardware-tested stack.

Begin on the development laptop. Package a local launcher after the acquisition contract stabilizes. A small Linux computer can later own the adapter while a tablet connects to its authenticated local UI. Container packaging is optional for development and network-only deployment; do not make USB access or first-time installation depend on Docker.

## System structure

```mermaid
flowchart TB
    UI["Browser: overview, systems, charts, reports"]
    API["Local API and telemetry stream"]
    SESSION["Session coordinator and capability registry"]
    RULES["Contextual health rules"]
    STORE["SQLite and raw session files"]
    DECODE["Validated decoders and quality checks"]
    SCHED["One query scheduler and transport owner"]
    POLICY["Outbound request policy"]
    ELM["ELM TCP or qualified USB adapter"]
    HTTP["Versioned WiCAN telemetry adapter"]
    RAW["Optional CAN and ISO-TP adapter"]
    SIM["Synthetic ECU simulator"]
    REPLAY["Recorded transport replay"]
    WICAN["WiCAN Pro"]
    CAR["Vehicle ECUs"]
    PROFILE["Versioned vehicle profile and evidence"]
    UI <--> API
    API <--> SESSION
    SESSION --> SCHED
    PROFILE --> SESSION
    PROFILE --> DECODE
    SCHED --> POLICY
    POLICY --> ELM
    POLICY --> RAW
    SCHED --> SIM
    SCHED --> REPLAY
    ELM <--> WICAN
    RAW <--> WICAN
    HTTP --> DECODE
    WICAN --> HTTP
    WICAN <--> CAR
    ELM --> DECODE
    RAW --> DECODE
    SIM --> DECODE
    REPLAY --> DECODE
    DECODE --> STORE
    DECODE --> RULES
    DECODE --> API
    RULES --> API
```

Select exactly one acquisition mode per session: host polling, WiCAN-managed telemetry, simulation, or replay. The diagram shows alternative adapters, not simultaneous pollers. Passive capture may be qualified separately, but it must not introduce another diagnostic transmitter.

## Core components

| Component | Responsibility | Boundary |
| --- | --- | --- |
| Session coordinator | Identity, state transitions, mode, cancellation, reconnect | A reconnect creates a new source epoch and rechecks identity |
| Capability registry | Which signals/operations are supported and why | UI areas are capability-driven; a tab is not an ECU |
| Query scheduler | Aggregate subscriptions, priorities, deduplication, rate limits and backoff | Only one in-flight ELM transaction initially |
| Request policy | Validate exact requests, adapter configuration and profile permissions | Profiles cannot grant themselves new vehicle authority |
| Transport adapters | TCP/serial framing, deadlines, errors and raw recording | Do not interpret vehicle health |
| Diagnostic codecs | Generic OBD and Toyota local-ID responses; UDS only where applicable | Preserve source ECU and service/identifier identity |
| Decoders | Byte extraction, scaling, units, sentinels and validation | No unrestricted expression evaluation |
| Quality engine | Freshness, incomplete sweeps, invalid values, skew and source quality | A plausible number is not proof of validity |
| Health rules | Context, thresholds, persistence, hysteresis and explanations | No rule executes vehicle commands |
| Recorder/replay | Immutable raw exchanges and repeatable normalized results | Replay has no hardware transport factory |
| API/UI | Read models, actions, reports and live updates | Browser cannot send raw adapter/vehicle requests |

Name the layers **ECU → query → signal**. Reserve “battery block” for a physical diagnostic grouping. A single query may return many block voltages, so the scheduler operates on queries rather than polling each displayed signal.

## Connection and transport contract

Each adapter exposes connect, identify capabilities, execute an approved diagnostic request where supported, receive timestamped results, cancel, and close. HTTP/MQTT ingestion adapters declare that they cannot execute host queries. The capability descriptor includes firmware, framing mode, timestamp support and maximum qualified payload size.

ELM TCP is the first choice because it is documented across the relevant WiCAN generations. Validate echo, line endings, prompt termination, headers on/off, multi-ECU replies, `NO DATA`, `STOPPED`, buffer errors, split packets, timeouts and reconnects. The `>` prompt belongs to adapter framing, not vehicle payload.

Choose explicitly whether the ELM layer returns already assembled diagnostic payloads or header-bearing frame lines. Normalize that form once. With raw CAN, a host ISO-TP implementation handles segmentation and flow control. Never apply ISO-TP framing twice or mistake continuation/header bytes for sensor bytes. Do not claim CAN-wire fidelity from a log containing only ELM text.

Keep adapter identity/version separate from the ELM interpreter's version. Feature-detect read endpoints and handle missing APIs without falling into a different firmware configuration path. No automatic firmware upgrades or profile downloads during a diagnostic session.

## Scheduling and performance

Tabs subscribe to normalized signals. The query planner unions those subscriptions with the configured recording set, groups signals by query, and requests each query once. Closing a tab may reduce display-only work but must not silently remove recorded channels.

Initial planning classes are: key visible engine signals approximately 1–5 Hz; complete battery sweep approximately 1 Hz; temperatures/status approximately 0.2–1 Hz; DTC scans and identity on demand. These are priorities and targets, not guaranteed rates. Start hardware tests at about one request per second and increase only after measuring latency and errors.

Use measured service occupancy `sum(query_rate × observed_transaction_time)` with a proposed ceiling near 60% during initial qualification. This is scheduler occupancy, **not measured CAN bus utilization**. Eight independent 100 ms queries at 1 Hz consume 80% before failures or overhead; at the proposed ceiling their equal rate is only 0.75 Hz. A batched query containing 17 values can radically change the budget.

Log achieved rates, queue delay, transaction percentiles, timeout counts and dropped samples. Deprioritize display-only updates, expensive scans and optional signals before losing battery coherence. Capture-plan channels remain recorded even when their charts are hidden. Reduce rates on repeated errors; bound retries and enter degraded/disconnected state. A timeout does not prove lack of ECU support.

The UI renders independently from acquisition: a smooth cursor or transition must not fabricate samples. Send bounded batches over the live stream, cap chart history in memory, and apply backpressure. Target receipt-to-display under 250 ms on the selected laptop; establish a benchmark workload before accepting the target.

## Data contracts

Every measurement carries:

- Session ID, source mode, connection epoch, sample/query sequence and ECU identity.
- Stable signal ID, canonical unit, value or explicit absence, and measurement kind: ECU-reported, derived, user annotation, or synthetic.
- Request start/finish time, receive time on a monotonic clock, wall-clock time, and source timestamp when supplied. Record timestamp quality and uncertainty.
- Profile version/hash, decoder version, firmware/adapter identity, raw exchange reference and validation status.
- Quality reasons, freshness deadline, and battery sweep/group identity when applicable.

Keep separate axes for **measurement quality** (`valid`, `stale`, `missing`, `invalid`, `incomplete`), **support evidence** (`candidate`, `documented`, `observed`, `cross_validated`), and **health assessment** (`unknown`, `within_reference`, `warming`, `advisory`, `critical`). A simulated value can be internally valid but can never become vehicle evidence.

A vehicle profile contains identity constraints, calibration fingerprints, expected topology, ECU routes, query definitions, payload checks, typed decoder operations, signal metadata, sampling preferences, source/license records and validation records. Runtime profiles are reviewed immutable inputs. Imported candidate definitions start disabled. Generic standard reads may use a reviewed baseline profile after supported-PID discovery; enhanced queries require a specifically reviewed qualification profile before vehicle experiments and independent validation before normal use.

Qualification sessions expose observed-only enhanced values through an Engineering / provisional read model. This is a view and evidence policy, not a fifth acquisition transport. Normal dashboard subscriptions exclude these values, and the health engine returns unknown for them. The API and exports preserve their evidence tier; switching the UI cannot promote evidence or authorize additional requests.

Do not use `eval` for community formulas. Compile a small typed decoder model: bounded byte/bit extraction, byte order, signed/offset encoding, affine scaling, enumerations and explicit sentinel handling. Record offsets relative to the normalized payload, specifying whether service and identifier bytes are excluded.

## Storage and API design

Store vehicles, profiles, sessions, ECU inventories, query metadata, signals, fault snapshots, alerts, annotations and validation records in SQLite. Use batched writes and WAL after verifying shutdown/recovery behavior. Store original transport exchanges in append-only session files, with offsets and hashes referenced from the database. Keep local VIN data private and offer pseudonymous exports.

Start with SQLite plus compressed JSONL. Add Parquet export only when useful for large analysis workloads. For scale planning, 50 signals at 2 Hz yield 360,000 measurements/hour; at an assumed 150 bytes each that is roughly 54 MB/hour before indexes, raw logs and compression. Measure real sizes and expose retention limits; never silently delete a marked evidence session.

| Proposed endpoint | Purpose |
| --- | --- |
| `GET /api/v1/status` | Mode, vehicle, adapter, connection and recording health |
| `GET /api/v1/capabilities` | Available signals, systems, reasons and evidence |
| `GET /api/v1/signals` | Signal catalog and definitions |
| `GET /api/v1/sessions/{id}/samples` | Time-range query with explicit display aggregation |
| `WS /api/v1/stream` | Bounded sample/status/event batches with sequence numbers |
| `POST /api/v1/sessions` | Start an explicit simulation, replay or live session |
| `POST /api/v1/sessions/{id}/stop` | End acquisition and flush recording |
| `POST /api/v1/scans` | Schedule an approved diagnostic read job |
| `POST /api/v1/exports` | Create a redacted report or data export |

These are application API proposals, not WiCAN routes. Generate frontend types from the backend schema. Treat reconnect as a new stream epoch; expose gaps and avoid duplicate inserts. Export rendering must escape vehicle annotations and guard CSV formula injection.

## Local security and vehicle command boundary

Bind to loopback initially. Use a local session secret and validate Host/Origin and WebSocket origin; localhost alone does not prevent a malicious website from reaching a local service. Tablet/LAN mode requires explicit binding, authentication and an appropriate TLS setup. Do not port-forward the scanner or expose raw command routes.

All outbound vehicle requests, including profile initializers, must pass the exact request policy. Initial releases deny DTC clear, actuator tests, security access, routines, resets, programming and writes. Diagnostic reads still transmit requests; only a separately configured passive listener is receive-only. Future control support belongs in a distinct operation executor with preconditions, a lease, a stop/recovery strategy and an audit trail.

On vehicle power changes, cancel pending jobs, invalidate live values, release leases and close the source epoch. Sleep management must distinguish engine-off while READY from vehicle-off. Reconnection must never auto-resume a previous service action.

## Proposed code organization

```text
apps/web/                    React views, charts and accessibility
services/api/                FastAPI and local launcher
packages/diagnostics/        session, scheduler, policy, codecs
packages/vehicle_profiles/   schemas and reviewed vehicle definitions
packages/analysis/           quality, contextual rules and summaries
packages/recording/          raw exchanges, storage, replay, export
simulator/                  original synthetic ECU scenarios
tests/                      fixtures, contracts, integration and UI checks
docs/                       research, decisions, validation and release scope
```

This is a future layout. The P1 backend slice is one installable Python package, `src/toyotascan/`, whose subpackages (`contracts`, `policy`, `simulator`, `recording`, `pipeline`, `session`) map onto the backend rows above; split them into separate packages only if a second consumer needs that. Keep the first implementation a modular single service. Additional processes, cloud services or a message broker need a demonstrated reason.
