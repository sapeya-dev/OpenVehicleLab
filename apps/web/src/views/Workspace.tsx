import { EnginePanel } from "./EngineInvestigation";
import { useEffect, useRef, useState } from "react";
import { useApp } from "../context";
import { Badge, Notice, Panel } from "../components/ui";
import { convertThreshold, display } from "../format";
import type { InvestigationIndex } from "../generated/investigation-index";
import type { AcceptedBaseline, ArtifactSnapshot, InvestigationRevision, InvestigationView, MaintenanceEntry, WorkspaceDrive, WorkspaceEvidence, WorkspaceTrace } from "../generated/workspace-evidence";
import { BatteryExplorer } from "./BatteryInvestigation";
import { HistoryPlots } from "./HistoryPlots";
import { number, percent, signed } from "./historyView";
import { occurrenceLabel, quantityLabel } from "./maintenanceView";
import { KINDS, readable } from "./investigationView";
import { atTime, canShowPayload, checkedProjection, intervalPaths, navKey, observedSeconds, pinLatest, readSelection, revisionFor, saveSelection, SIGNALS, SIGNAL_UNITS, spanKey, spanLabel, validSelection, WORKSPACE_API, WORKSPACE_STORAGE, workspacePath, type WorkspaceSelection } from "./workspaceView";
import "../workspace.css";

function useRequest() { const ref = useRef(0); useEffect(() => () => { ref.current++; }, []); return ref; }
const errorMessage = (e: unknown) => (e as Error).message;

