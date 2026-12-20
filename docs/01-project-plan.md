# WiCAN Pro vehicle health project plan

## Objective

Create an exceptionally clear, capable vehicle health dashboard for the owner's US-market 2010 Toyota Camry Hybrid. Combine live measurements, contextual health indications, diagnostic trouble codes, battery analysis, and historical comparisons in a local web application. Extend the same architecture to other vehicles through independently validated profiles.

The ambition is to compete with leading public diagnostic tools through clarity, trustworthy measurements, useful analysis, and excellent interaction. Feature count alone is insufficient: a beautifully displayed but incorrectly decoded voltage is a product failure.

## Confirmed direction

- Initial vehicle: US-market 2010 Toyota Camry Hybrid.
- Initial adapter: WiCAN Pro; not yet available.
- Initial host: laptop or small computer; tablet access later.
- Purpose: health monitoring and diagnostics, including comprehensive available hybrid battery information.
- Presentation: rich live charts, statistics, intuitive system navigation, and contextual colors.
- Audience: owners and independent mechanics equally; shared evidence with different levels of explanation.
- Expanded research: complete-drive and long-term diagnosis, case/repair history, external measurements, agent assistance, configurable settings and legitimate key-service feasibility.
- Expansion: other vehicles and selected service controls after the first vehicle is validated.

The operating system, installed battery history, public-release intent, budget, and development capacity remain open. They do not prevent starting the offline foundation. Assume one experienced developer and periodic access to a Toyota-capable technician for planning estimates.

## Product outcomes

1. An owner can see connection quality, important temperatures, battery state, and diagnostic alerts without interpreting raw PIDs.
2. A detailed chart explains what changed, when it changed, which conditions applied, and whether the reading is trustworthy.
3. Hybrid battery analysis exposes every validated block and available temperature channel, preserving the distinction between measured values and derived indicators.
4. A saved session can be replayed and shared as a redacted report without reconnecting to the vehicle.
5. Every supported signal can be traced to its source, decoder, calibration context, and validation evidence.
6. A second vehicle can be added without rewriting the dashboard or scheduling engine.
7. An intermittent symptom can become a traceable case with competing hypotheses, useful next tests and a comparable post-repair check.
8. Long-term comparisons explain changes in operating conditions, configuration and data coverage before suggesting deterioration.

## Release scope

| Release | Included | Exit condition |
| --- | --- | --- |
| Offline design and engineering preview | Dashboard concept, synthetic scenarios, replay pipeline, profile contract, health semantics | Clear simulation labeling; repeatable software checks; no claim of live compatibility |
| Live foundation engineering preview | WiCAN connection, supported generic OBD readings, DTC/readiness views, recording | G4a transport/read-path validation; does not satisfy the G6 Camry release gate |
| Camry diagnostic release | Validated enhanced engine/hybrid/battery data, system coverage map, reports and trends | Battery and engine acceptance gates; truthful status for every other system |
| Expanded Camry coverage | Brakes, HVAC, electrical, TPMS, body and SRS diagnostics where accessible | Each capability independently verified |
| Service controls and additional vehicles | Selected documented service functions; profile extension | Separate control validation and second-vehicle regression gates |

ECU tuning, emissions defeat and road-going actuation remain outside the project. Native calibration flashing and unqualified actuator/security operations are outside the current implementation. The owner's expanded request adds **research into authorized key registration, customization and OEM service handoff**; feasibility and exact tool requirements are unresolved. This replaces the earlier blanket exclusion of key-service research while preserving the first release's read-only policy. See the [service scope](20-workflows-services-and-agent.md).

The [advanced research tracks](22-advanced-research-roadmap.md) add whole-drive analysis, longitudinal evidence, cases and an optional assistant to the implemented offline foundation. Their research definitions are not shipped feature claims, and they can proceed before hardware qualification.

## Definition of a supported feature

The interface works; the data source is known; its decoder passes fixture tests; the target vehicle provides the signal; a suitable independent comparison agrees; expected failure states are handled; documentation states the validated scope. A sibling vehicle or synthetic fixture satisfies only part of that definition.

System coverage will be reported as capabilities, not a single percentage. A tab can have validated DTC reads and unavailable live data. An unanswered ECU is not automatically absent or healthy.

## Delivery strategy

Use small vertical slices: a simulator produces one measurement, the backend records and streams it, the chart presents it, and replay reproduces it. Expand to a complete battery sweep, then mixed engine and battery queries. Introduce hardware without changing the public measurement contract.

Research and implementation continue together. Close expensive unknowns early: Toyota hybrid query availability, full battery response length, correct block ordering, current sign, reference-tool access, and attainable sample rates.

Use Techstream data lists, Health Check, freeze frames, and ECU organization as functional references. Use Dr. Prius and Hybrid Assistant to compare battery and trend workflows. Build original UI and analytical methods; retain source and license provenance for any reused data. See [research](02-research-findings.md).

## Resources and planning budget

| Item | Planning treatment |
| --- | --- |
| WiCAN Pro | Manufacturer listed USD 89 when checked; verify seller total and delivery before purchase. [Product page](https://www.meatpi.com/products/wican-pro/) |
| Existing laptop and local storage | Use initially; avoid purchasing a dedicated computer before profiling the application |
| Cables and suitable mounting | Allow a small accessory budget after choosing the host and connection |
| Toyota repair information | Plan legitimate TIS access for model-specific data lists, wiring, and procedures |
| Independent diagnostic reference | Prefer a technician session or access to a supported Techstream setup; this is a separate budget item from WiCAN |
| Optional Toyota-supported VIM | Toyota's April 2026 FAQ lists the Mongoose-Plus MFC3 hardware-only kit at USD 545, excluding shipping/tax and subscription. Recheck before buying. [Toyota FAQ](https://techinfo.toyota.com/techInfoPortal/staticcontent/en/techinfo/html/prelogin/docs/tslfaqtinfo.pdf) |
| Development effort | Original P1–P6 planning baseline: 18–30 engineering weeks plus approximately 25% reserve, about 23–38 weeks. This includes foundation work now completed and is not remaining effort. Expanded offline A1–A5 work is provisionally 8–14 additional weeks, about 10–18 with reserve; hardware, reference access and service qualification are separate. Re-estimate after measured feasibility gates |

The roadmap gives task ranges rather than a promised calendar date. A strong offline preview is feasible well before all Toyota diagnostics are resolved. Comprehensive multi-system coverage and service controls are subsequent work, not hidden inside a short MVP estimate.

## Success measures

Target laptop chart interaction below 100 ms and receipt-to-display latency below 250 ms at the agreed workload; measure on the chosen host. Neither number describes ECU refresh rate. Target a useful battery sweep near 1 Hz if the validated transport permits it, with actual age and achieved rate displayed.

Release correctness outranks those targets: incomplete battery sweeps cannot appear healthy; stale data cannot be shown as current; unverified profiles cannot silently activate; a disconnect cannot convert replay into live operation; and unavailable systems cannot contribute a healthy result.
