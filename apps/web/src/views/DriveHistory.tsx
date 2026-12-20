import { useEffect, useRef, useState } from "react";
import { useApp } from "../context";
import { Badge, Notice, Panel } from "../components/ui";
import type { AcceptedBaseline, HistoryWindow } from "../generated/history-baseline";
import type { HistoryBaselineRequest, HistorySelection } from "../generated/history-baseline-request";
import type { HistoryCatalogue, HistoryCandidate, HistoryPartition } from "../generated/history-catalogue";
import type { HistoryComparison } from "../generated/history-comparison";
import type { HistoryComparisonRequest } from "../generated/history-comparison-request";
import type { HistoryPartitionRequest } from "../generated/history-partition-request";
import type { HistoryIndex } from "../generated/history-index";
import { HistoryPlots } from "./HistoryPlots";
import { MaintenanceResultContext } from "./MaintenanceHistory";
import { baselineMatches, candidateKey, candidateProblem, comparisonMatches, configurationKey, draftFor, HISTORY_API, number, percent, selectionFor, signed, utcLabel, type WindowDraft } from "./historyView";

function useRequest() {
  const request = useRef(0);
  useEffect(() => () => { request.current++; }, []);
  return request;
}

export function DriveHistory() {
  const { api } = useApp();
  const request = useRequest();
  const [data, setData] = useState<{ catalogue: HistoryCatalogue; index: HistoryIndex; revision: number } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const refresh = () => {
    const id = ++request.current;
    setData(null); setError(null);
    Promise.all([api.get<HistoryCatalogue>(`${HISTORY_API}/catalogue`), api.get<HistoryIndex>(HISTORY_API)])
      .then(([catalogue, index]) => { if (request.current === id) setData({ catalogue, index, revision: id }); })
      .catch(e => { if (request.current === id) setError(e.message); });
  };
  useEffect(refresh, [api]);
  return <div className="view history-workspace">
    <div className="history-hero"><div><span className="history-eyebrow">Recorded evidence · synthetic workspace</span><h2>Drive history</h2><p>Build an observed reference from several recordings, then compare later drives under the same recorded conditions.</p></div><button type="button" className="button" onClick={refresh}>Refresh history</button></div>
    <div className="history-principle"><Badge tone="blue">Observed reference</Badge><p>A reference describes these recordings. It does not certify a healthy battery, predict remaining life, or prove that a change has a particular cause.</p></div>
    {error ? <Notice tone="red" title="Drive history unavailable">{error}</Notice> : !data ? <p role="status">Loading recorded history and saved references…</p> : <HistoryWorkspace key={data.revision} initialCatalogue={data.catalogue} initialIndex={data.index} />}
  </div>;
}

type View = { kind: "new" } | { kind: "baseline"; baseline: AcceptedBaseline } | { kind: "comparison"; comparison: HistoryComparison };

