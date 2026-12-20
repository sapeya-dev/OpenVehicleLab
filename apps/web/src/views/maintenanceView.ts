import type { EvidenceSelection, ObservationInput, Occurrence, MaintenanceQuantity } from "../generated/maintenance-mutation";
import type { MaintenanceEvidence, MaintenanceItem, MaintenanceObservation, MaintenanceView } from "../generated/maintenance-view";
import type { TransitionPreview } from "../generated/maintenance-transition-preview";
import type { TransitionRequest } from "../generated/maintenance-transition-request";

export const MAINTENANCE_API = "/api/v1/maintenance";
export const KINDS: Record<ObservationInput["kind"], string> = { observation: "Observation", maintenance: "Maintenance", repair: "Repair", replacement: "Part replacement", software_update: "Software update", recalibration: "Recalibration", inspection: "Inspection" };
export const EFFECTS: Record<NonNullable<ObservationInput["configuration_effect"]>, string> = { not_assessed: "Not assessed", reported_change: "Configuration change reported", no_change_reported: "No configuration change reported" };
export type QuantityDraft = { basis: MaintenanceQuantity["basis"] | "not_recorded"; value: string; unit: string };
export type ObservationDraft = {
  kind: ObservationInput["kind"]; precision: Occurrence["precision"]; date: string; instant: string;
  source: ObservationInput["source"]; description: string; components: string; effect: NonNullable<ObservationInput["configuration_effect"]>;
  expected: string; odometer: QuantityDraft; quantities: { name: string; quantity: QuantityDraft }[]; evidence: EvidenceSelection[];
};

export function evidenceKey(e: MaintenanceEvidence | EvidenceSelection) { return `${e.kind}:${e.ref_id}:${"sha256" in e ? e.sha256 : e.expected_sha256}`; }
export function toSelection(e: MaintenanceEvidence): EvidenceSelection { return { kind: e.kind, ref_id: e.ref_id, expected_sha256: e.sha256 }; }
export function quantityDraft(q?: MaintenanceQuantity | null, unit = "km"): QuantityDraft { return q ? { basis: q.basis, value: q.value == null ? "" : String(q.value), unit: q.unit } : { basis: "not_recorded", value: "", unit }; }

export function observationDraft(o?: MaintenanceObservation): ObservationDraft {
  return { kind: o?.kind ?? "observation", precision: o?.occurred.precision ?? "unknown", date: o?.occurred.date ?? "", instant: o?.occurred.instant_utc ?? "",
    source: o?.source ?? "owner", description: o?.description ?? "", components: o?.components?.join(", ") ?? "", effect: o?.configuration_effect ?? "not_assessed", expected: o?.expected_change ?? "",
    odometer: quantityDraft(o?.odometer), quantities: o?.quantities?.map(q => ({ name: q.name, quantity: quantityDraft(q.quantity, q.quantity.unit) })) ?? [], evidence: o?.evidence?.map(toSelection) ?? [] };
}

function validDate(value: string) {
  if (!/^\d{4}-\d\d-\d\d$/.test(value) || value.startsWith("0000")) return false;
  const ms = Date.parse(`${value}T00:00:00Z`);
  return Number.isFinite(ms) && new Date(ms).toISOString().slice(0, 10) === value;
}

/** Preserve fractional nanoseconds; Date is used only for the whole second. */
export function instantNs(value: string): bigint | null {
  const m = /^(\d{4}-\d\d-\d\d)T(\d\d):(\d\d):(\d\d)(?:\.(\d{1,9}))?(Z|[+-]\d\d:\d\d)$/.exec(value);
  if (!m || !validDate(m[1]) || +m[2] > 23 || +m[3] > 59 || +m[4] > 59 || (m[6] !== "Z" && (+m[6].slice(1, 3) > 23 || +m[6].slice(4) > 59))) return null;
  const ms = Date.parse(`${m[1]}T${m[2]}:${m[3]}:${m[4]}${m[6]}`);
  return Number.isFinite(ms) ? BigInt(ms) * 1_000_000n + BigInt((m[5] ?? "").padEnd(9, "0")) : null;
}

export function quantityValue(q: QuantityDraft, odometer = false): MaintenanceQuantity | null {
  if (q.basis === "not_recorded") return null;
  if (!q.unit.trim() || q.unit.length > 24) throw new Error("Every recorded quantity needs a unit of at most 24 characters.");
  if (odometer && !["km", "mi"].includes(q.unit)) throw new Error("Odometer units must be km or mi.");
  if (q.basis === "unknown") return { basis: "unknown", value: null, unit: q.unit.trim() };
  const value = Number(q.value);
  if (!q.value.trim() || !Number.isFinite(value) || (odometer && value < 0)) throw new Error(odometer ? "Enter a nonnegative odometer value, or choose Unknown." : "Enter a finite quantity value, or choose Unknown.");
  return { basis: q.basis, value, unit: q.unit.trim() };
}

