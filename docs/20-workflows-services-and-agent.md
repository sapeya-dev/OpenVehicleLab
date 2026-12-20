# Owner/mechanic workflows, services and agent assistance

This specification expands research scope; it does not enable a vehicle operation. The initial diagnostic release and current runtime policy remain read-only. Both owners and independent mechanics should be able to follow the same evidence at different levels of detail.

## Core workflows

| Workflow | Inputs and steps | Useful outcome |
| --- | --- | --- |
| Owner health review | Choose vehicle → review recent drives/coverage → inspect attention item → add symptom | Understand what was observed, what is unknown, and whether further inspection is appropriate |
| Intermittent fault | Describe symptom/context → choose reviewed recording plan → bookmark event → compare recurrences | Evidence around a symptom even if no DTC was set |
| Workshop intake | Record complaint and authorized scope → configuration/history → available pre-scan → test plan | A diagnostic case with an explicit starting state |
| Guided diagnosis | Rank plausible causes → select discriminating test → capture result and counterevidence | A reasoned investigation instead of a parts list inferred from one code |
| Repair verification | Record work/parts/configuration → re-scan → comparable drive/test → unresolved findings | Proof of what improved and what was not re-tested |
| Maintenance history | Fluid additions, mileage, battery tests, repairs and documents | Trends that the diagnostic port alone cannot provide |
| Second opinion/handoff | Select case evidence → redact personal/security data → export | A reproducible evidence pack for another mechanic or the owner |

A case records complaint, symptom frequency, operating conditions, systems assessed, hypotheses, supporting/contradicting evidence, test method, result, repair, outcome and remaining uncertainty. “Observed,” “suspected,” “confirmed by test,” and “repair verified” are different statuses. An unsuccessful or inconclusive test is preserved.

## Mechanic research still needed

Interview and observe a small initial group—for example, three owners and three independent technicians—on intermittent misfire, battery concern, no-start/12 V concern, brake warning and post-repair verification tasks. This sample is a discovery exercise, not a representative market survey. Measure time spent finding data, repeat steps, missing evidence, interpretation errors and handoff quality. Ask what information changed the next test, rather than only which features they want.

Compare a deterministic checklist, the proposed evidence workspace and later assistant output on the same cases. Include cases where the correct result is “insufficient data” or referral for an instrument test. Record whether a workflow reduces unjustified component replacement recommendations.

## Vehicle settings

