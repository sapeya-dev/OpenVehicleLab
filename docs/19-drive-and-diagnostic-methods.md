# Whole-drive and longitudinal diagnostic methods

These are proposed methods and qualification experiments, not validated diagnostic algorithms. The first target remains a stock-topology 2010 US Camry Hybrid. Preserve the [battery specification](05-battery-monitoring.md) and its required channel gates.

## What a complete drive means

A trip is not necessarily one file, one engine-on interval, or one uninterrupted connection. Model a trip as ordered recording segments with known clock epochs. Preserve stops, reconnects, file rotations, ECU resets and missing intervals. In a hybrid, engine-off while READY is a normal operating possibility; zero RPM alone does not establish vehicle-off.

Every drive review should state its recorded duration, eligible duration per analysis, missing coverage, available systems, source configuration and any unresolved clock corrections. A visually continuous chart must not conceal an unobserved interval.

Classify operating context using a versioned state machine with prerequisites and an unknown state:

| Context | Candidate evidence | Important ambiguity |
| --- | --- | --- |
| Cold/warming engine | Coolant history, soak/ambient context, engine operation | A single low reading does not establish a cold start |
| Warm stationary engine operation | RPM, speed, coolant, fuel-system status | A commanded hybrid charging interval differs from ordinary idle |
| Steady cruise / changing load | Speed, RPM, load, acceleration proxy | Road grade, A/C load and wind may be unmeasured |
| Engine stopped while READY | Valid READY/power-state information and RPM | A silent ECU or lost response is not proof of this state |
| Regeneration / battery discharge | Validated signed current, motion and brake context | Battery charging alone does not identify its energy source |
| Fuel cut / engine spinning | Validated fueling indication and RPM | RPM alone cannot distinguish combustion from rotation |
| Stationary service | Explicit operator-selected session and procedure | Never infer authorization from speed being zero |
| Unknown | Missing prerequisites or conflicting inputs | Excluded from methods requiring a known state |

Record overlapping context dimensions instead of forcing every situation into one label: thermal state, motion, combustion state, battery flow and service mode can vary independently.

## Sampling, alignment and features

1. Keep the original samples, raw exchanges and source times. Display resampling is a separate product.
2. Join inputs within a method-specific tolerance **and the same epoch**. Record their skew and age. Avoid using a future sample in a real-time feature; offline nearest-neighbor analysis must disclose its alignment rule.
3. Compute duration-weighted statistics over eligible intervals. Record whether interpolation is hold, linear or none and why that signal permits it. Do not extend a value past its freshness deadline or across a source reset.
4. Preserve extrema and event durations separately from averages. Downsampling uses extrema-aware display buckets, not smoothing that erases evidence.
5. Separate an observed value, a derived feature, a baseline deviation, a diagnostic hypothesis and a confirmed test outcome. None automatically proves the next.
6. State coverage in **time**, opportunities and independent events, not only sample count. An adaptive poller can generate many correlated samples during one incident.

Useful initial features include time within a qualified temperature condition, warm-up rate during comparable operation, fuel-trim distributions by load/fuel-system state, count/rate of qualified misfire events, battery block residuals, thermal spread, charge/discharge throughput and repeated anomaly episodes. Each feature has minimum coverage, prerequisite signals, unit, uncertainty, calculation version and invalidation reasons.

## Original feasibility experiments

The [standalone arithmetic prototype](../research/diagnostic-methods/feasibility.py) uses constructed data and no application or vehicle interface. Its [results](research/method-feasibility-results.json) demonstrate why the advanced methods need stricter contracts.

| Experiment | Result on the synthetic construction | Design consequence |
| --- | --- | --- |
| M01 Adaptive polling | Sample-count mean is 74.21 °C; duration-weighted mean of the same signal is 87.00 °C | Sampling density must not change the meaning of a trip average |
| M02 Sequential block sampling | Identical ideal blocks show 0.40 V apparent spread during a changing load, versus 0.00 V for a coherent snapshot; span is only 0.32 s | A complete array and a 500 ms span limit are insufficient without dynamics/atomicity evidence |
| M03 SOC-window capacity proxy | 0.6 Ah divided by 8%, 10% or 12% SOC change yields 7.5, 6.0 or 5.0 Ah | Small SOC uncertainty materially changes an apparent capacity; this is not measured SOH |
| M04 Gap integration | Bridging missing data gives 22.22 Wh; observed eligible intervals account for 5.56 Wh with 25% time coverage | Report observed throughput and missing coverage; total-trip energy remains unknown |
| M05 Drive-mix confounding | Unmatched mean spread rises by 0.12 V; matched-condition change is zero | Traffic/load mix can mimic deterioration without any changed component behavior |

