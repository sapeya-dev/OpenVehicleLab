# Development roadmap and backlog

## Research phase for broader coverage

The [first coverage study](39-diagnostic-capability-research.md) compares two 2010 Camry powertrains and a 2025 Explorer test group. It recommends a read-only code detail view first. Review the [five code examples](39-diagnostic-capability-research.md#trouble-code-pilot) and [acceptance criteria](39-diagnostic-capability-research.md#delivery-order) before implementation. Hardware and service gates remain separate.

## Delivery assumptions

Estimates are engineering effort for one experienced developer, with occasional technician support and available reference information. Hardware delivery, vehicle availability, licensed service information and technician/reference-tool access have external lead times. Arrange them before P4; waiting for them is not included in its 2–3 engineering weeks. Ranges are provisional; mapping Toyota enhanced diagnostics is the largest uncertainty.

The original baseline through G6 was approximately **18–30 engineering weeks**, plus a planning reserve of roughly 25%: **about 23–38 engineering weeks**, excluding external lead times. This historical estimate includes foundation work now completed; it is not remaining effort. The 2026-11-29 [advanced roadmap](22-advanced-research-roadmap.md) separately estimates A1–A5 offline capabilities at 8–14 additional weeks, about 10–18 with reserve. Hardware qualification, expanded systems, service functions and other vehicles retain separate dependencies and estimates.

## Phases and gates

| Phase | Effort | Work | Dependency | Exit gate |
| --- | --- | --- | --- | --- |
| P0 Research and planning | Current planning package; remaining access research in P4 | Scope, evidence, UX, architecture and question register | User vehicle/platform choice | G0: reviewable development baseline; unknowns explicit |
| P1 Contracts and simulator | 2–3 weeks | Profile/measurement contracts, original ECU simulator, modes and fixtures | G0 | G1: repeatable synthetic scenarios; no hardware path in replay |
| P2 Acquisition foundation | 3–4 weeks | ELM parser, query scheduler, request policy, recording/replay, generic OBD codecs | G1 | G2: end-to-end simulated reads survive error cases |
| P3 Dashboard preview | 3–5 weeks | Overview, Engine, Battery, Diagnostics, session charts, contextual rules and reports | P1; complete after G2 | G3: offline task checks and keyboard/touch layout acceptance; tablet LAN use remains later |
| P4 Hardware feasibility | 2–3 weeks | Qualify WiCAN firmware/path, identity, generic reads and battery query availability | Hardware + G2 + arranged reference access | G4a: stable generic transport; G4b: complete battery response path and evidence sufficient to attempt decoding |
| P5 Enhanced Camry diagnostics | 5–9 weeks | Battery mapping, engine details, DTC/INF, freeze frames, condition-aware analysis | G4a for engine; G4b for battery; reference access | G5: exact-car engine comparisons and required battery channels validated |
| P6 First vehicle release | 3–6 weeks | Soak/recovery, packaging, reports, performance, documentation and usability | G3 + G5 | G6: release gate matrix passes, task checks repeated and installation reproducible |
| P7 Additional Camry systems | 3–6+ weeks | Brake, hybrid thermal detail, HVAC, TPMS, body, EPS, SRS capability expansion | G6; may investigate during P5 | G7: per-system verification; unknown coverage remains explicit |
| P8 Selected service controls | Per-operation estimate | DTC clear, selected stationary tests and qualified convenience settings; authorized key/OEM handoff research in AR22–AR26 | G7 + exact procedures + qualified review for native execution; research can start earlier | G8: preconditions, outcome, disconnect and recovery demonstrated per enabled operation |
| P9 Other vehicles | 2–4+ weeks for initial extension, then vehicle-specific | Second profile, topology generalization, regression and contributions | G6 minimum | G9: second vehicle works without Camry code branches |

The original 18–30 week baseline is the sum of P1–P6. The offline implementation and automated checks are now recorded in [the dashboard notes](14-dashboard-and-offline.md); G3 is validated by agent-based checks against the [UX rubric](24-ux-rubric.md) (D23); a human walkthrough is optional. The older design concept alone was not evidence of completing P3.

```mermaid
flowchart LR
    G0[Planning] --> G1[Contracts and simulator]
    G1 --> G2[Acquisition and replay]
    G1 --> UI[Dashboard implementation]
    G2 --> G3[Offline preview]
    UI --> G3
    HW[WiCAN and vehicle access] --> G4A[Generic transport G4a]
    G2 --> G4A
    REF[Reference diagnostics and service information] --> G4A
    G4A --> G4B[Battery response feasibility G4b]
    REF --> G4B
    G4A --> ENG[Engine qualification]
    G4B --> BAT[Battery qualification]
    ENG --> G5[Validated Camry engine and battery]
    BAT --> G5
    G3 --> G6[First vehicle release]
    G5 --> G6
    G6 --> SYS[Additional systems]
    SYS --> CTRL[Selected service controls]
    G6 --> VEH[Second vehicle profile]
```

## Implementation backlog

Items start planned unless implementation or validation is explicitly recorded. The status below applies to the original B backlog. Expanded proposals use separate AR identifiers; no remote issues or messages have been sent by this planning work.

**Status (2026-11-29):** The original offline foundation B01–B17 and B34 is implemented, with validation recorded in the linked notes. B01–B09 are covered in the [P1 notes](12-p1-implementation.md) and [acquisition foundation notes](13-acquisition-foundation.md). B10–B17 (dashboard, chart primitives, engine and battery workspaces, rule engine, DTC/readiness workflow, session compare, reports, offline packaging) and B34 are covered in the [dashboard notes](14-dashboard-and-offline.md) and the [licensing review](15-licensing-and-data.md). Gate status: G1 and G2 passed with notes after an independent review, which found eight defects; all are fixed with regression tests ([gate reviews](16-gate-reviews.md)). G3 automated task checks, emulated touch-layout acceptance and an unfamiliar-scenario walkthrough passed, and the owner chose agent-based validation: the [UX rubric](24-ux-rubric.md) scores truthfulness, efficiency, accessibility, layout, performance, resilience, data features and content, plus a naive-reader comprehension gate (D23). A human walkthrough is optional. B18 onward need hardware, the vehicle, service data or a release decision. B29 (tablet LAN), B30–B32 (service operations), B33 and B35 depend on later gates. **Additional offline work is proposed in AR01–AR30**; AR01–AR04 (trip, context and evidence contracts, time-aware features) are implemented ([status](22-advanced-research-roadmap.md#implementation-status)). The rest is not blocked by waiting for hardware or owner feedback.

| ID | Priority | Deliverable | Dependencies | Done when |
| --- | --- | --- | --- | --- |
| B01 | P0 | Runtime/profile/measurement schemas | G0 | Examples validate; mode/evidence/quality are separate |
| B02 | P0 | Query and policy model | B01 | Exact reviewed requests and bounded adapter settings represented |
| B03 | P0 | Original synthetic ECU simulator | B01 | Normal, cold, hot, missing-data and corrupt-reply scenarios deterministic |
| B04 | P0 | Raw session format | B01 | Transcript, timestamps, provenance and privacy fields round-trip |
| B05 | P0 | ELM stream parser | B02–B04 | Fragmentation, prompt, headers, echo and multi-response fixtures pass |
| B06 | P0 | Central scheduler | B02, B05 | One transaction owner; duplicate subscriptions merge; backoff bounded |
| B07 | P0 | Generic OBD codecs | B05 | Supported-PID discovery and a small read subset decode independently |
| B08 | P0 | Replay mode | B04–B07 | Reproducible values/events; cannot instantiate hardware |
| B09 | P0 | API and live stream | B01, B06 | Typed contract, bounded queues, epoch/gap handling |
| B10 | P0 | Overview and system navigation | B09 | Coverage, source and evidence clear; provisional view separated; G3 task checks pass |
| B11 | P0 | Chart primitives | B09 | Linked cursor, units, gaps, bands, min/max downsampling |
| B12 | P0 | Engine health workspace | B07, B11 | Correlated engine data with contextual explanations |
| B13 | P0 | Battery workspace | B03, B11 | 17-block fixture, thermal views, incomplete-sweep handling |
| B14 | P0 | Health rule engine | B01, B11 | Context, hysteresis, persistence and missing-data cases pass |
| B15 | P0 | DTC and readiness workflow | B07, B10 | ECU/status/detail preserved; no clear route in first release |
| B16 | P1 | Session compare and reports | B08, B11 | Reproducible report includes sources, gaps and redaction |
| B17 | P1 | Offline packaging and access | B09, B10 | One local launcher; origin checks; no internet dependency |
| B18 | P0 | WiCAN commissioning record | Hardware | Exact SKU/firmware/link/settings and rollback information recorded |
| B19 | P0 | Generic vehicle qualification | B05–B07, B18 | Supported reads compared; baseline scan preserved |
| B20 | P0 | Enhanced battery feasibility | B19, reference access | G4b passes: complete response obtainable and decoding plan has sufficient evidence; otherwise gate stays open |
| B21 | P0 | Battery decoder and golden captures | B20 | All blocks and temperature targets checked; current sign verified |
| B22 | P0 | Enhanced engine and hybrid profile | B19, service data | Each enabled signal has exact-car evidence and fixtures |
| B23 | P0 | Enhanced faults and freeze frames | B22 | Codes/detail snapshots match reference within declared scope |
| B24 | P0 | Sampling and thermal qualification | B21, B22 | Actual rate, coherence, latency and rule context measured |
| B25 | P0 | Power/reconnect/session recovery | B18, B24 | Ignition changes, sleep and cable/network loss recover cleanly |
| B26 | P1 | Brakes and stability | B19, service data | Wheel/regen/status and DTC subsets independently validated |
| B27 | P1 | HVAC, TPMS, body, EPS and SRS inventory | B19, service data | Read-only capability matrix and system-specific fixtures |
| B28 | P0 | Release validation and documentation | B12–B25 | G6 matrix and repeated UX tasks pass; report and known limitations recorded in repo |
| B29 | P1 | Tablet LAN deployment | B17, B28 | Authenticated UI, touch layout and reconnect verified |
| B30 | P2 | Bounded service operation executor | G7 | Operation identity, preconditions, lease and audit enforced |
| B31 | P2 | DTC clear workflow | B30, exact procedure | Snapshot saved, consequences explained, outcome verified |
| B32 | P2 | Candidate fan/pump service test | B30, qualified procedure | Timeout/disconnect/restore validated; no automatic road activation |
| B33 | P1 | Second vehicle profile | G6 | Different topology supported; Camry regressions pass |
| B34 | P1 | Data/license distribution review | Public release intent | Attribution and redistribution decisions resolved for included material |
| B35 | P2 | Optional MQTT and advanced exports | G6 | Telemetry-only integration cannot become a second acquisition owner |

## First implementation iteration

Deliver B01–B04 and a minimal vertical slice: a synthetic coolant trace and a 17-block battery sweep pass through the same normalization and recording contract. Include TB1–TB4 plus intake as the target thermal schema. Add missing block, wrong topology and disconnected scenarios immediately.

Next complete B05–B09 against the simulator, then the visual workspace. Do not spend the first iteration implementing many isolated gauge components or copying an unverified Toyota PID list.

## Feasibility decision after hardware arrives

G4a passes only when the chosen firmware/link sustains reviewed generic reads, identifies responders, handles stop/reconnect and preserves evidence without unexplained induced faults. G4b passes only when the complete enhanced battery response set is obtainable on the identified vehicle, including the 17-position voltage payload and thermal/current/SOC candidates, with enough documentation or reference evidence to attempt decoding. G4b does not establish numerical correctness; that belongs to G5.

Time-box the first battery communication investigation to the P4 range. If a complete ELM response cannot be qualified, compare a wired path or a raw CAN/ISO-TP adapter and document the limitation. If Toyota definitions remain unresolved, continue generic dashboard, engine and replay work under G4a while G4b and battery qualification remain open. A revised investigation plan does not count as a passed gate. Do not relabel the product as fully supported to meet a date.

## Release gate matrix

| Battery state | Permitted delivery | G5 / G6 result |
| --- | --- | --- |
| Core channels complete and cross-validated; reliability and UX checks pass | Camry diagnostic release with explicit status for optional resistance, cooling and other capabilities | Eligible to pass with validated engine scope and all other checks |
| Responses observed but decoder or reference comparison incomplete | Clearly labeled Engineering / provisional view; no normal health assessment from those readings | Open |
| Some required blocks, thermal channels, SOC, current or battery fault reads unavailable | Live-foundation engineering preview with partial/unknown coverage; continue investigation | Open; required core coverage cannot be waived |
| Battery communication unavailable; generic transport qualified | Generic live-foundation engineering preview and offline battery simulation | Open |
| Transport unqualified | Offline simulation and replay only | Open |

Required battery core is defined in the [battery completion gate](05-battery-monitoring.md#battery-completion-gate). A future decision to release a separately scoped generic-only product would require an explicit roadmap change; it cannot silently satisfy G6. G3/G6 usability checks are defined in the [interface requirements](03-requirements-and-ux.md#presentation-and-accessibility-targets).

Release gates can accept explicit unavailable optional capabilities. They cannot waive incorrect decoding, hidden stale data, incomplete battery topology, or uncontrolled vehicle writes.
