# Recorded vehicle readings

Open **Vehicle readings** or use [the local dashboard](http://127.0.0.1:8765/#vehicle). Compare the two responder columns, switch between °C and °F, and expand **Parameter guide** to see which IDs were advertised versus sampled. **Verified recording** shows the source digest. Reopening the tab rechecks the file. Other tabs retain their own simulation and replay labels.

## Source and boundaries

The operator can pin one completed stationary WiCAN Pro qualification transcript in the local dashboard. Set TOYOTASCAN_VEHICLE_CAPTURE to the absolute raw.jsonl path outside the sessions directory and TOYOTASCAN_VEHICLE_SHA256 to its previously verified lowercase SHA-256. Leave both unset to disable the feature. Never commit this file or point the synthetic session store at it.

The authenticated capabilities response exposes only a boolean recorded_vehicle flag. GET /api/v1/vehicle-readings revalidates the pinned bytes for each request. No path or query input is accepted. An absent configuration returns 404. An unreadable or mismatched capture returns 409 without a file path or partial values. The response is a RecordedVehicleSnapshot. There is no acquisition endpoint.

Version 1 accepts the single-frame, headers-on qualification sequence with a support bitmap and one reading each for speed, RPM, coolant and intake air, in that order. Check the original request and response bytes, per-event digests, strictly increasing monotonic times, consistent wall times, prompt boundaries, protocol, exact replies and advertised support. Require exactly 7E8 and 7EA on each read and zero speed for both. This deliberately limits version 1 to the observed family of replies. Firmware, VIN and model identity cannot be established from the ELM banner. Derive all values from the recording. Show differences without averaging or assigning ECU names. Render time with its original UTC offset. Record support only for the first PID range. Voltage is an adapter reading. The capture does not measure hybrid READY or vehicle health.

Vehicle readings are independent of the synthetic stream, drive library, rules, cases, replay and backup. No automatic refresh, no polling, no writes. Use the source file and its independent digest for archival recovery.

## Diagnostic development priorities

Start with the 2010 Camry Hybrid. The first stationary capture covered only the Mode 01 support bitmap for IDs 01–20 hex and four values. Those are spot readings, so a trend chart would be misleading. Separate the time and source of each observation from any interpretation.

| Priority | Build next | What would make it useful in a shop |
|---|---|---|
| 1. Hybrid battery | Establish the installed pack and ECU configuration with a trusted Toyota reference. Verify block order, voltage scale, current direction, SOC, temperature channel locations, intake temperature and fan status. | Compare a block with the rest of the pack at similar current, charge direction, SOC and temperature. Show repeat occurrences and sample time skew. Suppress whole-pack spread on incomplete sweeps. Reserve capacity or remaining-life estimates for independently validated methods. |
| 2. Engine and combustion | Validate calculated load, fuel system state, short- and long-term fuel trims, mass airflow, throttle and ignition timing alongside RPM and temperatures. Add an independent READY signal. | Compare like operating conditions and exclude engine-off, open-loop or stale intervals where inappropriate. Preserve ECU-reported misfire counts, monitor definitions, reset conditions and freeze frames when available. |
| 3. Performance monitoring | Capture time series with one scheduler. Measure useful samples per second, response latency, missed requests, age and gaps as each channel is added. | Show synchronized traces and a linked cursor, event bookmarks, before/after windows, clear units and a print view. A slow channel must never appear freshly sampled simply because another value updated. |
| 4. WiCAN Pro and other vehicles | Compare the qualified Wi-Fi path with separately verified wired, SD log and passive CAN options on the installed firmware. Isolate adapter functions from vehicle definitions. | Keep protocol, responding IDs, calibration, units, supported queries, decoder versions and evidence scoped to the vehicle. Repeat the generic checks before enabling enhanced diagnostics on a second vehicle. |

### Engine signals already worth following up

The parked support bitmap from both responders included calculated load (04) and throttle position (11). The 7E8 response also included fuel system state (03), bank 1 trims (06 and 07), ignition timing advance (0E) and mass airflow (10). These are **candidates** for a subsequent reviewed recording. They were not sampled on this run. See the [Mode 01 parameter table](https://python-obd.readthedocs.io/en/latest/Command%20Tables/) for names.

Treat air and fuel preparation, knock, misfire and pre-ignition as different questions. Spark advance alone does not identify a knock event. A [Bosch knock sensor](https://www.bosch-mobility.com/en/solutions/sensors/knock-sensor/) senses vibrations. Researchers have used [cycle-resolved ion current](https://saemobilus.sae.org/papers/cycle-resolved-combustion-pre-ignition-diagnostic-employing-ion-current-a-pfi-boosted-si-engine-2015-01-0881) to study pre-ignition. Neither sensor stream appears in this capture. Use the dashboard to find intervals for investigation and reserve event identification for appropriate evidence.

### Battery qualification and repeatability

The Camry research target is 17 voltage blocks and four battery temperature channels. Confirm the installed hardware, sensor definitions and timing against a reference before adopting that layout. A block voltage is not an individual module measurement. A 12 V adapter reading says nothing about high-voltage pack capacity. See the [battery specification](05-battery-monitoring.md), [diagnostic methods](19-drive-and-diagnostic-methods.md) and [synthetic battery investigation guide](28-battery-investigation.md).

For the first comparison, retain the original timestamped readings, the reference tool record, unit conversions, sample skew and missing rows. Record a separate finding for each validated signal. A pack-level score requires a reference population and an independently tested accuracy bound. The existing synthetic battery view is useful for checking how those limits are displayed.
