// Local API client. The token comes from a <meta> tag the backend injects
// when it serves this page (B17), or from ?token= during development.

import type {
  BatterySweep, DtcReport, Finding, IdentityReport, MonitorStatusReport, SessionEvent,
  StreamMeasurement, SupportedPidReport,
} from "./generated";

type NoProv<T> = Omit<T, "provenance">;
export type Measurement = StreamMeasurement;
export type Sweep = NoProv<BatterySweep>;
export type Event = NoProv<SessionEvent>;
export type Dtc = NoProv<DtcReport>;
export type Pids = NoProv<SupportedPidReport>;
export type Identity = NoProv<IdentityReport>;
export type Monitors = NoProv<MonitorStatusReport>;
export type FindingRec = NoProv<Finding>;
export type Report = Dtc | Pids | Identity | Monitors;
export type StreamRecord = Measurement | Sweep | Event | Report | FindingRec;

export interface SignalInfo {
  id: string; name: string; system: string; unit: string; evidence: string; query_id: string; ecu: string;
  max_rate_hz: number | null; priority: string; freshness_ms: number | null;
}

export interface SchedulerQuery {
  query_id: string; planned_hz: number; achieved_hz: number; transactions: number; failures_in_row: number;
  tx_p50_ms: number | null; tx_p95_ms: number | null; queue_delay_p95_ms: number | null; in_backoff: boolean;
}

export interface SessionStatus {
  id: string; mode: "simulation" | "replay"; state: string; error: string | null; started_utc: string;
  recording: string | null; scenario?: string; seed?: number; speed?: number; framing?: string;
  source_session?: string; integrity?: string;
  epoch?: number; connected?: boolean; virtual_time_s?: number; transport?: string;
  scheduler?: { planned_occupancy: number; measured_occupancy: number | null; ceiling: number; degraded: boolean;
                pending_jobs: number; queries: SchedulerQuery[] };
}

export interface Status {
  version: string;
  profile: { id: string; version: string; kind: string; hash: string };
  session: SessionStatus | null;
  clients: number;
}

export interface Capabilities {
  recorded_vehicle?: boolean;
  vehicle_monitor?: boolean;
  profile_kind: string; vehicle_evidence: string; systems: Record<string, string[]>;
  scans: { query_id: string; codec: string; ecu: string }[];
  scenarios: { name: string; description: string }[];
  live_vehicle_acquisition: boolean; write_operations: string[];
}

export interface RecordedSession {
  id: string; file: string; mode: string; created_utc: string; profile_id: string; scenario: string | null;
  bytes: number;
}

export interface Snapshot {
  session_id: string | null; mode?: string; state?: string; latest?: Record<string, Measurement>;
  reports?: Report[]; findings?: FindingRec[]; sweep?: Sweep | null; events?: Event[]; last_t_ns?: number;
}

export interface Bucket { t0_ns: number; t1_ns: number; count: number; invalid: number; min: number | null; max: number | null; last: number | null }
export interface Samples { session_id: string; signal_id: string; unit: string; buckets: Bucket[] }

export interface Bookmark { id: number; session_id: string; t_ns: number; label: string; note: string | null; created_utc: string }

export interface SignalSummary {
  signal_id: string; unit: string; evidence: string; valid: number; not_valid: number; min: number | null;
  max: number | null; mean: number | null; achieved_hz: number | null; gaps: number; longest_gap_s: number;
}
export interface SessionSummary {
  session_id: string; source_mode: string; scenario: string | null; integrity: string; duration_s: number;
  contains_vin: boolean; signals: SignalSummary[]; sweeps: Record<string, number>; findings: FindingRec[];
  events: Record<string, number>; epochs: number[];
}
export interface CompareRow {
  signal_id: string; unit: string; delta_mean: number | null;
  a: { mean: number | null; min: number | null; max: number | null; valid: number };
  b: { mean: number | null; min: number | null; max: number | null; valid: number } | null;
}
export interface Comparison { a: string; b: string; condition: string | null; rows: CompareRow[]; note: string }

export function readToken(doc: Document = document, loc: Location = location, store: Storage | null = sessionStorage): string | null {
  const meta = doc.querySelector('meta[name="toyotascan-token"]')?.getAttribute("content");
  if (meta) return meta;
  const q = new URLSearchParams(loc.search).get("token");
  if (q) {
    store?.setItem("toyotascan-token", q);
    return q;
  }
  return store?.getItem("toyotascan-token") ?? null;
}

export class ApiError extends Error {
  constructor(public status: number, message: string) { super(message); }
}

export class Api {
  constructor(public token: string | null, private base = "") {}

