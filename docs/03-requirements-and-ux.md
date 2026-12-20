# Dashboard requirements and interface

## Design direction

The interface is a vehicle health workstation: visually rich, calm at a glance, detailed when investigated. Use strong typography, generous chart space, synchronized time cursors, contextual reference bands, and concise explanations. Diagnostic confidence and connection state should be as easy to see as the measurement itself.

Start with a laptop layout. On tablets, use the same backend and responsive browser UI; reorganize panels and enlarge touch targets. Do not depend on a tablet browser opening a raw TCP connection to WiCAN. A tablet-only deployment would require a later native bridge or separately qualified adapter API.

## Information architecture

| Tab or area | Primary content | Key interaction |
| --- | --- | --- |
| Overview | Attention items, scan coverage, coolant trend, battery SOC/power, 12 V status, selected live metrics | Select an item to open the relevant system and time window |
| Engine health | Coolant and intake temperature, RPM/load context, fuel trims, air/fuel sensors, misfire counters where supported, readiness | Overlay related signals; mark an event; compare with prior sessions |
| Hybrid battery | All 17 block voltages, spread, SOC/current, temperatures, available resistance estimates and fan state | Select a block and inspect its behavior under comparable load |
| Hybrid system | MG1/MG2 and inverter temperatures/speeds where exposed, converter data, energy flow | Explain charging/discharging states from validated inputs |
| Brakes and stability | Wheel speeds, pedal/switch status, regenerative request/operation, ABS/VSC/ECB faults where available | Compare wheels and correlate brake events with battery current |
| Electrical | Adapter supply voltage and ECU voltage separately, DC/DC context, power transitions | Compare OFF, IG-ON, READY and charging conditions |
| Climate and cooling | HVAC data, intake/ambient temperature, available pump/fan states | Correlate battery temperature with intake and fan behavior |
| Body and safety | Available TPMS, EPS, body and SRS diagnostic information | Show per-system capability and fault status without implying complete coverage |
| Diagnostics | ECU inventory, DTCs, Toyota detail/INF codes, freeze frames, readiness and scan history | Save a baseline; compare scans; inspect raw supporting evidence |
| Sessions and reports | Recordings, bookmarks, replay, comparison, CSV/JSON and printable reports | Revisit an incident without the car |
| Connection and settings | Adapter/firmware, selected vehicle, sampling mode, units, local storage | Explain missing/stale signals and adjust display preferences |
| Drive review and history (proposed expansion) | Context timeline, matched-condition trends, repairs and configuration changes | Select an eligible interval and compare its evidence |
| Cases and service (proposed expansion) | Complaint, hypotheses, tests, outcomes, settings catalog and qualified tool handoff | Attach a chart to a case; inspect prerequisites before a procedure |

These are user areas, not a fixed ECU map. One tab may combine several ECUs; one ECU may supply several tabs. Keep an unavailable area visible with a clear reason when it helps explain coverage, and let the owner hide it from normal navigation.

## Overview composition

The header contains the vehicle, source mode, connection, vehicle operating state, recording state, and data age. The first row summarizes attention items and scan coverage. The main chart shows a chosen health trend; smaller aligned charts show battery behavior and electrical context. A short system list links to details.

Avoid a universal numeric health score. Prefer statements such as “No faults reported by 5 scanned systems; 3 systems not scanned” or “Coolant trend needs review; latest sample 0.7 s ago.” An absent fault code does not establish mechanical health.

Every chart supports a shared cursor, a readable value/unit, a time range, and a route to its signal details. Signal details disclose source ECU, meaning, measurement type, threshold source, validation scope, latest sample age, and the reason for an unavailable value.

Source mode and evidence level are separate. A live response can still be unverified. Observed-only enhanced readings belong in an explicitly selected **Engineering / provisional** view with a persistent label and per-signal evidence status. They cannot contribute normal health colors, alerts, or supported-feature claims. Exports retain this status. Cross-validation permits promotion into the normal dashboard; it does not erase the original evidence record.

