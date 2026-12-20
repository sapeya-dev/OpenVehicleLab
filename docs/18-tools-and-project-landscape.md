# Tools and open-source assessment

Reviewed 2026-11-29. Selection favors relevance, inspectable evidence, interoperability, licensing and maintenance status. This is not a popularity ranking. GitHub stars and commit dates are retained in the [snapshot](research/repository-review.json) only as dated metadata; they do not measure diagnostic accuracy. No listed product was tested against the owner's car during this research.

## Diagnostic and engineering tools

| Reference | Capability worth studying | Proposed ToyotaScan improvement or integration | Boundary |
| --- | --- | --- | --- |
| [Toyota Techstream](https://www.techinfo.toyota.com/techInfoPortal/appmanager/t3/ti?_nfpb=true&_pageLabel=ti_ts_lite) | Target-system data lists, DTC detail, utilities and customization | Exact-car commissioning reference; preserve original ECU meanings and procedure identity | OEM software, subscription and suitable interface are separate from WiCAN |
| [Snap-on ZEUS+](https://www.snapon.com/Files/Diagnostics-US-2020/Platforms/ZEUS1/ZEUSBrochure-Final.pdf) | Guided tests, fault-focused information, pre/post repair workflow | Explicit hypotheses, counterevidence and measured repair verification | Repair databases and known-good waveforms are not free redistribution assets |
| [Autel MaxiSYS Ultra S2](https://autel.us/product/maxisys-ultra-s2/) | Topology views, cross-system live data, reference comparisons, scope integration | Show documented topology separately from observed responders; link multiple instruments to one case | Hardware, vehicle coverage and service entitlements must be checked per function |
| [Pico Automotive](https://www.picoauto.com/library/case-studies/non-intrusive-engine-evaluation) | Combining scanner data and direct measurements to distinguish causes | Timestamped waveform imports and guided evidence attachment | OBD cannot replace instrument bandwidth; a conventional engine example is not a hybrid procedure |
| [Hybrid Assistant/Reporter](https://hybridassistant.blogspot.com/p/report.html) | Whole-trip summaries, operating context and per-block observations | Condition-matched longitudinal comparisons with explicit missing coverage and units | Do not copy a competitor's score or assume its adapter support applies here |
| [Dr. Prius](https://www.priusapp.com/index.html) | Focused battery view and guided test presentation | Accessible owner view with a deeper engineering layer | Advertised battery-life tests do not validate our capacity model |
| [Vector CANoe](https://www.vector.com/en/product/canoe/) | ECU/network simulation, diagnostics and reproducible testing | Simulator fault injection, protocol conformance and versioned diagnostic definitions | Engineering suite, not a supplied Toyota diagnostic database |
| [ETAS INCA recording](https://docs.etas.com/inca/docs/V7.6.1/EN/Subsystems/Get/Content/Topics/Configuring%20Measured%20Data%20Recording.htm) | Triggered recordings with pre/post event context | Continuous base recording plus bounded event windows and annotations | Measurement workflow reference; calibration tuning remains outside this product |
| [ATEQ TPMS tools](https://www.ateq-tpms.com/wp-content/uploads/2022/06/VT47-User-Manual-EN-091725.pdf) | Distinguishes sensor activation/programming from ECU relearn | Import sensor checks and record a supported relearn workflow | WiCAN is not a wheel-sensor radio activation tool |

The target is a measurable improvement in finding relevant evidence, avoiding misleading conclusions, and verifying repairs. A future comparison should use the same vehicle, symptom and reference result. Feature lists alone cannot establish that ToyotaScan is better.

## GitHub review

The following 15 repositories have pinned revision metadata and README/license hashes in the snapshot. Top-level licenses are a screening result; file-specific notices and distribution obligations still need review before code reuse. Nothing was vendored or installed from them in this phase.

| ID / project | Observed role | License inspected | Decision |
| --- | --- | --- | --- |
| GH01 [AndrOBD](https://github.com/fr3ts0n/AndrOBD) | Generic diagnostics, recording/reload, export, demo and plugins | GPL-3.0 | Workflow reference; retain our original implementation |
| GH02 [OVMS](https://github.com/openvehicles/Open-Vehicle-Monitoring-System-3) | Vehicle metrics, persistent monitoring, events and per-vehicle modules | MIT for majority; explicitly allows separately annotated licenses | Study freshness, module and monitoring patterns; no assumed Camry support |
| GH03 [asammdf](https://github.com/danielhrisca/asammdf) | MDF2/3/4 reading/editing and measurement tooling | LGPL-3.0 text | Evaluate optional offline import adapter; pin version and inspect dependencies |
| GH04 [COVESA VSS](https://github.com/COVESA/vehicle_signal_specification) | Common vehicle signal names and semantics | MPL-2.0 | Map interoperable names through an optional overlay; preserve Toyota-specific identifiers |
| GH05 [KUKSA Databroker](https://github.com/eclipse-kuksa/kuksa-databroker) | VSS-oriented gRPC broker and provider abstraction | Apache-2.0 | Defer runtime broker; current single backend does not need it |
| GH06 [TeslaMate](https://github.com/teslamate-org/teslamate) | Self-hosted vehicle history, drive/charge dashboards and integrations | AGPL-3.0-or-later in README; additional NOTICE terms referenced | Product reference; do not import dashboards/code without the separate license review |
| GH07 [web Cabana](https://github.com/commaai/cabana) | CAN/DBC exploration UI | MIT | **Archived**, last inspected commit dated 2023-04-18; do not adopt as a maintained base. README points to a successor that was not qualified here |
| GH08 [SavvyCAN](https://github.com/collin80/SavvyCAN) | CAN capture and analysis workstation | MIT | External engineering companion for qualified capture investigation |
| GH09 [cantools](https://github.com/cantools/cantools) | CAN database parsing, decoding and associated tooling | MIT | Optional DBC import/decoding adapter; definitions need separate provenance |
| GH10 [odxtools](https://github.com/mercedes-benz/odxtools) | Parsing diagnostic descriptions and request/response coding | MIT | Later importer if legitimate ODX/PDX data becomes available; library supplies no Camry database |
| GH11 [udsoncan](https://github.com/pylessard/python-udsoncan) | UDS client services | MIT | Future applicable profiles; not a replacement for Toyota local-ID codecs or our request policy |
| GH12 [python-can-isotp](https://github.com/pylessard/python-can-isotp) | Host ISO-TP transport | MIT | Only for paths where the host owns segmentation; never double-frame ELM output |
| GH13 [DuckDB](https://github.com/duckdb/duckdb) | In-process analytics and file queries, including Parquet | MIT | Benchmark for history queries before adding; retain SQLite for operational metadata |
| GH14 [ruptures](https://github.com/deepcharles/ruptures) | Offline change-point methods | BSD-2-Clause | Experimental post-drive trend segmentation after deterministic baselines |
| GH15 [River](https://github.com/online-ml/river) | Online/streaming learning methods | BSD-3-Clause | Later shadow-mode anomaly experiments; no automatic retraining into production health rules |

The existing [source register](09-sources.md) separately covers WiCAN firmware, OBDb Camry/Hybrid, python-OBD, python-can, opendbc and ELM327-emulator. Their original limitations remain: newer battery definitions are candidates, public CAN databases do not imply target support, and restrictive/reference-only material should not quietly become a runtime dependency.

## Build, integrate, or defer

**Build:** evidence and capability contracts, Toyota profiles, condition matching, original diagnostic packs, owner/mechanic cases, visualization and agent guardrails. These contain the project's distinguishing behavior.

**Integrate selectively:** proven format parsers and analysis libraries behind narrow adapters; imported records retain source clocks, units, calibration and uncertainty. A successful file import does not elevate its diagnostic evidence.

**Use externally:** OEM service software, scope software, TPMS instruments and CAN workbenches. Capture supported exports or manual results into the case; avoid UI scraping or unofficial automation of protected services.

**Defer:** fleet cloud infrastructure, a general broker, deep-learning models trained without representative data, generic ECU programming, and native immobilizer operations. Revisit when a specific validated use case justifies their cost.

## Interoperability requirements

CSV needs a units/time/schema sidecar. MDF may carry high-rate channels and multiple clocks; retain raster and trigger metadata. DBC describes message decoding, ODX describes diagnostics, and VSS describes signal semantics: none is interchangeable with the others or with permission to operate an ECU. Keep exported hardware evidence distinguishable from simulated/replayed data. Accept immutable imports first; never replay an imported CAN trace onto a car by default.
