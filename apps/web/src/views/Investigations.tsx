import { useEffect, useRef, useState, type FormEvent } from "react";
import { ApiError } from "../api";
import { useApp } from "../context";
import { Badge, Notice, Panel } from "../components/ui";
import type { InvestigationCatalogue, InvestigationOrigin } from "../generated/investigation-catalogue";
import type { InvestigationIndex } from "../generated/investigation-index";
import type { InvestigationCreate } from "../generated/investigation-create";
import type { InvestigationUpdate } from "../generated/investigation-update";
import type { ArtifactSnapshot, InvestigationEvidenceStatus, InvestigationHypothesis, InvestigationRevision, InvestigationScope, InvestigationView, Occurrence } from "../generated/investigation-view";
import { occurrenceLabel } from "./maintenanceView";
import { artifactKey, buildDraft, choiceKey, evidenceOptions, evidenceUses, fromContent, fromOrigin, INVESTIGATIONS_API, KINDS, localId, readable, restoredChoice, sameConfiguration, selectedRevision, STANCES, type EditorDraft, type EditorTest } from "./investigationView";

const message = (e: unknown) => (e as Error).message;
function useRequest() { const ref = useRef(0); useEffect(() => () => { ref.current++; }, []); return ref; }
type Selection = { id: string; revision?: string; reload: number };

