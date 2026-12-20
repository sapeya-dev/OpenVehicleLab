# AR13 unified diagnostic workspace

Accepted over synthetic evidence at `d6b33ff`, building on accepted AR12
(`e5d4428`, closure `3fd4b34`).
The workspace follows a saved question through its exact recorded evidence and
returns to that same investigation revision. It is read-only; editing remains
in Investigations. Existing tabs retain their relative order, including the
established Drive review/Drive history keyboard adjacency.

## Frozen navigation and projection contract

Add Workspace after Investigations and before Connection & settings. Entry from
each saved investigation revision carries investigation ID and revision ID;
Workspace can also select from the investigation index. Resolve latest only
when initially choosing an investigation without a revision. Pin the returned
revision immediately. Reload, evidence switching and return never select latest
implicitly. Owner/mechanic mode changes detail only, not facts or selection.

GET `/api/v1/investigations/{id}/revisions/{revision_id}/workspace/{evidence_id}`
returns WorkspaceEvidence from workspace_records.py. `evidence_id` is a local
content evidence ID or reserved `$origin`; unknown investigation/revision/link is
404. Reuse existing authentication and exact HistoryStore instance/lock.
The request accepts no paths, source hashes or caller-supplied snapshots. Resolve
the full investigation chain, selected revision, exact artifact and its captured
scope using InvestigationRuntime. Current status/details come from the selected
revision's current context; historical reasoning and snapshots stay unchanged.

If current status is missing/changed/unavailable/incompatible, return a normal
response with the saved artifact and context, but no newly resolved payload or
drive traces. Never fall back to another file, attachment, latest revision or
group. Superseded/retracted maintenance remains readable as historical reported
context with explicit status. Resolve verified payloads from exact byte hashes;
validate numerical provenance through AR12 resolve/_compatible. Recheck all
dependencies under the shared lock. No new disk records or migrations.

Payload fields are mutually exclusive and match artifact.kind: legacy_case,
battery_case, baseline, comparison or maintenance_entry (recording has none).
Each artifact span can yield WorkspaceDrive with that exact span. Trace up to
eight selected signals: engine RPM, coolant, vehicle speed, HV battery current,
SOC and temperature/intake channels when present. Use timeline held/restrict
half-open intervals from one exact raw/connection epoch, clipping to span bounds;
retain explicit gaps and units. Each trace caps display intervals at 2000 and
flags truncation; never interpret missing/truncated display as zero or health.
Report missing channels visibly. Battery/history numerical payloads retain their
existing coverage/abstention and limitations. No new statistical/health methods.

Workspace shows selected question, outcome and hypotheses, scope identity,
captured/current context, origin plus linked evidence, a clear active evidence
selection, exact window/epoch chart drill-down, and return to the pinned revision.
Owner view leads with observations/absence; mechanic view expands exact hashes,
methods, windows and source provenance. Unavailable catalogue/index must not hide
a directly selected saved investigation. In-flight responses must match the
entire navigation tuple and cannot repopulate another selection after navigation.
Refresh of current context must preserve the pinned revision and evidence ID.
Store only bounded validated navigation identities in sessionStorage, not payloads.

Saved Investigation entry, return, library selection and post-save navigation
load the saved index and exact revision without eagerly scanning the global
fresh-evidence catalogue. New/start-from-case, Edit and explicit catalogue refresh
request fresh choices. Index and catalogue requests have separate generations;
failed or pending fresh choices cannot replace the pinned reasoning or saved
draft. Server-side exact source validation and both write-head checks still apply.

## Development and acceptance

Tickets ts-ar13-00 through ts-ar13-04 cover frozen contracts, backend projection,
workspace UI, independent controls, and integration/QA. Root owns shared schemas,
generated types/assets, entry wiring and QA. Workers use fresh isolated claimed
worktrees with isolated dependencies/ports and cannot modify sibling trees.
Independent evidence and QA review precede complete clean locked acceptance.

Demonstrate all six evidence kinds; exact old revision after a later save;
maintenance corrections/retractions/transitions; missing/changed sources and
cross-vehicle/configuration isolation; raw windows/gaps/epochs; delayed responses;
return navigation; owner/mechanic parity; actual desktop/tablet flows. Browser
fixtures use existing validated raw/legacy inputs, create their own investigations
and references, and preserve source bytes. Retain failed runs and exact artifact
bindings. Use the complete existing gate; no baseline refresh or test weakening.
Fresh U1 comprehension and physical/vehicle qualification remain separate.
No health/capacity/remaining-life, compatibility, causal repair or execution claims.

