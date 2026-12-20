import { useEffect, useRef, useState, type FormEvent } from "react";
import { ApiError } from "../api";
import { useApp } from "../context";
import { Badge, Notice, Panel } from "../components/ui";
import type { MaintenanceCatalogue } from "../generated/maintenance-catalogue";
import type { MaintenanceContext } from "../generated/maintenance-context";
import type { MaintenanceMutation, ObservationInput } from "../generated/maintenance-mutation";
import type { MaintenanceEntry, MaintenanceEvidence, MaintenanceItem, MaintenanceObservation, MaintenanceView } from "../generated/maintenance-view";
import type { TransitionRequest } from "../generated/maintenance-transition-request";
import type { TransitionPreview } from "../generated/maintenance-transition-preview";
import type { TransitionAccept } from "../generated/maintenance-transition-accept";
import { candidateKey, utcLabel } from "./historyView";
import { buildObservation, EFFECTS, evidenceKey, instantNs, KINDS, MAINTENANCE_API, observationDraft, occurrenceLabel, previewMatches, quantityLabel, timelineGroups, toSelection, viewMatches, type ObservationDraft, type QuantityDraft } from "./maintenanceView";

function useRequest() {
  const request = useRef(0);
  useEffect(() => () => { request.current++; }, []);
  return request;
}
const vehiclePath = (vehicle: string) => `${MAINTENANCE_API}/vehicles/${encodeURIComponent(vehicle)}`;
const message = (e: unknown) => (e as Error).message;
const conflict = (e: unknown) => e instanceof ApiError && e.status === 409;

export function MaintenanceHistory() {
  const { api } = useApp();
  const request = useRequest();
  const [data, setData] = useState<{ catalogue: MaintenanceCatalogue; revision: number } | null>(null);
  const [vehicle, setVehicle] = useState(() => sessionStorage.getItem("toyotascan-maintenance-vehicle") ?? "");
  const [error, setError] = useState<string | null>(null);
  const refresh = () => {
    const id = ++request.current;
    setData(null); setError(null);
    api.get<MaintenanceCatalogue>(`${MAINTENANCE_API}/catalogue`).then(catalogue => {
      if (id !== request.current) return;
      setData({ catalogue, revision: id });
      setVehicle(current => catalogue.vehicles.some(v => v.vehicle_ref === current) ? current : catalogue.vehicles.length === 1 ? catalogue.vehicles[0].vehicle_ref : "");
    }).catch(e => { if (id === request.current) setError(message(e)); });
  };
  useEffect(refresh, [api]);
  return <div className="view maintenance-workspace">
    <div className="maintenance-hero"><div><span className="maintenance-eyebrow">Recorded context · synthetic workspace</span><h2>Maintenance history</h2><p>Keep observations, work and supporting evidence together. Preserve what was known when each result was saved.</p></div><button type="button" className="button" onClick={refresh}>Refresh maintenance</button></div>
    <div className="maintenance-principle"><Badge tone="blue">An auditable record</Badge><p>Reported work provides context. Timing alone does not show that a repair caused a measured change or that a battery is healthy.</p></div>
    {error ? <Notice tone="red" title="Maintenance catalogue unavailable">{error}</Notice> : !data ? <p role="status">Loading vehicles and evidence…</p> : <>
      <Panel title="Choose a vehicle" sub="Entries and configuration transitions stay with this pseudonym."><label className="maintenance-vehicle">Maintenance vehicle<select value={vehicle} onChange={e => { setVehicle(e.target.value); sessionStorage.setItem("toyotascan-maintenance-vehicle", e.target.value); }}><option value="">Choose a recorded vehicle…</option>{data.catalogue.vehicles.map(v => <option key={v.vehicle_ref} value={v.vehicle_ref}>{v.label} · {v.vehicle_ref}</option>)}</select></label></Panel>
      {vehicle ? <VehicleMaintenance key={`${data.revision}:${vehicle}`} vehicle={vehicle} catalogue={data.catalogue} /> : <p className="maintenance-empty">Select a vehicle to view its timeline or add an entry.</p>}
      <details className="maintenance-details"><summary>Evidence availability and catalogue limitations</summary><ul>{Object.entries(data.catalogue.excluded).map(([ref, reason]) => <li key={ref}><strong>{ref}</strong>: {reason}</li>)}{data.catalogue.limitations?.map((l, i) => <li key={i}>{l}</li>)}</ul></details>
    </>}
  </div>;
}

