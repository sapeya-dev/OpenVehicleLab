# Acquisition foundation notes (B05–B09)

This records what the second backend slice implements, the decisions it makes and what is still missing. Everything still runs offline against the original simulator. No vehicle or WiCAN has been connected, and no profile exists that would allow it.

## End-to-end path

```text
API / CLI ──► AcquisitionSession (one per process)
                │  QueryScheduler.next ─► RequestPolicy.approve ─► Transport.execute
                │        ▲                                            │
                │        └──── complete(status, timing) ◄─────────────┤
                ▼                                                     ▼
        Normalizer ─► Measurement / BatterySweep / DtcReport / SupportedPidReport
                ─► FreshnessTracker ─► sinks: SessionWriter, LiveStore, WebSocket batches
```

The session needs one of three transports, all behind the same interface:

| Transport | Framing | Used by |
| --- | --- | --- |
| `SimulatedTransport` | Assembled payloads | Fast deterministic tests (`--framing direct`) |
| `ElmTransport` + `EmulatorStream` | ELM327 text, in memory, virtual clock | Framing tests (`--framing elm`) |
| `ElmTransport` + `TcpStream` | ELM327 text over TCP | Loopback test against `toyotascan emulator`; the future WiCAN path |

## B05: ELM stream parser and transport (`diagnostics/elm.py`)

- **Framing decision.** The adapter runs with headers on (`ATH1`) and spaces off. Each reply line then carries the responder's CAN id and the ISO-TP PCI byte, and the host reassembles single, first and consecutive frames once, per responder. The rest of the system sees assembled payloads plus the raw adapter text, which is stored in `Exchange.raw_adapter_text`. A headers-off parser exists as a fallback, but it cannot tell responders apart.
- **What the parser handles:**
  - prompt detection across arbitrary split reads and NUL bytes, plus echo removal;
  - `SEARCHING...` and other noise lines;
  - `NO DATA`, `STOPPED`, `BUFFER FULL`, `CAN ERROR` and `?`, each mapped to an explicit exchange status (`adapter_error` is new);
  - frames flagged `<DATA ERROR`;
  - padding bytes;
  - interleaved replies from several ECUs;
  - sequence gaps (reported as truncation, never as data);
  - `7F xx 78` responsePending followed by the final answer.
- **Addressing.** The policy derives `ATSH`/`ATCRA` commands from the profile's reviewed ECU routes and passes them along with each approval. The transport resends them only when the target changes. Only 11-bit routes are accepted so far.
- **Timeouts and re-synchronisation.** A missing prompt within the timeout yields `timeout`. Before the next command, the transport re-synchronises:
  - it sends one byte, which interrupts a command still running;
  - it then sends `ATI` (`policy.SYNC_COMMAND`, the only command a transport sends on its own);
  - it discards every prompt until the adapter's identity answer, matched against the identity learnt at connect.

  A bare CR is never used, because a real ELM327 repeats the last command on a bare CR. Bytes that arrive between commands are drained and also trigger a sync, so a late reply can never pair with a later request (gate review finding 2, [gate reviews](16-gate-reviews.md)).
- **Emulator (`simulator/elm_emulator.py`).** An original implementation of the public ELM327 conventions over the synthetic ECUs. It supports echo, linefeeds, spaces, headers on/off, multi-frame output and shuffled multi-ECU replies. The `elm_adversarial` scenario adds split chunks, periodic `STOPPED` and `BUFFER FULL`. Further fault switches model replies delivered after the host timeout (`elm_late_reply_every_nth`) and the bare-CR repeat. `toyotascan emulator` serves it on loopback TCP.
- **Equivalence checks.** Tests check that ELM framing yields the same quality, sweep and epoch results as the direct path. They also check that recorded adapter text re-parses to the recorded payloads (`recording/verify.py`, also run by `toyotascan inspect`).

## B06: Central scheduler (`diagnostics/scheduler.py`)

- **Subscriptions.** Views (`display`) and the recorder (`record`) subscribe to signals. Signals map to queries; a block-array query covers all 17 blocks. Each query runs once, at the highest requested rate capped by the profile. Unsubscribing a view never removes recorded channels.
- **Occupancy budget.** Rates are planned against Σ rate × measured transaction time (an EWMA), with a 0.6 ceiling. This is scheduler occupancy, not CAN bus load. Over budget, tiers are slowed in this order: lowest priority first, and display-only before recorded within a priority. The plan is re-run every 20 completions so throttled queries recover once measured times allow it. Live sessions start from a conservative 100 ms per transaction estimate; simulation starts from its known model (50 ms).
- **Ordering.** On-demand jobs (scans) go first. Then comes the highest-priority query that is already due, otherwise the one due soonest. After a stall the schedule keeps its cadence without burst catch-up.
- **Backoff.** `no_data`, `timeout`, `negative_response`, `truncated` and `adapter_error` back off exponentially, capped at 30 s, and reset on success. A query in backoff marks the scheduler `degraded`.
- **Statistics.** Planned and achieved rate, transaction p50/p95 and queue-delay p95 per query, plus planned and measured occupancy.
- **Coordinator (`session/coordinator.py`).** The `AcquisitionSession` coordinator replaces the P1 loop.
  - On disconnect it cancels pending jobs (never resumes them), marks every live signal stale and closes the epoch, then reconnects with backoff (1/2/4/8 s) into a new epoch.
  - A failed adapter initialization counts as a failed connection.
  - Simulation sessions refuse non-simulation profiles. Any other mode refuses a profile that is neither live-enabled nor a qualification profile.

