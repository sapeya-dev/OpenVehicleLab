# Research findings and feasibility

Research date: 2026-11-28. Manufacturer documentation establishes advertised capabilities; repository inspection establishes what definitions exist; neither establishes behavior on the owner's vehicle. Exact revisions and source links are in the [source register](09-sources.md).

## WiCAN Pro integration

The adapter is suitable for the proposed investigation: it exposes an ELM-compatible diagnostic interface and additional CAN/integration facilities. A new dashboard should run on the laptop backend rather than become a firmware fork.

| Path | Evidence | Planning decision |
| --- | --- | --- |
| ELM-compatible TCP | Legacy Pro setup specifies AP address `192.168.0.10`, port `35000` | Primary live transport; address configurable; verify prompt and multiline behavior |
| Stable AutoPID HTTP | Legacy documentation describes `/autopid_data` | Optional telemetry ingestion; preserve unknown sample age if the source lacks timestamps |
| Version 6 HTTP and WebSocket | New manual documents `/api/...` and `/ws/obd` | Separate beta adapter; do not use these routes as a stable 4.x contract |
| USB | New Pro documentation exposes serial/network options | Prefer a verified wired mode for long stationary sessions; qualify by hardware/firmware revision |
| Raw CAN and slcan | Manufacturer describes raw CAN and SocketCAN integration | Later capture/diagnostic fallback with explicit ISO-TP ownership |
| J2534 | Version 6 documentation describes a Windows driver and pass-through behavior | Optional comparison/fallback experiment; not required for the first dashboard |
| MQTT | Manufacturer provides telemetry integration | Later outbound integration or alternate ingestion mode, not a second simultaneous poller |

