# Research sources and provenance

Reviewed 2026-11-28, Pacific/Honolulu. Links are primary manufacturer/project material unless marked as an archival mirror. Current documentation may change; repository revisions below preserve the inspected scope. No vehicle compatibility was experimentally verified.

The 2026-11-29 [expanded source register](23-expanded-research-sources.md) adds RD01–RD29 and 15 pinned GitHub reviews for drive analysis, professional workflows, service research and agent architecture. Original S identifiers and candidate limitations remain unchanged.

## WiCAN manufacturer sources

| ID | Source | What it supports |
| --- | --- | --- |
| S01 | [WiCAN Pro product](https://www.meatpi.com/products/wican-pro/) | Advertised hardware/interfaces and observed USD 89 listing |
| S02 | [WiCAN Pro manual](https://docs.meatpi.com/wican-pro/) | Manual applies to firmware 6.x beta; stable version identified as 4.52 |
| S03 | [Stable 4.52 Pro release](https://github.com/meatpiHQ/wican-fw/releases/tag/v4.52p) | Published stable firmware artifact |
| S04 | [6.0.0 Pro beta 15 release](https://github.com/meatpiHQ/wican-fw/releases/tag/v6.0.0p-beta.15) | Distinct prerelease firmware family |
| S05 | [Legacy Car Scanner setup](https://meatpihq.github.io/wican-fw/car_scanner/usage/) | Pro ELM TCP default address/port and configuration |
| S06 | [Legacy AutoPID](https://meatpihq.github.io/wican-fw/config/automate/usage/) | `/autopid_data`, custom profiles and device polling |
| S07 | [Version 6 app connections](https://docs.meatpi.com/wican-pro/send-data/apps/) | TCP, USB, WebSocket, raw CAN and documented client arbitration |
| S08 | [Version 6 HTTP API](https://docs.meatpi.com/wican-pro/reference/http-api/) | API conventions, trust model and endpoint families |
| S09 | [Version 6 vehicle API](https://docs.meatpi.com/wican-pro/reference/http-api/vehicle/) | AutoPID timestamps/state and diagnostic facilities |
| S10 | [Version 6 J2534](https://docs.meatpi.com/wican-pro/send-data/j2534/) | Pass-through behavior, Windows driver and transport limits |
| S11 | [Legacy sleep mode](https://meatpihq.github.io/wican-fw/config/sleep-mode/) | Sleep configuration research starting point |
| S12 | [Firmware profiles](https://github.com/meatpiHQ/wican-fw/tree/b44b3998f4ebf7c4b4eeb8ad12df75738de67c10/vehicle_profiles/toyota) | No Camry in the five Toyota files at inspected revision |

## Toyota and tool-author references

| ID | Source | What it supports and limits |
| --- | --- | --- |
| S13 | [Toyota AHV40 dismantling guide](https://techinfo.toyota.com/techInfoPortal/staticcontent/en/techinfo/html/prelogin/docs/camryhvdisman.pdf) | Original-generation pack architecture and hybrid operating context; not a PID map or battery disassembly task |
| S14 | [Toyota 2010 Camry Hybrid press kit](https://pressroom.toyota.com/presskit/toyota-camry-hybrid-2010/) | Official model context; direct page was intermittently inaccessible |
| S15 | [Toyota 2010 P0A80 repair-manual description, archival mirror](https://charm.li/Toyota/2010/Camry%20L4-2.4L%20%282AZ-FXE%29%20Hybrid/Repair%20and%20Diagnosis/A%20L%20L%20%20Diagnostic%20Trouble%20Codes%20%28%20DTC%20%29/Testing%20and%20Inspection/P%20Code%20Charts/P0A80/) | 17 battery blocks/two modules per block; original service content on a third-party host; verify against TIS |
| S16 | [Toyota 2010 hybrid-control data list, archival mirror](https://charm.li/Toyota/2010/Camry%20L4-2.4L%20%282AZ-FXE%29%20Hybrid/Repair%20and%20Diagnosis/Hybrid%20Drive%20Systems/Testing%20and%20Inspection/Scan%20Tool%20Testing%20and%20Procedures/Hybrid%20Control%20System/Data%20List%20%2F%20Active%20Test/) | Data-list targets; inspected table images include four battery temperatures and 17 resistance entries; no wire-protocol proof |
| S17 | [Toyota Techstream Lite](https://www.techinfo.toyota.com/techInfoPortal/appmanager/t3/ti?_nfpb=true&_pageLabel=ti_ts_lite) | North American diagnostic scope and subscription requirement |
| S18 | [Toyota Techstream Lite FAQ, April 2026](https://techinfo.toyota.com/techInfoPortal/staticcontent/en/techinfo/html/prelogin/docs/tslfaqtinfo.pdf) | Supported VIM distinction and dated equipment pricing; not WiCAN certification |
| S19 | [Toyota installation guide](https://techinfo.toyota.com/techInfoPortal/staticcontent/en/techinfo/html/prelogin/docs/tslproinstalltinfo.pdf) | Health Check/system-selection workflow; screenshots are from another vehicle |
| S20 | [Toyota known bugs](https://techinfo.toyota.com/techInfoPortal/staticcontent/en/techinfo/html/prelogin/tsrss/ts_known_bugs.html) | Data-list, graphing, freeze-frame and utility workflow references; not target-car defect claims |
| S21 | [Dr. Prius overview](https://www.priusapp.com/index.html) | Battery display/test benchmark and model list; no WiCAN pairing verification |
| S22 | [Hybrid Assistant FAQ](https://hybridassistant.blogspot.com/p/faq.html) | Diagnostics/reporting UX and adapter/control limitations; no assumed Camry/WiCAN compatibility |
| S23 | [ScanGauge Toyota reference](https://www.scangauge.com/support/x-gauge-commands/toyota-lexus-scion/) | Additional query research leads; model/protocol applicability needs checking |

S15 and S16 were successfully retrieved with direct HTTP after browser-tool fetch errors. Their original service tables were inspected rather than relying only on search snippets. No full repair manual or copied table is stored in this repository. The licensed TIS version remains the commissioning reference.

## Pinned repository inspection

| ID | Repository | Revision | Inspected material |
| --- | --- | --- | --- |
| S24 | [meatpiHQ/wican-fw](https://github.com/meatpiHQ/wican-fw) | `b44b3998f4ebf7c4b4eeb8ad12df75738de67c10` | README, Toyota profile directory and profile format |
| S25 | [meatpiHQ/meatpi-docs](https://github.com/meatpiHQ/meatpi-docs) | `de5828dcd501799c4f7ae884f2d18be8f144174d` | Pro manual, connections, API and J2534 pages |
| S26 | [OBDb/Toyota-Camry-Hybrid](https://github.com/OBDb/Toyota-Camry-Hybrid) | `58cbfd444bbf1fe6733c13dbe50e7fc82d19b95d` | Signal definitions, year directories, 2007 support and command fixtures, license |
| S27 | [OBDb/Toyota-Camry](https://github.com/OBDb/Toyota-Camry) | `f4b2429e66c98f71ce98bf610c7e00a8a1fbb758` | Signal definitions, 2010 support and command fixtures, license |
| S28 | [Ircama/ELM327-emulator](https://github.com/Ircama/ELM327-emulator) | `dd3b1d2b19368875830ea8c86cea070040c26caf` | README and CC BY-NC-SA 4.0 license |

Repository copies were read in temporary research storage. The project retains original summaries and a [revision manifest](planning/source-revisions.json), not vendored upstream code or datasets. OBDb's same-year conventional Camry captures are not assumed to establish a hybrid ECU match.

## Optional software components

| ID | Official project documentation | License reference |
| --- | --- | --- |
| S29 | [python-OBD](https://python-obd.readthedocs.io/en/latest/) | [GPL-2.0 text](https://github.com/brendan-w/python-OBD/blob/master/LICENSE) |
| S30 | [python-can](https://python-can.readthedocs.io/en/stable/) | [LGPL-3.0 text](https://github.com/hardbyte/python-can/blob/main/LICENSE.txt) |
| S31 | [python-can-isotp](https://can-isotp.readthedocs.io/en/latest/) | [MIT](https://github.com/pylessard/python-can-isotp/blob/v2.x/LICENSE.txt) |
| S32 | [udsoncan](https://udsoncan.readthedocs.io/en/latest/) | [MIT](https://github.com/pylessard/python-udsoncan/blob/master/LICENSE.txt) |
| S33 | [cantools](https://github.com/cantools/cantools) | [MIT](https://github.com/cantools/cantools/blob/master/LICENSE) |
| S34 | [SavvyCAN](https://github.com/collin80/SavvyCAN) | [MIT](https://github.com/collin80/SavvyCAN/blob/QT6WIP/LICENSE) |
| S35 | [opendbc](https://github.com/commaai/opendbc) | [MIT](https://github.com/commaai/opendbc/blob/master/LICENSE) |
| S36 | [Prius Gen 2 Torque PIDs](https://github.com/gerdbremer/Prius-gen2-torque-PIDs) | Reuse rights unresolved; reference only |
| S37 | [React](https://react.dev/), [Vite](https://vite.dev/guide/), [FastAPI](https://fastapi.tiangolo.com/), [SQLite](https://www.sqlite.org/whentouse.html) | Check exact selected release licenses when implementation dependencies are locked |

For optional components, documentation and repository/license metadata were checked; their implementations have not been integrated or qualified. Keep project code, third-party data, source notices and fixture provenance distinguishable. A repository being public does not establish permission to redistribute every included item.

## Research method and follow-through

The planning review inspected manufacturer material, pinned profile files, actual year-specific capture presence, and license texts. An independent read-only DeepSeek worker provided an architecture critique; its output was advisory, and the findings used here were checked separately. No worker report is treated as evidence of vehicle execution.

Future research entries should record question, source/revision, applicable vehicle and firmware, result, confidence, contradictions, experiment needed and closure condition. Use the [candidate query ledger](planning/candidate-queries.csv) as the initial set of bounded investigations. Refresh sources at P4 and before public distribution, preserving what changed.
