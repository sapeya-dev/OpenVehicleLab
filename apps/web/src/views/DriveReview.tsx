import { batteryScope } from "./batteryView";
import { EnginePanel } from "./EngineInvestigation";
import { useEffect, useRef, useState } from "react";
import { useApp, useLive } from "../context";
import { Badge, Notice, Panel } from "../components/ui";
import { Chart, type ChartSeries } from "../components/Chart";
import type { RecordedSession } from "../api";
import type { DerivationManifest, ContextInterval } from "../generated/derived-trip";
import type { DiagnosticCase, WindowSpec } from "../generated/diagnostic-case";
import type { CaseEventLink } from "../generated/case-event-link";
import { comparisonOverlay } from "./driveSeries";
import { display } from "../format";
import { EventCard, type CapturedEvent, type EventResponse } from "./EventEvidence";
import { eventInterval, secondsInput } from "./eventSelection";
import { BatteryInvestigationPanel, CaseBatteryInvestigation } from "./BatteryInvestigation";

type SeriesData = { raw_sha256: string; series: { signal_id: string; connection_epoch: number; points: [number, number | null][] }[] };
type Saved = Pick<DiagnosticCase, "case_id" | "title" | "source_kind" | "vehicle_ref">;
const pretty = (s: string) => s.replaceAll("_", " ");
const fixed = (v: number | null | undefined, n = 2) => v == null ? "Unknown" : v.toFixed(n);
const dimensions = ["thermal", "motion", "engine_rotation", "vehicle_power", "battery_flow", "ecu_response"];

