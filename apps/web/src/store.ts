// Client-side live state. Pure data handling, no React, so it can be tested.
//
// Rules carried over from the backend contracts:
// * a value that is not valid is drawn as a gap, never as zero or a held value;
// * a missing stream batch or an epoch change breaks every line;
// * synthetic data stays labelled synthetic.

import type {
  Dtc, Event, FindingRec, Identity, Measurement, Monitors, Pids, Report, Snapshot, Status, StreamRecord, Sweep,
} from "./api";
import type { BatchMessage, ConnState, SeqCheck } from "./stream";
import { reasonsText } from "./format";

export const SERIES_POINTS = 900;

export interface Series { xs: number[]; ys: (number | null)[] }

export interface LiveState {
  sessionId: string | null;
  status: Status | null;
  conn: ConnState;
  latest: Record<string, Measurement>;
  receivedAt: Record<string, number>; // browser ms when the latest value arrived
  series: Record<string, Series>;
  reports: Record<string, Report>;
  findings: Record<string, FindingRec>;
  sweep: Sweep | null;
  sweepBlocks: Record<string, Measurement>; // block signal -> measurement from the latest sweep id
  events: Event[];
  streamGaps: number;
  lastGapAt: number | null;
  lastBatchAt: number | null;
  /** Browser ms when the last valid measurement arrived (batches of stale events do not count). */
  lastValidAt: number | null;
  lastTns: number;
}

export function emptyState(): LiveState {
  return {
    sessionId: null, status: null, conn: "connecting", latest: {}, receivedAt: {}, series: {}, reports: {},
    findings: {}, sweep: null, sweepBlocks: {}, events: [], streamGaps: 0, lastGapAt: null, lastBatchAt: null, lastValidAt: null,
    lastTns: 0,
  };
}

export function reportKey(r: Report): string {
  switch (r.record) {
    case "dtc_report": return `dtc_report:${r.ecu_id}:${(r as Dtc).service}`;
    case "identity_report": return `identity_report:${r.ecu_id}:${(r as Identity).kind}`;
    case "supported_pids": return `supported_pids:${r.ecu_id}:${(r as Pids).base}`;
    default: return `${r.record}:${r.ecu_id}`;
  }
}

function push(s: Series, x: number, y: number | null): void {
  s.xs.push(x);
  s.ys.push(y);
  if (s.xs.length > SERIES_POINTS) {
    s.xs.splice(0, s.xs.length - SERIES_POINTS);
    s.ys.splice(0, s.ys.length - SERIES_POINTS);
  }
}

function breakAll(series: Record<string, Series>, x: number): void {
  for (const s of Object.values(series)) {
    if (s.ys.length && s.ys[s.ys.length - 1] !== null) push(s, x, null);
  }
}

/** Expected gap (s) after which two valid samples must not be joined. */
export function joinLimitS(freshnessMs: number | null | undefined): number {
  return (freshnessMs ?? 5000) / 1000;
}

export class LiveStore {
  state: LiveState = emptyState();
  private listeners = new Set<() => void>();
  private freshness: Record<string, number | null> = {};
  private lastEpoch: Record<string, number> = {};
  private pendingBlocks: Record<string, Measurement> = {};
  /** A sweep whose blocks are still arriving (they can span stream batches). */
  private pendingSweep: Sweep | null = null;

  subscribe = (fn: () => void): (() => void) => {
    this.listeners.add(fn);
    return () => this.listeners.delete(fn);
  };

  getState = (): LiveState => this.state;

  setFreshness(map: Record<string, number | null>): void {
    this.freshness = map;
  }

  private emit(next: Partial<LiveState>): void {
    this.state = { ...this.state, ...next };
    this.listeners.forEach((fn) => fn());
  }

  setConn(conn: ConnState): void { this.emit({ conn }); }

  setStatus(status: Status): void {
    const sid = status.session?.id ?? null;
    if (sid && sid !== this.state.sessionId) this.reset(sid);
    this.emit({ status });
  }

  reset(sessionId: string | null): void {
    this.lastEpoch = {};
    this.pendingBlocks = {};
    this.pendingSweep = null;
    this.state = { ...emptyState(), status: this.state.status, conn: this.state.conn, sessionId };
    this.emit({});
  }

