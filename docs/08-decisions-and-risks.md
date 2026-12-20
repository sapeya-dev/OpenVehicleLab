# Decisions and research risks

## Decisions

| ID | Decision | Status and reason |
| --- | --- | --- |
| D01 | Health and diagnostics are the purpose | Confirmed by owner; no performance tuning |
| D02 | US-market 2010 Camry Hybrid first | Confirmed by owner |
| D03 | Local laptop/small-computer backend, tablet UI later | Confirmed platform direction |
| D04 | One backend owns acquisition | Proposed; prevents independent tab/app pollers |
| D05 | React/TypeScript plus Python/FastAPI/SQLite | Proposed; good fit for local rich UI and diagnostic tooling |
| D06 | ELM TCP first; versioned transport abstraction | Proposed; documented common path without coupling to beta APIs |
| D07 | Simulation/replay before hardware | Required by current hardware availability |
| D08 | Capability and evidence driven vehicle profiles | Proposed; future vehicles should change data definitions, not chart code |
| D09 | 17 battery blocks; four battery temperature targets plus intake | Documented stock target; exact-car decoding still pending |
| D10 | No opaque overall health or battery-life percentage | Proposed; use explained findings and evidence |
| D11 | Read-only diagnostics first; selected service operations later | Proposed release sequence, consistent with owner's later controls goal |
| D12 | Original simulator; third-party data/code selectively reused | Proposed; avoid making restrictive or uncertain licenses core dependencies |
| D13 | ELM framing with headers on; host reassembles ISO-TP once and stores raw adapter text | Implemented offline (B05); confirm WiCAN behaves this way during H1 |
| D14 | Live acquisition only with a live-enabled or qualification profile; simulation profiles are simulation-only | Implemented (B06 coordinator); no such vehicle profile exists yet |
| D15 | Local API bound to loopback with a per-process token and Host/Origin checks; no raw request route | Implemented (B09); LAN/tablet mode waits for B29 |
| D16 | Findings carry a proposed state and a separate assessment; the assessment stays unknown for illustrative rules or non-cross-validated inputs | Implemented (B14); enforced by the Finding model |
| D17 | Vehicle silence with the link up is a power state (epoch closed, 5 s probe), not a disconnect; identity mismatch limits an ECU to generic services | Implemented offline; confirm thresholds during H4 |
| D18 | Exports are redacted by default and redaction fails closed; unredacted VIN export is CLI-only | Implemented (B16) |
| D19 | The built dashboard is package data served from the API origin with the token in a meta tag and a strict CSP | Implemented (B17) |
| D20 | G1 and G2 passed with notes after an independent review; its eight defects were fixed with regression tests ([gate reviews](16-gate-reviews.md)) | Recorded 2026-11-29; owner to read. Adapter sync behaviour gets re-checked on WiCAN firmware in B18/B19 |
| D21 | Owners and independent mechanics have equal design priority | Confirmed by owner; shared evidence with audience-appropriate detail |
| D23 | Agent-based validation replaces the G3 owner walkthrough for now: a weighted rubric with automated browser checks and naive-reader agents ([UX rubric](24-ux-rubric.md)); a human walkthrough stays optional | Owner decision 2026-11-29. Agents are not people: repeat a human check before the first vehicle release (G6) |
| D22 | Expand from live dashboard to whole-drive evidence, history, cases and repair verification | Owner-requested research direction; AR01–AR04 and an initial saved-case workflow now implemented offline ([scope](25-drive-review-and-cases.md)); broader AR work remains planned |
| D23 | Include legitimate key-service and customization feasibility research | Supersedes the prior blanket research exclusion; no native compatibility or execution approval implied |
| D24 | Start agent assistance with typed read-only evidence tools and deterministic calculations | Proposed; no vehicle execution or self-promotion of evidence |
| D25 | Keep trip throughput, reported SOC, power capability and independently measured capacity distinct | Research design; M03 demonstrates proxy sensitivity, not automotive validation |

The project owner approved public distribution of ToyotaScan under the [MIT License](../LICENSE). See the [licensing and data review](15-licensing-and-data.md) for dependency notices and vehicle-data handling.

## Open choices