export function DriveReview({ onStartInvestigation }: { onStartInvestigation?: (caseId: string) => void }) {
  const { api, theme, notify, settings } = useApp();
  const live = useLive();
  const [recordings, setRecordings] = useState<RecordedSession[]>([]);
  const [session, setSession] = useState(() => sessionStorage.getItem("toyotascan-review-session") ?? "");
  const [man, setMan] = useState<DerivationManifest | null>(null);
  const [data, setData] = useState<SeriesData | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [epoch, setEpoch] = useState(1);
  const [start, setStart] = useState("");
  const [end, setEnd] = useState("");
  const [role, setRole] = useState<"symptom" | "comparison">("comparison");
  const [label, setLabel] = useState("");
  const [windows, setWindows] = useState<WindowSpec[]>([]);
  const [events, setEvents] = useState<CapturedEvent[]>([]);
  const [selectedEvent, setSelectedEvent] = useState<CapturedEvent | null>(null);
  const [eventIds, setEventIds] = useState<Partial<Record<WindowSpec["role"], string>>>({});
  const [title, setTitle] = useState("");
  const [complaint, setComplaint] = useState("");
  const [hypothesis, setHypothesis] = useState("");
  const [nextTest, setNextTest] = useState("");
  const [saved, setSaved] = useState<Saved[]>([]);
  const [opened, setOpened] = useState<DiagnosticCase | null>(null);
  const requestId = useRef(0);
  const caseRequestId = useRef(0);
  const startInput = useRef<HTMLInputElement>(null);
  const refresh = () => {
    api.sessions().then(r => setRecordings([...r.recorded].reverse())).catch(e => setError(e.message));
    api.get<{ cases: Saved[] }>("/api/v1/cases").then(r => setSaved(r.cases)).catch(e => setError(e.message));
  };
  useEffect(() => { refresh(); }, [api, live.status?.session?.state]);
  useEffect(() => () => { requestId.current++; caseRequestId.current++; }, []);

  async function load() {
    const id = ++requestId.current;
    setError(null); setBusy(true); setMan(null); setData(null); setWindows([]); setEvents([]); setEventIds({}); setSelectedEvent(null); setStart(""); setEnd("");
    try {
      const [m, d, captured] = await Promise.all([
        api.get<DerivationManifest>(`/api/v1/trips?sessions=${encodeURIComponent(session)}`),
        api.get<SeriesData>(`/api/v1/sessions/${encodeURIComponent(session)}/drive-series`),
        api.get<EventResponse>(`/api/v1/sessions/${encodeURIComponent(session)}/events`),
      ]);
      if (id !== requestId.current) return;
      if (m.raw[0].sha256 !== d.raw_sha256) throw new Error("Recording changed during analysis; load it again.");
      if (captured.events.some(e => e.raw_sha256 !== m.raw[0].sha256)) throw new Error("Event evidence differs from the analyzed recording; load it again.");
      setMan(m); setData(d); setEpoch(m.trip.segments[0].connection_epoch); setEvents(captured.events);
    } catch (e) { if (id === requestId.current) setError((e as Error).message); }
    finally { if (id === requestId.current) setBusy(false); }
  }
  const feature = (id: string) => man?.features.find(f => f.feature_id === id);
  const observed = feature("trip.observed_time");
  const coolant = display(feature("mean:engine.coolant_temperature")?.value, "degC", settings);
  const choose = (c: ContextInterval) => {
    setSelectedEvent(null);
    setEpoch(c.connection_epoch); setStart((Math.ceil(c.start_ns / 1e6) / 1000).toFixed(3));
    setEnd((Math.floor(c.end_ns / 1e6) / 1000).toFixed(3)); setLabel(pretty(c.state));
  };
  const chooseEvent = (event: CapturedEvent, selectedRole: WindowSpec["role"]) => {
    const interval = eventInterval(event.window, man?.trip.segments ?? []);
    if (!interval || !event.raw_sha256) { setError("This event has no nonempty recorded interval available for a case."); return; }
    setSelectedEvent(event); setEpoch(interval.connection_epoch); setStart(secondsInput(interval.start_ns));
    setEnd(secondsInput(interval.end_ns)); setRole(selectedRole); setLabel(event.window.label); setError(null);
    requestAnimationFrame(() => startInput.current?.focus());
  };
  const addWindow = () => {
    const a = Number(start), b = Number(end);
    const seg = man?.trip.segments.find(s => s.connection_epoch === epoch);
    if (!seg || !start || !end || !Number.isFinite(a + b) || a * 1e9 < seg.start_ns || b * 1e9 > seg.end_ns || b <= a) {
      setError("Choose a positive interval inside the selected connection epoch. A window cannot bridge the recording gap."); return;
    }
    setWindows(ws => [...ws.filter(w => w.role !== role), { session_id: session, connection_epoch: epoch,
      start_ns: Math.round(a * 1e9), end_ns: Math.round(b * 1e9), role, label: label.trim() || pretty(role) }]);
    setEventIds(ids => {
      const next = { ...ids };
      if (selectedEvent) next[role] = selectedEvent.window.event_id;
      else delete next[role];
      return next;
    });
    setError(null); notify(`${pretty(role)} window attached to draft`);
  };
  async function saveCase() {
    setError(null); setBusy(true);
    try {
      const c = await api.post<DiagnosticCase>("/api/v1/cases", { sessions: [session], title, complaint,
        hypothesis, next_test: nextTest, windows, events: eventIds });
      setOpened(c); refresh(); notify("Diagnostic case saved");
    } catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }
  const chartSeries = (signal: string): ChartSeries[] => (data?.series.filter(s => s.signal_id === signal) ?? []).map(s => ({
    label: `Epoch ${s.connection_epoch}`, color: s.connection_epoch % 2 ? "--c1" : "--c4",
    xs: s.points.map(p => p[0]), ys: s.points.map(p => p[1]),
  }));
  const active = live.status?.session;

  return <div className="view">
    {error && <Notice tone="red" title="Evidence request failed">{error}</Notice>}
    <Panel title="Drive review" sub="Recorded context, eligible coverage and reproducible evidence">
      <p>Use a finished recording. The full_trip simulation includes a cold start, engine-stopped READY, a link gap and an invented block-9 deviation.</p>
      <form className="form-row" onSubmit={e => { e.preventDefault(); void load(); }}>
        <label>Recorded drive<select value={session} required disabled={busy} onChange={e => {
          requestId.current++; setSession(e.target.value); setMan(null); setData(null); setWindows([]); setError(null);
          setEvents([]); setEventIds({}); setSelectedEvent(null); setStart(""); setEnd(""); sessionStorage.setItem("toyotascan-review-session", e.target.value);
        }}><option value="">Choose a recording…</option>{recordings.map(r => <option key={r.id} value={r.id}
          disabled={active?.id === r.id && ["running", "starting"].includes(active.state)}>{r.scenario ?? r.id} · {r.id}</option>)}</select></label>
        <button className="button primary" disabled={busy || !session}>{busy ? "Calculating…" : "Analyze drive"}</button>
        <button type="button" className="button" onClick={refresh}>Refresh recordings</button>
      </form>
    </Panel>
    {man && data && <>
      <Notice tone="amber" title={`${man.source_kind === "synthetic" ? "Synthetic recording" : "Recorded vehicle data"} · Health not assessed`}>
        Context thresholds are illustrative. READY requires an explicit observation; older recordings show unknown. All results retain source hashes and method versions.
      </Notice>
      {(man.trip.notes ?? []).map(note => <Notice key={note} tone="amber" title="Recording limitation">{note}</Notice>)}
      <div className="kpis">
        <div className="kpi"><span className="kpi-label">Any-signal coverage</span><strong>{fixed((observed?.coverage ?? 0) * 100, 1)}%</strong><small>{fixed(observed?.eligible_s, 1)} of {fixed(observed?.scope_s, 1)} s; each analysis has its own coverage</small></div>
        <div className="kpi"><span className="kpi-label">Time-weighted coolant</span><strong>{coolant.text} {coolant.unit}</strong><small>Eligible coverage {fixed((feature("mean:engine.coolant_temperature")?.coverage ?? 0) * 100, 1)}%</small></div>
        <div className="kpi"><span className="kpi-label">Engine stopped while READY</span><strong>{fixed(feature("context.engine_stopped_ready")?.value, 1)} s</strong><small>Requires both fresh RPM and READY</small></div>
        <div className="kpi"><span className="kpi-label">Connection epochs</span><strong>{man.trip.segments.length}</strong><small>Gaps are excluded from calculations</small></div>
      </div>
      <Panel title="Recorded events" sub="Select captured bounds as symptom or comparison evidence; no window can cross a connection epoch">
        {!events.length ? <p className="muted">This recording has no captured events. You can still select intervals from the context timeline below.</p> : <div className="event-list">
          {events.map(event => {
            const available = !!eventInterval(event.window, man.trip.segments) && !!event.raw_sha256;
            return <EventCard key={event.window.event_id} evidence={event} actions={<>
              <button type="button" className="button" disabled={!available} onClick={() => chooseEvent(event, "symptom")} aria-label={`Use ${event.window.label} as symptom`}>Use as symptom</button>
              <button type="button" className="button" disabled={!available} onClick={() => chooseEvent(event, "comparison")} aria-label={`Use ${event.window.label} as comparison`}>Use as comparison</button>
              {!available && <span className="muted">No nonempty captured interval is available for a case.</span>}
            </>} />;
          })}
        </div>}
      </Panel>
      <Panel title="Whole-drive context timeline" sub="Select a context interval to seed an evidence window; edit its exact bounds below">
        <Timeline man={man} choose={choose} />
        <ul className="plain-list">{man.trip.missing?.map((g, i) => <li key={i}>Unobserved: {pretty(g.reason)} · {((Date.parse(g.wall_end_utc) - Date.parse(g.wall_start_utc)) / 1000).toFixed(2)} s</li>)}</ul>
      </Panel>
      <div className="grid-2 inner">
        <Panel title="Battery block spread" sub="Complete atomic synthetic sweeps only; no diagnostic threshold"><Chart title="Drive battery spread" unit="V" series={chartSeries("battery.spread")} theme={theme} syncKey="drive" /></Panel>
        <Panel title="Signed battery current" sub="Positive = discharge; compare similar load"><Chart title="Drive battery current" unit="A" series={chartSeries("hv_battery.current")} theme={theme} syncKey="drive" /></Panel>
      </div>
      <Panel title="Evidence window" sub="Use the same epoch or selected event for engine, battery and case evidence. Clear both bounds for a whole-epoch engine analysis.">
        {selectedEvent && <Notice tone="blue" title={`Selected event: ${selectedEvent.window.label}`}>The captured interval will be linked when you attach this window. Editing its bounds or choosing a context interval creates a manual selection.</Notice>}
        <form className="form-row" onSubmit={e => { e.preventDefault(); addWindow(); }}>
          <label>Connection epoch<select value={epoch} onChange={e => { setEpoch(Number(e.target.value)); setSelectedEvent(null); }}>{man.trip.segments.map(s => <option key={s.connection_epoch} value={s.connection_epoch}>{s.connection_epoch} ({(s.start_ns / 1e9).toFixed(2)}–{(s.end_ns / 1e9).toFixed(2)} s)</option>)}</select></label>
          <label>Window start (s)<input ref={startInput} type="number" step="any" value={start} onChange={e => { setStart(e.target.value); setSelectedEvent(null); }} required /></label>
          <label>Window end (s)<input type="number" step="any" value={end} onChange={e => { setEnd(e.target.value); setSelectedEvent(null); }} required /></label>
          <label>Evidence role<select value={role} onChange={e => setRole(e.target.value as typeof role)}><option value="comparison">Comparison</option><option value="symptom">Symptom</option></select></label>
          <label>Window label<input maxLength={120} value={label} onChange={e => setLabel(e.target.value)} /></label>
          <button className="button" type="submit">Attach window</button>
        </form>
      </Panel>
      <EnginePanel scope={batteryScope(session, epoch, man.trip.segments, start, end, !!(start || end))}
        sha={man.raw[0].sha256} configuration={man.configuration.epoch_id} />
      <BatteryInvestigationPanel session={session} sha256={man.raw[0].sha256} epoch={epoch} segments={man.trip.segments}
        start={start} end={end} eventLabel={selectedEvent?.window.label} />
      <Panel title="Build a diagnostic case" sub="Attach one symptom interval and one comparison interval above. Comparison is an operator label, not a health verdict.">
        <ul className="plain-list" aria-label="Draft evidence windows">{windows.map(w => <li key={w.role}><Badge tone="blue">{w.role}</Badge> {w.label} · epoch {w.connection_epoch} · {w.start_ns / 1e9}–{w.end_ns / 1e9} s · {eventIds[w.role] ? "Captured event linked" : "Manual interval"}</li>)}</ul>
        <form className="form case-form" onSubmit={e => { e.preventDefault(); void saveCase(); }}>
          <label>Case title<input value={title} onChange={e => setTitle(e.target.value)} maxLength={160} required /></label>
          <label>Complaint or question<textarea value={complaint} onChange={e => setComplaint(e.target.value)} maxLength={2000} required /></label>
          <label>Working hypothesis<textarea value={hypothesis} onChange={e => setHypothesis(e.target.value)} maxLength={2000} /></label>
          <label>Next test proposal<textarea value={nextTest} onChange={e => setNextTest(e.target.value)} maxLength={2000} /></label>
          <button className="button primary" disabled={busy || windows.length !== 2}>Save diagnostic case</button>
        </form>
      </Panel>
      <Panel title="Calculation evidence" sub="Original recordings remain unchanged">
        <details><summary>Methods, coverage and input hashes</summary>
          <div className="table-wrap"><table className="table"><thead><tr><th>Feature</th><th>Value</th><th>Coverage</th><th>Limitations</th></tr></thead>
          <tbody>{man.features.filter(f => !f.feature_id.startsWith("context.time:")).map(f => { const value = display(f.value, f.unit, settings); return <tr key={f.feature_id}><td>{f.feature_id}</td><td>{value.text} {value.unit}</td><td>{fixed(f.coverage * 100, 1)}%</td><td>{f.absence_reason ?? f.uncertainty}</td></tr>; })}</tbody></table></div>
          <p className="mono evidence-hash">Raw SHA-256: {man.raw[0].sha256}</p><p>Methods: {Object.values(man.method_versions).join(" · ")}</p>
        </details>
      </Panel>
    </>}
    <Panel title="Saved diagnostic cases" sub="Immutable local evidence snapshots; investigation status remains explicit">
      {!saved.length && <p>No cases saved yet.</p>}
      <ul className="plain-list">{saved.map(c => <li key={c.case_id}><button type="button" className="text-button" onClick={() => {
        const id = ++caseRequestId.current;
        setOpened(null);
        api.get<DiagnosticCase>(`/api/v1/cases/${c.case_id}`).then(value => { if (id === caseRequestId.current) setOpened(value); }).catch(e => { if (id === caseRequestId.current) setError(e.message); });
      }}>{c.title}</button> <Badge tone="amber">{c.source_kind}</Badge></li>)}</ul>
    </Panel>
    {opened && <CaseDetail key={opened.case_id} c={opened} data={data} session={session} theme={theme} onStartInvestigation={onStartInvestigation} />}
  </div>;
}