## Accepted integration — 2026-12-04 UTC

Clean tested revision: `d6b33ff1f6713abae6b06912eeaf802caf7fd7cb`.
All **33 locked QA stages passed**: **1,184 pytest tests plus 9 subtests**,
**87 Vitest tests**, and **94 Playwright tests**, with zero failures, skips or
retries. Source and installed dependencies stayed unchanged; generated schemas,
TypeScript contracts and packaged assets matched their sources. The gate code
and its own controls remain identical to accepted AR12.

The [accepted manifest](../output/qa/2026-12-04T084920.218062Z-d6b33ff1f671-1726db62/manifest.json)
has SHA-256 `78d6bea9e64b7e4c98ad349d36a9a2efaa8f20bb7d44dd8a438e89fe68a14144`.
The integration owner rehashed all **1,627 published artifacts**, their complete
inventory and all 33 command logs; see the
[artifact verification](../output/qa/ar13-reviews/accepted-artifact-verification.json).
The [independent final audit](../../TOYOTO_SCAN-workspace-qa/output/qa/ar13-final-audit-d6b33ff/final-audit.json)
has SHA-256 `958de8e094f53bef71d1ffbc5e984618ac119904e8a1e15347ab8f534041cd16`.
It independently verified 396 source files, dependency inventories, five demo
archive/source/restored file maps, 22 browser seed bindings and generated outputs.
Both persisted workspace fixtures contain six real artifact kinds, exact old and
later investigation revisions, a separate second vehicle, and current maintenance
retractions. Desktop and tablet journeys refresh the same window, return to the
same historical revision, switch vehicles, and preserve selection across tab,
reload and Glance remounts.

Independent controls validate all six evidence kinds, exact payload identity,
cross-vehicle/configuration rejection, missing/changed/incompatible data
suppression, maintenance corrections/retractions, raw dependency loss, read races,
shared-lock publication, clipped half-open intervals, gaps, epochs, wrong-unit
termination, bounded display and read-only behavior. Transport review added
cross-field revision/link/status/payload/span bindings. UI review corrected a
sticky App handoff and persistence of a pending or failed direct selection. A
small tablet hero sizing correction followed screenshot inspection; no visual
baseline was refreshed.

The [first full run](../output/qa/2026-12-04T081735.205148Z-f71795e3e30a-12cef296/manifest.json)
is **failed and ineligible for acceptance**. After all 92 existing browser tests
passed, the new workspace journey exceeded its original 90-second limit. Retained
traces showed a global fresh-evidence catalogue taking about 23.5 seconds and
holding the shared lock while exact saved reads waited. Exact selected reads
themselves took roughly 0.5–0.8 seconds. Read-only Investigation navigation now
requests only its index and exact saved view; fresh choices load on New, Edit or
explicit refresh. Four request regressions and an independent 31-test review
validate that change. Timeouts, retries and browser assertions were unchanged.

The [large-store proof](../output/qa/ar13-reviews/performance-fix-binding.json)
retains the same real desktop/tablet flows on a private copy of the accumulated
failed store: 60.5 and 59.6 seconds, with all 159 raw recordings and 231 prior
immutable files unchanged. Only old workspace test investigation graphs were
removed from that private copy to avoid repeated fixture-name collisions; an
earlier copied-fixture collision failure is retained separately. The original
failed store, source traces and failed environment/focused logs remain preserved.

All six AR13 tickets are closed. Worker claims and registrations were explicitly
released; all branches/worktrees and contributor `ae530af` are preserved. This
acceptance entry and ticket closure are metadata after the tested source revision,
not another full run on the closure commit. Fresh U1 comprehension, physical
tablet ergonomics and WiCAN/vehicle qualification remain separate. No health,
capacity, remaining-life, compatibility, causal repair or execution claim follows.

Recommended next is bounded **AR08 engine operation and warm-up investigations**:
add coolant/RPM/load context and explicit hybrid engine-off/unknown intervals to
the evidence platform, with duration/coverage controls and abstention for missing
fueling or combustion semantics. Begin with contracts and synthetic negative
controls; physical diagnostic qualification remains a later gate.
