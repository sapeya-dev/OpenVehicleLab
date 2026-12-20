import type { ReactNode } from "react";
import { useApp } from "../context";
import { Badge } from "../components/ui";
import { display } from "../format";
import type { EventEvidence, EventWindow } from "../generated/event-evidence";

export type CapturedEvent = Omit<EventEvidence, "raw_sha256" | "raw_integrity"> & {
  raw_sha256: string | null;
  raw_integrity: EventEvidence["raw_integrity"] | "recording";
};
export type PendingEvent = Pick<EventWindow, "event_id" | "label" | "trigger_ns" | "requested_start_ns" |
  "requested_end_ns" | "connection_epoch" | "trigger_kind"> & { status: "pending" };
export type EventResponse = { mode: "simulation" | "replay" | "recorded"; pending: PendingEvent[]; events: CapturedEvent[] };

export const timeText = (ns: number) => (ns / 1e9).toFixed(2);
const issueText: Record<string, string> = {
  pre_window_unavailable: "Some requested pre-event history was unavailable.",
  post_window_unavailable: "Capture ended before the requested post-event interval finished.",
  required_signal_coverage_incomplete: "Required channels include missing or stale time.",
  buffer_limit: "Some observations could not be retained within the capture buffer limit.",
  plan_changed: "The capture plan was stopped or replaced.",
  epoch_changed: "A new connection epoch started.",
  epoch_closed: "The connection epoch ended.",
  disconnected: "The adapter connection was lost.",
  vehicle_unresponsive: "The source stopped responding.",
  recording_failed: "The recording could not continue.",
  session_stopped: "The session stopped.",
};

export function EventCard({ evidence, actions }: { evidence: CapturedEvent; actions?: ReactNode }) {
  const { catalog, settings } = useApp();
  const w = evidence.window;
  const duration = (w.requested_end_ns - w.requested_start_ns) / 1e9;
  const minimumCoverage = w.signals.length ? Math.min(...w.signals.map(s => s.coverage)) : null;
  const signalName = (id: string) => catalog.find(s => s.id === id)?.name ?? "Required channel";
  const formatted = (value: number | null, id: string) => {
    const unit = catalog.find(s => s.id === id)?.unit;
    if (value == null || !unit) return "Not observed";
    const d = display(value, unit, settings);
    return `${d.text} ${d.unit}`;
  };
  return <article className="event-card" aria-label={w.label}>
    <div className="row-between">
      <h4>{w.label}</h4>
      <Badge tone={w.status === "partial" ? "amber" : "blue"}>{w.status === "partial" ? "Partial window" : "Complete window"}</Badge>
    </div>
    <p className="event-meta">{w.trigger_kind === "automatic" ? "Automatic synthetic trigger" : "Manual mark"} at {timeText(w.trigger_ns)} s · Epoch {w.connection_epoch}</p>
    <dl className="event-bounds">
      <div><dt>Requested window</dt><dd>{timeText(w.requested_start_ns)}–{timeText(w.requested_end_ns)} s <span className="muted">({duration.toFixed(2)} s)</span></dd></div>
      <div><dt>Captured bounds</dt><dd>{timeText(w.start_ns)}–{timeText(w.end_ns)} s</dd></div>
      <div><dt>Lowest required-channel coverage</dt><dd>{minimumCoverage == null ? "Unknown" : `${(minimumCoverage * 100).toFixed(1)}%`} <span className="muted">of requested time</span></dd></div>
      <div><dt>Observed battery spread</dt><dd>{w.spread_min_v == null || w.spread_max_v == null ? "Not observed" : `${w.spread_min_v.toFixed(3)}–${w.spread_max_v.toFixed(3)} V`}</dd></div>
    </dl>
    <p className="event-meta">Bounds can include unobserved time. Coverage uses each channel’s eligible time within the requested window.</p>
    {!!w.issues.length && <ul className="event-issues">{w.issues.map(issue => <li key={issue}>{issueText[issue] ?? issue.replaceAll("_", " ")}</li>)}</ul>}
    {evidence.raw_integrity === "unterminated" && <p className="event-warning">The source recording ended without a closing integrity footer.</p>}
    <details className="event-details"><summary>Signal coverage ({w.signals.length} required channels)</summary>
      <div className="table-wrap"><table className="table" aria-label={`Signal coverage for ${w.label}`}>
        <thead><tr><th>Channel</th><th>Eligible time</th><th>Coverage</th><th>Minimum</th><th>Mean</th><th>Maximum</th></tr></thead>
        <tbody>{w.signals.map(s => <tr key={s.signal_id}><td>{signalName(s.signal_id)}</td><td>{s.eligible_s.toFixed(2)} / {duration.toFixed(2)} s</td><td>{(s.coverage * 100).toFixed(1)}%</td><td>{formatted(s.minimum, s.signal_id)}</td><td>{formatted(s.mean, s.signal_id)}</td><td>{formatted(s.maximum, s.signal_id)}</td></tr>)}</tbody>
      </table></div>
    </details>
    <details className="event-details"><summary>Event provenance</summary>
      <p>{w.source_kind === "synthetic" ? "Synthetic evidence" : "Recorded vehicle evidence"} · Health not assessed</p>
      <p>Capture plan {w.config.plan_id}, version {w.config.plan_version} · Method {w.method_version ?? "events-1"}</p>
      <div className="evidence-hash mono"><p>Event: {w.event_id}</p><p>Event SHA-256: {evidence.event_sha256}</p>
        <p>Raw SHA-256: {evidence.raw_sha256 ?? "Available after the recording closes"}</p><p>Plan SHA-256: {w.config.plan_sha256}</p></div>
      <p>{w.exchange_seqs.length} referenced exchanges · Source integrity: {evidence.raw_integrity === "recording" ? "recording in progress" : evidence.raw_integrity}</p>
    </details>
    {actions && <div className="button-row event-actions">{actions}</div>}
  </article>;
}
