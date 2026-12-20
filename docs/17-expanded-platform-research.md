# Advanced diagnostic platform: research direction

Research date: 2026-11-29. This expands the original dashboard plan after the owner requested deeper diagnosis, whole-drive and long-term monitoring, configurable vehicle settings, legitimate key services, and agent-assisted troubleshooting. **Owners and independent mechanics have equal design priority.** The first validation vehicle remains the US-market 2010 Camry Hybrid; WiCAN Pro remains the intended initial adapter.

## Recommended product

Develop a vehicle health and diagnostic workspace that connects **observe → investigate → test → repair → verify → monitor**. Its distinctive value should be an understandable explanation backed by measurements and a reproducible investigation. A useful result is “this deviation recurs under these conditions; here is the evidence and the next discriminating test,” rather than a larger collection of gauges.

One workspace can combine its own validated diagnostics, imported instrument results, and handoffs to authorized OEM tools. It does not need to reproduce every instrument or proprietary service function to provide a complete workflow. “Supported natively,” “supported through an external tool,” “research candidate,” and “unavailable” must be different capability states.

| Layer | Owner experience | Mechanic experience |
| --- | --- | --- |
| Live monitoring | Clear attention items, temperatures, battery behavior and connection quality | Synchronized signals, actual sampling rates, ECU scope and raw evidence |
| Drive review | What changed during this drive and whether it recurs | Operating-state segments, event windows, comparable-condition plots |
| Vehicle history | Maintenance, fluid additions, recurring warnings and progress after repairs | Configuration/part history, baselines, calibration changes and repair outcomes |
| Diagnostic case | Explain the symptom, evidence and next step in plain language | Competing hypotheses, test plan, measurements, counterevidence and verification |
| Service workspace | Understand a setting change or service request | Eligibility, procedure version, original values, execution state and result |
| Assistant | Ask questions about a drive or symptom | Retrieve evidence, calculate approved features, compare cases and propose tests |

## What research established