## Health colors and chart bands

| State | Visual treatment | Meaning |
| --- | --- | --- |
| Within applicable reference conditions | Green marker and explicit status text | Reading fits a documented or validated contextual reference; not a whole-vehicle health certificate |
| Warming up or cold operating condition | Blue marker and warm-up label | Expected context or a source-defined cold condition; not automatically a malfunction |
| Advisory or developing anomaly | Amber marker, labeled band/event | Sustained deviation worth inspecting; show duration and context |
| Critical source-defined condition | Red marker, icon, text and event | Validated critical threshold or vehicle-reported warning; preserve the distinction |
| Unknown, stale or unavailable | Gray marker with reason and age | No current conclusion; never a healthy zero |
| Simulation or replay | Persistent mode label | Visual source identity, separate from health severity |

Thresholds are a rule model, not decorative hard-coded numbers. Each rule records its vehicle/calibration scope, signal, unit, operating-state conditions, source, threshold, persistence, hysteresis, and required data quality. With no justified threshold, show the measurement without a healthy/unhealthy conclusion.

For coolant, distinguish a cold start from a fully warmed engine. For battery spread, compare similar current, SOC and temperature. For fuel trims, use load and closed-loop context. Preserve OEM warnings even when a project rule has no threshold. Do not use one blanket limit across every vehicle.

Reference bands need labels explaining whether they are OEM limits, observed comparison ranges, or user preferences. A user-set alert is not an OEM diagnostic threshold. Examples in the design concept use illustrative bands, not Camry service limits.

Do not rely on red/green alone. Use text, symbols, line styles and accessible contrast. Keep chart colors stable between tabs; do not color every battery block differently. Use color to identify selected blocks or an explained status.

## Functional requirements

| ID | Requirement | Acceptance evidence |
| --- | --- | --- |
| FR01 | Explicit live, simulation, replay and disconnected modes | Mode remains visible in UI, exports and screenshots |
| FR02 | Overview with per-system coverage and attention items | Unknown/unscanned systems cannot render healthy |
| FR03 | Multi-signal time charts and linked cursor | Cursor aligns by source timestamps and exposes skew |
| FR04 | Contextual bands, alert persistence and hysteresis | Boundary/noise/stale/context-change fixtures |
| FR05 | Engine diagnostic data and trends | Validated engine signal subset plus documented unavailable items |
| FR06 | Complete validated battery block view | Exactly 17 identified blocks for the stock target profile; partial responses visibly incomplete |
| FR07 | Battery thermal, current, SOC and resistance views | Per-signal validation and explicit missing capability |
| FR08 | Available brake/hybrid/climate/electrical/body data | Independent capability inventory; no assumed module presence |
| FR09 | DTCs with ECU, status, detail code and source | Duplicate codes across ECUs remain distinct; unknown detail retained |
| FR10 | Generic and enhanced freeze frames where supported | Snapshot includes source/time/decoder metadata |
| FR11 | Readiness and scan comparison | Unsupported and incomplete monitors are distinguishable |
| FR12 | Recording, bookmarks and deterministic replay | Raw reply remains linked to each normalized measurement |
| FR13 | Redacted export and printable diagnostic report | Data mode, coverage, gaps, units and rule versions included |
| FR14 | Per-signal freshness and achieved rate | Lost link immediately changes source state; last value retains age |
| FR15 | Vehicle/profile identification and capabilities | Unmatched calibration uses generic/unknown mode |
| FR16 | Unit preferences | Store canonical units; display conversions do not alter alert evaluation |
| FR17 | Responsive laptop and tablet layouts | Keyboard, touch, landscape and portrait checks |
| FR18 | Read-only vehicle acquisition in initial releases | Backend policy rejects unsupported writes before transport |
| FR19 | Later bounded service controls | Per-operation procedure and recovery validated before enabling |
| FR20 | Local operation without an internet account | Application assets, profiles, recording and reports work offline |
| FR21 | Separate provisional engineering view | Observed-only enhanced data never appears as validated health; UI and exports preserve evidence tier |
| FR22 | Whole-drive context and time-aware summaries | Epoch isolation, gaps, eligible duration and adaptive-sampling controls pass |
| FR23 | Longitudinal comparison with configuration history | Matched conditions and baseline provenance shown; inadequate overlap causes abstention |
| FR24 | Diagnostic cases and repair verification | Hypotheses, counterevidence, test outcomes and unresolved items remain traceable |
| FR25 | Optional evidence-linked investigation assistant | Typed case-scoped reads, deterministic calculations and grounded-answer evaluation; no vehicle execution |
| FR26 | Settings and authorized service research/handoff | Exact function, tool, applicability and qualification status visible; no assumed key or programming support |
| FR27 | External measurement and device-log import | Source clock, instrument metadata, units, gaps and raw-versus-decoded origin retained |