export function Workspace({ initial, onReturn }: { initial?: WorkspaceSelection; onReturn: (id: string, rid: string) => void }) {
  const { api } = useApp();
  const request = useRequest(), libraryRequest = useRequest();
  const [selection, setSelection] = useState<WorkspaceSelection | null>(() => initial ? validSelection(initial) ? initial : null : readSelection());
  const [index, setIndex] = useState<InvestigationIndex | null>(null);
  const [indexError, setIndexError] = useState<string | null>(null);
  const [view, setView] = useState<InvestigationView | null>(null);
  const [projection, setProjection] = useState<WorkspaceEvidence | null>(null);
  const [error, setError] = useState<string | null>(initial && !validSelection(initial) ? "The requested workspace identities are invalid." : null);
  const [busy, setBusy] = useState(false);
  const [reload, setReload] = useState(0);
  const [mechanic, setMechanic] = useState(false);
  const pinned = useRef<{ key: string; revision: InvestigationRevision } | null>(null);
  const initialKey = initial && validSelection(initial) ? navKey(initial) : initial ? "invalid" : "";
  const seenInitial = useRef(initialKey);
  const key = selection ? navKey(selection) : "";
  const navigate = (next: WorkspaceSelection | null) => {
    request.current++; setProjection(null); setError(null); setBusy(!!next);
    if (!next || !selection || next.investigationId !== selection.investigationId || next.revisionId !== selection.revisionId) { setView(null); pinned.current = null; }
    setSelection(next);
    if (next) { saveSelection(next); setReload(n => n + 1); }
  };
  useEffect(() => {
    if (initialKey === seenInitial.current) return;
    seenInitial.current = initialKey;
    if (initial && validSelection(initial)) navigate(initial);
    else if (initial) { navigate(null); setError("The requested workspace identities are invalid."); }
  }, [initialKey]);
  const refreshLibrary = () => {
    const id = ++libraryRequest.current; setIndexError(null);
    api.get<InvestigationIndex>(WORKSPACE_API).then(value => { if (id === libraryRequest.current) setIndex(value); }).catch(e => { if (id === libraryRequest.current) setIndexError(errorMessage(e)); });
  };
  useEffect(refreshLibrary, [api]);
  useEffect(() => { if (selection) saveSelection(selection); }, [key]);
  useEffect(() => {
    if (!selection) return;
    const id = ++request.current, tuple = selection;
    setBusy(true); setError(null);
    const revisionKey = `${tuple.investigationId}/${tuple.revisionId}`;
    const expected = pinned.current?.key === revisionKey ? pinned.current.revision : undefined;
    api.get<WorkspaceEvidence>(workspacePath(tuple)).then(value => {
      if (id !== request.current) return;
      checkedProjection(value, tuple, expected);
      pinned.current = { key: revisionKey, revision: revisionFor(value.investigation, tuple) };
      setView(value.investigation); setProjection(value); saveSelection(tuple);
    }).catch(e => { if (id === request.current) { setProjection(null); setError(errorMessage(e)); } }).finally(() => { if (id === request.current) setBusy(false); });
  }, [api, key, reload]);
  const chooseInvestigation = async (id: string) => {
    navigate(null); try { sessionStorage.removeItem(WORKSPACE_STORAGE); } catch { /* Optional storage. */ }
    if (!id) { setBusy(false); return; }
    const generation = ++request.current; setBusy(true);
    try {
      const result = await api.get<InvestigationView>(`${WORKSPACE_API}/${encodeURIComponent(id)}`);
      if (generation !== request.current) return;
      navigate(pinLatest(result, id));
    } catch (e) { if (generation === request.current) { setError(errorMessage(e)); setBusy(false); } }
  };
  const revision = view && selection && (!initial || initialKey === seenInitial.current) ? revisionFor(view, selection) : null;
  const links = revision ? [{ id: "$origin", artifact: revision.origin }, ...(revision.content.evidence ?? []).map(e => ({ id: e.evidence_id, artifact: e.artifact }))] : [];
  return <div className="view evidence-workspace">
    <div className="workspace-hero"><div><span className="workspace-eyebrow">One question · exact saved evidence</span><h2>Diagnostic workspace</h2><p>Follow the recorded evidence without losing the question, configuration or revision you started from.</p></div><Badge tone="blue">Synthetic · read-only</Badge></div>
    <div className="workspace-principle"><strong>Evidence, interpretation and current context</strong><p>This workspace makes no health or causal repair assessment. Test plans remain records only. Editing stays in Investigations.</p></div>
    <Panel title="Choose an investigation" sub="Choosing from the library resolves latest once, then pins that exact revision."><div className="workspace-library-row"><label>Workspace investigation<select value={selection?.investigationId ?? ""} onChange={e => { void chooseInvestigation(e.target.value); }}><option value="">Choose a saved investigation…</option>{selection && !index?.investigations.some(i => i.investigation_id === selection.investigationId) && <option value={selection.investigationId}>Pinned investigation · {selection.investigationId}</option>}{index?.investigations.map(i => <option key={i.investigation_id} value={i.investigation_id}>{i.title} · {i.scope.configuration.vehicle_ref}</option>)}</select></label><button type="button" className="button" onClick={refreshLibrary}>Refresh library</button></div>{indexError && <Notice tone="amber" title="Investigation library unavailable">{indexError} A directly selected saved revision remains available.</Notice>}{!index && !indexError && <p className="workspace-help" role="status">Loading the investigation library…</p>}{!!Object.keys(index?.excluded ?? {}).length && <details><summary>Unavailable library items</summary><ul>{Object.entries(index!.excluded ?? {}).map(([id, reason]) => <li key={id}>{id}: {reason}</li>)}</ul></details>}</Panel>
    {selection && <div className="workspace-toolbar"><div className="workspace-toggle" role="group" aria-label="Workspace detail level"><button type="button" aria-pressed={!mechanic} onClick={() => setMechanic(false)}>Owner view</button><button type="button" aria-pressed={mechanic} onClick={() => setMechanic(true)}>Mechanic view</button></div><button type="button" className="button" onClick={() => { request.current++; setBusy(true); setReload(n => n + 1); }}>Refresh current context</button><button type="button" className="button primary" onClick={() => onReturn(selection.investigationId, selection.revisionId)}>Return to pinned revision</button></div>}
    {busy && <p className="workspace-loading" role="status">{projection ? "Refreshing availability for this exact selection; the previously loaded evidence remains labelled below." : "Loading the exact saved evidence selection…"}</p>}
    {error && <Notice tone="red" title="Selected evidence could not be loaded">{error} No other revision or source was substituted.</Notice>}
    {revision && selection ? <div className="workspace-layout"><aside className="workspace-sidebar"><Panel title="Pinned question" sub={`Revision ${revision.sequence} · ${revision.actor}`}><h3 className="workspace-question">{revision.content.question}</h3><p><strong>{readable(revision.content.outcome?.disposition ?? "unresolved")}</strong> · {revision.content.status ?? "open"}</p><p>{revision.content.outcome?.summary}</p><dl className="workspace-facts"><dt>Vehicle</dt><dd>{revision.scope.configuration.vehicle_ref}</dd><dt>Observed configuration</dt><dd className="workspace-hash">{revision.scope.configuration.epoch_id}</dd><dt>Declared group</dt><dd>{revision.scope.partition?.label ?? "Ungrouped recorded sources"}</dd></dl><details className="workspace-details" open={mechanic || undefined}><summary>Saved reasoning and revision audit</summary><p><strong>Saved title:</strong> {revision.content.title}</p><p>Entered {revision.recorded_utc} · {revision.reason}</p><p className="workspace-hash">Revision: {revision.revision_id}</p>{revision.content.hypotheses?.map(h => <article key={h.hypothesis_id} className="workspace-reasoning"><h4>{h.statement}</h4><p>{readable(h.disposition ?? "open")}</p>{h.evidence?.map(e => <p key={e.evidence_id}><strong>{readable(e.stance)}:</strong> {e.interpretation} <span className="workspace-help">({links.find(l => l.id === e.evidence_id)?.artifact.label ?? e.evidence_id})</span></p>)}</article>)}<h4>Unresolved questions</h4>{revision.content.unresolved_questions?.length ? <ul>{revision.content.unresolved_questions.map((q, i) => <li key={i}>{q}</li>)}</ul> : <p>No additional questions recorded.</p>}<p>{revision.content.tests?.length ?? 0} planned-test records remain in the pinned investigation; nothing executes here.</p></details></Panel>
      <Panel title="Evidence in this revision" sub="Choose a link to inspect its exact saved scope."><div className="workspace-evidence-list" role="group" aria-label="Workspace evidence selection">{links.map(link => <button type="button" key={link.id} aria-pressed={(selection.evidenceId ?? "$origin") === link.id} aria-label={`Inspect ${link.id === "$origin" ? "origin case" : link.artifact.label}`} onClick={() => navigate({ ...selection, evidenceId: link.id })}><span className="workspace-kind">{link.id === "$origin" ? "Origin" : KINDS[link.artifact.kind]}</span><strong>{link.artifact.label}</strong><span>{link.artifact.scope_basis === "vehicle_reported_context" ? "Vehicle-level reported context" : `${link.artifact.spans?.length ?? 0} exact recorded spans`}</span></button>)}</div></Panel>
    </aside><div className="workspace-main">
      <Panel title="Current context for the pinned revision" sub="Later changes do not rewrite saved reasoning.">{projection ? <><Notice tone={view!.context.maintenance_status === "current" ? "blue" : "amber"} title={busy ? "Refreshing current context" : view!.context.maintenance_status === "current" ? "Maintenance checkpoint still current" : "Maintenance context needs review"}>{busy ? "The values below describe the last completed availability check for this same revision." : `Current maintenance status: ${readable(view!.context.maintenance_status)}.`}</Notice>{view!.context.warnings?.map((w, i) => <p key={i}>{w}</p>)}{view!.context.save_blocked_reason && <p>{view!.context.save_blocked_reason}</p>}<details open={mechanic || undefined}><summary>Captured and current maintenance checkpoint</summary><p className="workspace-hash">Captured: {revision.maintenance_checkpoint.head_id}</p><p className="workspace-hash">Current: {view!.context.current_head?.head_id ?? "Unavailable"}</p></details></> : <p>Current availability is {busy ? "being checked" : "unavailable"}. The saved question and reasoning above remain pinned.</p>}</Panel>
      {projection && <EvidenceView key={key} data={projection} mechanic={mechanic} />}
    </div></div> : !busy && !error && <Panel title="Follow a saved question"><p>Open an investigation here, or choose “Explore this revision in Workspace” from Investigations. Return navigation will bring you back to that same revision.</p></Panel>}
  </div>;
}

