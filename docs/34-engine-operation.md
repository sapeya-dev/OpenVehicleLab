# Recorded engine operation and warm-up

## Try it without a vehicle

1. In **Drive review**, choose a completed synthetic drive such as `sim-full_trip-1-elm`. Select **Analyze drive**.
2. Choose one connection epoch. Clear both window bounds to review the epoch, or enter two times in seconds inside it. Select **Analyze engine**.
3. Compare **Stopped in READY** with **READY off** and **Unknown**. A stationary engine can be expected in a simulated hybrid that is still READY. Blank parts of the traces are missing evidence. The duration bar shows totals, not time order.
4. Switch epochs to inspect the recording after reconnect. Review the source hash under **Engine method and source**. To revisit a saved interval, open the investigation in **Workspace**, select a recorded drive span and choose **Analyze engine** there.

The analysis reads a completed synthetic file. It cannot connect to a vehicle or verify USB operation. A powered adapter is unnecessary for this workflow.

## Contract for the offline AR08 slice

Use only a finished, verified synthetic recording. GET /api/v1/sessions/{session_id}/engine-investigation requires the exact raw SHA-256 (expected_sha256), connection_epoch, start_ns and end_ns. Both bounds are monotonic, in one connection epoch, with the end excluded. Validate identity, configuration, units and provenance. A changed file requires a fresh selection. Never write an analysis into a case or saved revision.

Use the AR03 held-value method and AR04 illustrative 100 rpm threshold. Clip at the next observation, including invalid samples, freshness deadline, epoch boundary and selected bounds. Explicit READY plus fresh RPM qualifies rotating or stopped time. An explicit false READY is separate. All other time is unknown. The four durations partition the full selected window. Unknown time includes missing READY, even with fresh RPM. A reconnect always starts a new selection.

Show the observed coolant trajectory with gaps, time-weighted mean RPM while rotating in READY, and coolant coverage and mean during those same rotating intervals. Compare coolant samples only within a single continuous interval of fresh coolant and rotating READY. Describe the longest such interval with at least two distinct coolant observations inside it. Prefer the earlier interval on ties. Use first and last actual observations, never invented endpoint values. No extrapolation or assumption of a cold start. Current recordings omit calculated load. Load, fueling, misfire counts and combustion remain unsupported. No diagnosis, rate threshold, service action or health claim.

Display at most 2,000 intervals per series with truncation disclosed. Compute summaries over all eligible time. The dashboard requests results on demand in Drive review and on an exact pinned Workspace drive span. Changing scope invalidates pending results. No raw data, acquisition policy or saved artifact format changes. See [the cross-vehicle software review](35-wican-projects.md).