function VehicleMaintenance({ vehicle, catalogue }: { vehicle: string; catalogue: MaintenanceCatalogue }) {
  const { api } = useApp();
  const request = useRequest();
  const [view, setView] = useState<MaintenanceView | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    const id = ++request.current;
    api.get<MaintenanceView>(vehiclePath(vehicle)).then(result => {
      if (id !== request.current) return;
      if (!viewMatches(result, vehicle)) throw new Error("The returned ledger does not match this vehicle. Refresh maintenance.");
      setView(result);
    }).catch(e => { if (id === request.current) setError(message(e)); });
  }, [api, vehicle]);
  return error ? <Notice tone="red" title="Vehicle history unavailable">{error}</Notice> : !view ? <p role="status">Loading this vehicle’s maintenance ledger…</p> : <LedgerWorkspace key={view.ledger.head.head_id} view={view} catalogue={catalogue} vehicle={vehicle} onSaved={setView} />;
}

type Editor = { kind: "create" } | { kind: "correct" | "retract"; item: MaintenanceItem } | { kind: "transition" };
function LedgerWorkspace({ view, catalogue, vehicle, onSaved }: { view: MaintenanceView; catalogue: MaintenanceCatalogue; vehicle: string; onSaved: (view: MaintenanceView) => void }) {
  const [mode, setMode] = useState<"owner" | "mechanic">("owner");
  const [audit, setAudit] = useState(false);
  const [editor, setEditor] = useState<Editor>({ kind: "create" });
  const [version, setVersion] = useState(0);
  const editorRef = useRef<HTMLDivElement>(null);
  const edit = (next: Editor) => { setEditor(next); setVersion(v => v + 1); editorRef.current?.scrollIntoView?.({ block: "start", behavior: "smooth" }); };
  const active = view.ledger.items.filter(item => item.status === "active");
  return <>
    {view.warnings?.map((warning, i) => <Notice key={i} tone="amber" title="Current history context">{warning}</Notice>)}
    <div className="maintenance-toolbar"><div className="maintenance-toggle" role="group" aria-label="Detail level"><button type="button" aria-pressed={mode === "owner"} onClick={() => setMode("owner")}>Owner view</button><button type="button" aria-pressed={mode === "mechanic"} onClick={() => setMode("mechanic")}>Mechanic view</button></div><span>{active.length} active {active.length === 1 ? "entry" : "entries"} · {view.ledger.head.count} audit records · {view.ledger.transition_ids.length} transitions</span><button type="button" className="button" onClick={() => edit({ kind: "create" })}>New entry</button></div>
    <div className="maintenance-layout"><Panel title="Vehicle timeline" sub="Occurrence is reported separately from entry time. Date-only entries have no known time or timezone.">
      <div className="maintenance-toggle" role="group" aria-label="Timeline view"><button type="button" aria-pressed={!audit} onClick={() => setAudit(false)}>Current entries</button><button type="button" aria-pressed={audit} onClick={() => setAudit(true)}>Audit history</button></div>
      {!view.ledger.entries.length && <div className="maintenance-empty"><h4>No maintenance entries yet</h4><p>Add an observation or work record. Unknown dates and quantities can remain unknown.</p></div>}
      {audit ? <ol className="maintenance-audit">{[...view.ledger.entries].reverse().map(entry => <li key={entry.entry_id}><AuditEntry entry={entry} view={view} mechanic={mode === "mechanic"} /></li>)}</ol> : <div className="maintenance-timeline">{timelineGroups(view.ledger.items).map(([day, items]) => <section key={day} aria-label={`Occurrences: ${day}`}><h4 className="maintenance-day">{day}</h4>{items.map(item => <article className="maintenance-card" data-status={item.status} key={item.root_entry_id} aria-label={item.observation.description}>
        <div className="maintenance-card-heading"><Badge tone="blue">{KINDS[item.observation.kind]}</Badge><span>{item.status === "retracted" ? "Retracted · retained in audit" : item.revision_ids.length > 1 ? `Corrected · ${item.revision_ids.length} records` : "Current entry"}</span></div>
        <ObservationDetails observation={item.observation} view={view} mechanic={mode === "mechanic"} />
        <p className="maintenance-recorded">Latest entry: {item.latest_recorded_utc} · {item.last_actor}</p>
        {!!item.transition_entry_ids?.length && <Notice tone="amber" title="Configuration transition retained">A transition was accepted from this record. Later corrections or retractions do not undo that historical transition.</Notice>}
        {mode === "mechanic" && <p className="maintenance-hash mono">Current entry ID: {item.current_entry_id}</p>}
        {item.status === "active" && <div className="maintenance-actions"><button type="button" className="button" onClick={() => edit({ kind: "correct", item })}>Correct entry</button><button type="button" className="button" onClick={() => edit({ kind: "retract", item })}>Retract entry</button></div>}
      </article>)}</section>)}</div>}
      <details className="maintenance-details"><summary>Ledger integrity and limitations</summary><p className="maintenance-hash mono">Head: {view.ledger.head.head_id}</p><p>The current ledger is checked as a complete ordered record. A coherent rollback of the entire ledger and head cannot be detected without an independent checkpoint. Entry timestamps come from this server’s clock.</p><ul>{view.ledger.limitations?.map((l, i) => <li key={i}>{l}</li>)}</ul></details>
    </Panel><div ref={editorRef} className="maintenance-editor-column">
      {editor.kind === "transition" ? <TransitionEditor key={version} vehicle={vehicle} view={view} catalogue={catalogue} onSaved={onSaved} onCancel={() => edit({ kind: "create" })} /> : <EntryEditor key={version} editor={editor} vehicle={vehicle} view={view} catalogue={catalogue} onSaved={onSaved} />}
      {editor.kind !== "transition" && <Panel title="A configuration change?" sub="Keep before and after recordings in separately declared groups."><p>Report the work first, then review an explicit transition. Existing references, comparisons and source assignments stay as saved.</p><button type="button" className="button" disabled={!active.some(i => i.observation.configuration_effect === "reported_change")} onClick={() => edit({ kind: "transition" })}>Review a configuration transition</button><p className="maintenance-help">Available after an active entry reports a configuration change. A date-only observation does not establish the transition time.</p></Panel>}
    </div></div>
  </>;
}