function EvidenceView({ data, mechanic }: { data: WorkspaceEvidence; mechanic: boolean }) {
  const a = data.artifact;
  const [role, setRole] = useState<"comparison" | "symptom">("comparison");
  const available = canShowPayload(data.status);
  return <><Panel title="Selected evidence" sub={`${KINDS[a.kind]} · ${a.label}`}><div className="workspace-selection-heading"><Badge tone={data.status === "verified" ? "blue" : "amber"}>{readable(data.status)}</Badge><p>{data.detail}</p></div><ArtifactIdentity artifact={a} mechanic={mechanic} />{!available && <Notice tone="amber" title="Recorded values withheld">The exact saved link remains visible. Current source verification failed, so numerical payloads and traces are not shown. No substitute file, group or revision was used.</Notice>}</Panel>
    {available && <>
      {data.legacy_case && <Panel title="Saved drive case" sub="Original comparison and symptom windows remain unchanged."><p><strong>Complaint:</strong> {data.legacy_case.complaint}</p><p><strong>Working hypothesis:</strong> {data.legacy_case.hypothesis || "Not recorded"}</p><p><strong>Reported outcome:</strong> {data.legacy_case.outcome}</p><div className="table-wrap"><table className="table"><caption>Exact case windows</caption><thead><tr><th>Role / recording</th><th>Epoch and interval</th><th>Spread mean</th><th>Eligible spread coverage</th></tr></thead><tbody>{data.legacy_case.windows.map(w => { const spread = w.features.find(f => f.feature_id === "battery.spread_mean"); return <tr key={w.window_id}><td>{w.spec.role} · {w.spec.session_id}</td><td>{w.spec.connection_epoch} · [{w.spec.start_ns / 1e9}, {w.spec.end_ns / 1e9}) s</td><td>{number(spread?.value, 3)}{spread?.value != null && " V"}</td><td>{spread ? percent(spread.coverage) : "Not available"}</td></tr>; })}</tbody></table></div><p>Spread difference: {number(data.legacy_case.comparison.unmatched_delta_v, 3)} V unmatched; {number(data.legacy_case.comparison.matched_delta_v, 3)} V condition matched.</p><p className="workspace-help">{data.legacy_case.comparison.absence_reason ?? data.legacy_case.comparison.method} · {data.legacy_case.comparison.limitation}</p></Panel>}
      {data.battery_case && <Panel title="Saved battery evidence" sub="This exact attachment is separate from other analyses of the same case."><div className="workspace-metrics"><div><span>Assessment</span><strong>{readable(data.battery_case.assessment.status)}</strong></div><div><span>Shared eligible time</span><strong>{number(data.battery_case.assessment.common_support_s)} s</strong></div></div>{data.battery_case.assessment.reasons.map((r, i) => <p key={i}>{r}</p>)}<label>Battery evidence window<select value={role} onChange={e => setRole(e.target.value as typeof role)}><option value="comparison">Comparison window</option><option value="symptom">Symptom window</option></select></label><BatteryExplorer key={`${a.ref_id}:${role}`} report={data.battery_case[role]} />{mechanic && <div className="workspace-hash"><p>Case canonical digest: {data.battery_case.case_sha256}</p><p>Comparison window: {data.battery_case.comparison_window_id}</p><p>Symptom window: {data.battery_case.symptom_window_id}</p></div>}</Panel>}
      {data.baseline && <ReferenceEvidence baseline={data.baseline} mechanic={mechanic} />}
      {data.comparison && <><Panel title="Saved history comparison" sub={`${data.comparison.title} · fixed reference conditions and weights`}><div className="history-workspace"><HistoryPlots key={a.ref_id} comparison={data.comparison} /></div><ul className="workspace-help">{data.comparison.limitations.map((l, i) => <li key={i}>{l}</li>)}</ul></Panel><ReferenceEvidence baseline={data.comparison.baseline} mechanic={mechanic} /></>}
      {data.maintenance_entry && <MaintenanceEvidence entry={data.maintenance_entry} status={data.status} mechanic={mechanic} />}
      {!!data.drives?.length && <DriveEvidence configuration={a.configuration?.epoch_id} drives={data.drives} mechanic={mechanic} />}
      {a.kind === "recording" && !data.drives?.length && <Notice tone="amber" title="No scoped drive traces">No exact recorded span is available to display.</Notice>}
    </>}
  </>;
}

