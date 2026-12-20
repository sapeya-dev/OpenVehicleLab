import { useApp, useLive } from "../context";
import { Badge, Panel } from "../components/ui";
import { useRuleSet } from "./rules";

export function Settings() {
  const { settings, setSettings, caps } = useApp();
  const st = useLive();
  const ses = st.status?.session;
  const rs = useRuleSet();
  const set = <K extends keyof typeof settings>(k: K, v: (typeof settings)[K]) => setSettings({ ...settings, [k]: v });
  return (
    <div className="view">
      <div className="grid-2">
        <Panel title="Display" sub="Saved in this browser">
          <div className="form">
            <fieldset>
              <legend>Temperature unit</legend>
              {(["C", "F"] as const).map((u) => (
                <label key={u} className="check"><input type="radio" name="temp" checked={settings.temp === u} onChange={() => set("temp", u)} /> °{u}</label>
              ))}
            </fieldset>
            <fieldset>
              <legend>Appearance</legend>
              {(["system", "light", "dark"] as const).map((t) => (
                <label key={t} className="check"><input type="radio" name="theme" checked={settings.theme === t} onChange={() => set("theme", t)} /> {t[0].toUpperCase() + t.slice(1)}</label>
              ))}
            </fieldset>
            <label className="check"><input type="checkbox" checked={settings.contrast} onChange={(e) => set("contrast", e.target.checked)} /> High contrast</label>
            <label className="check"><input type="checkbox" checked={settings.engineering} onChange={(e) => set("engineering", e.target.checked)} /> Engineering view (query ids, quality reasons, scheduler)</label>
            <p className="muted small">Recordings and exports always keep metric units.</p>
          </div>
        </Panel>
        <Panel title="Connection" sub="Local backend on this computer">
          <dl className="facts">
            <dt>Backend stream</dt><dd><Badge tone={st.conn === "open" ? "green" : "red"}>{st.conn}</Badge></dd>
            <dt>Backend version</dt><dd>{st.status?.version ?? "—"}</dd>
            <dt>Profile</dt><dd>{st.status?.profile.id} v{st.status?.profile.version} <span className="muted">({st.status?.profile.kind})</span></dd>
            <dt>Profile hash</dt><dd className="mono">{st.status?.profile.hash.slice(0, 23)}…</dd>
            <dt>Rule set</dt><dd>{rs ? <>{rs.rule_set_id} v{rs.version} <span className="muted">(illustrative thresholds)</span></> : "—"}</dd>
            <dt>Vehicle adapter</dt><dd>{caps?.live_vehicle_acquisition ? "configured" : "WiCAN Pro not configured — simulation and replay only"}</dd>
            <dt>Write operations</dt><dd>{caps && caps.write_operations.length === 0 ? "none (read-only)" : caps?.write_operations.join(", ")}</dd>
            <dt>Session</dt><dd>{ses ? `${ses.id} (${ses.state})` : "none"}</dd>
            {ses?.transport && <><dt>Transport</dt><dd>{ses.transport}</dd></>}
            {ses?.epoch != null && <><dt>Connection epoch</dt><dd>{ses.epoch}{ses.connected ? "" : " (not connected)"}</dd></>}
            <dt>Missed stream batches</dt><dd>{st.streamGaps}</dd>
          </dl>
        </Panel>
      </div>
      {settings.engineering && ses?.scheduler && (
        <Panel title="Scheduler" sub={`Planned occupancy ${(ses.scheduler.planned_occupancy * 100).toFixed(0)}% of ${(ses.scheduler.ceiling * 100).toFixed(0)}% ceiling${ses.scheduler.degraded ? " · degraded" : ""} · ${ses.scheduler.pending_jobs} pending job(s)`}>
          <div className="table-wrap">
            <table className="table">
              <thead><tr><th>Query</th><th className="num">Planned Hz</th><th className="num">Achieved Hz</th><th className="num">Transactions</th><th className="num">p50 ms</th><th className="num">p95 ms</th><th>State</th></tr></thead>
              <tbody>
                {ses.scheduler.queries.map((q) => (
                  <tr key={q.query_id}>
                    <td className="mono">{q.query_id}</td>
                    <td className="num">{q.planned_hz.toFixed(2)}</td>
                    <td className="num">{q.achieved_hz.toFixed(2)}</td>
                    <td className="num">{q.transactions}</td>
                    <td className="num">{q.tx_p50_ms?.toFixed(0) ?? "—"}</td>
                    <td className="num">{q.tx_p95_ms?.toFixed(0) ?? "—"}</td>
                    <td>{q.in_backoff ? <Badge tone="amber">backoff ({q.failures_in_row} failures)</Badge> : <Badge tone="green">ok</Badge>}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Panel>
      )}
      {settings.engineering && (
        <Panel title="Recent events" sub="Newest first">
          <ul className="plain-list mono small">
            {[...st.events].reverse().slice(0, 40).map((e, i) => (
              <li key={i}>{(e.monotonic_ns / 1e9).toFixed(1)}s [{e.epoch}] {e.kind}{e.signal_id ? ` ${e.signal_id}` : ""}{e.detail ? ` — ${e.detail}` : ""}</li>
            ))}
          </ul>
        </Panel>
      )}
    </div>
  );
}