function HistoryWorkspace({ initialCatalogue, initialIndex }: { initialCatalogue: HistoryCatalogue; initialIndex: HistoryIndex }) {
  const { api, notify } = useApp();
  const request = useRequest();
  const [catalogue, setCatalogue] = useState(initialCatalogue);
  const [index, setIndex] = useState(initialIndex);
  const [view, setView] = useState<View | null>({ kind: "new" });
  const [baselineId, setBaselineId] = useState("");
  const [comparisonId, setComparisonId] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [draftVersion, setDraftVersion] = useState(0);
  const newReference = () => { request.current++; setDraftVersion(v => v + 1); setView({ kind: "new" }); setBaselineId(""); setComparisonId(""); setBusy(false); setError(null); };
  async function openBaseline(id: string) {
    if (!id) { newReference(); return; }
    const generation = ++request.current;
    setView(null); setBaselineId(id); setComparisonId(""); setBusy(true); setError(null);
    try {
      const baseline = await api.get<AcceptedBaseline>(`${HISTORY_API}/baselines/${encodeURIComponent(id)}`);
      if (generation !== request.current) return;
      if (baseline.baseline_id !== id) throw new Error("The saved reference identity differs from the selection. Refresh history.");
      setView({ kind: "baseline", baseline });
    } catch (e) { if (generation === request.current) setError((e as Error).message); }
    finally { if (generation === request.current) setBusy(false); }
  }
  async function openComparison(id: string) {
    if (!id) { if (baselineId) void openBaseline(baselineId); return; }
    const generation = ++request.current;
    const summary = index.comparisons.find(c => c.comparison_id === id);
    setView(null); setComparisonId(id); setBaselineId(summary?.baseline_id ?? ""); setBusy(true); setError(null);
    try {
      const comparison = await api.get<HistoryComparison>(`${HISTORY_API}/comparisons/${encodeURIComponent(id)}`);
      if (generation !== request.current) return;
      if (comparison.comparison_id !== id || comparison.baseline.baseline_id !== summary?.baseline_id) throw new Error("The saved comparison differs from its selected reference. Refresh history.");
      setView({ kind: "comparison", comparison });
    } catch (e) { if (generation === request.current) setError((e as Error).message); }
    finally { if (generation === request.current) setBusy(false); }
  }
  const assign = (windows: HistoryWindow[], partition: string) => {
    const fingerprints = new Set(windows.map(w => w.acquisition_fingerprint));
    setCatalogue(c => ({ ...c, candidates: c.candidates.map(candidate => fingerprints.has(candidate.acquisition_fingerprint) ? { ...candidate, assigned_partition_id: partition } : candidate) }));
  };
  const accepted = (baseline: AcceptedBaseline) => {
    const id = baseline.baseline_id!;
    assign(baseline.references, baseline.partition.partition_id!);
    setIndex(i => ({ ...i, baselines: [...i.baselines.filter(b => b.baseline_id !== id), { baseline_id: id, title: baseline.title, partition_id: baseline.partition.partition_id!, vehicle_ref: baseline.partition.configuration.vehicle_ref, accepted_utc: baseline.accepted_utc, reference_count: baseline.references.length }] }));
    setBaselineId(id); setComparisonId(""); setView({ kind: "baseline", baseline }); notify("Observed reference accepted and saved");
  };
  const compared = (comparison: HistoryComparison) => {
    const id = comparison.comparison_id!;
    assign(comparison.targets.map(t => t.window), comparison.baseline.partition.partition_id!);
    setIndex(i => ({ ...i, comparisons: [...i.comparisons.filter(c => c.comparison_id !== id), { comparison_id: id, baseline_id: comparison.baseline.baseline_id!, title: comparison.title, created_utc: comparison.created_utc, target_count: comparison.targets.length, abstaining_count: comparison.targets.filter(t => t.absence_reasons.length).length }] }));
    setComparisonId(id); setView({ kind: "comparison", comparison }); notify("Drive comparison saved");
  };
  return <>
    <Panel title="Your reference library" sub="Reopen an immutable reference or comparison; new work never overwrites saved evidence.">
      <div className="history-library"><label>Saved reference<select value={baselineId} onChange={e => void openBaseline(e.target.value)}><option value="">Create a new reference…</option>{index.baselines.map(b => <option key={b.baseline_id} value={b.baseline_id}>{b.title} · {b.reference_count} recordings</option>)}</select></label>
        <label>Saved comparison<select value={comparisonId} onChange={e => void openComparison(e.target.value)}><option value="">Choose a saved comparison…</option>{index.comparisons.map(c => <option key={c.comparison_id} value={c.comparison_id}>{c.title} · {c.target_count} recordings{c.abstaining_count ? ` · ${c.abstaining_count} without matched support` : ""}</option>)}</select></label>
        <button type="button" className="button" onClick={newReference}>New reference</button>
      </div>
    </Panel>
    {error && <Notice tone="red" title="Saved history could not be opened">{error}</Notice>}
    {busy && <p role="status">Loading the selected evidence…</p>}
    {view?.kind === "new" && <ReferenceBuilder key={draftVersion} catalogue={catalogue} onGroup={group => setCatalogue(c => ({ ...c, partitions: [...c.partitions.filter(g => g.partition_id !== group.partition_id), group] }))} onAccepted={accepted} />}
    {view?.kind === "baseline" && <><ReferenceSummary baseline={view.baseline} /><MaintenanceResultContext kind="baseline" resultId={view.baseline.baseline_id!} vehicleRef={view.baseline.partition.configuration.vehicle_ref} /><TargetBuilder key={view.baseline.baseline_id} baseline={view.baseline} catalogue={catalogue} onCompared={compared} /></>}
    {view?.kind === "comparison" && <>
      <MaintenanceResultContext kind="comparison" resultId={view.comparison.comparison_id!} vehicleRef={view.comparison.baseline.partition.configuration.vehicle_ref} />
      <Panel title={view.comparison.title} sub={`Saved by ${view.comparison.created_by} · ${view.comparison.created_utc}`} actions={<button type="button" className="button" onClick={() => { setComparisonId(""); setView({ kind: "baseline", baseline: view.comparison.baseline }); }}>New comparison from this reference</button>}>
        <div className="history-run-stats"><span><strong>{view.comparison.baseline.references.length}</strong> reference recordings</span><span><strong>{view.comparison.targets.length}</strong> later recordings</span><span><strong>{view.comparison.baseline.cells.length}</strong> fixed condition cells</span><span><strong>{view.comparison.targets.filter(t => t.absence_reasons.length).length}</strong> without matched support</span></div>
        <HistoryPlots key={view.comparison.comparison_id} comparison={view.comparison} />
        <details className="history-details"><summary>Comparison provenance and limitations</summary><p className="mono history-hash">Comparison ID: {view.comparison.comparison_id}</p><p className="mono history-hash">Reference ID: {view.comparison.baseline.baseline_id}</p><ul>{view.comparison.limitations.map((l, i) => <li key={i}>{l}</li>)}</ul>{view.comparison.targets.map(t => <WindowProvenance key={t.window.window_id} window={t.window} />)}</details>
      </Panel>
      <ReferenceSummary baseline={view.comparison.baseline} />
    </>}
    <details className="history-details history-catalogue-notes"><summary>Recording availability and catalogue limitations</summary>
      {Object.entries(catalogue.excluded).length ? <ul>{Object.entries(catalogue.excluded).map(([source, reason]) => <li key={source}><strong>{source}</strong>: {reason}</li>)}</ul> : <p>No sources were excluded by the catalogue.</p>}
      <ul>{catalogue.limitations.map((l, i) => <li key={i}>{l}</li>)}</ul>
    </details>
  </>;
}