FR22–FR27 are proposed by the 2026-11-29 expansion, not implemented acceptance claims. See [methods](19-drive-and-diagnostic-methods.md), [workflows](20-workflows-services-and-agent.md) and [AR backlog](22-advanced-research-roadmap.md). Owner and mechanic presentation must use the same evidence and capability status.

## Chart and diagnostic interaction details

Show raw samples when inspecting evidence and downsample only for display. Preserve peaks with min/max buckets; ordinary averaging can erase brief overheating or voltage sag. Gaps must remain gaps. Avoid connecting a line across an ignition cycle or missing interval as though it were measured.

Let users pin a small number of relevant charts, save a diagnostic layout, compare two sessions under similar conditions, and annotate repairs or symptoms. Shared cursors expose correlated events without implying causation. Use separate labeled axes or aligned panels for different units.

Battery charts should include a voltage bar view, selected-block time series, spread/current alignment, thermal trends and a condition-filtered session summary. Use a useful voltage axis with a clearly displayed range; a truncated bar axis must not imply a proportional energy quantity.

The first service-control UI should expose eligibility and consequences, bounded execution progress, stop/recovery status, and an audit result. DTC clearing must be separate from reading. Do not add tuning sliders, reset-all shortcuts or a general raw-command field.

## Presentation and accessibility targets

Use a polished instrument layout with restrained surfaces and clear hierarchy. Support light/dark appearance and high-contrast chart states. Keep controls reachable without hover, give touch targets about 44 px, and allow keyboard operation. A large changing number should not shift surrounding content.

Provide a simplified glance view for a mounted tablet; detailed exploration is for a stationary operator or passenger. Recording continues without requiring interaction. The application does not replace dashboard warning lamps.

Evaluate the design with concrete tasks: identify which system needs attention; explain why a temperature is amber; find a missing battery block; compare the same symptom before/after a repair; and export a useful session report. Measure errors and time to understanding, not just visual preference.

At G3, record a walkthrough by the owner or a representative reviewer using unfamiliar synthetic scenarios. Proposed targets are: identify the source mode and attention item within 10 seconds; locate a missing block within 15 seconds; explain an amber state, its context and its illustrative/validated basis within 30 seconds; compare a bookmarked event within 60 seconds; and export the selected session within 60 seconds. Require correct interpretation in every task, especially no confusion between simulation and live data, stale and healthy, or SOC and battery health. Record results and revise targets with evidence rather than treating these numbers as industry benchmarks.

G3 also requires keyboard operation, light/dark readability, no clipped values at supported widths, and a touch-layout review. Tablet work at this gate is responsive layout readiness, not qualified tablet-to-backend deployment. Repeat the task checks at G6 with representative validated recordings and document the owner's visual feedback and remaining issues; actual authenticated tablet LAN operation is B29.