All 12 numerical invariants passed. These arithmetic demonstrations establish no diagnostic accuracy or vehicle compatibility. M02 does not assert that the Camry samples/transmits its blocks sequentially. Its actual snapshot semantics still require investigation.

## Engine and combustion investigation

Interpret the owner's “pre-combustion” request as two workstreams: **air/fuel/ignition preparation and combustion quality**, plus a separate feasibility question for **knock/pre-ignition detection**. These terms must not become interchangeable labels in the UI.

| Diagnostic question | Useful candidate inputs | Method / visual | What the result can support |
| --- | --- | --- | --- |
| Does an air/fuel deviation recur? | STFT/LTFT, fuel-system state, RPM/load, MAF or MAP, A/F/O2, temperatures | Load/RPM heatmap with coverage; event overlays and matched baseline | Pattern worth testing; not an automatic vacuum-leak or injector diagnosis |
| Which cylinder has reported misfires and when? | ECU cylinder counters, DTCs, freeze frames, load, coolant | Cylinder/event matrix, counter deltas within known reset epochs | ECU-reported pattern; distinguish test results, cumulative counts and live rates |
| Does warm-up differ from baseline? | Coolant, ambient/intake, RPM/load, engine-on duration, heater context | Warm-up curve aligned to qualified engine operation | Investigation of cooling/sensor/thermostat behavior; no universal minute threshold |
| Is a sensor behaving implausibly? | Related sensors, voltage/status, operating state | Residual, stuck-value, discontinuity and response checks | Suspected source/measurement issue, not proof the physical sensor failed |
| Does ignition correction correlate with load or temperature? | Validated timing/knock correction channels and operating context | Condition-filtered scatter and event windows | Report ECU behavior; an adjustment is not direct proof of pre-ignition |
| Is combustion mechanically uneven? | Independent waveform/instrument evidence plus scanner context | Synchronized crank/ignition/pressure evidence where obtained by a qualified method | A deeper test result when instrument, procedure and reference are known |
| Is oil consumption changing? | Measured additions, mileage, checking conditions, leaks/repair history | Quantity-per-distance trend with observation quality | An observed consumption history; no OBD-only oil-level estimate |