function GroupIdentity({ group }: { group: HistoryPartition }) {
  const c = group.configuration;
  return <div className="history-group-identity"><div><span className="history-eyebrow">Declared configuration group</span><h4>{group.label}</h4><p>{group.rationale}</p><span>Declared by {group.declared_by} · {group.created_utc}</span></div><Badge tone="blue">Synthetic</Badge>
    <details><summary>Configuration and declaration</summary><dl><dt>Vehicle pseudonym</dt><dd>{c.vehicle_ref}</dd><dt>Observed configuration epoch</dt><dd className="mono history-hash">{c.epoch_id}</dd><dt>Profile / decoder</dt><dd>{c.profile_id} · {c.decoder_version}</dd><dt>Profile SHA-256</dt><dd className="mono history-hash">{c.profile_hash}</dd><dt>Observed calibrations</dt><dd>{c.calibrations?.join(" · ") || "None recorded; this does not prove an unchanged physical configuration."}</dd><dt>Group ID</dt><dd className="mono history-hash">{group.partition_id}</dd></dl><p>{group.interpretation ?? "Operator-declared unchanged vehicle/pack configuration; not independently verified."}</p></details>
  </div>;
}

function ReferenceBuilder({ catalogue, onGroup, onAccepted }: { catalogue: HistoryCatalogue; onGroup: (group: HistoryPartition) => void; onAccepted: (baseline: AcceptedBaseline) => void }) {
  const { api } = useApp();
  const request = useRequest();
  const [partitionId, setPartitionId] = useState("");
  const [anchorKey, setAnchorKey] = useState("");
  const [groupLabel, setGroupLabel] = useState("");
  const [groupOperator, setGroupOperator] = useState("");
  const [groupReason, setGroupReason] = useState("");
  const [drafts, setDrafts] = useState<WindowDraft[]>([]);
  const [title, setTitle] = useState("");
  const [operator, setOperator] = useState("");
  const [rationale, setRationale] = useState("");
  const [ack, setAck] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const partition = catalogue.partitions.find(g => g.partition_id === partitionId);
  const anchor = catalogue.candidates.find(c => candidateKey(c) === anchorKey);
  const selections = collectSelections(catalogue.candidates, drafts);
  async function createGroup() {
    if (!anchor) return;
    const id = ++request.current; setBusy(true); setError(null);
    const body: HistoryPartitionRequest = { anchor: { scope: anchor.scope, expected_sha256: anchor.source.sha256 }, label: groupLabel.trim(), declared_by: groupOperator.trim(), rationale: groupReason.trim() };
    try {
      const group = await api.post<HistoryPartition>(`${HISTORY_API}/partitions`, body);
      if (id !== request.current) return;
      if (!group.partition_id || configurationKey(group.configuration) !== configurationKey(anchor.configuration)) throw new Error("The group configuration differs from its source anchor. Refresh history before continuing.");
      onGroup(group); setPartitionId(group.partition_id); setDrafts([]); setAck(false);
    } catch (e) { if (id === request.current) setError((e as Error).message); }
    finally { if (id === request.current) setBusy(false); }
  }
  async function accept() {
    if (!partition || !selections || selections.length < 3 || !ack) return;
    const id = ++request.current; setBusy(true); setError(null);
    const body: HistoryBaselineRequest = { partition_id: partition.partition_id!, references: selections as HistoryBaselineRequest["references"], title: title.trim(), accepted_by: operator.trim(), rationale: rationale.trim(), observed_reference_acknowledged: true };
    try {
      const baseline = await api.post<AcceptedBaseline>(`${HISTORY_API}/baselines`, body);
      if (id !== request.current) return;
      if (!baselineMatches(baseline, partition, selections)) throw new Error("Accepted evidence differs from the selected source hashes or windows. Refresh history before continuing.");
      onAccepted(baseline);
    } catch (e) { if (id === request.current) setError((e as Error).message); }
    finally { if (id === request.current) setBusy(false); }
  }
  return <>
    <Panel title="1 · Declare the configuration group" sub="Keep observations from different vehicle or pack configurations separate.">
      {error && <Notice tone="red" title="Reference could not be saved">{error}</Notice>}
      <fieldset className="history-fieldset" disabled={busy}><label>Configuration group<select value={partitionId} onChange={e => { setPartitionId(e.target.value); setDrafts([]); setAck(false); setError(null); }}><option value="">Declare a new group…</option>{catalogue.partitions.map(g => <option key={g.partition_id} value={g.partition_id}>{g.label} · {g.configuration.vehicle_ref}</option>)}</select></label>
        {partition ? <GroupIdentity group={partition} /> : <form className="history-form" onSubmit={e => { e.preventDefault(); void createGroup(); }}>
          <p>Describe a period when the vehicle and battery pack configuration were unchanged. This is an operator declaration. Creating a group does not assign any recording; its first accepted use fixes that assignment.</p>
          <label>Configuration anchor<select required value={anchorKey} onChange={e => { setAnchorKey(e.target.value); setError(null); }}><option value="">Choose a recorded epoch…</option>{catalogue.candidates.map(c => <option key={candidateKey(c)} value={candidateKey(c)}>{utcLabel(c.scope_start_utc_ns)} · {c.source.session_id} · epoch {c.scope.connection_epoch}</option>)}</select></label>
          <div className="history-form-pair"><label>Group label<input required maxLength={120} value={groupLabel} onChange={e => setGroupLabel(e.target.value)} placeholder="e.g. Original synthetic pack configuration" /></label><label>Declaring operator<input required maxLength={120} value={groupOperator} onChange={e => setGroupOperator(e.target.value)} autoComplete="off" /></label></div>
          <label>Configuration rationale<textarea required maxLength={2000} value={groupReason} onChange={e => setGroupReason(e.target.value)} placeholder="What supports treating this configuration as unchanged?" /></label>
          <button className="button primary" disabled={!anchor || !groupLabel.trim() || !groupOperator.trim() || !groupReason.trim()}>{busy ? "Saving declaration…" : "Create configuration group"}</button>
        </form>}
      </fieldset>
      {!catalogue.candidates.length && <p>No eligible recorded epochs are available. Recording exclusions are listed below.</p>}
    </Panel>
    {partition && <Panel title="2 · Accept an observed reference" sub="Use one window from each of 3–12 distinct recordings in this group.">
      <fieldset className="history-fieldset" disabled={busy}><WindowPicker candidates={catalogue.candidates} partition={partition} drafts={drafts} onChange={value => { setDrafts(value); setAck(false); setError(null); }} purpose="reference" />
        <form className="history-form" onSubmit={e => { e.preventDefault(); void accept(); }}>
          <div className="history-form-pair"><label>Reference title<input required maxLength={160} value={title} onChange={e => setTitle(e.target.value)} /></label><label>Accepting operator<input required maxLength={120} value={operator} onChange={e => setOperator(e.target.value)} autoComplete="off" /></label></div>
          <label>Reference rationale<textarea required maxLength={2000} value={rationale} onChange={e => setRationale(e.target.value)} placeholder="Why are these recordings a useful reference for later observations?" /></label>
          <label className="history-ack"><input type="checkbox" checked={ack} onChange={e => setAck(e.target.checked)} />I accept these recordings as an observed reference, not as a certified healthy battery.</label>
          <button className="button primary" disabled={!selections || selections.length < 3 || !ack || !title.trim() || !operator.trim() || !rationale.trim()}>{busy ? "Checking support and saving…" : "Accept and save reference"}</button>
          <p className="muted">The server checks distinct acquisitions, chronology and common condition support before acceptance. Several windows from one recording cannot increase the recording count.</p>
        </form>
      </fieldset>
    </Panel>}
  </>;
}