function Timeline({ man, choose }: { man: DerivationManifest; choose: (c: ContextInterval) => void }) {
  const origin = Date.parse(man.trip.wall_start_utc);
  const span = Math.max(1, Date.parse(man.trip.wall_end_utc) - origin);
  return <div className="drive-timeline" aria-label="Drive context timeline">
    {dimensions.map(dim => <div className="timeline-row" key={dim}><span>{pretty(dim)}</span><div className="timeline-track">
      {man.contexts.filter(c => c.dimension === dim).map((c, i) => {
        const seg = man.trip.segments.find(s => s.session_id === c.session_id && s.connection_epoch === c.connection_epoch)!;
        const offset = Date.parse(seg.wall_start_utc) - origin + (c.start_ns - seg.start_ns) / 1e6;
        const text = `${pretty(c.state)} · epoch ${c.connection_epoch} · ${(c.start_ns / 1e9).toFixed(2)}–${(c.end_ns / 1e9).toFixed(2)} s`;
        return <button key={i} type="button" data-state={c.state} onClick={() => choose(c)} title={text} aria-label={`${pretty(dim)}: ${text}`}
          style={{ left: `${offset / span * 100}%`, width: `${(c.end_ns - c.start_ns) / 1e6 / span * 100}%` }}>{pretty(c.state)}</button>;
      })}
    </div></div>)}
    <p className="muted small">Left to right: {fixed(span / 1000, 1)} s. Hatched spaces are unobserved; gray intervals have unknown context. Colors identify states, not health.</p>
  </div>;
}

