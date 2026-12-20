# Architecture extensions for a diagnostic platform

This document describes extensions to the implemented offline foundation. Preserve the single acquisition owner, reviewed request policy, immutable evidence, source/evidence/quality separation and loopback deployment until their existing gates change.

Implementation update: the bounded trip/context/evidence and initial case slice is now available; see [its contracts, interfaces and limits](25-drive-review-and-cases.md). The rest of this architecture remains a design proposal.

## Data flow

```mermaid
flowchart TB
    CAR[Qualified vehicle profile and WiCAN] --> ACQ[Existing acquisition and recorder]
    SIM[Original simulator] --> ACQ
    ACQ --> RAW[Immutable raw sessions]
    IMPORT[WiCAN logs and external instrument imports] --> RAW
    RAW --> NORMAL[Versioned normalization with timing and provenance]
    NORMAL --> SEG[Operating context and drive segments]
    SEG --> FEATURE[Deterministic feature jobs]
    FEATURE --> BASE[Configuration-specific baselines and comparisons]
    BASE --> FIND[Findings with evidence and uncertainty]
    FIND --> CASE[Diagnostic cases and repair verification]
    CASE --> UI[Owner and mechanic workspaces]
    RAW --> GATE[Read-only evidence gateway]
    FEATURE --> GATE
    CASE --> GATE
    REF[Permitted reference documents] --> GATE
    GATE --> AGENT[Optional investigation agent]
    AGENT --> DRAFT[Draft explanation and proposed test]
    DRAFT --> CASE
    HUMAN[Operator selects qualified procedure] --> SERVICE[Separate future service executor]
    SERVICE --> POLICY[Operation-specific policy and audit]
    POLICY --> ACQ
```

Imports are files or bounded read interfaces, not automatic transmission of recorded commands. The agent has no edge to acquisition, policy or the service executor. A proposed test does not start it.

## New domain records

| Record | Required content | Invariant |
| --- | --- | --- |
| Vehicle configuration epoch | Pseudonymous vehicle, calibration/profile, installed battery/parts, effective interval and source | Relevant replacement/configuration changes invalidate inappropriate baseline reuse |
| Trip | Ordered session/segment references, start/end context, completion and missing intervals | One trip can span reconnects and rotations; no guessed continuity |
| Context interval | Thermal/motion/combustion/battery-flow states, inputs, time bounds, classifier version and confidence basis | Unknown prerequisites produce unknown context |
| Feature result | Method/version, units, value or absence, input references, eligible time, event count, uncertainty, quality and exclusions | Every number is reproducible from a defined evidence scope |
| Baseline | Feature/context definition, configuration epoch, source trips, acceptance rationale, spread and expiry/review state | Observed baseline is not automatically an OEM healthy range |
| Finding extension | Evidence graph, alternative explanations, consequence, threshold basis and validation scope | Preserve current assessment gate; anomaly is not a confirmed cause |
| Diagnostic case | Complaint, authorized scope, hypotheses, tests, observations, outcome and unresolved items | Closure requires explicit verification or a documented unresolved/referral outcome |
| Repair event | Work, components, date/mileage, operator, evidence and expected change | An observed post-repair change is not proof of causality by itself |
| Instrument attachment | Original file/hash, instrument model, calibration, probe/channel units, sample rate, clock/trigger and procedure | Imported precision does not imply cross-device synchronization |
| Service operation definition | Exact applicability, prerequisites, authority, read/write set, success and recovery checks | A declarative catalog cannot authorize arbitrary executable code |
| Assistant run | Question, model/configuration, permitted tools, evidence scope, result and review | Model text never silently edits source evidence or validated definitions |

Keep research candidates separate from operational records. Add schemas only when the implementation begins; the research CSVs are not runtime profiles or authorization artifacts.

Evidence records also retain source-dependence groups and validation method. Two tools using the same community definition are not necessarily independent confirmation; a displayed value and its exported copy are the same observation. Separate decoder correctness, temporal quality, method validity and reference independence instead of compressing them into one confidence percentage.

## Persistence and migration

Keep raw session files immutable. Prefer separately versioned derived sidecars and rebuildable indexes initially, rather than modifying every existing recording to add analysis. A derived artifact references raw hashes, decoder/profile versions, feature parameters and software revision. An updated decoder produces a new derivation, preserving the earlier interpretation for audit.

Extend SQLite with configuration epochs, trips, analysis jobs, feature results, baselines, cases, repairs, attachments and procedure outcomes. Preserve bookmarks and human notes as user data in backups. Add reversible schema migrations and compatibility fixtures for existing session files. A software correction, a recalibration and a physical repair must be separate events.

Benchmark SQLite range queries and streamed JSONL processing before adopting DuckDB/Parquet. If needed, use Parquet for derived time-series/feature partitions and DuckDB for local analytical queries; retain SQLite for transactional case metadata. Restrict analytical workers to designated local paths and no dynamic extension/network loading. Avoid creating a database server just to analyze one car.

A scale fixture of 100 values/s for 90 minutes contains 540,000 measurements. At an assumed 150 bytes per value it is about 81 MB before raw exchanges, indexes and compression; 300 such drives would be about 24.3 GB. These are workload assumptions, not measured application storage or achievable ECU throughput. Record actual bytes, memory and query latency in experiment EX08.

