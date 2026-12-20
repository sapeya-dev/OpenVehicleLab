import { useCallback, useEffect, useState } from "react";
import { useApp, useLive } from "../context";
import { bytes, display, fmt, seconds } from "../format";
import type { Bookmark, Comparison, RecordedSession, SessionSummary } from "../api";
import { Badge, Notice, Panel } from "../components/ui";
import { CaptureControls } from "./CaptureControls";

export function Sessions() {
  const { api, caps, notify } = useApp();
  const st = useLive();
  const ses = st.status?.session;
  const active = !!ses && (ses.state === "running" || ses.state === "starting");
  const [recorded, setRecorded] = useState<RecordedSession[]>([]);
  const [scenario, setScenario] = useState("normal");
  const [speed, setSpeed] = useState(1);
  const [duration, setDuration] = useState("");
  const [record, setRecord] = useState(true);
  const [selected, setSelected] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const refresh = useCallback(() => {
    api.sessions().then((r) => setRecorded([...r.recorded].reverse())).catch((e) => setError(String(e.message ?? e)));
  }, [api]);
  useEffect(() => { refresh(); }, [refresh, ses?.state]);

  const act = async (fn: () => Promise<unknown>, ok: string) => {
    setError(null);
    try { await fn(); notify(ok); refresh(); } catch (e) { setError((e as Error).message); }
  };
  const scenarios = caps?.scenarios ?? [];

  return (
    <div className="view">
      {error && <Notice tone="red" title="Request failed">{error}</Notice>}
      <div className="grid-2">
        <Panel title="Start a simulation" sub="Synthetic data from the project simulator; never vehicle evidence">
          <form className="form" onSubmit={(e) => { e.preventDefault(); act(() => api.startSimulation({ scenario, speed, duration_s: duration ? Number(duration) : null, record }), `Started ${scenario}`); }}>
            <label>Scenario
              <select value={scenario} onChange={(e) => setScenario(e.target.value)}>
                {scenarios.map((s) => <option key={s.name} value={s.name}>{s.name}</option>)}
              </select>
            </label>
            <p className="muted small">{scenarios.find((s) => s.name === scenario)?.description}</p>
            <div className="form-row">
              <label>Speed
                <select value={speed} onChange={(e) => setSpeed(Number(e.target.value))}>
                  {[1, 2, 5, 10, 20].map((v) => <option key={v} value={v}>{v}×</option>)}
                </select>
              </label>
              <label>Duration (s, optional)
                <input type="number" min={1} max={86400} inputMode="numeric" value={duration} onChange={(e) => setDuration(e.target.value)} placeholder="until stopped" />
              </label>
            </div>
            <label className="check"><input type="checkbox" checked={record} onChange={(e) => setRecord(e.target.checked)} /> Record to a session file</label>
            <div className="button-row">
              <button type="submit" className="button primary" disabled={active}>Start simulation</button>
              {active && <button type="button" className="button" onClick={() => act(() => api.stop(ses!.id), "Stopped")}>Stop {ses!.mode}</button>}
            </div>
            {active && <p className="muted small">One session at a time. Stop the current {ses!.mode} first.</p>}
          </form>
        </Panel>
        <Panel title="Live vehicle" sub="Requires the WiCAN Pro adapter">
          <Notice tone="muted" title="Not available in this build">
            Vehicle acquisition is disabled until the adapter is commissioned and the generic profile is qualified on the car (B18–B19). Simulation and replay use the same pipeline.
          </Notice>
        </Panel>
      </div>

      <CaptureControls key={ses?.id ?? "no-session"} session={ses} />
      <Panel title="Recorded sessions" sub={`${recorded.length} file(s) in the sessions folder`} actions={<button type="button" className="button" onClick={refresh}>Refresh</button>}>
        {!recorded.length ? <p className="muted">No recordings yet.</p> : (
          <div className="table-wrap">
            <table className="table">
              <thead><tr><th>Session</th><th>Mode</th><th>Created (UTC)</th><th>Size</th><th><span className="sr-only">Actions</span></th></tr></thead>
              <tbody>
                {recorded.map((r) => (
                  <tr key={r.id} aria-selected={selected === r.id}>
                    <td><button type="button" className="text-button" onClick={() => setSelected(selected === r.id ? null : r.id)}>{r.id}</button>{r.scenario && <div className="muted small">{r.scenario}</div>}</td>
                    <td><Badge tone={r.mode === "simulation" ? "amber" : "blue"}>{r.mode}</Badge></td>
                    <td className="num">{r.created_utc.replace("T", " ").replace("Z", "")}</td>
                    <td className="num">{bytes(r.bytes)}</td>
                    <td className="actions">
                      <button type="button" className="button small" disabled={active} onClick={() => act(() => api.startReplay(r.id, 5), `Replaying ${r.id}`)}>Replay</button>
                      <button type="button" className="button small" onClick={() => setSelected(r.id)}>Open</button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Panel>
      {selected && <SessionDetail key={selected} id={selected} others={recorded.filter((r) => r.id !== selected)} running={ses?.id === selected && active} />}
    </div>
  );
}

function SessionDetail({ id, others, running }: { id: string; others: RecordedSession[]; running: boolean }) {
  const { api, notify, catalog, settings } = useApp();
  const nameOf = (id: string) => catalog.find((c) => c.id === id)?.name ?? id;
  const unitOf = (u: string) => display(0, u, settings).unit;
  const val = (v: number | null | undefined, u: string) => (v != null ? display(v, u, settings).text : "—");
  // A temperature difference converts without the 32° offset.
  const diff = (v: number | null | undefined, u: string) =>
    v == null ? "—" : fmt(u === "degC" && settings.temp === "F" ? v * 9 / 5 : v, u);
  const [summary, setSummary] = useState<SessionSummary | null>(null);
  const [marks, setMarks] = useState<Bookmark[]>([]);
  const [label, setLabel] = useState("");
  const [at, setAt] = useState("");
  const [other, setOther] = useState("");
  const [cond, setCond] = useState("");
  const [cmp, setCmp] = useState<Comparison | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const loadMarks = useCallback(() => api.bookmarks(id).then(setMarks).catch(() => {}), [api, id]);
  useEffect(() => {
    if (!running) api.summary(id).then(setSummary).catch((e) => setErr(e.message));
    loadMarks();
  }, [api, id, running, loadMarks]);
  const wrap = (fn: () => Promise<unknown>) => async () => {
    setErr(null);
    try { await fn(); } catch (e) { setErr((e as Error).message); }
  };

  return (
    <Panel title={`Session ${id}`} sub={summary ? `${summary.source_mode} · ${summary.scenario ?? ""} · ${fmt(summary.duration_s)} s · integrity ${summary.integrity}${summary.contains_vin ? " · contains VIN" : ""}` : running ? "Still running — summary, report and export are available after it stops" : "Loading…"}>
      {err && <Notice tone="red" title="Request failed">{err}</Notice>}
      <div className="button-row">
        <button type="button" className="button primary" disabled={running} onClick={wrap(() => api.openReport(id, other || undefined))}>Open printable report</button>
        <button type="button" className="button" disabled={running} onClick={wrap(async () => { await api.download(`/api/v1/sessions/${encodeURIComponent(id)}/export?format=csv`, `${id}.csv`); notify("CSV exported (redacted)"); })}>Export CSV</button>
        <button type="button" className="button" disabled={running} onClick={wrap(() => api.download(`/api/v1/sessions/${encodeURIComponent(id)}/export?format=json`, `${id}.json`))}>Export JSON</button>
        <button type="button" className="button" disabled={running} onClick={wrap(() => api.download(`/api/v1/sessions/${encodeURIComponent(id)}/export?format=session`, `${id}.jsonl`))}>Redacted session file</button>
      </div>
      <p className="muted small">Exports remove the VIN and other identifiers by default. Unredacted export is CLI-only.</p>

      <div className="grid-2 inner">
        <div>
          <h4>Bookmarks</h4>
          <form className="form-row" onSubmit={(e) => { e.preventDefault(); wrap(async () => { await api.addBookmark(id, Math.round(Number(at || 0) * 1e9), label); setLabel(""); setAt(""); loadMarks(); })(); }}>
            <label>At (s)<input type="number" min={0} step="0.1" value={at} onChange={(e) => setAt(e.target.value)} required /></label>
            <label>Label<input value={label} maxLength={120} onChange={(e) => setLabel(e.target.value)} required /></label>
            <button type="submit" className="button">Add bookmark</button>
          </form>
          {!marks.length ? <p className="muted">No bookmarks.</p> : (
            <ul className="plain-list">
              {marks.map((b) => (
                <li key={b.id} className="row-between">
                  <span><strong>{seconds(b.t_ns)}</strong> {b.label}</span>
                  <button type="button" className="text-button" aria-label={`Delete bookmark ${b.label}`} onClick={wrap(async () => { await api.deleteBookmark(id, b.id); loadMarks(); })}>Delete</button>
                </li>
              ))}
            </ul>
          )}
        </div>
        <div>
          <h4>Compare with another session</h4>
          <form className="form-row" onSubmit={(e) => { e.preventDefault(); wrap(async () => setCmp(await api.compare(id, other, cond ? Number(cond) : undefined)))(); }}>
            <label>Session
              <select value={other} onChange={(e) => setOther(e.target.value)} required>
                <option value="">Choose…</option>
                {others.map((o) => <option key={o.id} value={o.id}>{o.id}</option>)}
              </select>
            </label>
            <label>Only when |current| below (A)<input type="number" min={1} value={cond} onChange={(e) => setCond(e.target.value)} placeholder="any load" /></label>
            <button type="submit" className="button" disabled={running || !other}>Compare</button>
          </form>
        </div>
      </div>
      {cmp && (
        <div className="table-wrap">
          <p className="muted small">{cmp.note}{cmp.condition ? ` Condition: ${cmp.condition}.` : ""}</p>
          <table className="table">
            <thead><tr><th>Signal</th><th className="num">Mean A</th><th className="num">Mean B</th><th className="num">Δ (B−A)</th><th className="num">Samples A/B</th></tr></thead>
            <tbody>
              {cmp.rows.map((r) => (
                <tr key={r.signal_id}>
                  <td>{nameOf(r.signal_id)} <span className="muted">{unitOf(r.unit)}</span></td>
                  <td className="num">{val(r.a.mean, r.unit)}</td>
                  <td className="num">{val(r.b?.mean, r.unit)}</td>
                  <td className="num">{diff(r.delta_mean, r.unit)}</td>
                  <td className="num">{r.a.valid}/{r.b?.valid ?? 0}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {summary && (
        <details className="summary-details">
          <summary>Signal statistics ({summary.signals.length})</summary>
          <div className="table-wrap">
            <table className="table">
              <thead><tr><th>Signal</th><th className="num">Valid</th><th className="num">Not valid</th><th className="num">Min</th><th className="num">Mean</th><th className="num">Max</th><th className="num">Rate Hz</th><th className="num">Gaps</th></tr></thead>
              <tbody>
                {summary.signals.map((s) => (
                  <tr key={s.signal_id}>
                    <td>{nameOf(s.signal_id)} <span className="muted">{unitOf(s.unit)}</span></td>
                    <td className="num">{s.valid}</td><td className="num">{s.not_valid}</td>
                    <td className="num">{val(s.min, s.unit)}</td>
                    <td className="num">{val(s.mean, s.unit)}</td>
                    <td className="num">{val(s.max, s.unit)}</td>
                    <td className="num">{s.achieved_hz ?? "—"}</td>
                    <td className="num">{s.gaps}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </details>
      )}
    </Panel>
  );
}