function collectSelections(candidates: HistoryCandidate[], drafts: WindowDraft[]): HistorySelection[] | null {
  const selections = drafts.map(d => { const c = candidates.find(candidate => candidateKey(candidate) === d.key); return c ? selectionFor(c, d) : null; });
  return selections.every((s): s is HistorySelection => s !== null) ? selections : null;
}

function WindowPicker({ candidates, partition, drafts, onChange, baseline, purpose }: { candidates: HistoryCandidate[]; partition: HistoryPartition; drafts: WindowDraft[]; onChange: (drafts: WindowDraft[]) => void; baseline?: AcceptedBaseline; purpose: "reference" | "target" }) {
  const selected = candidates.filter(c => drafts.some(d => d.key === candidateKey(c)));
  return <div className="history-window-picker"><div className="history-picker-head"><strong>{drafts.length} / 12 {purpose === "reference" ? "reference" : "later"} recordings selected</strong><span>{purpose === "reference" ? "At least 3 distinct recordings required" : "Targets must follow all reference recordings"}</span></div>
    <div className="history-candidate-list">{candidates.map(c => {
      const key = candidateKey(c), draft = drafts.find(d => d.key === key);
      const problem = candidateProblem(c, partition, selected.filter(other => candidateKey(other) !== key), baseline);
      const invalid = draft && !selectionFor(c, draft);
      return <div key={key} className="history-candidate" data-selected={!!draft}>
        <label className="history-candidate-label"><input type="checkbox" checked={!!draft} disabled={!draft && !!problem} onChange={e => onChange(e.target.checked ? [...drafts, draftFor(c)] : drafts.filter(d => d.key !== key))} aria-label={`Select ${purpose} ${c.source.session_id} epoch ${c.scope.connection_epoch}`} /><span><strong>{utcLabel(c.scope_start_utc_ns)}</strong><span className="history-source-name">{c.source.session_id} · epoch {c.scope.connection_epoch}</span><small>{number((c.scope.end_ns - c.scope.start_ns) / 1e9)} s available · {c.assigned_partition_id ? "Previously assigned configuration group" : "No previous group assignment"}</small></span></label>
        {problem && <p className="history-selection-reason">{problem}</p>}
        {draft && <div className="history-window-bounds"><label>Start (s)<input type="number" step="any" aria-label={`${purpose} ${c.source.session_id} window start seconds`} value={draft.start} onChange={e => onChange(drafts.map(d => d.key === key ? { ...d, start: e.target.value } : d))} /></label><label>End (s)<input type="number" step="any" aria-label={`${purpose} ${c.source.session_id} window end seconds`} value={draft.end} onChange={e => onChange(drafts.map(d => d.key === key ? { ...d, end: e.target.value } : d))} /></label><span>Within epoch: {number(c.scope.start_ns / 1e9, 3)}–{number(c.scope.end_ns / 1e9, 3)} s · [start, end)</span>{invalid && <p role="alert">Choose a nonempty interval wholly inside this epoch.</p>}</div>}
        <details><summary>Recording identity and bounds</summary><dl><dt>Raw SHA-256</dt><dd className="mono history-hash">{c.source.sha256}</dd><dt>Acquisition fingerprint</dt><dd className="mono history-hash">{c.acquisition_fingerprint}</dd><dt>Whole recording</dt><dd>{utcLabel(c.recording_start_utc_ns)} to {utcLabel(c.recording_end_utc_ns)}</dd><dt>Exact UTC nanosecond bounds</dt><dd className="mono history-hash">{c.recording_start_utc_ns}–{c.recording_end_utc_ns}</dd></dl><p>Whole recording times determine overlap, even when a shorter window is selected. Fingerprints detect copied acquisitions, not physical independence or forged source clocks.</p></details>
      </div>;
    })}</div>
  </div>;
}