1. **A strong public-tool benchmark is the diagnostic workflow.** Snap-on documents guided component tests and pre/post scans; Autel documents cross-system visualization, reference sampling and integrated instrument workflows. These are vendor-described capabilities, not a hands-on ranking or proof of 2010 Camry coverage. Our improvement target is transparent evidence, repeated-drive comparisons and a shared owner/mechanic case. [Snap-on](https://www.snapon.com/Files/Diagnostics-US-2020/Platforms/ZEUS1/ZEUSBrochure-Final.pdf), [Autel](https://autel.us/product/maxisys-ultra-s2/)
2. **Long-term monitoring has useful open-source precedents.** OVMS offers vehicle metrics and monitoring; TeslaMate demonstrates vehicle history and dashboards. Their architecture is informative, but neither establishes a Camry diagnostic profile. [OVMS](https://github.com/openvehicles/Open-Vehicle-Monitoring-System-3), [TeslaMate](https://github.com/teslamate-org/teslamate)
3. **Whole-drive battery analysis is feasible as a research direction; a lifespan percentage is a separate claim.** INL published laboratory and vehicle battery testing for a 2007 Camry Hybrid, including static capacity and pulse-power characterization. This is a valuable same-generation reference, not a threshold set for the owner's pack. [INL report](https://www.osti.gov/biblio/974751)
4. **Combustion quality needs a hierarchy of evidence.** OBD fuel/air/misfire trends can support investigation. Cycle-resolved pre-ignition detection in published research used dedicated ion-current sensing; it is not established by a slow temperature or timing trace. [SAE research abstract](https://saemobilus.sae.org/papers/cycle-resolved-combustion-pre-ignition-diagnostic-employing-ion-current-a-pfi-boosted-si-engine-2015-01-0881)
5. **The initial vehicle benefits from maintenance evidence beyond OBD.** Toyota communications cover oil-consumption inspection and brake actuator/stroke-sensor concerns in the 2007–2011 Camry Hybrid family. These justify targeted investigation workflows, not a diagnosis or a promise of current warranty eligibility. [Toyota oil bulletin](https://static.nhtsa.gov/odi/tsbs/2015/MC-10132606-9999.pdf), [Toyota ZE1 communication](https://static.nhtsa.gov/odi/tsbs/2014/MC-10132793-9999.pdf)
6. **Settings and key services are different capabilities.** Target-year service information describes customization; Toyota/NASTF describe protected access for applicable security operations. The project should research legitimate spare-key registration and professional handoff while keeping the existing acquisition policy read-only. [Target-year customization](https://charm.li/Toyota/2010/Camry%20L4-2.4L%20%282AZ-FXE%29%20Hybrid/Repair%20and%20Diagnosis/Lighting%20and%20Horns/Testing%20and%20Inspection/Programming%20and%20Relearning/), [NASTF policy](https://wp.nastf.org/wp-content/uploads/2026/04/policies-2026-04-14.pdf)

## Highest-value additions

| Priority | Capability | Why it matters | First useful delivery |
| --- | --- | --- | --- |
| P0 | Drive segmentation and quality-aware features | Whole-trip averages hide context and short events | A drive timeline with explicit observed, inferred and unknown intervals |
| P0 | Comparable-condition history | Different traffic, temperature and SOC can mimic degradation | Compare eligible windows with coverage and baseline provenance |
| P0 | Diagnostic cases and repair verification | A code is a starting point, not a parts order | Symptom → hypotheses → evidence → next test → repair → comparable re-test |
| P0 | Hybrid battery evidence pack | Primary vehicle-specific differentiator | Block-by-time residual map, load/SOC context, four thermal channels and uncertainty |
| P1 | Engine and combustion investigation pack | Helps diagnose intermittent issues without a continuous MIL | Fuel-trim/load map, misfire-event context, warm-up and sensor plausibility |
| P1 | Maintenance and configuration history | Captures information the diagnostic bus does not measure | Oil additions, repairs, battery changes, settings snapshots and dated observations |
| P1 | Agent evidence interface | Makes the collected data easier to investigate | Cited, read-only case assistant with deterministic calculations |
| P1 | External measurement import | Extends diagnosis beyond OBD bandwidth and sensor coverage | CSV first; then qualified MDF/waveform imports with instrument metadata |
| P2 | Persistent recorder/import workflow | Supports complete drives without an open dashboard | Headless laptop recorder first; firmware-qualified WiCAN SD import later |
| P2 | Documented customization | Useful owner capability and workshop convenience | Readable catalog, original settings and dry-run change plan |
| P2 research | Authorized key registration and OEM service handoff | Addresses a real service need | Compatibility/requirements matrix and case handoff; no claim WiCAN can complete it |

These priorities are engineering recommendations, not findings from a completed mechanic survey. The research plan includes observation of owners and independent mechanics doing real diagnostic tasks.

## Baseline and gap

The existing repository already provides an offline simulator, request policy, recording/replay, a local dashboard, threshold findings, session summaries and comparison. Inspection of `src/toyotascan/analysis/summary.py` found descriptive min/max/mean/gap summaries and one low-current filter; the index holds sessions, samples and bookmarks. That is a useful base, not complete longitudinal diagnosis. No hardware-qualified enhanced profile exists.

The current low-current selector finds the nearest valid current sample within 1.5 seconds using timestamp alone; it does not include the measurement epoch in that join. Before reusing it for the expanded analysis, AR03 must add explicit epoch/context alignment and distinguish retrospective alignment from causal real-time use. This is a code-inspection finding recorded for implementation, not a reproduced vehicle failure.

This research phase adds design specifications, a reviewed project/tool landscape, capability and experiment ledgers, and five original arithmetic experiments. It does not install new runtime dependencies, enable vehicle writes, validate a car, or claim that the proposed features are implemented.

## Read the expansion

- [Tools and open-source assessment](18-tools-and-project-landscape.md)
- [Drive analysis and diagnostic methods](19-drive-and-diagnostic-methods.md)
- [Owner/mechanic workflows, services and assistant](20-workflows-services-and-agent.md)
- [Architecture extensions](21-advanced-architecture.md)
- [Research and delivery backlog](22-advanced-research-roadmap.md)
- [Sources and verification scope](23-expanded-research-sources.md)
- [Capability inventory](research/advanced-capabilities.csv), [experiment ledger](research/experiments.csv), [repository snapshots](research/repository-review.json)

The recommended next implementation is **drive segments + time-aware feature calculations + a diagnostic case**, with an evidence-backed assistant added after those contracts exist. Hardware qualification can run in parallel once the scanner and reference access are available.