function MaintenanceEvidence({ entry: e, status, mechanic }: { entry: MaintenanceEntry; status: WorkspaceEvidence["status"]; mechanic: boolean }) {
  const t = e.transition;
  return <Panel title="Historical maintenance report" sub="Vehicle-level reported context; no observed configuration is invented.">
    {["retracted", "superseded"].includes(status) && <Notice tone="amber" title={`This reported entry is ${status}`}>Its exact historical content remains readable. A later correction or retraction does not change what this investigation revision cited.</Notice>}
    <dl className="workspace-facts"><dt>Audit operation</dt><dd>{e.operation}</dd><dt>Recorded by / entered</dt><dd>{e.actor} · {e.recorded_utc}</dd><dt>Audit sequence</dt><dd>{e.sequence}</dd></dl>
    {e.observation && <><h4>{e.observation.description}</h4><p>{occurrenceLabel(e.observation.occurred)}</p><p>Reported source: {e.observation.source} · odometer: {quantityLabel(e.observation.odometer)}</p><p>Configuration effect: {readable(e.observation.configuration_effect ?? "not_assessed")}</p><ul>{e.observation.quantities?.map(q => <li key={q.name}>{q.name}: {quantityLabel(q.quantity)}</li>)}</ul></>}
    {t && <><h4>Declared configuration transition</h4><p>This operator declaration changes later comparison context. It does not establish a physical change or a causal repair effect; earlier results remain unchanged.</p><dl className="workspace-facts"><dt>Effective boundary</dt><dd>{t.request.effective_at_utc}</dd><dt>From group</dt><dd>{t.from_partition.label}</dd><dt>To group</dt><dd>{t.new_partition.label}</dd><dt>Declared by</dt><dd>{t.request.actor}</dd><dt>Rationale</dt><dd>{t.request.rationale}</dd><dt>After-anchor interval</dt><dd>{t.anchor.scope.session_id} · epoch {t.anchor.scope.connection_epoch} · [{t.anchor.scope.start_ns / 1e9}, {t.anchor.scope.end_ns / 1e9}) s</dd><dt>After-anchor raw SHA-256</dt><dd className="workspace-hash">{t.anchor.source.sha256}</dd><dt>Historical preservation</dt><dd>{e.preserve_historical_results_acknowledged ? "Explicitly acknowledged on acceptance" : "No acknowledgement recorded"}</dd></dl>{t.warnings?.map((w, i) => <p key={i}>{w}</p>)}<details open={mechanic || undefined}><summary>Transition identifiers and affected saved results</summary><p className="workspace-hash">From: {t.from_partition.partition_id} · To: {t.new_partition.partition_id}</p><p className="workspace-hash">Trigger entry: {t.request.trigger_entry_id} · Preview: {t.preview_id}</p>{t.impacts?.length ? <ul>{t.impacts.map((item, i) => <li key={i}>{item.kind} · {item.ref_id}: {item.reason}</li>)}</ul> : <p>No affected saved results were listed in this accepted preview.</p>}</details></>}
    {!e.observation && !t && <p>{e.reason ?? "No observation payload in this audit operation."}</p>}
    {mechanic && <div className="workspace-hash"><p>Entry: {e.entry_id}</p><p>Target: {e.target_entry_id ?? "None"}</p><p>Previous entry: {e.previous_entry_id ?? "None · genesis"}</p><p>Previous head: {e.previous_head_id}</p></div>}
  </Panel>;
}