function TargetBuilder({ baseline, catalogue, onCompared }: { baseline: AcceptedBaseline; catalogue: HistoryCatalogue; onCompared: (comparison: HistoryComparison) => void }) {
  const { api } = useApp();
  const request = useRequest();
  const [drafts, setDrafts] = useState<WindowDraft[]>([]);
  const [title, setTitle] = useState("");
  const [operator, setOperator] = useState("");
  const [ack, setAck] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const selections = collectSelections(catalogue.candidates, drafts);
  async function compare() {
    if (!selections?.length || !ack) return;
    const id = ++request.current; setBusy(true); setError(null);
    const body: HistoryComparisonRequest = { partition_id: baseline.partition.partition_id!, targets: selections as HistoryComparisonRequest["targets"], title: title.trim(), created_by: operator.trim(), unchanged_configuration_acknowledged: true };
    try {
      const comparison = await api.post<HistoryComparison>(`${HISTORY_API}/baselines/${baseline.baseline_id}/comparisons`, body);
      if (id !== request.current) return;
      if (!comparisonMatches(comparison, baseline, selections)) throw new Error("The comparison differs from the selected reference, source hashes or windows. Refresh history.");
      onCompared(comparison);
    } catch (e) { if (id === request.current) setError((e as Error).message); }
    finally { if (id === request.current) setBusy(false); }
  }
  return <Panel title="3 · Compare later drives" sub="The accepted reference fixes the condition cells and weights for every target.">
    {error && <Notice tone="red" title="Comparison could not be saved">{error}</Notice>}
    <fieldset className="history-fieldset" disabled={busy}><WindowPicker candidates={catalogue.candidates} partition={baseline.partition} baseline={baseline} drafts={drafts} onChange={value => { setDrafts(value); setAck(false); setError(null); }} purpose="target" />
      <form className="history-form" onSubmit={e => { e.preventDefault(); void compare(); }}>
        <div className="history-form-pair"><label>Comparison title<input required maxLength={160} value={title} onChange={e => setTitle(e.target.value)} /></label><label>Comparison operator<input required maxLength={120} value={operator} onChange={e => setOperator(e.target.value)} autoComplete="off" /></label></div>
        <label className="history-ack"><input type="checkbox" checked={ack} onChange={e => setAck(e.target.checked)} />I declare that these later recordings belong to this same unchanged vehicle and battery pack configuration.</label>
        <button className="button primary" disabled={!selections?.length || !ack || !title.trim() || !operator.trim()}>{busy ? "Comparing and saving…" : "Compare and save drives"}</button>
        <p className="muted">Missing fixed conditions remain an explicit “insufficient support” result. Weights are never adjusted to make a target comparable.</p>
      </form>
    </fieldset>
  </Panel>;
}