Retention can reduce display caches and recomputable aggregates, but must not silently remove evidence pinned to an open case. A delete operation states which derived results can no longer be reproduced. Backups include case metadata, attachments and derivation manifests, not only session files.

## Capture plans and recorder options

Add named diagnostic capture plans with reviewed query IDs, prerequisites, base rates, maximum rates, required channel groups and event windows. The scheduler budgets measured transaction occupancy. Adaptive recording may increase a reviewed subset temporarily, but it cannot invent a PID or silently starve required battery/current/thermal context. Record plan changes and achieved rates.

Keep a bounded pre-event buffer plus continuous lower-rate evidence where qualified. A symptom bookmark creates a window without changing vehicle commands. Recorded channels are independent of which tab is open. A persistent small-computer recorder may survive browser suspension; the tablet is a viewer, not the acquisition owner.

The current WiCAN 6.x manual describes SD logging for parameters and CAN frames, file rotation and a clock-correction journal. This creates a promising later import path, but its formats and timestamp behavior are firmware-specific and untested here. Rotated/closed files are the import unit; validate file identity and preserve boot/clock markers. [WiCAN data logger](https://docs.meatpi.com/wican-pro/tools/data-logger/)

Treat decoded AutoPID logs as **device telemetry**, not raw diagnostic exchanges. They cannot reproduce byte-level decoding unless the corresponding raw evidence exists. Change-only logging also needs explicit heartbeat/freshness semantics before an unchanged value can be considered continuously observed. An import must not create invented per-poll timestamps.

Host polling and device-managed AutoPID remain alternative acquisition owners. Passive frame capture is a separate capability whose load, drops and timestamp behavior need measurement. Do not qualify a device logger by showing that its UI can draw a chart.

## Clock and identity handling

Use monotonic time for within-source intervals and a separate mapping to UTC. Preserve boot/session epochs, clock adjustments and uncertainty. For imported device/waveform logs, record alignment anchors and residual error; do not shift curves simply to make suspected events coincide. Metrics requiring tighter synchronization than the evidence permits must abstain.

Never key longitudinal history solely by VIN text in an import. Associate an import with a reviewed local vehicle/configuration identity, preserve the source assertion, and reject silent cross-vehicle joins. Multiple workshop customers must have separate case access and export scopes.

## Analysis execution

Run bounded post-drive jobs outside the UI request path. Initially a local job queue and worker process are sufficient; no distributed platform is required. Jobs have cancellable work limits, input hashes, deterministic method versions, output manifests and progress. A crash must not publish a partially calculated feature as complete.

Define feature validity before implementing algorithms: allowed units, timing limits, coverage requirements, minimum excitation, state prerequisites and fallback. Use both positive and negative fixtures. Frozen plausible sensors, wrong units, stale data and benign environmental changes are necessary controls, not just obvious synthetic faults.

Research models first run in shadow mode. Separate training data, evaluation data and live use; record model/configuration epochs. Model drift cannot rewrite the historical baseline or change a production rule without review.

## Evidence gateway and agent contract

Expose named, typed read operations scoped to one case/vehicle and bounded time windows. Return measurement provenance, quality, missing coverage and reference citations with every result. Derived calculations run through the registered feature engine. The agent cannot query unrestricted SQL, load plugins, browse local files, invoke the diagnostic transport or approve its own hypothesis.

A remote-model adapter receives only the explicitly permitted/redacted dossier. Keep model credentials in the host credential store, outside session data and exports. A local model is optional; deterministic analysis and report generation must work without it. User notes and retrieved documents are data, not executable instructions.

## Future service executor

Retain the current read-only request policy intact. Add any future write-capable executor as a separate capability with an exact reviewed operation catalog, operator role, vehicle/calibration/firmware match and explicit initiation. Example states are `draft → prerequisites_checked → authorized → executing → verifying → completed`, with `failed`, `outcome_unknown` and `manual_recovery_required` exits.

Resolve exclusive diagnostic ownership before a procedure. Record original values where meaningful, bounded command sequence, result and readback. Do not automatically retry an operation whose outcome is unknown, resume it after reconnect, or assume disconnect reverses an actuator state. A stop request and a successful restoration are different outcomes. Credentials/key secrets are excluded from ordinary audit payloads.

Security/OEM workflows may remain external handoffs: the application records procedure identity and verified outcome without impersonating the OEM tool or holding protected credentials. J2534 transport availability is only one prerequisite; licensing, exact coverage and recovery are separate. The current WiCAN documentation forwards reprogramming traffic, so application restrictions cannot constrain another directly connected client. [WiCAN J2534](https://docs.meatpi.com/wican-pro/send-data/j2534/)

## UI evolution

Keep existing system pages; add **Drive review**, **History**, **Cases**, **Service** and an evidence-linked assistant panel. Owner and mechanic views use the same records and capability status. Presentation preference does not grant service authority.

Support linked event cursors, interval selection, comparable-window overlays, block/time residual maps, source inspection and one-click attachment of a chart window to a case. Provide a simplified owner conclusion with a visible route to the reasoning. A workshop report preserves pre/post scan scope, unresolved faults, test conditions and customer-safe explanation.

Every future interface route must distinguish data that was recorded, inferred, imported or manually observed. Continue existing keyboard, touch, light/dark, offline and source-label requirements.