  /** Seed state from /api/v1/live after (re)connecting. */
  applySnapshot(snap: Snapshot, now = Date.now()): void {
    if (!snap.session_id) return;
    if (snap.session_id !== this.state.sessionId) this.reset(snap.session_id);
    const latest = { ...this.state.latest, ...(snap.latest ?? {}) };
    const receivedAt = { ...this.state.receivedAt };
    for (const k of Object.keys(snap.latest ?? {})) receivedAt[k] ??= now;
    const reports = { ...this.state.reports };
    for (const r of snap.reports ?? []) reports[reportKey(r)] = r;
    const findings = { ...this.state.findings };
    for (const f of snap.findings ?? []) findings[f.rule_id] = f;
    const sweepBlocks: Record<string, Measurement> = {};
    if (snap.sweep) {
      for (const m of Object.values(latest)) if (m.sweep_id === snap.sweep.sweep_id) sweepBlocks[m.signal_id] = m;
    }
    this.emit({
      lastValidAt: Object.values(snap.latest ?? {}).some((m) => m.quality === "valid") ? now : this.state.lastValidAt,
      latest, receivedAt, reports, findings, sweep: snap.sweep ?? this.state.sweep,
      sweepBlocks: snap.sweep ? sweepBlocks : this.state.sweepBlocks,
      events: snap.events?.length ? snap.events.slice(-200) : this.state.events,
      lastTns: Math.max(this.state.lastTns, snap.last_t_ns ?? 0),
    });
  }

  /** Seed chart history from min/max/last buckets. Buckets with only invalid
   * samples, and spans longer than the freshness limit, become gaps. */
  applyHistory(signal: string, buckets: { t0_ns: number; t1_ns: number; count: number; invalid: number; last: number | null }[], sessionId?: string): void {
    // A history request can resolve after the session changed; its points belong to the old session.
    if (sessionId !== undefined && sessionId !== this.state.sessionId) return;
    const existing = this.state.series[signal];
    const firstLive = existing?.xs[0] ?? Infinity;
    const limit = joinLimitS(this.freshness[signal]);
    const s: Series = { xs: [], ys: [] };
    for (const b of buckets) {
      if (!b.count && !b.invalid) continue; // no sample in this bucket
      const x = (b.t0_ns + b.t1_ns) / 2e9;
      if (x >= firstLive) break;
      const lastX = s.xs[s.xs.length - 1];
      if (lastX !== undefined && x - lastX > limit && s.ys[s.ys.length - 1] !== null) push(s, (lastX + x) / 2, null);
      push(s, x, b.count > 0 ? b.last : null);
    }
    if (existing) {
      if (s.xs.length) push(s, s.xs[s.xs.length - 1], null);
      existing.xs.forEach((x, i) => push(s, x, existing.ys[i]));
    }
    this.emit({ series: { ...this.state.series, [signal]: s } });
  }

  /** Commit the pending sweep once its received blocks are all here (or now, if forced). */
  private takeSweep(force: boolean): { sweep: Sweep; sweepBlocks: Record<string, Measurement> } | null {
    const ps = this.pendingSweep;
    if (!ps) return null;
    const blocks = Object.fromEntries(Object.entries(this.pendingBlocks).filter(([, m]) => m.sweep_id === ps.sweep_id));
    if (!force && Object.keys(blocks).length < ps.received_blocks) return null;
    this.pendingSweep = null;
    this.pendingBlocks = Object.fromEntries(Object.entries(this.pendingBlocks).filter(([, m]) => m.sweep_id !== ps.sweep_id));
    return { sweep: ps, sweepBlocks: blocks };
  }