function WindowProvenance({ window }: { window: HistoryWindow }) {
  const r = window.report;
  return <div className="history-window-provenance"><h4>{r.source.session_id} · epoch {r.scope.connection_epoch}</h4><p>{utcLabel(window.scope_start_utc_ns)} to {utcLabel(window.scope_end_utc_ns)} · {number(r.scope.start_ns / 1e9, 3)}–{number(r.scope.end_ns / 1e9, 3)} s [start, end)</p><dl>
    <dt>Raw SHA-256</dt><dd className="mono history-hash">{r.source.sha256}</dd><dt>Acquisition fingerprint</dt><dd className="mono history-hash">{window.acquisition_fingerprint}</dd><dt>Window ID</dt><dd className="mono history-hash">{window.window_id}</dd><dt>Exact scope UTC nanoseconds</dt><dd className="mono history-hash">{window.scope_start_utc_ns}–{window.scope_end_utc_ns}</dd><dt>Method / source integrity at analysis</dt><dd>{r.method_version ?? "battery-investigation-1"} · {r.source.integrity}</dd>
  </dl><p>Reopened results use saved evidence; current raw files are not revalidated.</p>{r.display_truncated && <p>Embedded chart detail is bounded; numerical results use the original eligible intervals.</p>}</div>;
}