function ObservationDetails({ observation: o, view, mechanic }: { observation: MaintenanceObservation; view: MaintenanceView; mechanic: boolean }) {
  return <><h4 className="maintenance-description">{o.description}</h4><p className="maintenance-occurrence">Occurred: {occurrenceLabel(o.occurred)}</p><dl className="maintenance-facts"><div><dt>Reported source</dt><dd>{o.source}</dd></div><div><dt>Odometer</dt><dd>{quantityLabel(o.odometer)}</dd></div>{o.quantities?.map(q => <div key={q.name}><dt>{q.name}</dt><dd>{quantityLabel(q.quantity)}</dd></div>)}{o.components?.length ? <div><dt>Components</dt><dd>{o.components.join(", ")}</dd></div> : null}<div><dt>Configuration</dt><dd>{EFFECTS[o.configuration_effect ?? "not_assessed"]}</dd></div></dl>
    {o.expected_change && <p className="maintenance-help">Reported expectation (unverified): {o.expected_change}</p>}
    <EvidenceLinks evidence={o.evidence ?? []} view={view} mechanic={mechanic} />
  </>;
}

function EvidenceLinks({ evidence, view, mechanic }: { evidence: MaintenanceEvidence[]; view: MaintenanceView; mechanic: boolean }) {
  const { goTo } = useApp();
  if (!evidence.length) return <p className="maintenance-help">No supporting evidence linked.</p>;
  return <ul className="maintenance-evidence" aria-label="Linked evidence">{evidence.map(e => {
    const availability = view.evidence_availability?.find(a => evidenceKey(a.evidence) === evidenceKey(e));
    return <li key={evidenceKey(e)}><div><strong>{e.kind} · {e.label}</strong><span data-unavailable={availability?.status !== "verified"}>Current availability: {availability?.status === "verified" ? "exact linked content verified" : availability?.status ?? "not checked"}{availability?.reason ? ` · ${availability.reason}` : ""}</span></div>
      {e.kind === "recording" && availability?.status === "verified" && <button type="button" className="button" onClick={() => { sessionStorage.setItem("toyotascan-review-session", e.ref_id); goTo("drive"); }}>Open recording</button>}
      <details className="maintenance-details" open={mechanic}><summary>Evidence identity</summary><p className="maintenance-hash mono">ID: {e.ref_id}<br />Bound SHA-256: {e.sha256}<br />Configuration: {e.configuration_epoch_id}</p><p>Historical link · {e.source_kind ?? "synthetic"} · {e.vehicle_ref}</p></details></li>;
  })}</ul>;
}