Generic and enhanced Mode 06 results need monitor/test identifiers, unit scaling, limits, supported status and test-cycle semantics. Do not present a stored monitor result as a continuous sensor. Stored, pending and permanent codes remain distinct. BAR's documentation notes that some 2010 vehicles lack permanent-code support and that supported permanent codes clear through the OBD system's verification, not a scanner clear command. This is a protocol/UX reference, not a Hawaii inspection rule. [BAR reference](https://bar.ca.gov/obd-test-reference)

The Camry's upstream A/F sensor must be represented using its verified semantics, not automatically treated like a conventional narrowband voltage-switching sensor. Target-year Toyota service text explains that the diagnostic voltage is an ECM conversion of a current-output element; it is not a direct probe-voltage equivalent. [2010 P2195 description, archival Toyota material](https://charm.li/Toyota/2010/Camry%20L4-2.4L%20%282AZ-FXE%29%20Hybrid/Repair%20and%20Diagnosis/A%20L%20L%20%20Diagnostic%20Trouble%20Codes%20%28%20DTC%20%29/Testing%20and%20Inspection/P%20Code%20Charts/P2195/)

Fuel trims need closed-loop and load context; deceleration fuel cut, enrichment, hybrid engine starts and unmeasured fuel composition can invalidate a comparison. Confirm the actual channels before designing response-time tests around them.

For knock, Bosch describes high-frequency structure-borne sensing and ECU timing response. Published pre-ignition work uses cycle-resolved instrumentation. Our inference is that low-rate OBD cannot reconstruct missing combustion waveforms or confirm a pre-ignition event. Offer correlated indicators and an external-test path, not a fictional pre-ignition gauge. [Bosch](https://www.bosch-mobility.com/en/solutions/sensors/knock-sensor/), [SAE abstract](https://saemobilus.sae.org/papers/cycle-resolved-combustion-pre-ignition-diagnostic-employing-ion-current-a-pfi-boosted-si-engine-2015-01-0881)

Pico's hybrid discussion also shows why an ordinary starter-battery relative-compression method cannot simply be transferred to an MG1-started hybrid. Even HV battery/current waveforms can fail to expose useful compression events. Add instrument-result import first; choose a model-specific qualified procedure before offering a guided test. [Pico hybrid testing discussion](https://www.picoauto.com/support/topic21803.html)

## Hybrid battery investigation

Retain 17 monitored blocks, TB1–TB4 and intake as the stock target. Block resolution is not individual-module resolution. The analysis should answer separate questions:

- **Charge state:** what SOC does the ECU report, with what timing and behavior?
- **Available performance:** do coherent block deviations recur under comparable charge/discharge conditions?
- **Thermal behavior:** how do the temperature channels, intake and available fan information change with load and ambient/cabin context?
- **Capacity evidence:** what has actually been measured independently, versus inferred over a partial SOC window?
- **Trend:** does the same identified pack behave differently across comparable trips and repairs?

Start with block residual `block voltage − median of the qualified sweep`; plot block × time, overlay current/SOC, and retain raw voltage. Evaluate recurrence and magnitude separately for charging and discharging. Normal minimum/maximum rank is not a failed-block classification. Require enough independent eligible windows before issuing a comparative finding.

Load-response analysis can estimate a local effective resistance slope only when current excitation, timing, temperature and SOC are adequate. Show slope, fit residuals, uncertainty and excluded windows. Keep it separate from ECU-reported resistance and from true electrochemical resistance; polarization and hysteresis affect the relationship. A tiny current change must cause abstention, not an enormous resistance value.

For positive-discharge convention, integrate qualified power `V × I` separately into discharge and charge throughput. Do not call recovered battery energy “braking efficiency” without the mechanical-energy inputs and losses required by that definition. Energy throughput, ECU SOC, effective resistance and independently measured capacity are four different quantities.

INL's same-generation report distinguishes static capacity, pulse capability and in-vehicle behavior. Use it to design reference comparisons and uncertainty reporting. Its beginning-of-test laboratory comparison uses an Altima battery as a surrogate where Camry data were unavailable; retain that provenance limitation. Do not copy the study's voltages, capacity loss or operating limits into a production rule for a different pack. Full capacity/SOH research needs an independent reference method; a single partial drive cannot establish remaining life. [INL report](https://www.osti.gov/biblio/974751)

## Auxiliary battery, brakes and other systems

The 12 V battery view should distinguish resting, loaded and READY/DC-DC conditions and record the voltage source. Adapter voltage may include wiring offset; READY voltage alone does not measure auxiliary battery capacity or cranking health. Add external battery-test results and compare voltage recovery under known conditions. OBD polling can alter parked electrical behavior, so parasitic-draw analysis needs separate instrumentation and a controlled sleep study.

For brakes, collect validated wheel-speed, pedal, regeneration and fault information where available. Compare wheel-speed residuals only under suitable straight/stable conditions; tire size, steering and slip affect them. Brake actuator health, hydraulic integrity and stopping performance cannot be certified from “no DTC.” Use Toyota's historical ZE1 information to prioritize a guided case, with exact procedure and vehicle applicability checked independently. [Toyota communication](https://static.nhtsa.gov/odi/tsbs/2014/MC-10132793-9999.pdf)

Add HVAC/inverter thermal trends, TPMS histories and network responder changes incrementally. A topology picture needs documented wiring; a scan can establish responding addresses and fault scope, not the physical placement of every ECU. Missing response, unsupported signal, no stored fault and not scanned remain separate states.

## Longitudinal methods

Use a per-vehicle configuration epoch: battery replacement, sensor replacement, firmware/calibration change or relevant repair can start a new baseline. A baseline is an observed reference, not automatically a healthy reference. Store who accepted it and why.

Compare matched windows by thermal state, load/current, SOC, fuel-system state and known environment. Show overlap/coverage and abstain when there is no common support. Prefer robust medians, quantiles and effect sizes before complex models. Confidence intervals must respect time dependence; resample independent trips/events rather than treating each high-rate sample as independent evidence.

Later candidates include EWMA/CUSUM-style monitoring, offline change points and anomaly detection. Evaluate them on chronological, vehicle-separated data with repair outcomes held out. Prevent leakage between windows from the same event. Seasonal changes, tires, fuel, route and replaced parts can cause drift. Anomaly score is not probability of a failed component, and online learning must not gradually normalize a worsening fault into “healthy.”

## Visualization specification

Use a drive timeline with context bands and event markers; a block/time residual heatmap; aligned current/SOC/thermal panels; engine load maps with explicit missing cells; and a history plot with baseline range, repairs and configuration changes. The owner view summarizes findings in plain language; the mechanic opens the same finding's inputs, limits and competing explanations.

Keep OEM limit, observed baseline, user alert and provisional research output visually distinct. Use gray gaps and unknown states. Every finding opens the supporting time window and raw/source references. Do not draw a physical battery heat map assigning TB sensors to modules without a verified placement diagram.
