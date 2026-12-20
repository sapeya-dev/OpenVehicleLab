import type { AcceptedBaseline, HistoryWindow } from "../generated/history-baseline";
import type { HistoryCandidate, HistoryPartition, ConfigurationEpoch } from "../generated/history-catalogue";
import type { HistoryComparison } from "../generated/history-comparison";
import type { HistorySelection } from "../generated/history-baseline-request";

export type WindowDraft = { key: string; start: string; end: string };
export const HISTORY_API = "/api/v1/drive-history";
export const number = (value: number | null | undefined, digits = 1) => value == null ? "Not available" : value.toFixed(digits);
export const signed = (value: number | null | undefined) => {
  if (value == null) return "Not available";
  const rounded = value.toFixed(1);
  return rounded === "-0.0" || rounded === "0.0" ? "0.0" : `${value > 0 ? "+" : ""}${rounded}`;
};
export const percent = (value: number) => `${(value * 100).toFixed(1)}%`;

export function utcLabel(ns: string, time = true) {
  try {
    const iso = new Date(Number(BigInt(ns) / 1_000_000n)).toISOString();
    return time ? `${iso.slice(0, 10)} ${iso.slice(11, 19)} UTC` : iso.slice(0, 10);
  } catch { return "Date unavailable"; }
}

export function compareNs(a: string, b: string) { return BigInt(a) < BigInt(b) ? -1 : BigInt(a) > BigInt(b) ? 1 : 0; }

/** Convert only the bounded difference for drawing; never round absolute clocks. */
export function timeFraction(ns: string, start: string, end: string) {
  const span = BigInt(end) - BigInt(start);
  return span > 0n ? Number(BigInt(ns) - BigInt(start)) / Number(span) : .5;
}

export function configurationKey(c: ConfigurationEpoch) {
  return JSON.stringify([c.vehicle_ref, c.epoch_id, c.profile_id, c.profile_hash, c.decoder_version,
    c.synthetic, c.source ?? "session_header", c.calibrations ?? []]);
}

export function candidateKey(c: HistoryCandidate) {
  return `${c.source.session_id}:${c.source.sha256}:${c.scope.connection_epoch}`;
}

export function draftFor(c: HistoryCandidate): WindowDraft {
  return { key: candidateKey(c), start: String(c.scope.start_ns / 1e9), end: String(c.scope.end_ns / 1e9) };
}

export function selectionFor(c: HistoryCandidate, draft: WindowDraft): HistorySelection | null {
  const start = Math.round(Number(draft.start) * 1e9), end = Math.round(Number(draft.end) * 1e9);
  if (!draft.start.trim() || !draft.end.trim() || !Number.isSafeInteger(start) || !Number.isSafeInteger(end)
    || start < c.scope.start_ns || end > c.scope.end_ns || end <= start) return null;
  return { expected_sha256: c.source.sha256, scope: { ...c.scope, start_ns: start, end_ns: end } };
}

type SourceIdentity = Pick<HistoryCandidate, "acquisition_fingerprint" | "recording_start_utc_ns" | "recording_end_utc_ns" | "source">;
const sourceOf = (w: HistoryWindow): SourceIdentity => ({ ...w, source: w.report.source });
const repeated = (a: SourceIdentity, b: SourceIdentity) => a.acquisition_fingerprint === b.acquisition_fingerprint || a.source.sha256 === b.source.sha256 || a.source.session_id === b.source.session_id;
const overlap = (a: SourceIdentity, b: SourceIdentity) => compareNs(a.recording_start_utc_ns, b.recording_end_utc_ns) < 0 && compareNs(b.recording_start_utc_ns, a.recording_end_utc_ns) < 0;

export function candidateProblem(c: HistoryCandidate, partition: HistoryPartition, selected: HistoryCandidate[], baseline?: AcceptedBaseline): string | null {
  if (configurationKey(c.configuration) !== configurationKey(partition.configuration)) return "Different observed vehicle or configuration.";
  if (c.assigned_partition_id && c.assigned_partition_id !== partition.partition_id) return "Already assigned to another configuration group.";
  if (baseline) {
    if (baseline.references.some(w => repeated(c, sourceOf(w)))) return "This acquisition is already part of the reference.";
    if (baseline.references.some(w => compareNs(c.recording_start_utc_ns, w.recording_end_utc_ns) < 0)) return "Recording starts before all reference recordings have ended.";
  }
  if (selected.some(other => repeated(c, other))) return "Choose only one epoch/window per distinct recording; copied acquisitions cannot count twice.";
  if (selected.some(other => overlap(c, other))) return "Whole recording times overlap another selected recording.";
  if (selected.length >= 12) return "A selection can contain at most 12 recordings.";
  return null;
}

export function windowMatches(w: HistoryWindow, s: HistorySelection) {
  const a = w.report.scope, b = s.scope;
  return w.report.source.sha256 === s.expected_sha256 && w.report.source.session_id === b.session_id
    && a.session_id === b.session_id && a.connection_epoch === b.connection_epoch && a.start_ns === b.start_ns && a.end_ns === b.end_ns;
}

export function baselineMatches(b: AcceptedBaseline, partition: HistoryPartition, selections: HistorySelection[]) {
  return !!b.baseline_id && b.partition.partition_id === partition.partition_id
    && configurationKey(b.partition.configuration) === configurationKey(partition.configuration)
    && b.references.length === selections.length && selections.every(s => b.references.some(w => windowMatches(w, s)));
}

export function comparisonMatches(c: HistoryComparison, baseline: AcceptedBaseline, selections: HistorySelection[]) {
  return !!c.comparison_id && c.baseline.baseline_id === baseline.baseline_id && c.targets.length === selections.length
    && selections.every(s => c.targets.some(t => windowMatches(t.window, s)));
}

export function orderedTargets(comparison: HistoryComparison) {
  return [...comparison.targets].sort((a, b) => compareNs(a.window.scope_start_utc_ns, b.window.scope_start_utc_ns));
}