export function Investigations({ initialCaseId, initialSelection, onConsumed, onWorkspace }: {
  initialCaseId?: string | null; initialSelection?: { id: string; revision: string }; onConsumed?: () => void;
  onWorkspace?: (id: string, revision: string) => void;
}) {
  const { api } = useApp();
  const request = useRequest(), listing = useRequest(), catalogueRequest = useRequest();
  const [catalogue, setCatalogue] = useState<InvestigationCatalogue | null>(null);
  const [catalogueError, setCatalogueError] = useState<string | null>(null);
  const [index, setIndex] = useState<InvestigationIndex | null>(null);
  const [indexError, setIndexError] = useState<string | null>(null);
  const [selection, setSelection] = useState<Selection | null>(() => { if (initialSelection) return { ...initialSelection, reload: 0 }; const id = sessionStorage.getItem("toyotascan-investigation"); return !initialCaseId && id ? { id, reload: 0 } : null; });
  const [creating, setCreating] = useState(!!initialCaseId);
  const [originId, setOriginId] = useState(initialCaseId ?? "");
  const [view, setView] = useState<InvestigationView | null>(null);
  const [error, setError] = useState<string | null>(null);
  const refreshCatalogue = () => {
    const id = ++catalogueRequest.current;
    setCatalogueError(null);
    api.get<InvestigationCatalogue>(`${INVESTIGATIONS_API}/catalogue`).then(c => { if (id === catalogueRequest.current) setCatalogue(c); }).catch(e => { if (id === catalogueRequest.current) { setCatalogue(null); setCatalogueError(message(e)); } });
  };
  const refreshIndex = () => {
    const id = ++listing.current;
    setIndexError(null);
    api.get<InvestigationIndex>(INVESTIGATIONS_API).then(i => { if (id === listing.current) setIndex(i); }).catch(e => { if (id === listing.current) setIndexError(message(e)); });
  };
  const refresh = () => { refreshIndex(); refreshCatalogue(); };
  useEffect(() => { refreshIndex(); if (creating) refreshCatalogue(); onConsumed?.(); }, [api]);
  useEffect(() => {
    const id = ++request.current;
    setView(null); setError(null);
    if (!selection || creating) return;
    const path = `${INVESTIGATIONS_API}/${encodeURIComponent(selection.id)}${selection.revision ? `/revisions/${encodeURIComponent(selection.revision)}` : ""}`;
    api.get<InvestigationView>(path).then(result => {
      if (id !== request.current) return;
      selectedRevision(result, selection.id, selection.revision); setView(result);
    }).catch(e => { if (id === request.current) setError(message(e)); });
  }, [api, selection, creating]);
  const open = (id: string, revision?: string) => { request.current++; setView(null); setError(null); setCreating(false); setSelection(s => ({ id, revision, reload: (s?.reload ?? 0) + 1 })); sessionStorage.setItem("toyotascan-investigation", id); };
  const saved = (result: InvestigationView) => { open(result.ledger.head.investigation_id); refreshIndex(); };
  return <div className="view investigation-workspace">
    <div className="investigation-hero"><div><span className="investigation-eyebrow">Reasoning journal · synthetic evidence</span><h2>Diagnostic investigations</h2><p>Keep a question, competing explanations and the evidence that changed your thinking together.</p></div><button type="button" className="button" onClick={refresh}>Refresh investigation catalogue</button></div>
    <div className="investigation-principle"><Badge tone="blue">Operator-reported reasoning</Badge><p>Evidence and interpretation stay separate. Plans are records only; no test, vehicle or shell action can run here. A conclusion does not establish health or repair success.</p></div>
    {view && onWorkspace && <button type="button" className="button primary" onClick={() => onWorkspace(view.ledger.head.investigation_id, view.selected_revision_id)}>Explore this revision in Workspace</button>}
    <div className="investigation-layout"><aside className="investigation-sidebar"><Panel title="Investigation library" sub="Each save adds an attributed, immutable revision.">
      <button type="button" className="button primary" onClick={() => { request.current++; setView(null); setError(null); setSelection(null); setOriginId(""); setCreating(true); refreshCatalogue(); }}>New from a saved case</button>
      {indexError && <Notice tone="red" title="Library unavailable">{indexError}</Notice>}
      {!index && !indexError ? <p role="status">Loading investigations…</p> : !index?.investigations.length ? <p className="investigation-help">No saved investigations yet. Start with a finished drive's saved case.</p> : <ul className="investigation-library">{index.investigations.map(i => <li key={i.investigation_id}><button type="button" aria-pressed={!creating && selection?.id === i.investigation_id} onClick={() => open(i.investigation_id)}><strong>{i.title}</strong><span>{i.scope.configuration.vehicle_ref}</span><span>{readable(i.outcome)} · {i.status} · {i.revision_count} {i.revision_count === 1 ? "revision" : "revisions"}</span></button></li>)}</ul>}
      {!!Object.keys(index?.excluded ?? {}).length && <details><summary>Unavailable investigations</summary><ul>{Object.entries(index!.excluded ?? {}).map(([id, reason]) => <li key={id}>{id}: {reason}</li>)}</ul></details>}
    </Panel></aside><div className="investigation-main">
      {catalogueError && <Notice tone="amber" title="Fresh evidence catalogue unavailable">{catalogueError} Saved revisions remain available. New evidence cannot be selected until the catalogue is refreshed.</Notice>}
      {creating ? catalogue ? <CreateInvestigation key={originId} catalogue={catalogue} originId={originId} onOrigin={setOriginId} onSaved={saved} /> : !catalogueError && <p role="status">Loading eligible saved cases…</p> : error ? <Notice tone="red" title="Investigation could not be loaded">{error}</Notice> : selection ? view ? <InvestigationWorkspace key={`${view.ledger.head.head_id}:${view.selected_revision_id}`} view={view} catalogue={catalogue} onSaved={saved} onRevision={revision => open(selection.id, revision)} onRefresh={() => open(selection.id, selection.revision)} onEdit={refreshCatalogue} /> : <p role="status">Loading the selected investigation…</p> : <Panel title="Start with a question"><p>Save a case in Drive review, then bring its exact evidence into an investigation. Add alternate explanations, distinguish support from contradiction, and leave unknowns explicit.</p></Panel>}
      {catalogue && <details className="investigation-details"><summary>Catalogue eligibility and limitations</summary><ul>{Object.entries(catalogue.excluded ?? {}).map(([id, reason]) => <li key={id}><strong>{id}</strong>: {reason}</li>)}{catalogue.limitations?.map(l => <li key={l}>{l}</li>)}</ul></details>}
    </div></div>
  </div>;
}

function CreateInvestigation({ catalogue, originId, onOrigin, onSaved }: { catalogue: InvestigationCatalogue; originId: string; onOrigin: (id: string) => void; onSaved: (view: InvestigationView) => void }) {
  const origin = catalogue.origins.find(o => o.artifact.ref_id === originId);
  const [partitionId, setPartitionId] = useState(origin?.artifact.partition?.partition_id ?? "");
  const partition = catalogue.partitions.find(p => p.partition_id === partitionId);
  const head = catalogue.maintenance_heads.find(h => h.vehicle_ref === origin?.artifact.vehicle_ref);
  return <><Panel title="Start from a saved case" sub="The original case stays unchanged. This investigation has a fixed vehicle, observed configuration and optional declared group.">
    <label>Origin saved case<select value={originId} onChange={e => onOrigin(e.target.value)}><option value="">Choose an eligible case…</option>{catalogue.origins.map(o => <option key={o.artifact.ref_id} value={o.artifact.ref_id}>{o.legacy_case.title} · {o.artifact.vehicle_ref} · {o.artifact.ref_id}</option>)}</select></label>
    {originId && !origin && <Notice tone="amber" title="Case unavailable for a new investigation">This case is absent from the eligible catalogue. Review the exclusion reasons below; no different case was substituted.</Notice>}
    {origin && <><label>Declared configuration group<select value={partitionId} disabled={!!origin.artifact.partition} onChange={e => setPartitionId(e.target.value)}><option value="">Ungrouped · unassigned sources only</option>{catalogue.partitions.filter(p => origin.artifact.configuration && sameConfiguration(p.configuration, origin.artifact.configuration)).map(p => <option key={p.partition_id} value={p.partition_id}>{p.label}</option>)}</select></label><p className="investigation-help">Choosing a group does not assign recordings. New links must satisfy its declared era and configuration; the server checks boundaries and dependencies on save.</p><ArtifactDetails artifact={origin.artifact} /></>}
  </Panel>{origin && origin.artifact.configuration && (head?.head_id ? <RevisionEditor key={`${artifactKey(origin.artifact)}:${partitionId}:${head.head_id}`} origin={origin} scope={{ configuration: origin.artifact.configuration, partition }} catalogue={catalogue} maintenanceHeadId={head.head_id} onSaved={onSaved} /> : <Notice tone="amber" title="Verified maintenance checkpoint unavailable">Refresh the catalogue before creating an investigation for this vehicle.</Notice>)}</>;
}

function InvestigationWorkspace({ view, catalogue, onSaved, onRevision, onRefresh, onEdit }: { view: InvestigationView; catalogue: InvestigationCatalogue | null; onSaved: (v: InvestigationView) => void; onRevision: (id?: string) => void; onRefresh: () => void; onEdit: () => void }) {
  const revision = selectedRevision(view, view.ledger.head.investigation_id, view.selected_revision_id);
  const latest = revision.revision_id === view.ledger.head.tail_revision_id;
  const [editing, setEditing] = useState(false);
  const [mechanic, setMechanic] = useState(false);
  const blocked = view.context.save_blocked_reason || (!view.context.current_head?.head_id ? "A verified current maintenance head is required before saving." : view.ledger.head.count >= 250 ? "This investigation has reached its 250-revision limit." : null);
  return <>
    <div className="investigation-toolbar"><div className="investigation-toggle" role="group" aria-label="Investigation detail level"><button type="button" aria-pressed={!mechanic} onClick={() => setMechanic(false)}>Owner view</button><button type="button" aria-pressed={mechanic} onClick={() => setMechanic(true)}>Mechanic view</button></div><button type="button" className="button" onClick={onRefresh}>Reload selected revision</button></div>
    <Panel title="Saved revision" sub={`${revision.actor} · entered ${revision.recorded_utc}`}><div className="investigation-revision-heading"><label>Revision to inspect<select value={revision.revision_id} onChange={e => onRevision(e.target.value)}>{[...view.ledger.revisions].reverse().map(r => <option key={r.revision_id} value={r.revision_id}>Revision {r.sequence}{r.revision_id === view.ledger.head.tail_revision_id ? " · latest" : " · historical"} · {r.actor}</option>)}</select></label><Badge tone="blue">{latest ? "Latest committed revision" : "Historical · read-only"}</Badge></div><p><strong>Reason for this revision:</strong> {revision.reason}</p>
      {!latest && <p>Past reasoning is preserved exactly as saved. <button type="button" className="text-button" onClick={() => onRevision()}>Open latest revision to edit</button></p>}
      {mechanic && <div className="investigation-hash"><p>Investigation: {revision.investigation_id}</p><p>Revision: {revision.revision_id}</p><p>Verified head: {view.ledger.head.head_id}</p><p>Previous revision: {revision.previous_revision_id ?? "None · first revision"}</p></div>}
    </Panel>
    <CurrentContext view={view} />
    {editing ? <RevisionEditor view={view} scope={revision.scope} catalogue={catalogue} maintenanceHeadId={view.context.current_head!.head_id!} onSaved={onSaved} onCancel={() => setEditing(false)} /> : <>
      <Panel title={revision.content.title} sub={`${revision.scope.configuration.vehicle_ref} · ${revision.scope.partition?.label ?? "Ungrouped recorded sources"} · synthetic`} actions={latest && <button type="button" className="button primary" disabled={!!blocked} onClick={() => { setEditing(true); onEdit(); }}>Edit as a new revision</button>}>
        <div className="investigation-question"><span className="investigation-eyebrow">Question / symptom</span><p>{revision.content.question}</p></div><div className="investigation-summary"><div><strong>{revision.content.hypotheses?.length ?? 0}</strong><span>hypotheses</span></div><div><strong>{revision.content.evidence?.length ?? 0}</strong><span>linked artifacts</span></div><div><strong>{revision.content.tests?.length ?? 0}</strong><span>test records</span></div><div><strong>{readable(revision.content.outcome?.disposition ?? "unresolved")}</strong><span>{revision.content.status ?? "open"} investigation</span></div></div>
        {blocked && latest && <Notice tone="amber" title="New revision unavailable">{blocked}</Notice>}
      </Panel>
      <Panel title="Competing hypotheses" sub="Stances describe the operator's interpretation of an artifact, not an independent diagnosis.">{!revision.content.hypotheses?.length && <p>No hypotheses recorded.</p>}{revision.content.hypotheses?.map((h, i) => <article className="investigation-card" key={h.hypothesis_id} aria-label={`Saved hypothesis ${i + 1}`}><div className="investigation-card-top"><span className="investigation-number">H{i + 1}</span><Badge tone="blue">{readable(h.disposition ?? "open")}</Badge></div><h4>{h.statement}</h4>{!h.evidence?.length && <p className="investigation-help">No evidence interpretations recorded.</p>}{h.evidence?.map(e => <div className="investigation-interpretation" key={e.evidence_id} data-stance={e.stance}><strong>{STANCES[e.stance]}</strong><span>{revision.content.evidence?.find(a => a.evidence_id === e.evidence_id)?.artifact.label ?? e.evidence_id}</span><p>{e.interpretation}</p></div>)}{mechanic && <p className="investigation-hash">Hypothesis: {h.hypothesis_id}</p>}</article>)}</Panel>
      <Panel title="Planned tests and reported results" sub="Record-only plans. Nothing here initiates an action.">{!revision.content.tests?.length && <p>No test plans recorded.</p>}{revision.content.tests?.map((t, i) => <article className="investigation-card" key={t.test_id} aria-label={`Saved test ${i + 1}`}><div className="investigation-card-top"><span className="investigation-number">T{i + 1}</span><Badge tone="blue">{t.status === "cancelled" ? "Not performed" : readable(t.status ?? "planned")}</Badge></div><h4>{t.plan.title}</h4><p className="investigation-prewrap">{t.plan.description}</p><p><strong>Expected observations:</strong> {t.plan.expected_observations}</p><p className="investigation-help">Addresses: {t.plan.hypothesis_ids.map(id => revision.content.hypotheses?.find(h => h.hypothesis_id === id)?.statement ?? id).join(" · ")}</p>{t.result ? <div className="investigation-result"><strong>{readable(t.result.result)}</strong><p>{t.result.summary}</p><p>Reported by {t.result.reported_by} · {occurrenceLabel(t.result.occurred)}</p><EvidenceNames ids={t.result.evidence_ids ?? []} revision={revision} /></div> : <p className="investigation-help">No reported result. This plan does not imply a test was performed.</p>}{mechanic && <p className="investigation-hash">Exact plan: {t.plan.plan_id}</p>}</article>)}</Panel>
      <Panel title="Reported outcome and open questions"><Badge tone="blue">{readable(revision.content.outcome?.disposition ?? "unresolved")}</Badge><p>{revision.content.outcome?.summary ?? "No outcome recorded."}</p><EvidenceNames ids={revision.content.outcome?.evidence_ids ?? []} revision={revision} /><h4>Still unresolved</h4>{revision.content.unresolved_questions?.length ? <ul>{revision.content.unresolved_questions.map((q, i) => <li key={i}>{q}</li>)}</ul> : <p>No additional questions recorded.</p>}<p className="investigation-help">Closing records the operator's outcome. It does not establish diagnosis, compatibility or causal repair success.</p></Panel>
      <Panel title="Evidence and provenance" sub="Saved links bind exact artifacts. Reopened reasoning uses saved snapshots; current availability is reported separately."><h4>Original legacy case</h4><ArtifactDetails artifact={revision.origin} status={view.context.evidence.find(e => e.evidence_id === "$origin")} expanded={mechanic} />{revision.content.evidence?.map(e => <ArtifactDetails key={e.evidence_id} artifact={e.artifact} status={view.context.evidence.find(s => s.evidence_id === e.evidence_id)} expanded={mechanic} />)}</Panel>
    </>}
  </>;
}

function CurrentContext({ view }: { view: InvestigationView }) {
  const c = view.context;
  const text = { current: "The current verified maintenance head matches this revision's checkpoint.", extended: "Maintenance records were added after this revision. Review the new context without rewriting the saved reasoning.", unavailable: "Current maintenance context is unavailable. Saved reasoning is retained; a new revision cannot be saved yet.", invalid_prefix: "The captured maintenance history cannot be verified as a prefix of the current ledger. Saved reasoning is retained; new saves are blocked." };
  return <Panel title="Current maintenance context" sub="Current context is separate from the selected revision's saved outcome."><Notice tone={c.maintenance_status === "current" ? "blue" : "amber"} title={c.maintenance_status === "current" ? "Checkpoint still current" : "Context needs review"}>{text[c.maintenance_status]}</Notice>{c.warnings?.map((w, i) => <p key={i}>{w}</p>)}{c.evidence.filter(e => e.status !== "verified").map(e => <p className="investigation-availability" key={e.evidence_id}><strong>{e.evidence_id === "$origin" ? "Origin case" : e.evidence_id}: {e.status}.</strong> {e.detail}</p>)}<details className="investigation-details"><summary>Captured and current checkpoint</summary><p className="investigation-hash">Captured: {c.captured_head_id}</p><p className="investigation-hash">Current: {c.current_head?.head_id ?? "Unknown / unavailable"}</p><p>{c.current_head ? `${c.current_head.count} current maintenance audit records.` : "No current ledger count is available."}</p></details></Panel>;
}

function EvidenceNames({ ids, revision }: { ids: string[]; revision: InvestigationRevision }) { return ids.length ? <ul className="investigation-help">{ids.map(id => <li key={id}>{revision.content.evidence?.find(e => e.evidence_id === id)?.artifact.label ?? id}</li>)}</ul> : null; }

function ArtifactDetails({ artifact: a, status, expanded = false }: { artifact: ArtifactSnapshot; status?: InvestigationEvidenceStatus; expanded?: boolean }) {
  return <details className="investigation-artifact" open={expanded || undefined}><summary><span><strong>{a.label}</strong><span>{KINDS[a.kind]} · {a.scope_basis === "vehicle_reported_context" ? "Vehicle-level reported context" : "Recorded configuration"}{status ? ` · currently ${status.status}` : " · saved identity"}</span></span></summary><div className="investigation-artifact-body"><p>{a.vehicle_ref} · {a.configuration?.epoch_id ?? "No observed configuration asserted"} · {a.partition?.label ?? "No declared group captured"}</p>{status && <p>{status.detail}</p>}<p className="investigation-hash">Artifact: {a.ref_id}<br />SHA-256: {a.sha256}</p>{a.spans?.map(s => <div key={`${s.session_id}:${s.connection_epoch}:${s.start_ns}:${s.end_ns}`} className="investigation-span"><strong>{s.session_id}</strong><span>Epoch {s.connection_epoch} · [{s.start_ns / 1e9}, {s.end_ns / 1e9}) s</span><span className="investigation-hash">Raw SHA-256: {s.raw_sha256}</span></div>)}{a.maintenance_entry && <p>{a.maintenance_entry.operation} · {a.maintenance_entry.observation?.description ?? a.maintenance_entry.reason} · entered {a.maintenance_entry.recorded_utc}</p>}{!!a.dependencies?.length && <p className="investigation-help">{a.dependencies.length} exact artifact dependencies captured.</p>}</div></details>;
}

function RevisionEditor({ origin, view, scope, catalogue, maintenanceHeadId, onSaved, onCancel }: { origin?: InvestigationOrigin; view?: InvestigationView; scope: InvestigationScope; catalogue: InvestigationCatalogue | null; maintenanceHeadId: string; onSaved: (v: InvestigationView) => void; onCancel?: () => void }) {
  const { api, notify } = useApp();
  const request = useRequest();
  const revisions = view?.ledger.revisions ?? [];
  const current = view && selectedRevision(view, view.ledger.head.investigation_id, view.selected_revision_id);
  const [draft, setDraft] = useState<EditorDraft>(() => current ? fromContent(current.content) : fromOrigin(origin!));
  const [actor, setActor] = useState("");
  const [reason, setReason] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [stale, setStale] = useState(false);
  const [busy, setBusy] = useState(false);
  const [search, setSearch] = useState("");
  const options = evidenceOptions(catalogue, scope, revisions);
  if (origin && !options.some(a => artifactKey(a) === artifactKey(origin.artifact))) options.unshift(origin.artifact);
  const selectedArtifacts = draft.evidence.map(e => ({ selection: e, artifact: options.find(a => artifactKey(a) === choiceKey(e)) }));
  const change = (next: Partial<EditorDraft>) => setDraft(d => ({ ...d, ...next }));
  const hypothesis = (id: string, next: Partial<InvestigationHypothesis>) => setDraft(d => ({ ...d, hypotheses: d.hypotheses.map(h => h.hypothesis_id === id ? { ...h, ...next } : h) }));
  const test = (id: string, next: Partial<EditorTest>) => setDraft(d => ({ ...d, tests: d.tests.map(t => t.test_id === id ? { ...t, ...next } : t) }));
  const save = async (event: FormEvent) => {
    event.preventDefault(); setError(null);
    let content;
    try { content = buildDraft(draft, revisions); if (!actor.trim() || !reason.trim()) throw new Error("Recorded by and reason for this revision are required."); }
    catch (e) { setError(message(e)); return; }
    const id = ++request.current; setBusy(true);
    try {
      const path = view ? `${INVESTIGATIONS_API}/${view.ledger.head.investigation_id}/revisions` : INVESTIGATIONS_API;
      const body: InvestigationCreate | InvestigationUpdate = view ? { expected_head_id: view.ledger.head.head_id!, expected_maintenance_head_id: maintenanceHeadId, actor, reason, draft: content } : { origin: { kind: "case", ref_id: origin!.artifact.ref_id, expected_sha256: origin!.artifact.sha256 }, partition_id: scope.partition?.partition_id ?? null, expected_maintenance_head_id: maintenanceHeadId, actor, reason, draft: content };
      const result = await api.post<InvestigationView>(path, body);
      if (id !== request.current) return;
      const latest = selectedRevision(result, view?.ledger.head.investigation_id ?? result.ledger.head.investigation_id);
      if (latest.origin.ref_id !== (current?.origin.ref_id ?? origin!.artifact.ref_id) || latest.origin.sha256 !== (current?.origin.sha256 ?? origin!.artifact.sha256) || !sameConfiguration(latest.scope.configuration, scope.configuration) || (latest.scope.partition?.partition_id ?? null) !== (scope.partition?.partition_id ?? null)) throw new Error("The returned revision does not match the saved origin and scope. Reload before continuing.");
      notify("Investigation revision saved"); onSaved(result);
    } catch (e) { if (id === request.current) { setError(message(e)); if (e instanceof ApiError && e.status === 409) setStale(true); } }
    finally { if (id === request.current) setBusy(false); }
  };
  return <form className="investigation-editor" onSubmit={save}>
    <Panel title={view ? "Draft a new revision" : "New investigation"} sub="Nothing is committed until you save. Earlier revisions and original case bytes remain unchanged.">
      {error && <Notice tone="red" title={stale ? "Saved context changed — reload before saving" : "Revision could not be saved"}>{error}{stale && <p>Your draft is still shown. Review it before reloading; no automatic retry or merge was performed.</p>}</Notice>}
      <fieldset disabled={busy || stale}><legend className="sr-only">Investigation question</legend><label>Investigation title<input required maxLength={160} value={draft.title} onChange={e => change({ title: e.target.value })} /></label><label>Question or symptom<textarea required maxLength={3000} value={draft.question} onChange={e => change({ question: e.target.value })} /></label></fieldset>
    </Panel>
    <Panel title="1. Link evidence" sub="One artifact may support one explanation and contradict another. Duplicate artifacts do not add independent evidence."><fieldset disabled={busy || stale}><legend className="sr-only">Linked evidence</legend>
      <p>{draft.evidence.length} / 24 artifacts selected</p><label>Filter available evidence<input type="search" value={search} onChange={e => setSearch(e.target.value)} placeholder="Name, kind or recorded source" /></label>
      <div className="investigation-evidence-picker">{options.filter(a => `${a.label} ${a.ref_id} ${KINDS[a.kind]}`.toLowerCase().includes(search.toLowerCase())).map(a => {
        const selected = draft.evidence.find(e => choiceKey(e) === artifactKey(a));
        const retained = revisions.some(r => r.content.evidence?.some(e => artifactKey(e.artifact) === artifactKey(a)));
        const used = !!selected && evidenceUses(draft, selected.evidence_id);
        const collision = draft.evidence.some(e => e.kind === a.kind && e.ref_id === a.ref_id && choiceKey(e) !== artifactKey(a));
        return <label className="investigation-evidence-choice" key={artifactKey(a)}><input type="checkbox" checked={!!selected} disabled={used || (!selected && (draft.evidence.length >= 24 || collision))} onChange={e => change({ evidence: e.target.checked ? [...draft.evidence, restoredChoice(a, revisions)] : draft.evidence.filter(x => choiceKey(x) !== artifactKey(a)) })} /><span><strong>{a.label}</strong><span>{KINDS[a.kind]} · {a.ref_id}</span><span>{retained ? "Saved snapshot retained" : a.scope_basis === "vehicle_reported_context" ? "Vehicle-level reported context" : "Fresh selection · checked on save"}{used ? " · referenced by reasoning; remove its references first" : ""}{collision ? " · another version of this artifact is selected" : ""}</span></span></label>;
      })}</div>{!options.length && <p>No eligible evidence is currently available.</p>}
      {selectedArtifacts.some(e => !e.artifact) && <Notice tone="amber" title="Some saved evidence is not listed">Its exact selection is retained in the draft; it has not been silently removed.</Notice>}
    </fieldset></Panel>
    <Panel title="2. Compare hypotheses" sub="Saved statements keep their identity. Reformulating creates a new hypothesis; earlier wording stays in the audit."><fieldset disabled={busy || stale}><legend className="sr-only">Hypotheses</legend>
      {draft.hypotheses.map((h, i) => {
        const sealed = revisions.some(r => r.content.hypotheses?.some(old => old.hypothesis_id === h.hypothesis_id));
        const referenced = draft.tests.some(t => t.plan.hypothesis_ids.includes(h.hypothesis_id));
        return <article className="investigation-card" key={h.hypothesis_id} aria-label={`Hypothesis ${i + 1}`}><div className="investigation-card-top"><span className="investigation-number">H{i + 1}</span>{sealed && <span className="investigation-help">Saved statement · identity retained</span>}</div><label>Hypothesis {i + 1} statement<textarea required maxLength={2000} readOnly={sealed} value={h.statement} onChange={e => hypothesis(h.hypothesis_id, { statement: e.target.value })} /></label><label>Hypothesis {i + 1} disposition<select value={h.disposition ?? "open"} onChange={e => hypothesis(h.hypothesis_id, { disposition: e.target.value as InvestigationHypothesis["disposition"] })}>{["open", "supported", "contradicted", "inconclusive", "withdrawn"].map(x => <option key={x} value={x}>{readable(x)}</option>)}</select></label>
          {(h.evidence ?? []).map((link, n) => <div className="investigation-interpretation-editor" key={link.evidence_id}><p><strong>{selectedArtifacts.find(e => e.selection.evidence_id === link.evidence_id)?.artifact?.label ?? link.evidence_id}</strong></p><label>Hypothesis {i + 1} evidence {n + 1} stance<select value={link.stance} onChange={e => hypothesis(h.hypothesis_id, { evidence: h.evidence!.map(x => x.evidence_id === link.evidence_id ? { ...x, stance: e.target.value as typeof x.stance } : x) })}>{Object.entries(STANCES).map(([key, label]) => <option key={key} value={key}>{label}</option>)}</select></label><label>Hypothesis {i + 1} evidence {n + 1} interpretation<textarea required maxLength={1500} value={link.interpretation} onChange={e => hypothesis(h.hypothesis_id, { evidence: h.evidence!.map(x => x.evidence_id === link.evidence_id ? { ...x, interpretation: e.target.value } : x) })} /></label><button type="button" className="text-button" onClick={() => hypothesis(h.hypothesis_id, { evidence: h.evidence!.filter(x => x.evidence_id !== link.evidence_id) })}>Remove interpretation {n + 1} from hypothesis {i + 1}</button></div>)}
          <label>Add evidence to hypothesis {i + 1}<select value="" onChange={e => { if (e.target.value) hypothesis(h.hypothesis_id, { evidence: [...h.evidence ?? [], { evidence_id: e.target.value, stance: "neutral", interpretation: "" }] }); }}><option value="">Choose linked evidence…</option>{selectedArtifacts.filter(e => !h.evidence?.some(x => x.evidence_id === e.selection.evidence_id)).map(e => <option key={e.selection.evidence_id} value={e.selection.evidence_id}>{e.artifact?.label ?? e.selection.ref_id}</option>)}</select></label>
          <div className="investigation-actions">{sealed && <button type="button" className="button" disabled={draft.hypotheses.length >= 12} onClick={() => change({ hypotheses: [...draft.hypotheses.map(x => x.hypothesis_id === h.hypothesis_id ? { ...x, disposition: "withdrawn" as const } : x), { hypothesis_id: localId("h"), statement: h.statement, disposition: "open", evidence: [] }] })}>Reformulate hypothesis {i + 1}</button>}<button type="button" className="text-button" disabled={referenced} onClick={() => change({ hypotheses: draft.hypotheses.filter(x => x.hypothesis_id !== h.hypothesis_id) })}>Remove hypothesis {i + 1} from this draft</button>{referenced && <span className="investigation-help">A test plan still references this hypothesis.</span>}</div>
        </article>;
      })}<button type="button" className="button" disabled={draft.hypotheses.length >= 12} onClick={() => change({ hypotheses: [...draft.hypotheses, { hypothesis_id: localId("h"), statement: "", disposition: "open", evidence: [] }] })}>Add hypothesis</button>
    </fieldset></Panel>
    <Panel title="3. Record planned tests" sub="Save a plan first. A later revision can report observations, an inconclusive result, or that it was not performed."><fieldset disabled={busy || stale}><legend className="sr-only">Test plans</legend>
      {draft.tests.map((t, i) => <TestEditor key={t.test_id} test={t} index={i} hypotheses={draft.hypotheses} evidence={selectedArtifacts.map(e => ({ id: e.selection.evidence_id, label: e.artifact?.label ?? e.selection.ref_id }))} sealed={revisions.some(r => r.content.tests?.some(old => old.test_id === t.test_id))} onChange={next => test(t.test_id, next)} onRemove={() => change({ tests: draft.tests.filter(x => x.test_id !== t.test_id) })} />)}
      <button type="button" className="button" disabled={draft.tests.length >= 12 || !draft.hypotheses.length} onClick={() => change({ tests: [...draft.tests, { test_id: localId("t"), status: "planned", result: null, plan: { title: "", description: "", expected_observations: "", hypothesis_ids: [], execution_allowed: false } }] })}>Add test plan</button>{!draft.hypotheses.length && <p className="investigation-help">Add a hypothesis before planning a test.</p>}
    </fieldset></Panel>
    <Panel title="4. State the outcome" sub="Unknown and inconclusive outcomes are useful records. Conclusions are explicitly operator-reported."><fieldset disabled={busy || stale}><legend className="sr-only">Outcome</legend><div className="investigation-field-row"><label>Outcome disposition<select value={draft.outcome.disposition} onChange={e => change({ outcome: { ...draft.outcome, disposition: e.target.value as EditorDraft["outcome"]["disposition"] } })}><option value="unresolved">Unresolved</option><option value="inconclusive">Inconclusive</option><option value="reported_conclusion">Operator-reported conclusion</option></select></label><label>Investigation status<select value={draft.status} onChange={e => change({ status: e.target.value as EditorDraft["status"] })}><option value="open">Open</option><option value="closed">Closed with explicit outcome</option></select></label></div><label>Outcome summary<textarea required maxLength={3000} value={draft.outcome.summary} onChange={e => change({ outcome: { ...draft.outcome, summary: e.target.value } })} /></label><EvidenceChecks label="Outcome evidence" options={selectedArtifacts.map(e => ({ id: e.selection.evidence_id, label: e.artifact?.label ?? e.selection.ref_id }))} selected={draft.outcome.evidence_ids} onChange={ids => change({ outcome: { ...draft.outcome, evidence_ids: ids } })} />
      {draft.unresolved_questions.map((q, i) => <div className="investigation-unresolved" key={i}><label>Unresolved question {i + 1}<textarea required maxLength={1000} value={q} onChange={e => change({ unresolved_questions: draft.unresolved_questions.map((s, n) => n === i ? e.target.value : s) })} /></label><button type="button" className="text-button" onClick={() => change({ unresolved_questions: draft.unresolved_questions.filter((_, n) => n !== i) })}>Remove question {i + 1}</button></div>)}<button type="button" className="button" disabled={draft.unresolved_questions.length >= 12} onClick={() => change({ unresolved_questions: [...draft.unresolved_questions, ""] })}>Add unresolved question</button>
    </fieldset></Panel>
    <Panel title="Save an attributed revision"><fieldset disabled={busy || stale}><legend className="sr-only">Revision attribution</legend><label>Recorded by<input required maxLength={120} value={actor} onChange={e => setActor(e.target.value)} autoComplete="name" /></label><label>Reason for this revision<textarea required maxLength={2000} value={reason} onChange={e => setReason(e.target.value)} /></label><p className="investigation-help">This save checks the investigation head and the reviewed maintenance checkpoint together. A conflict requires reloading and reviewing the current context.</p><div className="investigation-actions"><button className="button primary" disabled={busy || stale}>{busy ? "Saving revision…" : view ? "Save new revision" : "Create investigation"}</button>{onCancel && <button type="button" className="button" onClick={onCancel}>Discard draft</button>}</div></fieldset></Panel>
  </form>;
}

function EvidenceChecks({ label, options, selected, onChange }: { label: string; options: { id: string; label: string }[]; selected: string[]; onChange: (ids: string[]) => void }) { return <fieldset className="investigation-checks"><legend>{label}</legend>{options.length ? options.map(e => <label key={e.id}><input type="checkbox" checked={selected.includes(e.id)} onChange={event => onChange(event.target.checked ? [...selected, e.id] : selected.filter(id => id !== e.id))} /><span>{e.label}</span></label>) : <p className="investigation-help">No linked evidence selected.</p>}</fieldset>; }

function TestEditor({ test: t, index: i, hypotheses, evidence, sealed, onChange, onRemove }: { test: EditorTest; index: number; hypotheses: InvestigationHypothesis[]; evidence: { id: string; label: string }[]; sealed: boolean; onChange: (next: Partial<EditorTest>) => void; onRemove: () => void }) {
  const updatePlan = (next: Partial<EditorTest["plan"]>) => onChange({ plan: { ...t.plan, ...next } });
  const result = t.result;
  return <article className="investigation-card" aria-label={`Test plan ${i + 1}`}><div className="investigation-card-top"><span className="investigation-number">T{i + 1}</span><Badge tone="blue">Record only</Badge></div><label>Test {i + 1} title<input required maxLength={160} readOnly={sealed} value={t.plan.title} onChange={e => updatePlan({ title: e.target.value })} /></label><label>Test {i + 1} plan<textarea required maxLength={2500} readOnly={sealed} value={t.plan.description} onChange={e => updatePlan({ description: e.target.value })} /></label><label>Test {i + 1} expected observations<textarea required maxLength={2000} readOnly={sealed} value={t.plan.expected_observations} onChange={e => updatePlan({ expected_observations: e.target.value })} /></label><fieldset className="investigation-checks" disabled={sealed}><legend>Test {i + 1} hypotheses</legend>{hypotheses.map(h => <label key={h.hypothesis_id}><input type="checkbox" checked={t.plan.hypothesis_ids.includes(h.hypothesis_id)} onChange={e => updatePlan({ hypothesis_ids: e.target.checked ? [...t.plan.hypothesis_ids, h.hypothesis_id] : t.plan.hypothesis_ids.filter(id => id !== h.hypothesis_id) })} /><span>{h.statement || "Untitled hypothesis"}</span></label>)}</fieldset>
    {sealed ? <><p className="investigation-help">This saved plan is fixed. To change its procedure or hypotheses, add a new test plan.</p><label>Test {i + 1} report<select value={t.status === "planned" ? "planned" : result?.result ?? "planned"} onChange={e => {
      const value = e.target.value;
      if (value === "planned") onChange({ status: "planned", result: null });
      else onChange({ status: value === "not_performed" ? "cancelled" : "reported", result: { plan_id: t.plan.plan_id!, summary: result?.summary ?? "", reported_by: result?.reported_by ?? "", occurred: result?.occurred ?? { precision: "unknown" }, evidence_ids: result?.evidence_ids ?? [], result: value as NonNullable<EditorTest["result"]>["result"] } });
    }}><option value="planned">Planned · no result</option><option value="reported_observation">Reported observation · evidence required</option><option value="inconclusive">Inconclusive result</option><option value="not_performed">Not performed · cancelled</option></select></label></> : <p className="investigation-help">Save this plan before recording a result. It will receive an exact plan ID.</p>}
    {result && <div className="investigation-result"><label>Test {i + 1} result summary<textarea required maxLength={2500} value={result.summary} onChange={e => onChange({ result: { ...result, summary: e.target.value } })} /></label><label>Test {i + 1} result reported by<input required maxLength={120} value={result.reported_by} onChange={e => onChange({ result: { ...result, reported_by: e.target.value } })} /></label><label>Test {i + 1} occurrence precision<select value={result.occurred.precision} onChange={e => onChange({ result: { ...result, occurred: { precision: e.target.value as Occurrence["precision"] } } })}><option value="unknown">Unknown</option><option value="date">Date only · time and timezone unknown</option><option value="instant">Exact reported instant with timezone</option></select></label>{result.occurred.precision === "date" && <label>Test {i + 1} occurrence date<input required type="date" value={result.occurred.date ?? ""} onChange={e => onChange({ result: { ...result, occurred: { precision: "date", date: e.target.value } } })} /></label>}{result.occurred.precision === "instant" && <label>Test {i + 1} occurrence instant<input required value={result.occurred.instant_utc ?? ""} placeholder="2026-01-01T12:00:00Z" onChange={e => onChange({ result: { ...result, occurred: { precision: "instant", instant_utc: e.target.value } } })} /></label>}<EvidenceChecks label={`Test ${i + 1} result evidence`} options={evidence} selected={result.evidence_ids ?? []} onChange={ids => onChange({ result: { ...result, evidence_ids: ids } })} /></div>}
    <button type="button" className="text-button" onClick={onRemove}>Remove test {i + 1} from this draft</button>
  </article>;
}