function AuditEntry({ entry: e, view, mechanic }: { entry: MaintenanceEntry; view: MaintenanceView; mechanic: boolean }) {
  return <article className="maintenance-card" aria-label={`Audit record ${e.sequence}`}><div className="maintenance-card-heading"><Badge tone={e.operation === "transition" ? "amber" : "blue"}>#{e.sequence} · {e.operation}</Badge><span>{e.actor}</span></div><p className="maintenance-recorded">Recorded: {e.recorded_utc}</p>{e.reason && <p>Reason: {e.reason}</p>}{e.observation && <ObservationDetails observation={e.observation} view={view} mechanic={mechanic} />}{e.operation === "retract" && <p>The target entry remains in the audit history; its observation is no longer current.</p>}{e.transition && <><h4>{e.transition.from_partition.label} → {e.transition.new_partition.label}</h4><p>Declared boundary: {e.transition.request.effective_at_utc}</p><p>{e.transition.request.rationale}</p><p>Preserving historical results: {e.preserve_historical_results_acknowledged === true ? "explicitly acknowledged" : "acknowledgment unavailable"}</p>{e.transition.warnings?.map((w, i) => <p key={i} className="maintenance-help">{w}</p>)}</>}{mechanic && <p className="maintenance-hash mono">Entry: {e.entry_id}{e.target_entry_id && <><br />Target: {e.target_entry_id}</>}<br />Previous head: {e.previous_head_id}</p>}</article>;
}

function QuantityFields({ name, value, onChange, odometer = false }: { name: string; value: QuantityDraft; onChange: (q: QuantityDraft) => void; odometer?: boolean }) {
  const numeric = value.basis === "measured" || value.basis === "estimated";
  return <div className="maintenance-quantity"><label>{name} basis<select value={value.basis} onChange={e => onChange({ ...value, basis: e.target.value as QuantityDraft["basis"], value: ["unknown", "not_recorded"].includes(e.target.value) ? "" : value.value })}>{odometer && <option value="not_recorded">Not recorded</option>}<option value="unknown">Unknown</option><option value="measured">Measured</option><option value="estimated">Estimated</option></select></label><label>{name} value<input type="number" step="any" min={odometer ? "0" : undefined} value={value.value} disabled={!numeric} onChange={e => onChange({ ...value, value: e.target.value })} placeholder={numeric ? "Enter value" : "Unknown / not recorded"} /></label><label>{name} unit{odometer ? <select value={value.unit} onChange={e => onChange({ ...value, unit: e.target.value })}><option value="km">km</option><option value="mi">mi</option></select> : <input value={value.unit} maxLength={24} onChange={e => onChange({ ...value, unit: e.target.value })} placeholder="e.g. L, V, °C" />}</label></div>;
}

function EvidencePicker({ draft, onChange, catalogue, view, original }: { draft: ObservationDraft; onChange: (d: ObservationDraft) => void; catalogue: MaintenanceCatalogue; view: MaintenanceView; original?: MaintenanceObservation }) {
  const vehicle = view.ledger.head.vehicle_ref;
  const all = new Map<string, MaintenanceEvidence>();
  for (const e of [...(original?.evidence ?? []), ...catalogue.evidence.filter(e => e.vehicle_ref === vehicle)]) all.set(evidenceKey(e), e);
  return <details className="maintenance-details"><summary>Link recorded evidence ({draft.evidence.length} selected)</summary><p className="maintenance-help">Links bind the exact content hash. A correction retains its existing links until you explicitly remove them.</p><div className="maintenance-evidence-picker">{[...all.values()].map(e => {
    const key = evidenceKey(e), selected = draft.evidence.some(s => evidenceKey(s) === key), available = catalogue.evidence.some(c => evidenceKey(c) === key);
    const status = view.evidence_availability?.find(a => evidenceKey(a.evidence) === key);
    return <label className="maintenance-check" key={key}><input type="checkbox" checked={selected} disabled={!selected && (!available || draft.evidence.length >= 20)} onChange={() => onChange({ ...draft, evidence: selected ? draft.evidence.filter(s => evidenceKey(s) !== key) : [...draft.evidence, toSelection(e)] })} /><span><strong>{e.kind} · {e.label}</strong><span>{e.ref_id}{!available ? ` · ${status?.status ?? "unavailable"}; preserved historical link` : " · available"}</span><span className="mono maintenance-hash">SHA-256 {e.sha256}</span></span></label>;
  })}{!all.size && <p>No eligible evidence is currently available for this vehicle.</p>}</div></details>;
}

