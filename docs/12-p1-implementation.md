# P1 implementation notes (B01–B04)

This records what the first backend slice does, the choices made while building it, and what is still missing. Everything runs offline. Nothing in this slice can talk to an adapter or a vehicle.

> **Update:** B05–B09 replaced the minimal runner with the `AcquisitionSession` coordinator and the central scheduler, and keyed simulator faults by request bytes. See the [acquisition foundation notes](13-acquisition-foundation.md). Gaps listed below that those items closed are marked there.

## Vertical slice

`SimulationSession` runs a deterministic loop on a virtual clock:

```text
profile query -> RequestPolicy.approve -> SimulatedTransport.execute -> Exchange
             -> Normalizer -> Measurement / BatterySweep -> FreshnessTracker -> SessionWriter
```

The tests drive a synthetic coolant trace (cold start: about 2 °C rising past 50 °C) and a 17-block battery sweep with TB1–TB4, intake temperature, signed current and SOC through this same path. Each run is also written to a session file and decoded again from that file.

## B01: Contracts (`src/toyotascan/contracts/`)

- **Separate axes.** `Quality` (valid/stale/missing/invalid/incomplete), `Evidence` (candidate → cross_validated, plus an off-ladder `synthetic`) and `HealthAssessment` are independent fields. Validators enforce the rules:
  - Simulator output must be `kind=synthetic` and `evidence=synthetic`. A replayed simulation keeps both, because `Provenance.origin_mode` records the mode that originally acquired the data.
  - A non-valid value carries no number and must state a reason.
  - Candidate, observed and synthetic evidence cannot carry a health assessment.
  - An incomplete battery sweep cannot be valid and cannot carry a pack assessment.
- **Vehicle profiles.** A profile holds identity, topology, ECU routes, exact queries and typed decoders (`scalar`, `block_array`: bounded offsets, byte order, signedness, affine scale, sentinels, plausibility range). It has no expression field, and unknown keys are rejected.
  - Simulation profiles can never be runtime-eligible or live.
  - Synthetic evidence is rejected in vehicle profiles.
  - A runtime-eligible profile needs `cross_validated` evidence for every signal.
  - The profile hash is SHA-256 of canonical JSON.
- **Rejection of the planning draft.** `docs/planning/vehicle-profile-draft.json` deliberately fails validation; there is a test for this.

## B02: Request policy (`src/toyotascan/policy/`)

- **What gets approved.** A request is approved only if it is an exact (query, ECU, payload) entry from the profile **and** a bounded read service (01, 02, 03, 07, 09, 0A, 19 report sub-functions, 1A, 21, 22). The allowlist lives in code.
  - Clear DTCs, writes, routines, IO control, security access, resets and session control are refused, with a named reason.
  - A profile that lists any of these fails to load, before any transport exists.
- **Adapter commands.** Initializers are checked against an ELM-style allowlist. Persistent parameters (`ATPP`), baud changes, monitor mode, command separators and control characters are refused.
- **Sealed approvals.** Transports accept only `ApprovedRequest`/`ApprovedAdapterCommand` objects minted by the policy, and tests assert zero sends after a denial. In Python this sealing is a guard against accidents, not a security boundary against hostile code in the same process.

## B03: Simulator (`src/toyotascan/simulator/`)

The vehicle model is original: an invented stop-go loop, engine on/off logic, a first-order coolant model, and pack current, SOC, block voltage (open-circuit voltage minus I·R) and thermal behaviour. The battery identifiers `22 FD01–FD03` and their byte layouts are **invented**. They are not Toyota addresses and must not be sent to a car. Generic mode 01 PIDs 05, 0C and 0D use the public SAE J1979 scaling.

| Scenario | Exercises |
| --- | --- |
| `normal`, `hot` | All signals valid; complete sweeps |
| `cold_start` | Coolant warm-up from near ambient (180 s) |
| `block_deviation` | Block 9 sags under load (data for future analysis and UI work) |
| `missing_block_15` | Sentinel at position 15 → every sweep `incomplete`, block 15 `missing` |
| `wrong_topology_14` | 14-block response → sweep `invalid` (`topology_mismatch`); no block values emitted |
| `stale_thermal` | Thermal query returns NO DATA from 20 s → TB1–TB4 and intake go stale; other signals unaffected |
| `disconnect` | Link down 20–26 s → epoch closes, all signals stale, reconnect backoff, epoch 2, signals recover |
| `truncated_reply` | Every 5th sweep cut short → no valid block values from that frame |

Runs are byte-for-byte reproducible for a given seed.

## B04: Session format (`src/toyotascan/recording/`)

- **File layout.** A session is a JSON Lines file, optionally gzip-compressed with a fixed mtime so identical runs produce identical bytes. It contains a header, then exchanges, measurements, sweeps and events, then a footer with the record count and SHA-256 over all preceding lines.
- **Header.** The header records the profile ID, version and hash, the decoder version, adapter, simulator scenario and seed, a vehicle pseudonym, and privacy flags. `contains_vin` must match whether a VIN is present, and a redacted session cannot hold a VIN.
- **Integrity reporting.** The reader reports `verified`, `unterminated` (no footer, e.g. a crash), `hash_mismatch` or `corrupt` (unreadable lines are skipped and counted). It recovers whatever it can from torn writes and truncated gzip streams.
- **No overwrites.** Writers refuse to overwrite an existing file.
- **Re-decoding.** `renormalize()` re-decodes the recorded exchanges with the same profile and reproduces the recorded measurements exactly. It refuses a profile whose hash differs from the header and has no transport. This is the core B08 replay will build on.

## Known gaps and deferred items

- **Scheduling:** the runner is a minimal earliest-due scheduler. Subscription merging, priorities, occupancy budgets and bounded retries belong to B06.
- **ELM framing:** the exchange stores assembled payloads only. The ELM parser (B05) will add raw adapter text and define the normalization point.
- **Redaction:** VIN privacy fields and the validator exist, but there is no redaction/export tool yet (B16), and no scenario includes mode 09 identity reads.
- **Battery fault scenarios:** swapped block order, reversed current sign and sensor discontinuity are listed in `docs/05-battery-monitoring.md` but are not simulated yet. Detecting them needs B14 plausibility/rule work.
- **Disk full / kill tests:** process termination is covered with a crash test (abandoned writer plus a torn final line). Disk-full handling is not yet tested.
- **Not started:** the API (B09) and the UI.

## Commands

```bash
.venv/bin/pytest
.venv/bin/toyotascan scenarios
.venv/bin/toyotascan simulate --scenario <name> [--duration S] [--seed N] [--out FILE]
.venv/bin/toyotascan inspect FILE        # exit 0 only when integrity is verified
.venv/bin/toyotascan export-schemas schemas
```