Sources: [legacy app connection](https://meatpihq.github.io/wican-fw/car_scanner/usage/), [legacy AutoPID](https://meatpihq.github.io/wican-fw/config/automate/usage/), [version 6 connections](https://docs.meatpi.com/wican-pro/send-data/apps/), [version 6 HTTP](https://docs.meatpi.com/wican-pro/reference/http-api/), [J2534](https://docs.meatpi.com/wican-pro/send-data/j2534/).

**Firmware split:** the official manual identifies 6.x as beta and 4.52 as stable. The inspected releases include `v4.52p` and prerelease `v6.0.0p-beta.15`. Record the installed firmware and qualify each transport against it; recheck releases when hardware arrives. [Manual](https://docs.meatpi.com/wican-pro/), [stable release](https://github.com/meatpiHQ/wican-fw/releases/tag/v4.52p), [beta release](https://github.com/meatpiHQ/wican-fw/releases/tag/v6.0.0p-beta.15).

The version 6 app guide says AutoPID yields while an OBD client is using the chip. This is useful arbitration, but application correctness should not depend on undocumented timing in another firmware. Choose one acquisition owner for each session and disable competing diagnostic jobs during validation.

The adapter's network interfaces can expose more authority than this application uses. Version 6 HTTP has no login by default, and the J2534 interface can forward writes. App read restrictions cannot protect against another client connected directly to WiCAN. Use a private link and keep unused services off. These are concrete properties of the chosen adapter, not a claim that a browser permission can make the vehicle interface read-only.

## Initial vehicle evidence

Toyota's AHV40 guide describes a 244.8 V NiMH battery containing 34 modules. The 2010 repair-manual P0A80 description identifies 17 monitored blocks, with two modules per block. The latter was read through an archival mirror; verify against licensed TIS and the actual battery configuration at commissioning. [Toyota AHV40 guide](https://techinfo.toyota.com/techInfoPortal/staticcontent/en/techinfo/html/prelogin/docs/camryhvdisman.pdf), [2010 Toyota repair-manual excerpt](https://charm.li/Toyota/2010/Camry%20L4-2.4L%20%282AZ-FXE%29%20Hybrid/Repair%20and%20Diagnosis/A%20L%20L%20%20Diagnostic%20Trouble%20Codes%20%28%20DTC%20%29/Testing%20and%20Inspection/P%20Code%20Charts/P0A80/).

A generic OBD connection is only the first layer. Battery blocks, hybrid details, brake data, body systems, and Toyota detail codes require enhanced definitions and per-ECU access. A diagnostic connector does not imply visibility of every internal bus or ECU.

Use CAN/ISO-TP as the initial transport hypothesis, then confirm the actual protocol, addressing, bitrate, and responder map. Do not assume all 2010 Toyota enhanced diagnostics use modern UDS; older Toyota local-identifier services need their own codec and response validation.

## Reference vehicle order

1. Exact 2010 US Camry Hybrid, with matching ECU calibration and battery configuration.
2. Other 2007–2011 Camry Hybrids, comparing production date, market, and ECU differences.
3. Related Toyota/Lexus hybrids for specific subsystems only. Prius and HS250h material can suggest methods but does not establish a Camry address or formula.
4. 2012–2017 Camry Hybrid definitions as a separately labeled research lead.
5. Newer Corolla/RAV4/Sienna/EV profiles only for integration patterns; never inherit their battery topology or identifiers into this vehicle.

## Open-source projects and practical use

| Project | Useful contribution | Important limitation | Recommended use |
| --- | --- | --- | --- |
| [WiCAN firmware](https://github.com/meatpiHQ/wican-fw) | Transport behavior and profile format | GPL-3.0; current Toyota directory has no Camry profile | Integrate with firmware; upstream a validated profile later if appropriate |
| [OBDb Camry Hybrid](https://github.com/OBDb/Toyota-Camry-Hybrid) | Enhanced signal definitions and 2007 captures | CC BY-SA 4.0; no 2010 test directory in inspected revision | Best initial community lead for same-generation ancillary systems |
| [OBDb Camry](https://github.com/OBDb/Toyota-Camry) | Generic/engine definitions and 2010 captures | Model repository does not prove hybrid applicability | Compare engine candidates; preserve powertrain uncertainty |
| [python-OBD](https://github.com/brendan-w/python-OBD) | Generic ELM/OBD reference implementation | GPL-2.0; not complete Toyota enhanced support | Evaluate for a development comparison tool; do not adopt as core before license/fit decision |
| [python-can](https://github.com/hardbyte/python-can) | CAN backends, logging, virtual interfaces | LGPL-3.0; CAN frames still need diagnostic protocols | Optional raw CAN backend |
| [python-can-isotp](https://github.com/pylessard/python-can-isotp) | ISO-TP transport | MIT; needed only where host owns ISO-TP | Raw CAN fallback, avoid double framing on ELM |
| [udsoncan](https://github.com/pylessard/python-udsoncan) | UDS client services | MIT; does not supply Toyota local-ID definitions | Future UDS-capable profiles |
| [cantools](https://github.com/cantools/cantools) | DBC parsing and decoding | MIT; DBC definitions require their own provenance | Validated passive signals later |
| [SavvyCAN](https://github.com/collin80/SavvyCAN) | Capture inspection and CAN analysis | MIT; not a ready Camry diagnostic database | Separate engineering tool |
| [opendbc](https://github.com/commaai/opendbc) | CAN database and vehicle abstraction patterns | MIT; reviewed presence does not establish 2010 Camry support | Architectural/passive-decoding reference; driving controls excluded |
| [ELM327-emulator](https://github.com/Ircama/ELM327-emulator) | TCP/serial emulator and Auris scenario | CC BY-NC-SA 4.0; Auris fixtures are not Camry evidence | Optional isolated research aid; build original core simulator and fixtures |
| [Prius Gen 2 Torque PIDs](https://github.com/gerdbremer/Prius-gen2-torque-PIDs) | Older hybrid query concepts | No clear license surfaced in inspected repository page; different vehicle | Reference only; do not redistribute definitions without resolving rights |

License entries describe the inspected top-level licenses, not a completed distribution review. Check individual files and notices before reuse. OBDb maintainers request contact before shipping a product containing their data; record that request for release planning. No contact has been sent.

## Concrete data quality findings

At OBDb Camry Hybrid revision `58cbfd4`, there are 2007 command captures for brake, cluster, HVAC, and engine data. Battery query families under `7E2 → 7EA`, including `2181`, `2187`, `2195`, and `2198`, are marked `dbg: true` and filtered to 2012–2017. No `7E2` command fixtures were present in its 2007, 2012, or 2013 directories. These facts weaken any automatic battery-support inference.

The `2181` definition has no consistently named block-15 voltage: the corresponding slot is named auxiliary battery voltage. Block 10 is labeled as a raw scalar, and block 16 uses a different scale. These are observed definition inconsistencies, **not confirmed ECU behavior or a proven upstream defect**. Do not fix them by guessing a uniform scale. Capture and independently decode the actual response first. [Pinned file](https://github.com/OBDb/Toyota-Camry-Hybrid/blob/58cbfd444bbf1fe6733c13dbe50e7fc82d19b95d/signalsets/v3/default.json).

## Public tool comparison

Techstream is the benchmark for system selection, fault detail, freeze frames, data lists, and documented service workflows. Toyota's documentation explicitly distinguishes validated diagnostic interfaces from general J2534 compatibility. WiCAN advertising J2534 does not establish Toyota approval or full Techstream compatibility. [Toyota Techstream Lite](https://www.techinfo.toyota.com/techInfoPortal/appmanager/t3/ti?_nfpb=true&_pageLabel=ti_ts_lite), [Toyota FAQ](https://techinfo.toyota.com/techInfoPortal/staticcontent/en/techinfo/html/prelogin/docs/tslfaqtinfo.pdf).

[Dr. Prius](https://www.priusapp.com/index.html) advertises battery block voltage, resistance, and temperature views, and lists Camry Hybrid. Use its presentation as a comparison, while verifying adapter/model compatibility independently. [Hybrid Assistant](https://hybridassistant.blogspot.com/p/faq.html) provides useful battery/reporting interaction ideas; its own FAQ explains adapter limitations and conditional fan support. Neither product is assumed to provide licensed PID data or an available integration API.

The product differentiation should be synchronized multi-system charts, honest data quality, strong offline replay, transparent thresholds, and actionable evidence. Do not claim superiority until representative users compare task completion, clarity, fault visibility, and reliability on the same vehicle.

## Techstream feature crosswalk

| Reference workflow | Project equivalent | Planned stage |
| --- | --- | --- |
| Health Check | Capability-aware ECU scan with a visible denominator and unscanned systems | Generic foundation, then expanded ECU coverage |
| Data List and graphs | Live charts, custom signal sets, linked cursors and contextual bands | Offline preview, then validated signals |
| DTC and detail information | ECU-specific codes/status and Toyota INF details where decoded | P5; generic codes earlier |
| Freeze Frame | Preserved generic/enhanced snapshots with metadata | P5; only supported snapshot types |
| Monitor/readiness | Emissions readiness and later qualified Mode 06 test results | Generic foundation; Mode 06 interpretation separately validated |
| ECU information | Identity and calibration evidence for profile selection | P4 |
| Stored data | Local recordings, deterministic replay and scan comparison | P2–P3 |
| Active Test | Selected documented stationary service operations only | P8, separately gated |
| Utility/customization | Individual future proposals with their own scope and procedure | Not a blanket parity commitment |
| Reprogramming/security work | Outside this project plan | No release commitment |

This mapping defines product scope. It does not imply every Techstream menu or ECU is available through WiCAN on the target vehicle.

## Research still required

Acquire the exact 2010 TIS data lists and ECU topology; establish current battery chemistry/history; determine enhanced battery addresses and payload formats; verify block ordering, current sign, resistance units, and temperature channels; check extended DTC/INF and freeze-frame paths; measure full-sweep throughput; resolve brake/HVAC/TPMS/SRS reachability; and arrange independent reference measurements. These are planned experiments with exit criteria in [validation](07-validation-and-hardware.md), not completed research claims.