function ArtifactIdentity({ artifact: a, mechanic }: { artifact: ArtifactSnapshot; mechanic: boolean }) { return <details className="workspace-details" open={mechanic || undefined}><summary>Exact artifact scope and provenance</summary><dl className="workspace-facts"><dt>Vehicle</dt><dd>{a.vehicle_ref}</dd><dt>Scope basis</dt><dd>{a.scope_basis === "vehicle_reported_context" ? "Vehicle-level reported context" : "Recorded configuration"}</dd><dt>Configuration / group</dt><dd>{a.configuration?.epoch_id ?? "Not asserted"} · {a.partition?.label ?? "No group captured"}</dd><dt>Artifact ID</dt><dd className="workspace-hash">{a.ref_id}</dd><dt>Exact file/content SHA-256</dt><dd className="workspace-hash">{a.sha256}</dd></dl>{a.spans?.map(s => <div className="workspace-source-span" key={spanKey(s)}><strong>{spanLabel(s)}</strong><span className="workspace-hash">Raw SHA-256: {s.raw_sha256}</span></div>)}<p className="workspace-help">Saved links and reasoning retain their captured identity. Current availability is a separate check; original artifacts are never edited here.</p></details>; }

function ReferenceEvidence({ baseline: b, mechanic }: { baseline: AcceptedBaseline; mechanic: boolean }) { return <Panel title="Accepted observed reference" sub={`${b.title} · accepted by ${b.accepted_by}`}><Notice tone="blue" title="Observed reference only">{b.reference_statement ?? "An accepted observation, not a certified healthy battery."}</Notice><p>{b.references.length} distinct recorded references · {b.rationale}</p><p className="workspace-help">Fixed condition weights apply to every comparable target. Reference variability is descriptive, not confidence limits or a healthy range.</p><div className="table-wrap"><table className="table"><caption>Reference block response in mV</caption><thead><tr><th>Block</th><th>Center</th><th>Observed min–max</th><th>Middle 50%</th><th>Sample SD</th></tr></thead><tbody>{b.blocks.map(block => <tr key={block.block}><th scope="row">{block.block}</th><td>{signed(block.center_mv)}</td><td>{signed(block.minimum_mv)} to {signed(block.maximum_mv)}</td><td>{signed(block.q25_mv)} to {signed(block.q75_mv)}</td><td>{number(block.sample_sd_mv)}</td></tr>)}</tbody></table></div><details className="workspace-details" open={mechanic || undefined}><summary>Fixed conditions, support and reference provenance</summary><div className="table-wrap"><table className="table"><caption>Fixed global condition weights</caption><thead><tr><th>Direction</th><th>Current</th><th>SOC</th><th>Temperature °C</th><th>Weight</th></tr></thead><tbody>{b.cells.map((c, i) => <tr key={i}><td>{c.direction}</td><td>{c.current_band}</td><td>{c.soc_band}</td><td>{c.temperature_band}</td><td>{percent(c.weight)}</td></tr>)}</tbody></table></div>{b.references.map(w => { const support = b.support.find(s => s.window_id === w.window_id); return <p key={w.window_id}>{w.report.source.session_id}: {support ? `${number(support.matched_s)} / ${number(support.scope_s)} s matched (${percent(support.fraction)})` : "Support unavailable"}. Epoch {w.report.scope.connection_epoch} · [{w.report.scope.start_ns / 1e9}, {w.report.scope.end_ns / 1e9}) s.<span className="workspace-hash"> Raw: {w.report.source.sha256}</span></p>; })}<p className="workspace-hash">Reference: {b.baseline_id} · method: {b.policy?.method_version ?? "longitudinal-residual-1"}</p><ul>{b.limitations.map((l, i) => <li key={i}>{l}</li>)}</ul></details></Panel>; }