| Question | Working assumption | When needed |
| --- | --- | --- |
| Host OS and CPU | Develop on current Linux workspace; preserve network-based portability | Before packaging and driver qualification |
| Battery replacement/conversion history | Stock NiMH topology is a planning target, not an inspected fact | Before live enhanced profile activation |
| Available time/budget | One experienced developer; estimates in engineering weeks | Before calendar commitments |
| Reference diagnostic access | Arrange technician/legitimate Techstream session; allow external lead time | Before P4 experiments and G4a/G4b |
| Tablet deployment | Tablet connects to retained backend | Before tablet-only architecture is considered |
| Long-term service actions | DTC clear, documented tests and convenience settings are candidates; key/OEM operations may remain external handoffs | Research now; exact-operation qualification before implementation |

These choices do not block the offline contracts, original simulator or design review.

## Risk register

| ID | Risk | Impact | Mitigation and trigger |
| --- | --- | --- | --- |
| R01 | Enhanced Toyota query definitions incomplete | Battery scope or schedule slips | Early P4 full-response feasibility gate; arrange reference access |
| R02 | Sibling model definitions look plausible but decode incorrectly | False health information | Disabled candidates; exact-calibration captures; independent comparisons |
| R03 | Stable/beta firmware API mismatch | Connection or data failures | Separate adapters; pinned firmware record; no automatic upgrades |
| R04 | ELM throughput or multiline limitations | Incoherent battery charts | Batch queries, measured scheduling, qualified USB/raw CAN fallback |
| R05 | Polling competes with AutoPID or another tester | Corruption, delays or induced faults | Single owner; explicit acquisition mode; stop on unexpected contention |
| R06 | Incomplete/stale values appear healthy | Misleading diagnosis | Separate quality and health models; complete-sweep gate |
| R07 | Universal chart thresholds misclassify normal behavior | Excess alerts or missed context | Source-backed rules, operating conditions, persistence and hysteresis |
| R08 | Adapter sleep keeps ECUs awake or drains 12 V battery | Reliability problems | Power-state tests; stop polling when session ends; qualify installed settings |
| R09 | Vehicle writes bypass UI restrictions | Unintended state changes | Backend exact-request policy; isolate direct adapter services |
| R10 | Proprietary or incompatible data reuse | Release rework | Source/license manifest; reference-only material stays out of runtime distribution |
| R11 | Tablet loses adapter network or suspends browser | Missing display/recording | Backend recording independent of browser; reconnect and age indicators |
| R12 | Battery conversion or ECU change invalidates profile | Incorrect topology/values | Identity and calibration checks; invalidate profile after relevant changes |
| R13 | Reports imply a diagnosis beyond evidence | Unnecessary repair decisions | Explain indicators, uncertainty and unscanned systems; preserve DTC meaning |
| R14 | Raw sessions leak identity/location | Privacy exposure | Local retention and tested redaction of raw and normalized records |
| R15 | “Best public tool” scope grows without a release | Endless development | Task-based benchmarks; explicit G6 release scope; later system gates |
| R16 | Timing skew, adaptive polling and condition mix create false trends | Misleading battery/engine conclusions | Time-aware features, snapshot evidence, matched windows and M01–M05 controls |
| R17 | Assistant invents evidence or a causal diagnosis | Unjustified repair or test recommendations | Typed scoped tools, deterministic numbers, counterevidence and held-out evaluation |
| R18 | Baselines or customer records cross vehicle/configuration boundaries | False comparisons and privacy exposure | Configuration epochs, explicit identity association and case-isolation checks |
| R19 | Service transport is mistaken for exact procedure support | Failed or unsupported settings/key workflows | Tool/procedure/credential matrix; retain external handoff when unresolved |
| R20 | Imported clocks or change-only logs imply false continuity | Wrong event alignment or freshness | Boot/clock journals, explicit heartbeat semantics and import uncertainty |
| R21 | Device marketing and firmware behavior differ | Unreliable unattended capture | Resolve WiCAN motion-wake documentation discrepancy and measure installed sleep/drain behavior in EX11 |

## Project change policy

Update requirements, capabilities, sources and gates together when new evidence changes scope. A new service action needs an explicit operation design; a new vehicle needs an independent profile qualification. Keep failed hypotheses in the research ledger with their reason so later development does not repeat them.

No purchase, account subscription, external message, repository publication or deployment is part of this planning delivery.