function CaseDetail({ c, data, session, theme, onStartInvestigation }: { c: DiagnosticCase; data: SeriesData | null; session: string; theme: string; onStartInvestigation?: (caseId: string) => void }) {
  const { api } = useApp();
  const [links, setLinks] = useState<CaseEventLink[] | null>(null);
  const [linkError, setLinkError] = useState<string | null>(null);
  useEffect(() => {
    let cancelled = false;
    setLinks(null); setLinkError(null);
    api.get<{ links: CaseEventLink[] }>(`/api/v1/cases/${c.case_id}/events`)
      .then(r => { if (!cancelled) setLinks(r.links); }).catch(e => { if (!cancelled) setLinkError(e.message); });
    return () => { cancelled = true; };
  }, [api, c.case_id]);
  const charts: ChartSeries[] = c.windows.flatMap((w, i) => {
    if (w.spec.session_id !== session || data?.raw_sha256 !== w.raw_sha256) return [];
    const pts = data.series.find(s => s.signal_id === "battery.spread" && s.connection_epoch === w.spec.connection_epoch)?.points
      .filter(p => p[0] >= w.spec.start_ns / 1e9 && p[0] <= w.spec.end_ns / 1e9) ?? [];
    return [{ label: `${w.spec.role}: ${w.spec.label}`, color: i ? "--c4" : "--c1", dash: !!i,
      xs: pts.map(p => p[0] - w.spec.start_ns / 1e9), ys: pts.map(p => p[1]) }];
  });
  return <Panel title={c.title} sub={`${c.source_kind} · Investigating · No health assessment`}>
    {onStartInvestigation && <div className="investigation-case-entry"><p>Develop this question with competing hypotheses, evidence interpretations and an immutable revision history. This saved case stays unchanged.</p><button type="button" className="button" onClick={() => onStartInvestigation(c.case_id)}>Start investigation from this case</button></div>}
    <p><strong>Complaint:</strong> {c.complaint}</p><p><strong>Hypothesis:</strong> {c.hypothesis || "Not recorded"}</p>
    <p><strong>Next test:</strong> {c.next_test || "Not recorded"}</p><p><strong>Outcome:</strong> {c.outcome}</p>
    <div className="table-wrap"><table className="table"><thead><tr><th>Evidence</th><th>Interval</th><th>Mean spread</th><th>Eligible coverage</th><th>Mean current</th></tr></thead>
      <tbody>{c.windows.map(w => { const spread = w.features.find(f => f.feature_id === "battery.spread_mean"); const paired = w.strata.reduce((sum, s) => sum + s.eligible_s, 0) / ((w.spec.end_ns - w.spec.start_ns) / 1e9); return <tr key={w.window_id}><td>{w.spec.role}: {w.spec.label}</td><td>Epoch {w.spec.connection_epoch} · {w.spec.start_ns / 1e9}–{w.spec.end_ns / 1e9} s</td><td>{fixed(spread?.value, 3)} V</td><td>Spread {fixed((spread?.coverage ?? 0) * 100, 1)}%<br />Paired {fixed(paired * 100, 1)}%</td><td>{fixed(w.features.find(f => f.feature_id === "battery.current_mean")?.value)} A</td></tr>; })}</tbody></table></div>
    <p>Spread difference, symptom minus comparison: <strong>{fixed(c.comparison.unmatched_delta_v, 3)} V</strong> before current matching; <strong>{fixed(c.comparison.matched_delta_v, 3)} V</strong> after matching.</p>
    <p>Differences use only intervals with both fresh current and complete spread observations. Shared current bands cover symptom {fixed(c.comparison.symptom_common_fraction * 100, 1)}% · comparison {fixed(c.comparison.comparison_common_fraction * 100, 1)}% of that eligible paired time.</p>
    <p className="muted">{c.comparison.absence_reason ?? c.comparison.method}. {c.comparison.limitation}</p>
    <div className="case-event-links">
      <h4>Linked captured events</h4>
      {linkError ? <Notice tone="red" title="Event links could not be loaded">{linkError}</Notice> : links === null ? <p className="muted">Loading event evidence…</p> : links.length ? <div className="event-list">{links.map(link => <section key={`${link.window_id}:${link.evidence.window.event_id}`} aria-label={`${link.role} event evidence`}>
        <p><strong>{pretty(link.role)} event</strong></p><EventCard evidence={link.evidence} />
      </section>)}</div> : <p className="muted">No captured events are linked. These evidence intervals were selected manually.</p>}
    </div>
    {charts.length === 2 ? <><p className="muted small">Overlay aligned to each window's start, with display-only interpolation between observed points. Matching above is by current band, not by horizontal position.</p><Chart title="Case evidence spread comparison" unit="V" series={comparisonOverlay(charts)} theme={theme} syncKey="case" /></> : <p className="muted">Analyze the case's recorded drive above to view the trace overlay. Saved window calculations remain available here.</p>}
    <CaseBatteryInvestigation diagnostic={c} />
    <details><summary>Evidence provenance</summary>{c.windows.map(w => <div key={w.window_id} className="evidence-hash mono"><p>{w.window_id}</p><p>Raw: {w.raw_sha256}</p><p>Derivation: {w.derivation_sha256}</p><p>Method: {w.method_version}; {w.exchange_seqs.length} referenced exchanges</p></div>)}</details>
  </Panel>;
}