function EntryEditor({ editor, vehicle, view, catalogue, onSaved }: { editor: Exclude<Editor, { kind: "transition" }>; vehicle: string; view: MaintenanceView; catalogue: MaintenanceCatalogue; onSaved: (view: MaintenanceView) => void }) {
  const { api, notify } = useApp();
  const request = useRequest();
  const original = editor.kind === "create" ? undefined : editor.item.observation;
  const [draft, setDraft] = useState(() => observationDraft(original));
  const [actor, setActor] = useState("");
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [stale, setStale] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const change = <K extends keyof ObservationDraft>(key: K, value: ObservationDraft[K]) => setDraft(d => ({ ...d, [key]: value }));
  async function save(event: FormEvent) {
    event.preventDefault(); if (busy || stale) return;
    const generation = ++request.current;
    setError(null);
    try {
      if (!actor.trim()) throw new Error("Name the person recording this entry.");
      if (editor.kind !== "create" && !reason.trim()) throw new Error("Explain this correction or retraction.");
      const body: MaintenanceMutation = { expected_head_id: view.ledger.head.head_id!, operation: editor.kind, actor: actor.trim(), ...(editor.kind === "create" ? {} : { target_entry_id: editor.item.current_entry_id, reason: reason.trim() }), ...(editor.kind === "retract" ? {} : { observation: buildObservation(draft) }) };
      setBusy(true);
      const result = await api.post<MaintenanceView>(`${vehiclePath(vehicle)}/entries`, body);
      if (generation !== request.current) return;
      if (!viewMatches(result, vehicle) || result.ledger.head.count !== view.ledger.head.count + 1 || result.ledger.entries.at(-1)?.previous_head_id !== body.expected_head_id) throw new Error("The saved ledger differs from this edit. Refresh maintenance to inspect the current record.");
      onSaved(result); notify("Maintenance audit record saved");
    } catch (e) { if (generation === request.current) { setStale(conflict(e)); setError(message(e)); } }
    finally { if (generation === request.current) setBusy(false); }
  }
  const title = editor.kind === "create" ? "Add a maintenance entry" : editor.kind === "correct" ? "Correct an entry" : "Retract an entry";
  return <Panel title={title} sub={editor.kind === "create" ? "Record what is known; leave missing information explicit." : "Append a new audit record. The original remains unchanged."}>
    <form className="maintenance-form" onSubmit={event => void save(event)}><fieldset disabled={busy || stale}>
      {editor.kind !== "create" && <div className="maintenance-edit-target"><strong>Selected record</strong><p>{original?.description}</p><p className="maintenance-help">{occurrenceLabel(original!.occurred)}</p></div>}
      {editor.kind !== "retract" && <>
        <div className="maintenance-fields"><label>Entry type<select value={draft.kind} onChange={e => change("kind", e.target.value as ObservationInput["kind"])}>{Object.entries(KINDS).map(([value, label]) => <option key={value} value={value}>{label}</option>)}</select></label><label>Reported source<select value={draft.source} onChange={e => change("source", e.target.value as ObservationInput["source"])}><option value="owner">Owner</option><option value="mechanic">Mechanic</option><option value="invoice">Invoice</option><option value="import">Import</option></select></label></div>
        <label>Work or observation<textarea value={draft.description} maxLength={2000} required rows={3} onChange={e => change("description", e.target.value)} placeholder="Describe the observation or work performed." /></label>
        <div className="maintenance-fields"><label>Occurrence precision<select value={draft.precision} onChange={e => change("precision", e.target.value as ObservationDraft["precision"])}><option value="unknown">Unknown</option><option value="date">Date only</option><option value="instant">Date, time and timezone</option></select></label>{draft.precision === "date" && <label>Occurrence date<input type="date" value={draft.date} required onChange={e => change("date", e.target.value)} /></label>}{draft.precision === "instant" && <label>Occurrence instant (with timezone)<input value={draft.instant} required onChange={e => change("instant", e.target.value)} placeholder="2026-02-01T09:00:00-10:00" /></label>}</div>
        <p className="maintenance-help">The server records entry time separately. Adding a past observation never changes a saved result.</p>
        <QuantityFields name="Odometer" odometer value={draft.odometer} onChange={q => change("odometer", q)} />
        <label>Components (comma separated)<input value={draft.components} onChange={e => change("components", e.target.value)} placeholder="Required for repairs and replacements" /></label>
        <label>Configuration effect<select value={draft.effect} onChange={e => change("effect", e.target.value as ObservationDraft["effect"])}>{Object.entries(EFFECTS).map(([value, label]) => <option key={value} value={value}>{label}</option>)}</select></label>
        <details className="maintenance-details"><summary>Additional quantities and reported expectation</summary>{draft.quantities.map((q, i) => <div className="maintenance-quantity-row" key={i}><label>Quantity {i + 1} name<input value={q.name} maxLength={80} onChange={e => change("quantities", draft.quantities.map((item, n) => n === i ? { ...item, name: e.target.value } : item))} /></label><QuantityFields name={`Quantity ${i + 1}`} value={q.quantity} onChange={quantity => change("quantities", draft.quantities.map((item, n) => n === i ? { ...item, quantity } : item))} /><button type="button" className="button" onClick={() => change("quantities", draft.quantities.filter((_, n) => n !== i))}>Remove quantity {i + 1}</button></div>)}<button type="button" className="button" disabled={draft.quantities.length >= 12} onClick={() => change("quantities", [...draft.quantities, { name: "", quantity: { basis: "unknown", value: "", unit: "" } }])}>Add a quantity</button><label>Expected change (unverified hypothesis)<textarea rows={2} maxLength={500} value={draft.expected} onChange={e => change("expected", e.target.value)} /></label></details>
        <EvidencePicker draft={draft} onChange={setDraft} catalogue={catalogue} view={view} original={original} />
      </>}
      <label>Recorded by<input value={actor} required maxLength={120} onChange={e => setActor(e.target.value)} autoComplete="off" /></label>
      {editor.kind !== "create" && <label>{editor.kind === "correct" ? "Correction reason" : "Retraction reason"}<textarea value={reason} required maxLength={1000} rows={2} onChange={e => setReason(e.target.value)} /></label>}
      <button type="submit" className="button primary">{busy ? "Saving audit record…" : editor.kind === "create" ? "Save entry" : editor.kind === "correct" ? "Save correction" : "Append retraction"}</button>
    </fieldset>{error && <Notice tone="red" title={stale ? "History changed — refresh required" : "Entry could not be saved"}>{error}{stale && <p>Use Refresh maintenance, inspect the current entries, then start a new edit. Nothing is retried automatically.</p>}</Notice>}</form>
  </Panel>;
}