export function buildObservation(d: ObservationDraft): ObservationInput {
  const occurred: Occurrence = d.precision === "unknown" ? { precision: "unknown" } : d.precision === "date" ? { precision: "date", date: d.date } : { precision: "instant", instant_utc: d.instant.trim() };
  if (d.precision === "date" && !validDate(d.date)) throw new Error("Enter a valid calendar date without inferring a time or timezone.");
  if (d.precision === "instant" && instantNs(d.instant.trim()) === null) throw new Error("Enter a date and time with an explicit timezone, such as 2026-01-07T12:00:00Z.");
  if (!d.description.trim()) throw new Error("Describe the work or observation.");
  const components = d.components.split(",").map(s => s.trim()).filter(Boolean);
  if (components.length > 20 || components.some(c => c.length > 120) || new Set(components).size !== components.length) throw new Error("Use at most 20 unique component labels, separated by commas.");
  if (["repair", "replacement"].includes(d.kind) && !components.length) throw new Error("Name the component involved in a repair or replacement.");
  if (d.quantities.length > 12 || d.evidence.length > 20) throw new Error("Use at most 12 quantities and 20 evidence links.");
  const names = d.quantities.map(q => q.name.trim());
  if (names.some(n => !n || n.length > 80) || new Set(names).size !== names.length) throw new Error("Every quantity needs a unique name of at most 80 characters.");
  const quantities = d.quantities.map(q => { const quantity = quantityValue(q.quantity); if (!quantity) throw new Error("Remove an unrecorded quantity row or choose its basis."); return { name: q.name.trim(), quantity }; });
  return { kind: d.kind, occurred, source: d.source, description: d.description.trim(), components: components as ObservationInput["components"], configuration_effect: d.effect,
    expected_change: d.expected.trim() || null, odometer: quantityValue(d.odometer, true), quantities: quantities as ObservationInput["quantities"], evidence: d.evidence as ObservationInput["evidence"] };
}

export function occurrenceLabel(o: Occurrence) {
  return o.precision === "unknown" ? "Occurrence unknown" : o.precision === "date" ? `${o.date} · date only; time and timezone unknown` : `${o.instant_utc} · reported instant`;
}
export function occurrenceDay(o: Occurrence) { return o.precision === "date" ? o.date! : o.precision === "instant" ? o.instant_utc!.slice(0, 10) : "Occurrence unknown"; }
export function quantityLabel(q?: MaintenanceQuantity | null) { return !q ? "Not recorded" : q.basis === "unknown" ? `Unknown ${q.unit}` : `${q.value} ${q.unit} · ${q.basis}`; }
export function timelineGroups(items: MaintenanceItem[]) {
  const groups = new Map<string, MaintenanceItem[]>();
  for (const item of items) { const key = occurrenceDay(item.observation.occurred); groups.set(key, [...(groups.get(key) ?? []), item]); }
  return [...groups].sort(([a], [b]) => a === "Occurrence unknown" ? 1 : b === "Occurrence unknown" ? -1 : b.localeCompare(a));
}
export function viewMatches(view: MaintenanceView, vehicle: string) {
  return !!view.ledger.head.head_id && view.ledger.head.vehicle_ref === vehicle && view.ledger.head.count === view.ledger.entries.length && view.ledger.entries.every(e => e.vehicle_ref === vehicle);
}
export function previewMatches(preview: TransitionPreview, request: TransitionRequest, vehicle: string) {
  const r = preview.request, a = r.after_anchor, b = request.after_anchor;
  return !!preview.preview_id && preview.vehicle_ref === vehicle && r.expected_head_id === request.expected_head_id
    && preview.from_partition.partition_id === request.from_partition_id && preview.new_partition.configuration.vehicle_ref === vehicle
    && preview.anchor.source.sha256 === b.expected_sha256 && preview.anchor.scope.session_id === b.scope.session_id
    && preview.anchor.scope.connection_epoch === b.scope.connection_epoch && preview.anchor.scope.start_ns === b.scope.start_ns && preview.anchor.scope.end_ns === b.scope.end_ns
    && r.trigger_entry_id === request.trigger_entry_id && r.from_partition_id === request.from_partition_id
    && r.actor === request.actor && r.label === request.label && r.rationale === request.rationale
    && instantNs(r.effective_at_utc) !== null && instantNs(r.effective_at_utc) === instantNs(request.effective_at_utc)
    && a.expected_sha256 === b.expected_sha256 && a.scope.session_id === b.scope.session_id && a.scope.connection_epoch === b.scope.connection_epoch && a.scope.start_ns === b.scope.start_ns && a.scope.end_ns === b.scope.end_ns;
}