  applyBatch(msg: BatchMessage, check: SeqCheck, now = Date.now()): void {
    if (msg.session_id !== this.state.sessionId) this.reset(msg.session_id);
    const st = this.state;
    const series = { ...st.series };
    const latest = { ...st.latest };
    const receivedAt = { ...st.receivedAt };
    const reports = { ...st.reports };
    const findings = { ...st.findings };
    let { sweep, sweepBlocks, lastTns } = st;
    const events = [...st.events];
    let gaps = st.streamGaps;
    let lastValidAt = st.lastValidAt;
    let lastGapAt = st.lastGapAt;
    if (check.gap) {
      gaps += check.missing;
      lastGapAt = now;
      breakAll(series, lastTns / 1e9);
    }
    for (const rec of msg.records as StreamRecord[]) {
      switch (rec.record) {
        case "m": {
          const m = rec as Measurement;
          const x = m.t_ns / 1e9;
          const s = (series[m.signal_id] = series[m.signal_id]
            ? { xs: [...series[m.signal_id].xs], ys: [...series[m.signal_id].ys] }
            : { xs: [], ys: [] });
          const lastX = s.xs[s.xs.length - 1];
          const epochChanged = this.lastEpoch[m.signal_id] !== undefined && this.lastEpoch[m.signal_id] !== m.epoch;
          if (lastX !== undefined && (epochChanged || x - lastX > joinLimitS(this.freshness[m.signal_id]))) {
            if (s.ys[s.ys.length - 1] !== null) push(s, (lastX + x) / 2, null);
          }
          this.lastEpoch[m.signal_id] = m.epoch;
          push(s, x, m.quality === "valid" ? m.value : null);
          latest[m.signal_id] = m;
          receivedAt[m.signal_id] = now;
          if (m.quality === "valid") lastValidAt = now;
          if (m.sweep_id) {
            // The backend emits the sweep record before its blocks; accept either order.
            if (sweep && m.sweep_id === sweep.sweep_id) sweepBlocks = { ...sweepBlocks, [m.signal_id]: m };
            else {
              this.pendingBlocks[m.signal_id] = m;
              const done = this.takeSweep(false);
              if (done) ({ sweep, sweepBlocks } = done);
            }
          }
          lastTns = Math.max(lastTns, m.t_ns);
          break;
        }
        case "battery_sweep": {
          // Show the previous sweep until this one's blocks have arrived, so the pack is never
          // drawn half old and half "no data".
          const prev = this.takeSweep(true);
          if (prev) ({ sweep, sweepBlocks } = prev);
          this.pendingSweep = rec as Sweep;
          const done = this.takeSweep(false);
          if (done) ({ sweep, sweepBlocks } = done);
          break;
        }
        case "event": {
          const e = rec as Event;
          events.push(e);
          if (events.length > 200) events.splice(0, events.length - 200);
          if (e.kind === "epoch_closed" || e.kind === "disconnected" || e.kind === "vehicle_unresponsive") {
            breakAll(series, e.monotonic_ns / 1e9);
            // A sweep from before the break is history, not the current pack state.
            sweepBlocks = Object.fromEntries(Object.entries(sweepBlocks).map(([k, m]) => [k, { ...m, quality: "stale" as const }]));
          }
          if (e.kind === "signal_stale" && e.signal_id && latest[e.signal_id]) {
            latest[e.signal_id] = { ...latest[e.signal_id], quality: "stale", reasons: [e.detail ?? "stale"] };
            if (sweepBlocks[e.signal_id]) sweepBlocks = { ...sweepBlocks, [e.signal_id]: { ...sweepBlocks[e.signal_id], quality: "stale" } };
          }
          lastTns = Math.max(lastTns, e.monotonic_ns);
          break;
        }
        case "finding": {
          const f = rec as FindingRec;
          findings[f.rule_id] = f;
          break;
        }
        case "dtc_report": case "supported_pids": case "identity_report": case "monitor_status": {
          const r = rec as Report;
          reports[reportKey(r)] = r;
          break;
        }
      }
    }
    this.emit({
      series, latest, receivedAt, reports, findings, sweep, sweepBlocks, events, streamGaps: gaps, lastGapAt,
      lastBatchAt: now, lastValidAt, lastTns,
    });
  }
}

// -- derived views ------------------------------------------------------------

export type Tone = "red" | "amber" | "blue" | "muted";

export interface AttentionItem {
  id: string; tone: Tone; title: string; detail: string; area: string; basis?: string; gate?: string | null;
}

const SYSTEM_AREA: Record<string, string> = { hv_battery: "battery", engine: "engine", vehicle: "engine" };
const RULE_AREA: Record<string, string> = { coolant: "engine", battery: "battery", dtc: "diagnostics", mil: "diagnostics" };