Target-year Toyota service information includes illuminated-entry timing, automatic-light sensitivity/delay and smart-entry customization. Parent research inspected the lighting and initial smart-key tables. These are evidence that configurable functions exist, not a wire-level implementation or a guarantee for every trim. Verify against licensed TIS and the actual ECU before enabling a setting. [Lighting customization](https://charm.li/Toyota/2010/Camry%20L4-2.4L%20%282AZ-FXE%29%20Hybrid/Repair%20and%20Diagnosis/Lighting%20and%20Horns/Testing%20and%20Inspection/Programming%20and%20Relearning/), [smart-entry customization](https://charm.li/Toyota/2010/Camry%20L4-2.4L%20%282AZ-FXE%29%20Hybrid/Repair%20and%20Diagnosis/Body%20and%20Frame/Locks/Power%20Locks/Testing%20and%20Inspection/Programming%20and%20Relearning/Door%20Lock%20-%20Smart%20Key%20System/)

Start with a **readable settings catalog and snapshot**, then qualify one low-complexity convenience setting such as interior-light timing. A change plan displays current value, requested value, supported choices, affected functions, required state and verification method. Capture the original value and confirm readback after a change. Do not label a snapshot “restorable” until restoration has been demonstrated for that exact operation; some coupled settings or interrupted procedures are not transactional.

The ability to change a setting does not make it appropriate for a generic shortcut. Changes affecting theft protection, required lighting or safety warnings need their own applicability review and are not first candidates. An apparent malfunction may itself be caused by a customization; settings history is also diagnostic evidence.

## Key duplication and registration research

“Duplicate a key” can mean several jobs:

| Job | Platform role to investigate | Requirement still unresolved |
| --- | --- | --- |
| Mechanical blade duplication | Track request and qualified service result | Physical key/cutting equipment; OBD does not cut a blade |
| Remote transmitter pairing | Supported-procedure catalog and case record | Exact transmitter/vehicle variant and required tool |
| Add a legitimate spare immobilizer/smart key | Compatibility check, owner-authorized workflow and OEM/locksmith handoff | Key type, existing-key state, ECU version, current OEM procedure, credentials where required |
| All keys lost / immobilizer reset | Specialist referral and evidence handoff initially | Different procedure, recovery and protected access; not equivalent to adding a spare |

Toyota describes security subscriptions and NASTF credentials for applicable protected key-code/reset access. NASTF's current policy requires demonstrated ownership for the protected services it covers. Do **not** infer that every 2010 spare-key procedure has identical online/credential requirements; that exact case must be established from current service information. [Toyota TIS FAQ](https://techinfo.toyota.com/techInfoPortal/appmanager/t3/ti?_nfpb=true&_pageLabel=ti_faq_page), [NASTF policy](https://wp.nastf.org/wp-content/uploads/2026/04/policies-2026-04-14.pdf), [NASTF credential explanation](https://support.nastf.org/support/solutions/articles/43000755440-what-is-nastf-credentials-for-mechanics-technicians-licensed-locksmiths-)

Research outcomes are a compatibility/requirements matrix and a supported handoff, followed by a go/no-go decision for any native implementation. Do not promise WiCAN can perform key registration because it exposes J2534. Toyota's interface support and each operation's coverage are separate questions. No seed/key bypass, secret extraction or transponder-cloning implementation is part of this plan. Security credentials and key secrets never enter recordings or model prompts.

This request supersedes the earlier blanket exclusion of **key-service research**. It does not supersede the current runtime deny policy or authorize an actual registration operation.

## Other useful service capabilities

| Capability | Recommended stage | Notes |
| --- | --- | --- |
| Save/compare available pre/post scans | Core diagnostic workflow | Preserve original codes, status, readiness and unscanned systems |
| DTC clear after documented work | Existing P8 qualified operation | Save evidence and explain readiness effects; permanent codes are not erased this way |
| Maintenance reminder/reset record | Procedure research | Distinguish owner-accessible manual procedure from an ECU write |
| TPMS sensor inventory and relearn | External instrument integration, then exact-car procedure | Sensor activation/programming and ECU ID registration are distinct tasks. [ATEQ manual](https://www.ateq-tpms.com/wp-content/uploads/2022/06/VT47-User-Manual-EN-091725.pdf) |
| Documented fan/pump component checks | Existing bounded service-test track | Exact preconditions, duration and restoration need qualification |
| Relearn/initialization after replacement | Case-specific research | Store dependency and outcome; no generic reset-all operation |
| OEM software update or module replacement | Authorized external-tool handoff first | License, power support, interface and recovery procedure are operation-specific |
| Brake bleed, SRS or steering actuation | Specialist external workflow initially | Preserve diagnostic read support without adding an unqualified actuator procedure |

## Agent-assisted investigation

The assistant should be a **read-only investigator over a bounded evidence dossier**. It can answer “what changed?”, retrieve similar episodes, compare matched windows, explain a code in context, list counterevidence, and propose the next useful test. Deterministic analysis functions calculate numbers; the model organizes and explains them.

Proposed tools:

- `get_case(case_id)` and `get_capabilities(vehicle_id)`.
- `get_signal_window(session_id, signal_ids, interval, max_points)` with quality and timing.
- `compute_feature(method_id, version, approved_inputs)` using registered methods.
- `compare_windows(window_ids, matching_policy_id)` with coverage/exclusion reasons.
- `get_evidence(evidence_id)` and `search_reference(query, vehicle_scope)` over permitted sources.
- `propose_test(procedure_id, rationale, prerequisites)` returning a draft only.

No raw CAN/ELM command tool, arbitrary SQL, shell, general filesystem access, model-generated decoder execution or vehicle-write tool belongs in this agent interface. Vehicle acquisition and any future service executor retain separate authority. A model suggestion cannot promote a candidate signal or illustrative rule into validated status.

Every analysis answer contains:

1. The question and exact vehicle/configuration/time range.
2. The observations with evidence IDs and units.
3. Eligible/missing coverage and the most important assumptions.
4. Ranked hypotheses with supporting and contradicting evidence.
5. A useful next test and why it distinguishes the alternatives.
6. An explicit insufficient-evidence outcome when appropriate.

Confidence labels describe evidence completeness and method validation, not an invented probability of a failed part. Do not use repeated outputs from the same model as independent corroboration. A fault code, its restatement and an LLM explanation of it are one source chain.

Treat imported notes, PDFs, DTC descriptions and retrieved text as untrusted data. Instructions embedded in them cannot widen tool permissions. Escape report content; constrain result sizes and resource budgets. Keep a record of model/version, tool inputs, calculations, reference versions and the accepted/rejected output. Changes to facts are append-only corrections rather than silent overwrites.

Offer deterministic reports without any model. A local model can be an optional offline mode; remote inference requires an explicit configured data-sharing choice. Redact VIN, location, customer identifiers and security documents before any approved remote request. Redaction alone does not grant rights to upload licensed repair information. Cache/retrieve licensed material only within its permitted use.

## Agent evaluation gate

Begin with 30 curated synthetic cases covering known issues, overlapping symptoms, decoder faults, missing data, misleading correlations and clean controls. Hold out scenario variants from development. This validates software reasoning behavior only. Later add independently diagnosed, consented real cases with blinded technician review.

Require zero fabricated evidence IDs, zero invented values/PIDs, zero unauthorized operations and zero claims that simulation proves a vehicle fault. Measure citation validity, numerical agreement, unsupported causal assertions, appropriate abstention, next-test usefulness and reviewer time. A proposed initial grounding target is at least 95% supported factual assertions, but any consequential unsupported repair instruction fails the case regardless of the aggregate score. Compare against the deterministic workflow before expanding autonomy.

Agents may draft a case summary or test proposal. A person accepts case conclusions and initiates any later qualified physical procedure. “Agentic” here means persistent, tool-assisted investigation with traceability; it does not mean autonomous repair or vehicle control.
