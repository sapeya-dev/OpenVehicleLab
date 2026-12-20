# Hybrid battery monitoring specification

## Measurement resolution

The stock target is a 244.8 V NiMH pack with 34 physical modules. The 2010 service description groups them into **17 monitored battery blocks, each containing two modules**. The dashboard should present all 17 block measurements and explain the physical grouping. Do not divide a block voltage by two and label the results as individually measured modules. [Toyota AHV40 guide](https://techinfo.toyota.com/techInfoPortal/staticcontent/en/techinfo/html/prelogin/docs/camryhvdisman.pdf), [2010 P0A80 description](https://charm.li/Toyota/2010/Camry%20L4-2.4L%20%282AZ-FXE%29%20Hybrid/Repair%20and%20Diagnosis/A%20L%20L%20%20Diagnostic%20Trouble%20Codes%20%28%20DTC%20%29/Testing%20and%20Inspection/P%20Code%20Charts/P0A80/).

The 2010 hybrid-control data list names block voltages V01–V17, internal resistance R01–R17, **battery temperatures TB1–TB4**, intake temperature, current, SOC, fan information and charge/discharge control values. Four battery temperature channels are an important target-specific difference from several three-sensor reference profiles. This establishes a data-list research target; exact WiCAN requests and byte decoding remain unvalidated. The table images were inspected directly. [2010 Toyota data list, archival mirror](https://charm.li/Toyota/2010/Camry%20L4-2.4L%20%282AZ-FXE%29%20Hybrid/Repair%20and%20Diagnosis/Hybrid%20Drive%20Systems/Testing%20and%20Inspection/Scan%20Tool%20Testing%20and%20Procedures/Hybrid%20Control%20System/Data%20List%20%2F%20Active%20Test/).

Confirm the owner's installed pack and ECU configuration before enabling this topology. A replacement or converted pack may invalidate assumptions. Block numbering follows the verified diagnostic definition; a physical left/right diagram requires a verified service illustration.

## Required battery views

| View | Required content | Evidence gate |
| --- | --- | --- |
| Pack summary | ECU SOC, current, reported voltage if available, derived power and sample age | Sign, units, voltage source and time alignment verified |
| Block map | 17 numbered voltage bars, values, selected block, missing status | Every position and scale independently checked |
| Block trends | Selected blocks, min/max, spread, associated current/SOC | Complete comparable sweep with known timing |
| Thermal | TB1–TB4 targets, intake temperature, hottest sensor, spread and trend | All available channels individually verified; no invented sensor-to-module assignment |
| Resistance | R01–R17 ECU estimates where readable, units and trend | Confirm semantics; keep distinct from an independently measured resistance |
| Cooling | Reported fan mode, monitoring voltage/feedback where available | Distinguish commanded state, feedback and actual airflow |
| Operating limits | Available ECU charge/discharge control values and related flags | Verify sign, units and meaning before calling them limits |
| Fault context | Battery/hybrid DTCs, INF details, freeze frame, scan time | Preserve original codes; no automatic parts diagnosis |
| Session assessment | Comparable-condition spread, weak-block recurrence and temperature exposure | Coverage, conditions and missing data included |

“Complete monitoring” means accounting for every relevant documented item: validated, still under investigation, unavailable through the chosen path, or unsupported on this configuration. It does not mean inventing individual cell sensors, per-module temperature, capacity or remaining life.

## Derived indicators

Calculate spread as `max(block voltages) − min(block voltages)` only for a complete qualified sweep. A partial view may show observed min/max but must say “partial”; it cannot drive a full-pack health conclusion. Store all input IDs and the calculation version.

For pack power, use `P_kW = V × I / 1000` with a canonical sign convention, proposed as positive for discharge. Preserve original signed current alongside any normalization. Compare charge and discharge behavior to a reference before enabling the flow arrows. A voltage sum is a derived pack-voltage estimate and must be labeled separately from an ECU-reported pack voltage.

Integrate valid signed power over time for energy in/out, excluding gaps and reporting covered duration. Energy measured over a trip is throughput, not full battery capacity. SOC is an ECU estimate, not SOH; changes in displayed SOC alone do not establish degradation.

Use repeated within-pack deviations under comparable load, SOC and temperature to identify a **block worth investigating**. Separate charge and discharge cohorts. Later analysis can compare voltage sag or fit a load-response relationship when sampling supports it; a simple `ΔV/ΔI` ratio includes polarization, timing and temperature effects and is not automatically true internal resistance.

Do not ship an unsupported health percentage or remaining-life countdown. A future capacity estimate needs a defined method, known instrumentation, validation against independent capacity measurements, uncertainty, and a separate product claim review.

## Timing and integrity

Assign a sweep ID and start/end interval. Preserve whether the ECU delivers an atomic snapshot or multiple independently sampled payloads. One multiline response arriving together does not prove every sensor was sampled simultaneously.

Initially target a full voltage sweep around 1 Hz, with slower thermal/resistance data as justified. Set permitted skew after measuring the path and observing dynamics. The earlier proposed 500 ms maximum is a provisional rejection limit, not proof that a shorter sweep is coherent or suitable for fast spread analysis. The [M02 experiment](19-drive-and-diagnostic-methods.md#original-feasibility-experiments) produces artificial imbalance within 320 ms under an invented changing-load model. Establish actual ECU snapshot semantics and method-specific timing/dynamics limits before enabling that analysis. No timing number here is an OEM specification.

The [advanced battery methods](19-drive-and-diagnostic-methods.md#hybrid-battery-investigation) add residual maps, condition-matched recurrence, separate charge/discharge throughput and uncertainty. These are research proposals; capacity, power capability, ECU SOC and remaining life stay distinct.

Check payload length, positive response identifier, expected ECU, declared block count, field encoding, invalid sentinels, duplicate/missing positions and plausibility. Never clamp bad values into a healthy range. Report a possible decoder/source fault when all fields saturate or an isolated field uses a suspicious scale.

The simulator should deliberately include a missing block 15, reversed current sign, swapped block order, stale temperature, truncated multiline data, sensor discontinuity and a 14-block Prius-like response. The latter must fail target topology checks instead of appearing as a complete Camry battery.

## Battery color rules

The default block chart uses a common measurement color. Highlight selected channels and explain persistent deviation rather than painting the highest/lowest block unhealthy in every sweep. A healthy pack still has a minimum and maximum.

Thermal rules depend on operating conditions, source-backed limits and duration. A cold morning is not a fault merely because the temperature is below a display preference. Fan mode does not prove airflow; a thermal rise can justify inspection without diagnosing a blocked duct.

Retain OEM warning information separately from project-generated advisories. Do not turn a service manual's representable measurement range into an acceptable operating band. The 2010 data-list text itself cautions that reference values depend on conditions and cannot alone establish health.

## Battery completion gate

The G5 battery gate requires validated identities and values for all 17 blocks, TB1–TB4, intake temperature, SOC and signed current, plus battery/hybrid DTC reads within a declared scope. Required live values must be compared against a suitable reference, with decode precision, timing and source uncertainty recorded. Resistance, fan detail and additional ECU estimates must either pass their own comparison or display an explicit unavailable/pending status; they remain tracked work and are not silently counted as complete.

If a required core channel cannot be qualified, the battery view remains an engineering preview and G5/G6 stay open. A useful generic dashboard can continue under the live-foundation preview track; it is not the planned Camry diagnostic release. The [release gate matrix](06-roadmap-and-backlog.md#release-gate-matrix) defines complete, partial and unavailable battery states. No work here requires opening the high-voltage battery or performing improvised charge/discharge tests.