function DriveEvidence({ drives, mechanic, configuration }: { configuration?: string; drives: WorkspaceDrive[]; mechanic: boolean }) {
  const [selected, setSelected] = useState(spanKey(drives[0].span));
  const d = drives.find(d => spanKey(d.span) === selected) ?? drives[0];
  return <><Panel title="Exact recorded drive span" sub="Separate epochs and windows are never joined across gaps."><label>Recorded span<select value={spanKey(d.span)} onChange={e => setSelected(e.target.value)}>{drives.map(d => <option key={spanKey(d.span)} value={spanKey(d.span)}>{spanLabel(d.span)}</option>)}</select></label><DriveCharts key={spanKey(d.span)} drive={d} mechanic={mechanic} /></Panel>
    {configuration && <EnginePanel scope={d.span} sha={d.span.raw_sha256} configuration={configuration} />}
  </>;
}

function DriveCharts({ drive, mechanic }: { drive: WorkspaceDrive; mechanic: boolean }) {
  const { settings } = useApp();
  const [time, setTime] = useState(drive.span.start_ns);
  const cursor = Math.max(drive.span.start_ns, Math.min(drive.span.end_ns - 1, time));
  const missing = Object.keys(SIGNALS).filter(id => !drive.traces.some(t => t.signal_id === id && t.intervals.length));
  return <div className="workspace-drive-charts"><p className="workspace-help">Held observations use half-open intervals [start, end). Each stroke ends at its recorded bound; blank time is unavailable, never zero. The cursor does not interpolate across gaps.</p>{drive.traces.some(t => t.display_truncated) && <Notice tone="amber" title="Displayed drive intervals are truncated">Each trace displays at most 2,000 intervals. Blank areas may include omitted display detail; they are not proof of a recording gap. Saved numerical evidence is unchanged.</Notice>}{missing.length > 0 && <Notice tone="amber" title="Selected channels without eligible observations">{missing.map(id => SIGNALS[id]).join(" · ")}</Notice>}<label>Recorded cursor · {number(cursor / 1e9, 3)} s<input type="range" min={drive.span.start_ns} max={drive.span.end_ns - 1} step={Math.max(1, Math.floor((drive.span.end_ns - drive.span.start_ns) / 1000))} value={cursor} onChange={e => setTime(Number(e.target.value))} aria-label="Recorded time cursor" /></label><div className="workspace-trace-grid">{Object.keys(SIGNALS).map(id => <HeldTrace key={id} trace={drive.traces.find(t => t.signal_id === id) ?? { signal_id: id, unit: SIGNAL_UNITS[id], intervals: [] }} drive={drive} cursor={cursor} />)}</div><p className="workspace-help">Time axis: {number(drive.span.start_ns / 1e9, 3)} to {number(drive.span.end_ns / 1e9, 3)} s · epoch {drive.span.connection_epoch} · {drive.span.session_id}. Temperature preference: {settings.temp === "F" ? "°F" : "°C"}.</p>{mechanic && <p className="workspace-hash">Raw SHA-256: {drive.span.raw_sha256}</p>}</div>;
}

