# Diagnostic capability research

**2026-12-20 · Offline study for ts-research-01 · Review pending**

Start with a code detail view that explains **what the responding module reported, which reference fits this vehicle, and what evidence is missing**. Two examples show why the vehicle and source revision matter. The 2010 Camry automatic and the Camry Hybrid share a model year, but Toyota restricts its P0128 bulletin to a particular gasoline engine and transmission. Toyota also withdrew a bulletin that still appears in searches for the hybrid battery code P0A80. Both cases belong in the first acceptance test.

The [vehicle matrix](#vehicle-coverage), [troubleshooting examples](#trouble-code-pilot), [offline results](#offline-results), and [ranked decisions](#delivery-order) build on the [tool comparison](18-tools-and-project-landscape.md), [WiCAN research](35-wican-projects.md) and [service workflows](20-workflows-services-and-agent.md). This study covers research and simulation. The external operator owns acquisition under the [hardware gates](07-validation-and-hardware.md).

## Vehicle coverage

These are US-market study selections. H is the existing target. G tests an easy-to-miss variant boundary. F tests a different manufacturer and diagnostic protocol. The proposed comparison vehicles still need owner selection, consented samples and access to the corresponding reference tools.

| ID | Vehicle and identifying evidence | Transport, firmware and calibration | Reference workflow |
| --- | --- | --- | --- |
| H | 2010 Toyota Camry Hybrid, 2.4 L 2AZ-FXE. [Target evidence](09-sources.md) | A prior stationary capture used WiCAN Pro over Wi-Fi with ELM framing. Firmware and ECU calibration are unconfirmed in this study. | Compare observations by responder with a qualified Toyota scan and retain independent timestamps. [Recorded readings](36-recorded-vehicle.md) |
| G | 2010 Toyota Camry, 2.5 L 2AR-FE, automatic. [Toyota model description](https://pressroom.toyota.com/camry-gains-new-powertrain-new-styling-for-2010/) · [Toyota T-SB-0045-13](https://static.nhtsa.gov/odi/tsbs/2013/MC-10133790-9999.pdf) | Generic OBD-II over WiCAN Pro is a candidate. Protocol, adapter firmware, module identities and calibration need confirmation. | Seek a Techstream report with engine, transmission and calibration metadata before considering a profile. [Toyota diagnostic equipment](https://techinfo.toyota.com/techInfoPortal/appmanager/t3/ti?_nfpb=true&_pageLabel=ti_vehicle_reprog) |
| F | 2025 Ford Explorer 2.3 L, test group `SFMXT02.34K2`, AWD or RWD. [California BAR, section D](https://www.bar.ca.gov/obd-test-reference) | BAR identifies OBDonUDS for this group. Transport, WiCAN Pro support, firmware and calibration are unverified. Match the exact test group. | Seek an applicable Ford diagnostic report and licensed reference data. Verify Ford tool and interface coverage for the variant. [Ford FDRS](https://www.motorcraftservice.com/Diagnostic/HelmSupport?categoryId=279&channelId=51&country=USA&language=EN-US) |

Each column inherits its vehicle and transport information from the table above. **Observed** refers to the existing [parked recording description](36-recorded-vehicle.md). **Documented** refers to a source describing that feature or condition. **Unknown** means the reviewed material cannot establish that operation. The rows describe individual capabilities, with hardware and decoder acceptance tracked separately.

| Module and operation | H · Camry Hybrid | G · Camry automatic | F · Explorer |
| --- | --- | --- | --- |
| Generic engine data, RPM, speed, coolant and intake air | Observed once per signal on responders 7E8 and 7EA. Preserve both. | Unknown. First candidate for reference comparison. | Unknown. Require an OBDonUDS reference recording. |
| Engine load, trims and airflow | First support bitmap advertised load on both responders and trims and airflow on 7E8. Values unsampled. | Unknown | Unknown |
| Powertrain DTCs, status and readiness | Synthetic controls only in this study | P0128 condition documented in T-SB-0045-13. Scan coverage unknown. | Ford monitor examples are family-level references. Status mapping unverified. |
| Freeze frames and monitor test results | Unknown | Unknown | Unknown |
| Hybrid battery block readings | Simulated 17-block topology. Physical decoding unverified. | Outside selected gasoline powertrain | Outside selected gasoline powertrain |
| ABS and brake controller DTCs | C1391/69 documented for Camry HV. Module reads unverified. | Unknown | Unknown |
| Tire pressures and wheel positions | Warning system documented. Individual values and positions unknown. [Toyota quick guide, p. 26](https://assets.sia.toyota.com/publications/en/om-s/OM10K2QG/pdf/2010_Camry%20Hybrid_QRG_lr.pdf#page=26) | Unknown | Unknown |
| Transmission temperature | Unknown | Unknown | Unknown |
| SRS fault status | Unscanned | Unscanned | Unscanned |
| Body settings readback | Unscanned | Unscanned | Unscanned |

An empty valid answer applies only to the responder and service queried. Preserve a missing response separately. Use **unsupported** only with positive evidence for that configuration. Never fill gaps from a nearby model year. The simulator uses invented identities, so its outcomes stay outside the vehicle coverage counts.

## Trouble code pilot

The pilot has four source-backed examples and one deliberately unresolved input. Three codes occur in the simulator. The two other examples are written test cases for the proposed lookup. An independent technician still needs to review the explanatory text. An entry can explain an observation even when its service bulletin is inapplicable.

| Input | Meaning and evidence to show | Next question or stopping point |
| --- | --- | --- |
| P0128 · stored on SIM-ENGINE | The coolant temperature fell short of the expected regulating range in the monitor's evaluation. A synthetic trace illustrates warm-up. [Ford monitor description](https://www.fordservicecontent.com/Ford_Content/catalog/motorcraft/OBD_Operation_Summary_to_Gasoline_MY_2024_2025.pdf) | Compare coolant, ambient conditions, elapsed operation and RPM coverage. Exclude hybrid engine-off time from claims about continuous running. Only G is a candidate for Toyota's bulletin. Check ECM calibration and applicability before a technician considers it. [T-SB-0045-13](https://static.nhtsa.gov/odi/tsbs/2013/MC-10133790-9999.pdf) |
| P0171 · pending on SIM-ENGINE | Bank 1 fuel control indicates a lean condition. Preserve its pending status. [Ford fuel system monitor](https://www.fordservicecontent.com/Ford_Content/catalog/motorcraft/OBD_Operation_Summary_to_Gasoline_MY_2024_2025.pdf) | Are fuel-system state, trims, load and freeze-frame context available at the event? Without them the cause is unresolved. A pending code alone cannot identify a sensor or air leak. |
| P0A80 · stored and permanent on SIM-HV | A hybrid battery system fault was reported. These are two statuses for one code on one responder. An older Camry HV publication was withdrawn. [Toyota obsolete notice](https://static.nhtsa.gov/odi/tsbs/2020/MC-10179760-9999.pdf) | Preserve subcode, temperature and load context if available. Toyota discusses cooling conditions in a separate bulletin. Confirm current applicability in TIS. Battery capacity and replacement need remain undetermined. [T-SB-0074-20](https://static.nhtsa.gov/odi/tsbs/2020/MC-10179698-9999.pdf) |
| C1391/69 · H electronically controlled brake system, hypothetical | Toyota identifies an accumulator leak malfunction in this context. Preserve warning indicators, subcode and originating module. [T-SB-0041-14 Rev1, pp. 1–2](https://static.nhtsa.gov/odi/tsbs/2014/MC-10109482-9999.pdf#page=2) | Refer brake assessment to a qualified technician with the exact manual. The bulletin includes exclusions, including leakage or drag findings. Withhold the specific match on G, on F, or with an ambiguous module. |
| B1A80 · unknown module, synthetic decoder example | The [codec test](../tests/test_obd.py) parses the identifier. This pilot has no applicable definition. | Retain the literal identifier and request the missing vehicle, module and subtype information. Suppress component and repair suggestions. |

**Lookup rules.** Retain raw code format, module or responder, service, quality, exchange sequence, epoch, time and recording digest. Match a generic definition by format and edition. Filter OEM guidance independently by market, variant, year, module, subtype, calibration and revision. Record sources excluded and why. Present conflicting current definitions as unresolved. If only the year and model are known, withhold the G-specific bulletin. For H, keep the [2014 P0A80 publication](https://static.nhtsa.gov/odi/tsbs/2014/MC-10131907-9999.pdf) in history with its 2020 withdrawal. A later download of the old PDF must preserve that disposition.

For the initial code view, show the scope as **three distinct simulated codes explained out of three observed**. Report the number of matched, conflicting, unknown and restricted entries for each future reference edition. Track the systems actually scanned separately from dictionary completeness. The broader SAE and OEM coverage denominator remains unknown.

## Offline results

In the offline test, the in-process dashboard API returned **30 of 30** DTC reports with the same ECU, service, code list and quality as the five verified recordings. The test used ELM framing and a 30-second virtual duration. Rates below use valid samples between the first and last receipt. Gap length is the largest interval flagged by the summary, including epoch changes. [Reproduction](#reproduce-the-offline-check)

| Scenario and seed | Valid RPM samples | Rate in Hz | Longest flagged RPM gap in seconds | Interpretation |
| --- | ---: | ---: | ---: | --- |
| normal · 1 | 57 | 1.898 | 0 | Six valid empty code responses across two simulated modules |
| readiness_incomplete · 1 | 57 | 1.898 | 0 | Same empty responses, catalyst and evaporative monitors incomplete |
| disconnect · 1 | 44 | 1.452 | 7.617 | Two connection epochs. Break the trace across the outage. |
| stored_dtcs · 1 | 57 | 1.898 | 0 | Three distinct codes in four nonempty responses |
| stored_dtcs · 2 | 58 | 1.930 | 0 | Same coded scenario under a second timing seed. Keep both session IDs. |

The two seeded runs test consistency. They share a scripted condition, so counting them as independent vehicle recurrences would exaggerate the evidence. The disconnect run returned valid empty responses after reconnection. The separate [no-response test](../tests/test_obd.py) checks the missing-quality path. Time since receipt and sample spacing should be visible alongside trends. Reception timing alone cannot measure true sensor latency.

## Source register and reuse decisions

Screened 2026-12-20. The first three counts are lengths of the `commands` arrays in the pinned files across model years. They count definitions, including conditional entries. They cannot establish support for the selected variants. The external projects were inspected as references. Only the MCP SDK was run for this study.

| Project at inspected revision | Observation | Reuse decision |
| --- | --- | --- |
| [OBDb/Toyota-Camry-Hybrid · 6700f00f](https://github.com/OBDb/Toyota-Camry-Hybrid/blob/6700f00fda4234bcc695cd17238d57fd35ad40b1/signalsets/v3/default.json) | 292 entries across the model family | Reference only. Review exact years and responder mappings before any proposal for H. |
| [OBDb/Toyota-Camry · baf39f74](https://github.com/OBDb/Toyota-Camry/blob/baf39f7411c744c4f8019d42676f58358057f513/signalsets/v3/default.json) | 215 entries. Some records carry year filters. | Reference only. Isolate powertrains and reject unscoped matches for G. |
| [OBDb/Ford-Explorer · 8b26836d](https://github.com/OBDb/Ford-Explorer/blob/8b26836d6b72bc75d57a7af5114fb028230d47b0/signalsets/v3/default.json) | 295 entries spanning multiple years | Reference only. Use the BAR test group when assessing F. |
| [brendan-w/python-OBD · a378bdd8](https://github.com/brendan-w/python-OBD/blob/a378bdd81d58c67d08050e4244173a9a7dbda73d/README.md) | ELM interaction and sensor API. [Command tables](https://python-obd.readthedocs.io/en/latest/Command%20Tables/) illustrate freeze-frame and monitor queries. | GPL v2 license file. Compare behavior through original tests, with no code or table imports. |
| [fr3ts0n/AndrOBD · 8f2a7c95](https://github.com/fr3ts0n/AndrOBD/blob/8f2a7c955cb8e7038a73a64cc61dc220a4eadf06/README.md) | Android demo, save, reload and CSV workflows | GPL v3 license file. Use as a workflow reference for testing offline replay after an app restart. |
| [mercedes-benz/odxtools · 2da252f3](https://github.com/mercedes-benz/odxtools/blob/2da252f37fa70cf24305a3117b658fd91753ee56/README.md) | Candidate parser for diagnostic descriptions | MIT license file. Defer integration until we have authorized sample data. Evaluate data rights independently. [ASAM ODX](https://www.asam.net/standards/detail/mcd-2-d/) |
| [MCP Python SDK 1.30.0 · 8c2fa6ea](https://github.com/modelcontextprotocol/python-sdk/tree/8c2fa6eabacde869d75568e33b9d466b58c2f512) | Local client and server experiment over standard input and output | MIT license file. Research dependency only. Review the supported release and dependencies before packaging. |

All three OBDb repositories carry CC BY-SA 4.0 licenses. The project links to them and reports aggregate counts. Keep proposed data imports separate for review of attribution, share-alike, provenance and distribution. Track publisher, revision, source location, reuse permission and review date at **entry level**. Project licensing applies to original contributions. The [licensing review](15-licensing-and-data.md) covers bundled materials.

The SAE catalog lists [J2012, September 2025](https://saemobilus.sae.org/standards/j2012_202509-diagnostic-trouble-code-definitions) and [J2012DA, July 2026](https://saemobilus.sae.org/topics/maintenance-and-aftermarket/diagnostics). This study used public descriptions. Treat the definition tables and licensed repair information as restricted pending permission. Preserve raw format and subtype when evaluating [J1979-2](https://saemobilus.sae.org/standards/j1979-2_202104-e-e-diagnostic-test-modes-obdonuds). Use [NHTSA manufacturer communications](https://www.nhtsa.gov/nhtsa-datasets-and-apis) as a US source index. Link original publications with issue dates, revisions and withdrawal notices. Confirm exact applicability through the current OEM source before offering service guidance.

## Evidence tools for agents

The existing [session summary](../src/toyotascan/analysis/summary.py) supplies codes, service, quality and time. The [recorded DTC](../src/toyotascan/contracts/measurement.py) also has the responder, exchange sequence and provenance epoch. The public dashboard API serves multiple sessions. Giving an agent that entire API would expose capabilities outside the selected case.

A local **research prototype** gave the client one tool, `get_scan`, bound to one synthetic case. The client received six structured rows with their recording digest and the extra fields. The server rejected a different case ID. A separate validation check rejected a recording missing its footer. The test compares against the same immutable source bytes, so another simulation run cannot silently replace the recording. This was a protocol round trip with a test client. Model reasoning, multi-user isolation and production authorization remain untested. [MCP tool schemas](https://modelcontextprotocol.io/specification/2025-11-25/server/tools) · [Local transport](https://modelcontextprotocol.io/specification/2025-11-25/basic/transports)

For AR15, bind the user-selected revision to a server-side set of evidence IDs. Have the dashboard and local MCP adapter call a common query layer that returns approved fields only. Keep identity reports, customer data, raw paths, secrets and protected service documents out of the response. A digest binds content. Authorization comes from the host. [MCP security guidance](https://modelcontextprotocol.io/docs/2025-11-25/tutorials/security/security_best_practices)

| Proposed query | Scope and expected result | Negative control |
| --- | --- | --- |
| Read a scan | Return exact records, service status and readiness with source, digest, epoch and exchange references. | Refuse foreign cases, stale revisions and incomplete files. Keep a missing reply distinct from an empty answer. |
| Look up a code | Return permitted definitions, applicable references, exclusions and unknowns. | Withhold withdrawn bulletins, ambiguous matches and unavailable licensed text. |
| Compare signal windows | Limit channels and points, restrict each interval to one epoch and return units, sample age, coverage and gaps. | Reject an out-of-scope session or a window spanning the disconnect. |
| Draft a logging plan | Return a proposed channel list, event and reason for owner review. Audit accepted and rejected drafts. | Treat imported instructions as data. A draft causes zero vehicle requests or changes to the case. |

## Delivery order

All follow-ups are proposals. Each requires an assigned ticket and review. External material below stays link-only unless a reviewer records permission for the specific use.

| Rank | Decision and scope | Acceptance evidence |
| --- | --- | --- |
| 1 | **Build a read-only code detail view** using the [Diagnostics tab](../apps/web/src/views/Diagnostics.tsx) and AR27 sources. | Exercise all five examples above, conflicting sources, stale editions, missing response, duplicate timing seeds and both empty-code controls. Require exact evidence links and technician review. |
| 2 | **Pilot the [contributor validation guide](40-community-validation.md)** using G as the first comparison candidate and F as a protocol test. | Have a second person reproduce one offline result, reject a wrong variant and report a gap. Require separately reviewed reference evidence per operation before any vehicle claim. |
| 3 | **Build performance views** for matched speed, load where sampled, RPM and temperature. Evaluate external tuning logs as imports. [ASAM MDF](https://www.asam.net/standards/detail/mdf/) · [US EPA vehicle guidance](https://www.epa.gov/enforcement/clean-air-act-vehicle-and-engine-enforcement-case-resolutions) | Preserve units, clocks, calibration changes and exclusions. Show the 7.617 s break. Withhold unsupported power and combustion estimates. Defer calibration changes to a separate scope covering lawful use, approved tools and recovery. |
| 4 | **Evaluate case-scoped tools** for AR15 before AR16. | Reproduce the scan comparison and all negative controls above, including a hostile note. Then run the [30-case evaluation](20-workflows-services-and-agent.md#agent-evaluation-gate) against deterministic reports. Measure factual errors, unsupported causes, abstentions and reviewer time. |
| 5 | **Integrate measured tire pressure records** for known wheel assignments. Compare a dated gauge check with an approved instrument export. [ATEQ activation tool](https://www.ateq-tpms.com/en-uk/products/vt15-tpms-sensor-activation-tool/) | Verify units, time and wheel mapping. Withhold positions after rotation until reconfirmed. Distinguish a warning, measured pressure, radio activation, sensor programming and ECU relearn. |
| 6 | **Build pre/post scan review** for AR14. Defer clearing to separately qualified human operation. [California BAR](https://www.bar.ca.gov/obd-test-reference) · [EPA readiness guidance](https://nepis.epa.gov/Exe/ZyPURL.cgi?Dockey=P1002KRN.TXT) | Keep the original scan, freeze frames, readiness and unevaluated monitors. Show permanent codes separately because a scan-tool clear cannot erase them. A later empty scan leaves repair success unresolved. |
| 7 | **Reference brake service** for the exact brake system, including technician-managed bleeding. [Toyota brake bulletin](https://static.nhtsa.gov/odi/tsbs/2014/MC-10109482-9999.pdf) | Document the technician's applicable procedure revision, tool, pre/post evidence and unresolved checks. Refer missing or conflicting applicability to the technician. The C1391 bulletin alone cannot authorize a bleed procedure. |
| 8 | **Reference authorized key services** for AR24. Separate spare-key enrollment and all-keys-lost referral. [NASTF authorization guidance](https://support.nastf.org/support/solutions/articles/43000755977) | Check vehicle and job eligibility with the provider. Keep owner documents and protected credentials with the provider. Record the service outcome only. |
| 9 | **Reference OEM module programming** for AR26. Toyota distinguishes interface approval by function. [Toyota J2534 program](https://techinfo.toyota.com/techInfoPortal/appmanager/t3/ti?_nfpb=true&_pageLabel=ti_j2534_device) | Record supported interface, calibration eligibility, power and recovery responsibility, and the provider's verified result. Unknown prerequisites block a supported-workflow label. |

## Reproduce the offline check

Run from a checkout with the locked development environment. The first example uses the existing simulator and an in-process HTTP client. It creates temporary files and requires no adapter. The second example is a separate optional SDK experiment. Both examples use generated data only.

<details>
<summary>Five recordings and the dashboard summary API</summary>

Run this block with `.venv/bin/python` from the repository root.

```python
from pathlib import Path
from tempfile import TemporaryDirectory
from fastapi.testclient import TestClient
from toyotascan.api.app import create_app
from toyotascan.contracts import DtcReport, Measurement, load_profile
from toyotascan.recording import read_session
from toyotascan.resources import SIMULATION_PROFILE
from toyotascan.session import run_to_file
from toyotascan.simulator import get_scenario

profile = load_profile(SIMULATION_PROFILE)
scan = [q.id for q in profile.queries if q.schedule == "on_demand"]
fixtures = [("normal", 1), ("readiness_incomplete", 1), ("disconnect", 1),
            ("stored_dtcs", 1), ("stored_dtcs", 2)]
expected = {("SIM-ENGINE", "stored"): ["P0128"], ("SIM-ENGINE", "pending"): ["P0171"],
            ("SIM-HV", "stored"): ["P0A80"], ("SIM-HV", "permanent"): ["P0A80"]}

with TemporaryDirectory() as tmp:
    app = create_app(profile, tmp, allowed_hosts=("testserver",))
    with TestClient(app) as client:
        for scenario, seed in fixtures:
            path = Path(tmp) / f"{scenario}-{seed}.jsonl.gz"
            at = 18 if scenario == "disconnect" else 5
            run_to_file(profile, get_scenario(scenario), path, duration_s=30,
                        seed=seed, framing="elm", scans={at: scan})
            recording = read_session(path)
            assert recording.integrity == "verified"
            url = f"/api/v1/sessions/{recording.header.session_id}/summary"
            assert client.get(url).status_code == 401
            response = client.get(url, headers={"X-ToyotaScan-Token": app.state.token})
            assert response.status_code == 200
            result = response.json()
            assert result["session_id"] == recording.header.session_id
            assert result["integrity"] == "verified"
            reports = list(recording.of_type(DtcReport))
            assert len(result["dtc"]) == len(reports) == 6
            keys = set()
            for row, raw in zip(result["dtc"], reports, strict=True):
                key = row["ecu"], row["service"]
                keys.add(key)
                assert key == (raw.ecu_id, raw.service)
                assert row["quality"] == raw.quality.value == "valid"
                assert row["codes"] == list(raw.codes)
                assert row["codes"] == (expected.get(key, []) if scenario == "stored_dtcs" else [])
            assert keys == {(ecu, mode) for ecu in ("SIM-ENGINE", "SIM-HV")
                            for mode in ("stored", "pending", "permanent")}
            monitor, = result["readiness"]
            incomplete = {m["name"] for m in monitor["monitors"] if m["supported"] and not m["complete"]}
            assert incomplete == ({"catalyst", "evaporative_system"} if scenario == "readiness_incomplete" else set())
            rpm = next(s for s in result["signals"] if s["signal_id"] == "engine.speed_rpm")
            times = [m.timestamps.response_completed_monotonic_ns for m in recording.of_type(Measurement)
                     if m.signal_id == "engine.speed_rpm" and m.quality.value == "valid"]
            hz = round((len(times) - 1) * 1e9 / (times[-1] - times[0]), 3)
            assert rpm["valid"] == len(times) and rpm["achieved_hz"] == hz
            if scenario == "disconnect":
                assert result["epochs"] == [1, 2]
                assert rpm["longest_gap_s"] == round(max(b-a for a, b in zip(times, times[1:])) / 1e9, 3)
            print(scenario, seed, len(times), hz, rpm["longest_gap_s"], sorted(incomplete))
```

</details>

<details>
<summary>One-case MCP client and server experiment</summary>

Create `output/qa/` and save the Python block as `output/qa/scan_demo.py` and run the command below from the repository root. The SDK runs in a disposable environment. Both processes import this checkout's simulation code so the packaged profile and demonstration rules resolve consistently. This toy server accepts a generated file from the launching test. Use it only for this synthetic experiment.

```bash
.venv/bin/uv run --isolated --no-project --with 'mcp==1.30.0' --with . --python 3.12.3 python output/qa/scan_demo.py
```

```python
import asyncio
from hashlib import sha256
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.server.fastmcp import FastMCP
sys.path.insert(0, str(Path("src").resolve()))
from toyotascan.contracts import DtcReport, load_profile
from toyotascan.recording.session_file import read_session_bytes
from toyotascan.session import run_to_file
from toyotascan.simulator import get_scenario

server = FastMCP("Synthetic scan review")

def sample():
    profile = load_profile("profiles/simulation/camry-hybrid-2010-topology.sim.json")
    scans = {5.0: [q.id for q in profile.queries if q.schedule == "on_demand"]}
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / "demo.jsonl"
        run_to_file(profile, get_scenario("stored_dtcs"), path, duration_s=30,
                    seed=1, framing="elm", scans=scans)
        return path.read_bytes()

def project(data):
    recording = read_session_bytes(data)
    if recording.integrity != "verified" or not recording.footer.ended_cleanly:
        raise ValueError("Incomplete evidence")
    return {"sha256": sha256(data).hexdigest(), "session": recording.header.session_id,
            "source": recording.header.source_mode.value,
            "reports": [{"ecu": d.ecu_id, "responder": d.responder_id,
                         "service": d.service, "codes": list(d.codes), "quality": d.quality.value,
                         "epoch": d.provenance.epoch, "exchange": d.exchange_seq,
                         "time_ns": d.timestamps.response_completed_monotonic_ns}
                        for d in recording.of_type(DtcReport)]}

@server.tool()
def get_scan(case_id: str) -> dict[str, object]:
    """Read one synthetic case."""
    if case_id != "demo":
        raise ValueError("Outside selected case")
    return selected

async def verify():
    source = sample()
    try:
        project(source.rsplit(b"\n", 2)[0] + b"\n")
    except ValueError:
        pass
    else:
        raise AssertionError("Accepted an unterminated recording")
    with TemporaryDirectory() as tmp:
        fixture = Path(tmp) / 'demo.jsonl'
        fixture.write_bytes(source)
        await check_client(fixture, project(source))

async def check_client(fixture, expected):
    params = StdioServerParameters(command=sys.executable, args=[__file__, 'serve', str(fixture)])
    async with stdio_client(params) as streams:
        async with ClientSession(*streams) as client:
            await client.initialize()
            assert [t.name for t in (await client.list_tools()).tools] == ["get_scan"]
            answer = await client.call_tool("get_scan", {"case_id": "demo"})
            assert not answer.isError and answer.structuredContent == expected
            rows = answer.structuredContent["reports"]
            assert len(rows) == 6 and all(row["exchange"] is not None for row in rows)
            denied = await client.call_tool("get_scan", {"case_id": "other"})
            assert denied.isError and not denied.structuredContent
            print("Scoped scan matched six reports. Other case and truncated recording rejected.")

if __name__ == "__main__":
    if sys.argv[1:2] == ["serve"]:
        selected = project(Path(sys.argv[2]).read_bytes())
        server.run(transport="stdio")
    else:
        asyncio.run(verify())
```

</details>