function TransitionEditor({ vehicle, view, catalogue, onSaved, onCancel }: { vehicle: string; view: MaintenanceView; catalogue: MaintenanceCatalogue; onSaved: (view: MaintenanceView) => void; onCancel: () => void }) {
  const { api, notify } = useApp();
  const generation = useRequest();
  const triggers = view.ledger.items.filter(i => i.status === "active" && i.observation.configuration_effect === "reported_change");
  const transitions = view.ledger.entries.flatMap(e => e.transition ? [e.transition] : []);
  const groups = [...new Map([...catalogue.partitions, ...transitions.flatMap(t => [t.from_partition, t.new_partition])].filter(g => g.configuration.vehicle_ref === vehicle).map(g => [g.partition_id!, g])).values()];
  const usedGroups = new Set(transitions.map(t => t.from_partition.partition_id));
  const candidates = catalogue.recordings.filter(c => c.configuration.vehicle_ref === vehicle && !c.assigned_partition_id);
  const [trigger, setTrigger] = useState(""); const [group, setGroup] = useState(""); const [anchor, setAnchor] = useState("");
  const [instant, setInstant] = useState(""); const [label, setLabel] = useState(""); const [actor, setActor] = useState(""); const [rationale, setRationale] = useState("");
  const [preview, setPreview] = useState<TransitionPreview | null>(null); const [ack, setAck] = useState(false);
  const [busy, setBusy] = useState<"preview" | "accept" | null>(null); const [stale, setStale] = useState(false); const [error, setError] = useState<string | null>(null);
  const change = (update: () => void) => { generation.current++; update(); setPreview(null); setAck(false); setBusy(null); setError(null); };
  async function review(event: FormEvent) {
    event.preventDefault(); if (busy || stale) return;
    const id = ++generation.current; setPreview(null); setAck(false); setError(null);
    try {
      const candidate = candidates.find(c => candidateKey(c) === anchor);
      if (!trigger || !group || !candidate || !label.trim() || !actor.trim() || !rationale.trim()) throw new Error("Choose the triggering entry, original group and after recording, and complete the declaration.");
      if (instantNs(instant.trim()) === null) throw new Error("Declare a transition instant with an explicit timezone.");
      const body: TransitionRequest = { expected_head_id: view.ledger.head.head_id!, trigger_entry_id: trigger, from_partition_id: group, after_anchor: { scope: candidate.scope, expected_sha256: candidate.source.sha256 }, effective_at_utc: instant.trim(), label: label.trim(), actor: actor.trim(), rationale: rationale.trim() };
      setBusy("preview");
      const result = await api.post<TransitionPreview>(`${vehiclePath(vehicle)}/transitions/preview`, body);
      if (id !== generation.current) return;
      if (!previewMatches(result, body, vehicle)) throw new Error("The preview does not match this declaration. Refresh maintenance before continuing.");
      setPreview(result);
    } catch (e) { if (id === generation.current) { setStale(conflict(e)); setError(message(e)); } }
    finally { if (id === generation.current) setBusy(null); }
  }
  async function accept() {
    if (!preview || !ack || busy || stale) return;
    const id = ++generation.current; setBusy("accept"); setError(null);
    try {
      const body: TransitionAccept = { preview, preserve_historical_results_acknowledged: true };
      const result = await api.post<MaintenanceView>(`${vehiclePath(vehicle)}/transitions`, body);
      if (id !== generation.current) return;
      const last = result.ledger.entries.at(-1);
      if (!viewMatches(result, vehicle) || result.ledger.head.count !== view.ledger.head.count + 1 || last?.previous_head_id !== view.ledger.head.head_id || last?.transition?.preview_id !== preview.preview_id || last?.preserve_historical_results_acknowledged !== true) throw new Error("The accepted transition differs from this preview. Refresh maintenance to inspect the current history.");
      onSaved(result); notify("Configuration transition recorded; historical results preserved");
    } catch (e) { if (id === generation.current) { setStale(conflict(e)); setPreview(null); setAck(false); setError(message(e)); } }
    finally { if (id === generation.current) setBusy(null); }
  }
  return <Panel title="Review a new configuration group" sub="Two steps: preview the declaration, then acknowledge and accept it." actions={<button type="button" className="button" onClick={onCancel}>Cancel transition</button>}>
    <form className="maintenance-form" onSubmit={event => void review(event)}><fieldset disabled={busy === "accept" || stale}>
      <label>Triggering change entry<select required value={trigger} onChange={e => change(() => setTrigger(e.target.value))}><option value="">Choose an active reported change…</option>{triggers.map(i => <option key={i.current_entry_id} value={i.current_entry_id}>{i.observation.description}</option>)}</select></label>
      <label>Original configuration group<select required value={group} onChange={e => change(() => setGroup(e.target.value))}><option value="">Choose the preceding group…</option>{groups.map(g => <option disabled={usedGroups.has(g.partition_id)} key={g.partition_id} value={g.partition_id}>{g.label}{usedGroups.has(g.partition_id) ? " · already transitioned" : ""}</option>)}</select></label>
      <label>After recording anchor<select required value={anchor} onChange={e => change(() => setAnchor(e.target.value))}><option value="">Choose an unassigned recording…</option>{candidates.map(c => <option key={candidateKey(c)} value={candidateKey(c)}>{c.scope.session_id} · epoch {c.scope.connection_epoch} · {utcLabel(c.scope_start_utc_ns)}</option>)}</select></label>
      <label>Declared transition instant (with timezone)<input required value={instant} onChange={e => change(() => setInstant(e.target.value))} placeholder="2026-02-01T00:00:00Z" /></label><p className="maintenance-help">Declare when the configuration boundary applies. This is separate from an unknown or date-only occurrence; it is not inferred from entry time.</p>
      <label>New configuration group label<input required maxLength={120} value={label} onChange={e => change(() => setLabel(e.target.value))} /></label><label>Transition declared by<input required maxLength={120} value={actor} onChange={e => change(() => setActor(e.target.value))} /></label><label>Transition rationale<textarea required maxLength={2000} rows={3} value={rationale} onChange={e => change(() => setRationale(e.target.value))} /></label>
      <button type="submit" className="button" disabled={!!busy}>{busy === "preview" ? "Checking current evidence…" : "Preview transition"}</button>
    </fieldset></form>
    {error && <Notice tone="red" title={stale ? "History changed — refresh required" : "Transition could not be completed"}>{error}{stale && <p>Refresh maintenance and review a new preview. This preview cannot be accepted.</p>}</Notice>}
    {preview && <div className="maintenance-transition-preview" role="region" aria-label="Transition preview"><span className="maintenance-eyebrow">Review before accepting</span><h4>{preview.from_partition.label} → {preview.new_partition.label}</h4><dl className="maintenance-facts"><div><dt>Declared boundary</dt><dd>{preview.request.effective_at_utc}</dd></div><div><dt>After recording</dt><dd>{preview.anchor.scope.session_id} · epoch {preview.anchor.scope.connection_epoch}</dd></div><div><dt>Declared by</dt><dd>{preview.request.actor}</dd></div></dl><p>{preview.request.rationale}</p><p className="maintenance-hash mono">Anchor SHA-256: {preview.anchor.source.sha256}</p>
      <h4>Existing evidence remains as saved</h4>{preview.impacts?.length ? <ul>{preview.impacts.map((impact, i) => <li key={i}><strong>{impact.kind} · {impact.ref_id}</strong><br />{impact.reason}</li>)}</ul> : <p>No existing result or assignment is listed as affected by this preview.</p>}{preview.warnings?.map((w, i) => <Notice key={i} tone="amber" title="Review context">{w}</Notice>)}
      <label className="maintenance-check"><input type="checkbox" checked={ack} disabled={!!busy} onChange={e => setAck(e.target.checked)} /><span>I acknowledge that historical results and assignments remain unchanged. This declaration creates a new group for future analyses and does not prove a repair effect.</span></label><button type="button" className="button primary" disabled={!ack || !!busy || stale} onClick={() => void accept()}>{busy === "accept" ? "Recording transition…" : "Accept transition and preserve history"}</button>
    </div>}
  </Panel>;
}