## B07: Generic OBD codecs (`diagnostics/obd.py`)

- **Mode 01 table.** Covers PIDs 04, 05, 0B, 0C, 0D, 0F, 10, 11, 1F, 42 and 46, expressed as typed `ScalarDecoder`s using the public SAE J1979 scaling. A test asserts that every generic query in the simulation profile matches the table exactly.
- **Supported-PID discovery.** Ranges 00/20/40 are parsed into `SupportedPidReport` records, including the "next range supported" bit.
- **DTC reads (03/07/0A).** Each responder's answer becomes a `DtcReport` that keeps the ECU identity, declared count and decoded codes. A missing reply has quality `missing` and carries no codes; "no reply" is never shown as "no codes". A count mismatch is `invalid`.
- **Test values.** Tests use independently worked values (for example `41 0C 1A F8` → 1726 rpm, bitmap `BE1FA813`, `01 33` → P0133, `C1 23` → U0123).
- **Simulator support.** The simulator answers discovery and DTC reads from two ECUs. The `stored_dtcs` scenario holds generic SAE codes.

## B08: Replay (`recording/replay.py`)

- **What replay does.** `ReplaySession` re-normalizes recorded exchanges through the current decoders and re-emits recorded events (connection, epoch, freshness, scans) unchanged. It ignores derived records stored in the file. Order, epochs and gaps follow the recording.
- **Equivalence.** Replayed records equal the originals except for `source_mode=replay`; `origin_mode` stays `simulation`, and so does the synthetic kind.
- **Pacing.** Replay can be paced with any clock (`PacedVirtualClock` for API playback at 0.1–100×).
- **No transport.** Replay has no transport attribute. A test confirms that importing it loads no simulator, session, transport or ELM module, and it refuses a profile whose hash differs from the recording's.

## B09: Local API and live stream (`api/`)

- **Starting the server.** `toyotascan serve` binds to loopback only; any other host is refused until B29 adds authentication and TLS. It prints a per-process token.
- **Security checks.** Every `/api` request needs the token (header or bearer). WebSockets take it as `?token=`. `Host` and `Origin` are validated against local names, which blocks other web pages and DNS rebinding.
- **Endpoints.**
  - `GET status | signals | capabilities | sessions | sessions/{id}/samples` (min/max/last buckets; empty buckets stay explicit)
  - `POST sessions` (simulation or replay; one acquisition owner, `409` while another runs)
  - `POST sessions/{id}/stop`
  - `POST scans` (DTC or PID presets, or named on-demand profile queries; they still pass the request policy)
  - `GET scans/{job}`
  - `WS stream`
- **No raw request route.** There is no endpoint for sending raw adapter or vehicle requests, and capabilities report no write operations and no live vehicle acquisition.
- **Stream protocol.**
  - `hello`, then `batch` messages every 100 ms with increasing `seq`, plus `status` once a second.
  - Clients may `subscribe` to signals. This filters their batches and adds a display subscription to the scheduler; disconnecting removes it.
  - Each client has a bounded queue of 64 batches. A slow client loses its oldest batches and the next delivered batch carries `dropped_batches`, so nothing is fabricated.
- **Recording.** Acquisition runs in a worker thread that is the only writer of the session file. Stopping, finishing, errors and server shutdown all close the file with a verified footer.

## Contract changes

- **Profile:**
  - ECU routes carry 11-bit request/response ids, plus a profile-level `functional_request_id`.
  - Queries gain `schedule` (`periodic` | `on_demand`), `priority` and `codec`.
  - The simulation profile is now `0.2.0`, with addresses `7E0/7E8`, the invented `7E6/7EE` and functional `7DF`.
- **Exchange:**
  - New `transaction` field (shared by multi-ECU replies) and `raw_adapter_text`.
  - `truncated` may carry no payload.
  - New `adapter_error` status.
- **New records:** `DtcReport`, `SupportedPidReport`, and `StreamMeasurement` (the compact stream form). JSON Schemas are in `schemas/`.

## Known gaps

- **Frontend types:** the schemas are exported, but no frontend exists yet to generate types into. The API also has no export or report endpoint (B16).
- **Live sample history:** kept in memory, bounded at 7200 points per signal. SQLite indexing from the architecture is not built yet; finished sessions are read back from their files.
- **Emulator fidelity:** the emulator follows public ELM327 conventions, not WiCAN firmware 4.52 or 6.x specifically. Adapter quirks remain a hardware-qualification item (H1).
- **Routes and readiness:** 29-bit CAN routes, mode 01 PID 01 (MIL and readiness) and VIN or identity reads are not implemented. VIN reads need the redaction work in B16 first.
- **Battery fault scenarios:** swapped block order, reversed current sign and sensor discontinuity are still not simulated.
- **Live acquisition:** a live host-polling session cannot be started from the API or CLI by design. No qualification profile exists.