function ReferenceSummary({ baseline }: { baseline: AcceptedBaseline }) {
  return <Panel title={`Observed reference: ${baseline.title}`} sub={`Accepted by ${baseline.accepted_by} · ${baseline.accepted_utc}`}>
    <div className="history-reference-lead"><div><Badge tone="blue">Accepted observation</Badge><p>{baseline.reference_statement ?? "Observed reference only; not a certified healthy battery."}</p><p><strong>Acceptance rationale:</strong> {baseline.rationale}</p></div><div className="history-reference-count"><strong>{baseline.references.length}</strong><span>distinct reference recordings</span></div></div>
    <GroupIdentity group={baseline.partition} />
    <details className="history-details"><summary>Fixed conditions, reference support and variability</summary>
      <p>{baseline.cells.length} condition cells are fixed by the reference, before any later drive is examined. Every target uses the same weights. Temperature bands retain their canonical °C definitions.</p>
      <div className="table-wrap"><table className="table"><caption>Frozen condition cells and global weights</caption><thead><tr><th>Direction</th><th>Current band</th><th>SOC band</th><th>Temperature band (°C)</th><th>Weight</th></tr></thead><tbody>{baseline.cells.map((c, i) => <tr key={i}><td>{c.direction}</td><td>{c.current_band}</td><td>{c.soc_band}</td><td>{c.temperature_band}</td><td>{percent(c.weight)}</td></tr>)}</tbody></table></div>
      <div className="table-wrap"><table className="table"><caption>Reference support, with the full requested scope as denominator</caption><thead><tr><th>Recording</th><th>Matched seconds</th><th>Requested seconds</th><th>Coverage</th></tr></thead><tbody>{baseline.references.map(w => { const s = baseline.support.find(v => v.window_id === w.window_id); return <tr key={w.window_id}><th scope="row">{w.report.source.session_id}</th><td>{number(s?.matched_s)}</td><td>{number(s?.scope_s)}</td><td>{s ? percent(s.fraction) : "Not available"}</td></tr>; })}</tbody></table></div>
      <div className="table-wrap"><table className="table"><caption>Reference recording variability in mV; descriptive, not confidence limits</caption><thead><tr><th>Block</th><th>Center</th><th>Minimum</th><th>25th percentile</th><th>Median</th><th>75th percentile</th><th>Maximum</th><th>Sample SD</th></tr></thead><tbody>{baseline.blocks.map(b => <tr key={b.block}><th scope="row">{b.block}</th><td>{signed(b.center_mv)}</td><td>{signed(b.minimum_mv)}</td><td>{signed(b.q25_mv)}</td><td>{signed(b.median_mv)}</td><td>{signed(b.q75_mv)}</td><td>{signed(b.maximum_mv)}</td><td>{number(b.sample_sd_mv)}</td></tr>)}</tbody></table></div>
      <p>One score per recording; a higher polling rate cannot create more reference recordings. Minimum support: {baseline.policy?.minimum_cell_s ?? 1} s in every fixed cell, {baseline.policy?.minimum_matched_s ?? 5} matched seconds, and {percent(baseline.policy?.minimum_scope_fraction ?? .1)} of the full window.</p>
    </details>
    <details className="history-details"><summary>Reference provenance and limitations</summary><p className="mono history-hash">Reference ID: {baseline.baseline_id}</p><p>Method: {baseline.policy?.method_version ?? "longitudinal-residual-1"}</p><ul>{baseline.limitations.map((l, i) => <li key={i}>{l}</li>)}</ul>{baseline.references.map(w => <WindowProvenance key={w.window_id} window={w} />)}</details>
  </Panel>;
}