export function MaintenanceResultContext({ kind, resultId, vehicleRef }: { kind: "baseline" | "comparison"; resultId: string; vehicleRef: string }) {
  return <ResultContext key={`${kind}:${resultId}:${vehicleRef}`} kind={kind} resultId={resultId} vehicleRef={vehicleRef} />;
}
function ResultContext({ kind, resultId, vehicleRef }: { kind: "baseline" | "comparison"; resultId: string; vehicleRef: string }) {
  const { api, goTo } = useApp();
  const request = useRequest();
  const [context, setContext] = useState<MaintenanceContext | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    const id = ++request.current;
    api.get<MaintenanceContext>(`${MAINTENANCE_API}/context?kind=${kind}&ref_id=${encodeURIComponent(resultId)}`).then(result => {
      if (id !== request.current) return;
      if (result.result_id !== resultId || result.vehicle_ref !== vehicleRef) throw new Error("Current context does not match the selected saved result.");
      setContext(result);
    }).catch(e => { if (id === request.current) setError(message(e)); });
  }, [api, kind, resultId, vehicleRef]);
  return <Panel className="maintenance-result-context" title="Current maintenance context" sub="Saved numerical evidence remains unchanged. Context can include observations recorded later." actions={<button type="button" className="button" onClick={() => { sessionStorage.setItem("toyotascan-maintenance-vehicle", vehicleRef); goTo("maintenance"); }}>Review maintenance</button>}>
    {error ? <Notice tone="amber" title="Current maintenance context unavailable">{error} The saved result remains available below; its current maintenance context has not been checked.</Notice> : !context ? <p role="status">Checking current maintenance context…</p> : <><Badge tone={context.status === "review_required" ? "amber" : "blue"}>{context.status === "no_history" ? "No maintenance history recorded" : context.status === "review_required" ? "Review current context" : "Maintenance context available"}</Badge>{context.warnings.map((w, i) => <p key={i} className="maintenance-context-warning">{w}</p>)}{context.observations.length > 0 && <details className="maintenance-details"><summary>{context.observations.length} current-context observations</summary><ul>{context.observations.map(o => <li key={o.root_entry_id}><strong>{o.observation.description}</strong> · {o.status}<br />Occurred: {occurrenceLabel(o.observation.occurred)}<br />Latest entry: {o.latest_recorded_utc} · {o.last_actor}</li>)}</ul><p className="maintenance-hash mono">Current ledger head: {context.current_head_id}</p></details>}<p className="maintenance-help">An observation or transition supplies context, not a causal repair-effect conclusion.</p></>}
  </Panel>;
}
