import type { ArtifactSnapshot, EvidenceSpan, InvestigationRevision, InvestigationView, WorkspaceDrive, WorkspaceEvidence, WorkspaceInterval, WorkspaceTrace } from "../generated/workspace-evidence";
import { configurationKey } from "./historyView";

export type WorkspaceSelection = { investigationId: string; revisionId: string; evidenceId?: string };
export const WORKSPACE_STORAGE = "toyotascan-workspace-selection-v1";
export const WORKSPACE_API = "/api/v1/investigations";
const inv = /^inv-[a-f0-9]{32}$/, rev = /^ir-[a-f0-9]{64}$/, eid = /^(\$origin|[a-z][a-z0-9_-]{0,47})$/;
export const SIGNALS: Record<string, string> = {
  "engine.speed_rpm": "Engine speed", "engine.coolant_temperature": "Coolant temperature", "vehicle.speed_kph": "Vehicle speed",
  "hv_battery.current": "HV battery current", "hv_battery.soc": "State of charge", "hv_battery.intake_temperature": "Battery intake temperature",
  "hv_battery.temperature.TB1": "Battery temperature 1", "hv_battery.temperature.TB2": "Battery temperature 2",
};
export const SIGNAL_UNITS: Record<string, string> = { "engine.speed_rpm": "rpm", "engine.coolant_temperature": "degC", "vehicle.speed_kph": "km/h", "hv_battery.current": "A", "hv_battery.soc": "%", "hv_battery.intake_temperature": "degC", "hv_battery.temperature.TB1": "degC", "hv_battery.temperature.TB2": "degC" };
export const navKey = (n: WorkspaceSelection) => `${n.investigationId}/${n.revisionId}/${n.evidenceId ?? "$origin"}`;
export const workspacePath = (n: WorkspaceSelection) => `${WORKSPACE_API}/${encodeURIComponent(n.investigationId)}/revisions/${encodeURIComponent(n.revisionId)}/workspace/${encodeURIComponent(n.evidenceId ?? "$origin")}`;

export function validSelection(value: unknown): value is WorkspaceSelection {
  if (!value || typeof value !== "object" || Array.isArray(value)) return false;
  const v = value as Record<string, unknown>;
  return Object.keys(v).every(k => ["investigationId", "revisionId", "evidenceId"].includes(k)) && typeof v.investigationId === "string" && inv.test(v.investigationId)
    && typeof v.revisionId === "string" && rev.test(v.revisionId) && (v.evidenceId === undefined || typeof v.evidenceId === "string" && eid.test(v.evidenceId));
}
export function readSelection(storage: Pick<Storage, "getItem" | "removeItem"> = sessionStorage): WorkspaceSelection | null {
  try {
    const raw = storage.getItem(WORKSPACE_STORAGE);
    if (!raw) return null;
    if (raw.length <= 300) { const value: unknown = JSON.parse(raw); if (validSelection(value)) return value; }
    storage.removeItem(WORKSPACE_STORAGE);
  } catch { /* Unavailable storage does not prevent an exact direct entry. */ }
  return null;
}
export function saveSelection(value: WorkspaceSelection, storage: Pick<Storage, "setItem"> = sessionStorage) {
  if (!validSelection(value)) throw new Error("Workspace navigation identities are invalid.");
  try { storage.setItem(WORKSPACE_STORAGE, JSON.stringify(value)); } catch { /* Browsing can continue without persistence. */ }
}
export function pinLatest(view: InvestigationView, id: string): WorkspaceSelection {
  const value = { investigationId: id, revisionId: view.selected_revision_id, evidenceId: "$origin" };
  if (!validSelection(value) || view.ledger.head.investigation_id !== id || view.ledger.head.tail_revision_id !== value.revisionId) throw new Error("The initial investigation response does not identify its latest committed revision.");
  revisionFor(view, value); return value;
}
export function revisionFor(view: InvestigationView, n: WorkspaceSelection): InvestigationRevision {
  const r = view.ledger.revisions.find(r => r.revision_id === n.revisionId);
  if (view.ledger.head.investigation_id !== n.investigationId || view.selected_revision_id !== n.revisionId || !r || r.investigation_id !== n.investigationId
    || view.context.captured_head_id !== r.maintenance_checkpoint.head_id) throw new Error("The response does not match the pinned investigation and revision.");
  return r;
}
export function artifactFor(r: InvestigationRevision, id: string): ArtifactSnapshot {
  const a = id === "$origin" ? r.origin : r.content.evidence?.find(e => e.evidence_id === id)?.artifact;
  if (!a) throw new Error("This evidence link is absent from the pinned revision. No other link was selected.");
  return a;
}
const canonical = (value: unknown): string => {
  if (Array.isArray(value)) return `[${value.map(canonical).join(",")}]`;
  if (value && typeof value === "object") return `{${Object.entries(value).filter(([, v]) => v !== undefined).sort(([a], [b]) => a.localeCompare(b)).map(([k, v]) => `${JSON.stringify(k)}:${canonical(v)}`).join(",")}}`;
  return JSON.stringify(value);
};
export const sameSnapshot = (a: unknown, b: unknown) => canonical(a) === canonical(b);
export const spanKey = (s: EvidenceSpan) => `${s.session_id}:${s.raw_sha256}:${s.connection_epoch}:${s.start_ns}:${s.end_ns}`;
export const spanLabel = (s: EvidenceSpan) => `${s.session_id} · epoch ${s.connection_epoch} · [${s.start_ns / 1e9}, ${s.end_ns / 1e9}) s`;
export const canShowPayload = (status: WorkspaceEvidence["status"]) => ["verified", "superseded", "retracted"].includes(status);