/** Things a person should look at, most important first. No health score. */
export function attentionItems(st: LiveState, catalog: { id: string; name: string }[] = []): AttentionItem[] {
  const out: AttentionItem[] = [];
  const name = (id: string) => catalog.find((c) => c.id === id)?.name ?? id;
  const ses = st.status?.session;
  if (ses?.error) out.push({ id: "session-error", tone: "red", title: "Session error", detail: ses.error, area: "sessions" });
  const lastOf = (kind: string) => [...st.events].reverse().find((e) => e.kind === kind);
  const recFail = lastOf("recording_failed");
  if (recFail) out.push({ id: "recording", tone: "red", title: "Recording failed — acquisition stopped", detail: recFail.detail ?? "", area: "sessions" });
  if (ses && ses.mode === "simulation" && ses.state === "running" && ses.connected === false) {
    out.push({ id: "link", tone: "amber", title: "Connection lost — reconnecting",
               detail: "The link to the adapter dropped. Tiles show no reading until it is back; nothing shown is current.", area: "connection" });
  }
  const unresp = lastOf("vehicle_unresponsive");
  const resp = lastOf("vehicle_responsive");
  if (unresp && (!resp || resp.monotonic_ns < unresp.monotonic_ns)) {
    out.push({ id: "vehicle-off", tone: "blue", title: "Vehicle not answering", detail: "Ignition off or ECUs asleep. Values are not current; probing every 5 s.", area: "connection" });
  }
  for (const e of st.events.filter((e) => e.kind === "identity_mismatch")) {
    out.push({ id: `identity-${e.detail}`, tone: "amber", title: "ECU identity does not match the profile",
               detail: `${e.detail ?? ""}. Only standard OBD requests are sent to this unit; its car-specific readings are switched off until the profile matches.`, area: "diagnostics" });
  }
  const order: Record<string, number> = { critical: 0, advisory: 1, warming: 2 };
  const active = Object.values(st.findings).filter((f) => f.state === "raised" || f.state === "updated")
    .sort((a, b) => (order[a.proposed] ?? 9) - (order[b.proposed] ?? 9));
  for (const f of active) {
    const tone: Tone = f.proposed === "critical" ? "red" : f.proposed === "warming" ? "blue" : "amber";
    out.push({ id: `finding-${f.rule_id}`, tone, title: f.title, detail: f.explanation, area: RULE_AREA[f.rule_id.split(".")[0]] ?? "overview",
               basis: f.basis, gate: f.gate_reason });
  }
  if (st.sweep && !st.sweep.complete) {
    const missing = st.sweep.missing_positions?.length ? `missing block ${st.sweep.missing_positions.join(", ")}` : "";
    const topo = st.sweep.declared_blocks != null && st.sweep.declared_blocks !== st.sweep.expected_blocks
      ? `ECU reported ${st.sweep.declared_blocks} blocks, profile expects ${st.sweep.expected_blocks}` : "";
    out.push({ id: "sweep", tone: "amber", title: "Battery sweep incomplete", detail: [topo, missing, reasonsText(st.sweep.quality_reasons, false)].filter(Boolean).join("; "), area: "battery" });
  }
  // A signal that had values and is now stale or unanswered is not current, whatever the
  // reason. Battery blocks are covered by the sweep item above.
  const stale = Object.values(st.latest).filter((m) => (m.quality === "stale" || m.quality === "missing")
    && !m.signal_id.startsWith("hv_battery.block_voltage."));
  if (stale.length) {
    out.push({ id: "stale", tone: "amber", title: `${stale.length} signal${stale.length > 1 ? "s" : ""} not current`,
               detail: `${stale.slice(0, 4).map((m) => name(m.signal_id)).join(", ")}${stale.length > 4 ? "…" : ""}: no recent valid value — not a healthy reading.`,
               area: SYSTEM_AREA[stale[0].signal_id.split(".")[0]] ?? "overview" });
  }
  if (st.streamGaps > 0 && st.lastGapAt && Date.now() - st.lastGapAt < 60_000) {
    out.push({ id: "gaps", tone: "muted", title: "Display missed stream updates", detail: `${st.streamGaps} batch(es) were not delivered to this page; charts show a gap. The recording is unaffected.`, area: "connection" });
  }
  if (ses?.scheduler?.degraded) {
    out.push({ id: "degraded", tone: "muted", title: "Sampling slowed", detail: "Requests are taking longer than planned (slow or unanswered queries use up the link), so lower-priority signals update less often.", area: "connection" });
  }
  return out;
}

export interface SweepView {
  blocks: { n: number; id: string; value: number | null; quality: string }[];
  min: { n: number; v: number } | null;
  max: { n: number; v: number } | null;
  spread: number | null;
  complete: boolean;
  /** The last sweep is older than its freshness limit or predates a disconnect. */
  stale: boolean;
}

export function sweepView(st: LiveState, expected = 17): SweepView {
  const blocks = Array.from({ length: expected }, (_, i) => {
    const id = `hv_battery.block_voltage.${String(i + 1).padStart(2, "0")}`;
    const m = st.sweepBlocks[id];
    return { n: i + 1, id, value: m && m.quality === "valid" ? m.value : null, quality: m?.quality ?? "missing" };
  });
  const valid = blocks.filter((b) => b.value !== null) as { n: number; value: number }[];
  const complete = !!st.sweep?.complete && valid.length === expected;
  const stale = blocks.some((b) => b.quality === "stale");
  if (!complete || !valid.length) return { blocks, min: null, max: null, spread: null, complete, stale };
  const lo = valid.reduce((a, b) => (b.value < a.value ? b : a));
  const hi = valid.reduce((a, b) => (b.value > a.value ? b : a));
  return { blocks, min: { n: lo.n, v: lo.value }, max: { n: hi.n, v: hi.value }, spread: hi.value - lo.value, complete, stale };
}

export function dtcRows(st: LiveState): Dtc[] {
  return Object.values(st.reports).filter((r): r is Dtc => r.record === "dtc_report");
}
export function monitorReports(st: LiveState): Monitors[] {
  return Object.values(st.reports).filter((r): r is Monitors => r.record === "monitor_status");
}
export function pidReports(st: LiveState): Pids[] {
  return Object.values(st.reports).filter((r): r is Pids => r.record === "supported_pids");
}
export function identityReports(st: LiveState): Identity[] {
  return Object.values(st.reports).filter((r): r is Identity => r.record === "identity_report");
}