function HeldTrace({ trace, drive, cursor }: { trace: WorkspaceTrace; drive: WorkspaceDrive; cursor: number }) {
  const { settings } = useApp();
  const label = SIGNALS[trace.signal_id] ?? trace.signal_id;
  const value = atTime(trace, cursor), shown = display(value, trace.unit, settings);
  const graph = intervalPaths(trace.intervals, drive.span, v => convertThreshold(v, trace.unit, settings));
  const x = (cursor - drive.span.start_ns) / (drive.span.end_ns - drive.span.start_ns) * 1000;
  return <figure className="workspace-held-trace" aria-label={`${label} recorded trace`}><figcaption><strong>{label}</strong><span>{value == null ? "Unavailable at cursor" : `${shown.text} ${shown.unit}`}</span></figcaption>{trace.intervals.length ? <><div className="workspace-trace-axis"><span>{number(graph.high)} {shown.unit}</span><span>{number(graph.low)} {shown.unit}</span></div><svg viewBox="0 0 1000 100" preserveAspectRatio="none" role="img" aria-label={`${label}, ${shown.unit}; separate held intervals with explicit blank gaps`}><line x1="0" x2="1000" y1="90" y2="90" className="workspace-chart-grid" />{graph.paths.map((d, i) => <path key={i} d={d} className="workspace-held-interval" />)}<line x1={x} x2={x} y1="0" y2="100" className="workspace-cursor-line" /></svg></> : <div className="workspace-empty-trace">No eligible observations in this exact span</div>}<p>{number(observedSeconds(trace), 3)} s shown / {number((drive.span.end_ns - drive.span.start_ns) / 1e9, 3)} s requested{trace.display_truncated ? " · display truncated" : ""}</p></figure>;
}