  private headers(extra: Record<string, string> = {}): Record<string, string> {
    return this.token ? { "X-ToyotaScan-Token": this.token, ...extra } : extra;
  }

  async raw(path: string, init: RequestInit = {}): Promise<Response> {
    const r = await fetch(this.base + path, { ...init, headers: this.headers(init.headers as Record<string, string>) });
    if (!r.ok) {
      let detail = r.statusText;
      try { detail = (await r.json()).detail ?? detail; } catch { /* not json */ }
      throw new ApiError(r.status, typeof detail === "string" ? detail : JSON.stringify(detail));
    }
    return r;
  }

  async get<T>(path: string): Promise<T> {
    return (await this.raw(path)).json();
  }

  async post<T>(path: string, body: unknown): Promise<T> {
    return (await this.raw(path, { method: "POST", body: JSON.stringify(body), headers: { "Content-Type": "application/json" } })).json();
  }

  async del(path: string): Promise<void> {
    await this.raw(path, { method: "DELETE" });
  }

  status() { return this.get<Status>("/api/v1/status"); }
  signals() { return this.get<{ signals: SignalInfo[] }>("/api/v1/signals").then((r) => r.signals); }
  capabilities() { return this.get<Capabilities>("/api/v1/capabilities"); }
  snapshot() { return this.get<Snapshot>("/api/v1/live"); }
  sessions() { return this.get<{ current: SessionStatus | null; recorded: RecordedSession[] }>("/api/v1/sessions"); }
  samples(session: string, signal: string, maxPoints = 600) {
    const q = new URLSearchParams({ signal, max_points: String(maxPoints) });
    return this.get<Samples>(`/api/v1/sessions/${encodeURIComponent(session)}/samples?${q}`);
  }
  summary(session: string) { return this.get<SessionSummary>(`/api/v1/sessions/${encodeURIComponent(session)}/summary`); }
  compare(a: string, b: string, absCurrentBelow?: number) {
    const q = new URLSearchParams({ a, b });
    if (absCurrentBelow) q.set("abs_current_below", String(absCurrentBelow));
    return this.get<Comparison>(`/api/v1/compare?${q}`);
  }
  bookmarks(session: string) {
    return this.get<{ bookmarks: Bookmark[] }>(`/api/v1/sessions/${encodeURIComponent(session)}/bookmarks`).then((r) => r.bookmarks);
  }
  addBookmark(session: string, t_ns: number, label: string, note?: string) {
    return this.post<Bookmark>(`/api/v1/sessions/${encodeURIComponent(session)}/bookmarks`, { t_ns, label, note: note || null });
  }
  deleteBookmark(session: string, id: number) { return this.del(`/api/v1/sessions/${encodeURIComponent(session)}/bookmarks/${id}`); }
  startSimulation(body: { scenario: string; speed: number; duration_s?: number | null; record: boolean; seed?: number }) {
    return this.post<{ id: string }>("/api/v1/sessions", { mode: "simulation", ...body });
  }
  startReplay(source_session: string, speed: number) {
    return this.post<{ id: string }>("/api/v1/sessions", { mode: "replay", source_session, speed });
  }
  stop(id: string) { return this.post<{ state: string }>(`/api/v1/sessions/${encodeURIComponent(id)}/stop`, {}); }
  scan(body: { preset?: "dtc" | "supported_pids"; queries?: string[] }) {
    return this.post<{ jobs: { id: string; query_id: string }[] }>("/api/v1/scans", body);
  }

  /** Fetch a file with the token and hand it to the browser as a download. */
  async download(path: string, fallbackName: string): Promise<void> {
    const r = await this.raw(path);
    const name = /filename="([^"]+)"/.exec(r.headers.get("content-disposition") ?? "")?.[1] ?? fallbackName;
    const url = URL.createObjectURL(await r.blob());
    const a = document.createElement("a");
    a.href = url;
    a.download = name;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 10_000);
  }

  /** Open the printable report in a new tab (fetched with the token). */
  async openReport(session: string, compareTo?: string): Promise<void> {
    const q = compareTo ? `?compare_to=${encodeURIComponent(compareTo)}` : "";
    const r = await this.raw(`/api/v1/sessions/${encodeURIComponent(session)}/report${q}`);
    const url = URL.createObjectURL(new Blob([await r.text()], { type: "text/html" }));
    window.open(url, "_blank", "noopener");
    setTimeout(() => URL.revokeObjectURL(url), 60_000);
  }

  streamUrl(): string {
    const proto = location.protocol === "https:" ? "wss:" : "ws:";
    return `${proto}//${location.host}${this.base}/api/v1/stream?token=${encodeURIComponent(this.token ?? "")}`;
  }
}
