# Expanded research sources and verification scope

Reviewed **2026-11-29, Pacific/Honolulu**. This register extends [the original sources](09-sources.md); it does not replace their pinned revisions or promote candidate Toyota signals. RD identifiers describe research sources, GH identifiers describe repository snapshots, EX identifiers describe planned experiments, and M identifiers describe executed synthetic arithmetic experiments.

## Vehicle, service and measurement sources

| ID | Source | Evidence used and limitation |
| --- | --- | --- |
| RD01 | [Toyota Techstream Lite FAQ](https://techinfo.toyota.com/techInfoPortal/staticcontent/en/techinfo/html/prelogin/docs/tslfaqtinfo.pdf) and [product information](https://www.techinfo.toyota.com/techInfoPortal/appmanager/t3/ti?_nfpb=true&_pageLabel=ti_ts_lite) | Official software/interface/subscription distinction. A WiCAN J2534 interface is not thereby a Toyota-supported VIM. No purchase or Toyota session performed. |
| RD02 | [Toyota TIS FAQ](https://techinfo.toyota.com/techInfoPortal/appmanager/t3/ti?_nfpb=true&_pageLabel=ti_faq_page) | Official indexed FAQ material on security access and applicable key-code/reset services. Direct page access timed out during review; no authenticated procedures inspected. Exact 2010 spare-key requirements remain open. |
| RD03 | [NASTF policy, April 14, 2026](https://wp.nastf.org/wp-content/uploads/2026/04/policies-2026-04-14.pdf) | Protected access, security-professional identity and ownership documentation. Does not establish that every spare-key procedure needs the same online authorization. |
| RD04 | [2010 Camry Hybrid lighting customization](https://charm.li/Toyota/2010/Camry%20L4-2.4L%20%282AZ-FXE%29%20Hybrid/Repair%20and%20Diagnosis/Lighting%20and%20Horns/Testing%20and%20Inspection/Programming%20and%20Relearning/) | Toyota-authored service material on a third-party archive; inspected table images for interior illumination and automatic lighting. Confirm current applicability in legitimate TIS information before implementation. No request bytes established. |
| RD05 | [2010 Camry Hybrid smart-key/door-lock customization](https://charm.li/Toyota/2010/Camry%20L4-2.4L%20%282AZ-FXE%29%20Hybrid/Repair%20and%20Diagnosis/Body%20and%20Frame/Locks/Power%20Locks/Testing%20and%20Inspection/Programming%20and%20Relearning/Door%20Lock%20-%20Smart%20Key%20System/) | Same archival limitation; inspected the first table and procedure cautions. Evidence of a customization area, not a complete reviewed setting catalog or immobilizer protocol. |
| RD06 | [Toyota T-SB-0158-14 Rev1 oil-consumption inspection](https://static.nhtsa.gov/odi/tsbs/2015/MC-10132606-9999.pdf) | Toyota bulletin hosted by NHTSA, covering the 2007–2011 Camry HV family among other vehicles. Motivates measured oil-addition history and an applicability check; does not diagnose this car or establish current coverage. |
| RD07 | [Toyota ZE1 brake actuator/stroke-sensor communication](https://static.nhtsa.gov/odi/tsbs/2014/MC-10132793-9999.pdf) | Historical Toyota warranty enhancement for the relevant model family. Not a recall, not a current eligibility promise, and not the later-generation ZJB program. |
| RD08 | [INL 2007 Camry-7129 hybrid battery report](https://www.osti.gov/biblio/974751), [full report](https://www.osti.gov/servlets/purl/974751) | Full PDF text reviewed, including static-capacity, pulse-power and driving sections. Laboratory capacity/power tests differ from trip energy integration. The report explicitly uses an Altima battery's beginning-of-test laboratory data as a surrogate where Camry data were unavailable. One study and an earlier vehicle cannot supply 2010 OBD health thresholds. |
| RD09 | [Bosch knock sensor](https://www.bosch-mobility.com/en/solutions/sensors/knock-sensor/) | Manufacturer description of vibration sensing and combustion control; supports distinguishing sensor-level events from low-rate diagnostic summaries. |
| RD10 | [SAE 2015-01-0881 pre-ignition diagnostic](https://saemobilus.sae.org/papers/cycle-resolved-combustion-pre-ignition-diagnostic-employing-ion-current-a-pfi-boosted-si-engine-2015-01-0881) | Public abstract only: dedicated ion-current, cycle-resolved research. Full paper not accessed. Does not validate a Camry method or prove OBD can detect pre-ignition. |
| RD11 | [Pico engine-testing webinar Q&A](https://www.picoauto.com/support/topic21803.html) | Pico-hosted discussion of MG1-started hybrid limitations for relative-compression observation. A conventional 12 V starter-current method cannot simply be transferred to this hybrid. |
| RD12 | [Pico non-intrusive engine evaluation case](https://www.picoauto.com/library/case-studies/non-intrusive-engine-evaluation) | First-party case study combining scan and instrument evidence. Different vehicle; workflow inspiration, not a target-year procedure or diagnostic threshold. |

## Tools, recording and supporting services

| ID | Source | Evidence used and limitation |
| --- | --- | --- |
| RD13 | [Autel MaxiSYS Ultra S2](https://autel.us/product/maxisys-ultra-s2/) | Advertised topology, data and instrument workflows. Not an independently measured benchmark or confirmation of every Camry service. |
| RD14 | [Snap-on ZEUS brochure](https://www.snapon.com/Files/Diagnostics-US-2020/Platforms/ZEUS1/ZEUSBrochure-Final.pdf) | Guided diagnostics and workshop workflow reference. Proprietary repair content is not incorporated into this repository. |
| RD15 | [Hybrid Assistant Reporter](https://hybridassistant.blogspot.com/p/report.html) | First-party whole-drive and battery report descriptions. Its scoring heuristics are not adopted as validated health methods. |
| RD16 | [Dr. Prius](https://www.priusapp.com/index.html) | First-party battery feature/model claims. No endorsement of an advertised life estimate, no compatible-adapter inference for WiCAN. |
| RD17 | [WiCAN Pro data logger](https://docs.meatpi.com/wican-pro/tools/data-logger/) | Current 6.x documentation describes parameter/CAN logging, rotation and clock corrections. Firmware-specific import opportunity; no device/files tested. |
| RD18 | [WiCAN Pro sleep and wake](https://docs.meatpi.com/wican-pro/power/sleep-and-wake/) | Voltage-based behavior and a statement that motion does not wake the device. Must be resolved against RD28 for the actual hardware/firmware. Hybrid engine-off READY is not vehicle shutdown. |
| RD19 | [WiCAN Pro J2534](https://docs.meatpi.com/wican-pro/send-data/j2534/) | Transport forwards diagnostic/programming traffic. This is neither Toyota tool approval nor a hardware-enforced read-only boundary. |
| RD20 | [WiCAN documentation verification log](https://docs.meatpi.com/contributing/verification/) | Documentation distinguishes source/UI inspection from actual hardware checks. A documented claim is not automatically bench verified. |
| RD21 | [NHTSA datasets and APIs](https://www.nhtsa.gov/nhtsa-datasets-and-apis), [recall lookup](https://www.nhtsa.gov/recalls) | Possible public reference integration. Model/year campaigns and an individual VIN's unresolved recall status are different outputs. |
| RD22 | [California BAR OBD reference](https://bar.ca.gov/obd-test-reference) | Monitor/permanent-DTC nuances, including vehicles without that capability. Technical UI reference only; not a Hawaii inspection-rule claim. |
| RD23 | [ATEQ VT47 manual](https://www.ateq-tpms.com/wp-content/uploads/2022/06/VT47-User-Manual-EN-091725.pdf) | Distinguishes radio sensor operations from ECU relearn. Exact target-vehicle procedure remains to be qualified. |
| RD24 | [Vector CANoe](https://www.vector.com/en/product/canoe/) | Network/ECU simulation and diagnostics engineering reference; not a Toyota data source. |
| RD25 | [ETAS INCA recording configuration](https://docs.etas.com/inca/docs/V7.6.1/EN/Subsystems/Get/Content/Topics/Configuring%20Measured%20Data%20Recording.htm) | Trigger and pre/post-event recording ideas. Original ToyotaScan design proposals are not an integration with INCA. |
| RD26 | [COVESA VSS licensing](https://covesa.github.io/vehicle_signal_specification/license/) | Explains VSS licensing scope. Per-file/version review is still needed for actual reuse. |
| RD27 | [NASTF credential information](https://support.nastf.org/support/solutions/articles/43000755440-what-is-nastf-credentials-for-mechanics-technicians-licensed-locksmiths-) | Supporting first-party information for legitimate professional security-service access. Exact tool and procedure requirements remain separate. |
| RD28 | [WiCAN Pro product page](https://www.meatpi.com/products/wican-pro/) | Advertises motion-wake hardware while RD18 states motion does not wake. Record as an unresolved product/manual discrepancy, not an enabled feature. |
| RD29 | [2010 Camry Hybrid P2195 description](https://charm.li/Toyota/2010/Camry%20L4-2.4L%20%282AZ-FXE%29%20Hybrid/Repair%20and%20Diagnosis/A%20L%20L%20%20Diagnostic%20Trouble%20Codes%20%28%20DTC%20%29/Testing%20and%20Inspection/P%20Code%20Charts/P2195/) | Toyota-authored text on an archival mirror; upstream A/F signal interpretation and ECM conversion of sensor current into displayed voltage. Used for semantics only; no service thresholds or active-test procedure incorporated. Confirm in TIS before operational use. |

## Repository evidence

[The repository manifest](research/repository-review.json) records 15 repositories, exact commit IDs, review dates, upstream README/license URLs and SHA-256 hashes. The [landscape assessment](18-tools-and-project-landscape.md) records GH01–GH15 reuse decisions. GitHub's automatic license label is preserved separately from the manual top-level reading; notably OVMS and asammdf had `NOASSERTION` metadata despite explanatory license text.

Scope was metadata, README and top-level license inspection, not a source-code audit, dependency audit, compatibility test or installation. TeslaMate's README refers to additional NOTICE terms; those must be reviewed before any reuse. Archived web Cabana is a historical reference; its successor was not qualified. No OEM database, third-party library, repair manual or protected procedure was vendored.

## Method and implementation review

The parent reviewed the existing `analysis/summary.py`, `analysis/rules.py`, recording index, contracts and planning boundaries. A read-only DeepSeek worker supplied an independent bounded critique of those areas; its suggestions were advisory and were checked against the repository. It did not establish external facts, execute vehicle operations or substitute for validation.

[The method script](../research/diagnostic-methods/feasibility.py) is original standard-library Python. M01–M05 demonstrate arithmetic failure modes with invented signals. The [saved output](research/method-feasibility-results.json) contains the script hash, all inputs needed to interpret the examples, and 12 numerical invariants. It is not a statistical study, a car simulation validation, or an application regression suite.

This phase completes a desk-research and engineering-design baseline. It does not complete EX01–EX18, interview mechanics, test a scanner, validate a Toyota PID, measure diagnostic accuracy, or establish comparative product superiority. Those distinctions are maintained in the experiment and capability ledgers.

## Research-package validation

The final local validation record is [research/validation.json](research/validation.json). It records only checks actually run on this package: document links, table shapes, unique/cross-referenced ledger identifiers, repository metadata/hashes, and deterministic method results. Runtime application tests are outside this documentation/research change; prior gate results remain in their original records.