export function checkedProjection(value: WorkspaceEvidence, n: WorkspaceSelection, expected?: InvestigationRevision): WorkspaceEvidence {
  const r = revisionFor(value.investigation, n), id = n.evidenceId ?? "$origin";
  const artifact = artifactFor(r, id);
  if (value.evidence_id !== id || !sameSnapshot(value.artifact, artifact) || expected && !sameSnapshot(expected, r)) throw new Error("The returned evidence or saved reasoning differs from the pinned selection.");
  const status = value.investigation.context.evidence.filter(s => s.evidence_id === id);
  if (status.length !== 1 || status[0].status !== value.status || status[0].detail !== value.detail) throw new Error("Evidence availability does not match the selected revision's current context.");
  if (artifact.vehicle_ref !== r.scope.configuration.vehicle_ref || artifact.configuration && configurationKey(artifact.configuration) !== configurationKey(r.scope.configuration)) throw new Error("Evidence belongs to a different vehicle or observed configuration.");
  const fields = ["legacy_case", "battery_case", "baseline", "comparison", "maintenance_entry"] as const;
  const present = fields.filter(k => value[k] != null);
  const field = { recording: null, case: "legacy_case", battery_case: "battery_case", baseline: "baseline", comparison: "comparison", maintenance_entry: "maintenance_entry" }[artifact.kind];
  if (!canShowPayload(value.status)) {
    if (present.length || value.drives?.length) throw new Error("Unavailable evidence unexpectedly contains resolved values. They have been withheld.");
    return value;
  }
  if ((value.status !== "verified" && artifact.kind !== "maintenance_entry") || present.length !== (field ? 1 : 0) || field && present[0] !== field) throw new Error("The payload kind does not match the selected artifact.");
  if (value.legacy_case && (value.legacy_case.case_id !== artifact.ref_id || value.legacy_case.vehicle_ref !== artifact.vehicle_ref)) throw new Error("The legacy case identity differs from the selected evidence.");
  if (value.battery_case && !artifact.ref_id.startsWith(`${value.battery_case.case_id}.`)) throw new Error("The battery attachment belongs to another case.");
  if (value.baseline && value.baseline.baseline_id !== artifact.ref_id || value.comparison && value.comparison.comparison_id !== artifact.ref_id || value.maintenance_entry && (value.maintenance_entry.entry_id !== artifact.ref_id || value.maintenance_entry.vehicle_ref !== artifact.vehicle_ref)) throw new Error("The resolved artifact identity differs from the selected evidence.");
  if (value.maintenance_entry && !sameSnapshot(value.maintenance_entry, artifact.maintenance_entry)) throw new Error("The maintenance payload differs from the captured reported entry.");
  const matchesWindow = (session: string, hash: string, epoch: number, start: number, end: number) => artifact.spans?.some(s => s.session_id === session && s.raw_sha256 === hash && s.connection_epoch === epoch && s.start_ns === start && s.end_ns === end);
  for (const w of value.legacy_case?.windows ?? []) if (!matchesWindow(w.spec.session_id, w.raw_sha256, w.spec.connection_epoch, w.spec.start_ns, w.spec.end_ns)) throw new Error("A case window differs from the selected artifact span.");
  const reports = [value.battery_case?.comparison, value.battery_case?.symptom, ...value.baseline?.references.map(w => w.report) ?? [], ...value.comparison?.baseline.references.map(w => w.report) ?? [], ...value.comparison?.targets.map(t => t.window.report) ?? []].filter(r => r != null);
  for (const report of reports) if (!matchesWindow(report.source.session_id, report.source.sha256, report.scope.connection_epoch, report.scope.start_ns, report.scope.end_ns) || report.scope.session_id !== report.source.session_id || configurationKey(report.configuration) !== configurationKey(r.scope.configuration)) throw new Error("A numerical report differs from the selected raw span or configuration.");
  const seen = new Set<string>();
  if ((value.drives ?? []).length !== (artifact.spans ?? []).length) throw new Error("The returned drive inventory omits an exact selected artifact span.");
  for (const [index, d] of (value.drives ?? []).entries()) {
    if (!sameSnapshot(artifact.spans?.[index], d.span) || seen.has(spanKey(d.span))) throw new Error("A drive trace does not belong to one exact selected artifact span.");
    seen.add(spanKey(d.span)); checkDrive(d);
  }
  return value;
}
export function checkDrive(d: WorkspaceDrive) {
  if (!Number.isSafeInteger(d.span.start_ns) || !Number.isSafeInteger(d.span.end_ns) || d.span.end_ns <= d.span.start_ns || d.traces.length > 8 || new Set(d.traces.map(t => t.signal_id)).size !== d.traces.length) throw new Error("The selected drive scope or signal inventory is invalid.");
  for (const t of d.traces) {
    if (t.intervals.length > 2000) throw new Error("A trace exceeds its bounded display limit.");
    let end = d.span.start_ns;
    for (const i of t.intervals) {
      if (!Number.isSafeInteger(i.start_ns) || !Number.isSafeInteger(i.end_ns) || i.start_ns < end || i.end_ns <= i.start_ns || i.end_ns > d.span.end_ns || !Number.isFinite(i.value)) throw new Error("A trace overlaps, crosses the selected span or contains invalid values.");
      end = i.end_ns;
    }
  }
}
export function atTime(trace: WorkspaceTrace, ns: number): number | null { return trace.intervals.find(i => i.start_ns <= ns && ns < i.end_ns)?.value ?? null; }
export function observedSeconds(trace: WorkspaceTrace) { return trace.intervals.reduce((sum, i) => sum + i.end_ns - i.start_ns, 0) / 1e9; }
/** A separate SVG stroke for each held half-open interval: no bridging missing time. */
export function intervalPaths(intervals: WorkspaceInterval[], span: Pick<EvidenceSpan, "start_ns" | "end_ns">, convert: (v: number) => number = v => v) {
  const values = intervals.map(i => convert(i.value));
  const min = Math.min(...values), max = Math.max(...values), padding = Math.max(1, (max - min) * .1);
  const low = values.length ? min - padding : 0, high = values.length ? max + padding : 1;
  const x = (ns: number) => (ns - span.start_ns) / (span.end_ns - span.start_ns) * 1000;
  const y = (v: number) => 90 - (convert(v) - low) / (high - low) * 80;
  return { low, high, paths: intervals.map(i => `M${x(i.start_ns)},${y(i.value)}H${x(i.end_ns)}`) };
}
