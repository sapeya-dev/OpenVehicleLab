import { useState } from "react";
import { useApp } from "../context";
import { Notice, Panel } from "../components/ui";
import { convertThreshold, display } from "../format";
import type { EngineInvestigation, EngineScope, WorkspaceInterval } from "../generated/engine-investigation";
import { sameBatteryScope } from "./batteryView";
import { intervalPaths } from "./workspaceView";
import "../engine.css";

const seconds = (ns: number) => ns > 0 && ns < 10_000_000 ? "<0.01" : (ns / 1e9).toFixed(2);
const percent = (part: number, total: number) => total ? (100 * part / total).toFixed(1) + "%" : "Unavailable";
type Source = { scope: EngineScope; sha: string; configuration: string };

export function matchesEngine(report: EngineInvestigation, source: Source) {
  return sameBatteryScope(report.scope, source.scope) && report.raw_sha256 === source.sha
    && report.configuration.epoch_id === source.configuration && report.configuration.synthetic
    && report.health_claim_allowed === false && report.method === "engine-operation-1";
}

export function EnginePanel({ scope, sha, configuration }: Omit<Source, "scope"> & { scope: EngineScope | null }) {
  return <Panel title="Engine operation and warm-up" sub="Review coolant and engine speed during one recorded interval.">
    {scope && configuration && [scope.start_ns, scope.end_ns].every(Number.isSafeInteger)
      ? <EngineRequest key={JSON.stringify([scope, sha, configuration])} scope={scope} sha={sha} configuration={configuration} />
      : <p>Enter both bounds within the selected epoch, or clear both for the whole epoch.</p>}
  </Panel>;
}

// The keyed component owns its request. An old response cannot update a new selection.
function EngineRequest(source: Source) {
  const { api } = useApp();
  const [result, setResult] = useState<EngineInvestigation | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const { scope, sha } = source;
  async function analyze() {
    setBusy(true); setError(""); setResult(null);
    const params = new URLSearchParams({ expected_sha256: sha, connection_epoch: String(scope.connection_epoch),
      start_ns: String(scope.start_ns), end_ns: String(scope.end_ns) });
    try {
      const data = await api.get<EngineInvestigation>(`/api/v1/sessions/${encodeURIComponent(scope.session_id)}/engine-investigation?${params}`);
      if (!matchesEngine(data, source)) throw new Error("Source or interval changed. Reload the recording.");
      setResult(data);
    } catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }
  return <>
    <div className="engine-scope">
      <span>Epoch {scope.connection_epoch} · {seconds(scope.start_ns)}–{seconds(scope.end_ns)} s · {seconds(scope.end_ns - scope.start_ns)} s selected</span>
      <button type="button" className="button primary" disabled={busy} onClick={analyze}>{busy ? "Analyzing…" : "Analyze engine"}</button>
    </div>
    {error && <Notice tone="red" title="Engine analysis unavailable">{error}</Notice>}
    {result && <EngineResults report={result} />}
  </>;
}

function EngineTrace({ title, intervals, scope, unit }: {
  title: string; intervals: WorkspaceInterval[]; scope: EngineScope; unit: "rpm" | "degC";
}) {
  const { settings } = useApp();
  const graph = intervalPaths(intervals, scope, v => convertThreshold(v, unit, settings));
  const bounds = intervals.map(i => i.value);
  const min = display(Math.min(...bounds), unit, settings);
  const max = display(Math.max(...bounds), unit, settings);
  return <figure className="engine-trace">
    <figcaption>{title}<strong>{intervals.length ? `${min.text}–${max.text} ${max.unit}` : "Unavailable"}</strong></figcaption>
    {intervals.length > 0 && <svg role="img" aria-label={title + " over the selected time, gaps left blank"}
      viewBox="0 0 1000 100" preserveAspectRatio="none">
      <path d={graph.paths.join(" ")} vectorEffect="non-scaling-stroke" />
    </svg>}
    <div><span>{seconds(scope.start_ns)} s</span><span>{seconds(scope.end_ns)} s</span></div>
  </figure>;
}

function EngineResults({ report: r }: { report: EngineInvestigation }) {
  const { settings } = useApp();
  const total = r.scope.end_ns - r.scope.start_ns;
  const temp = (c: number) => { const t = display(c, "degC", settings); return t.text + " " + t.unit; };
  const change = r.coolant_change;
  const states = [
    ["Rotating in READY", r.rotating_ready_ns, "--c1"],
    ["Stopped in READY", r.stopped_ready_ns, "--c4"],
    ["READY off", r.not_ready_ns, "--c2"],
    ["Unknown", r.unknown_ns, "--muted"],
  ] as const;
  return <div className="engine-results">
    <h4>Operating time · {percent(total - r.unknown_ns, total)} classified</h4>
    <div className="engine-duration" aria-hidden="true">{states.map(([label, ns, color]) =>
      <span key={label} style={{ width: (100 * ns / total) + "%", background: "var(" + color + ")" }} />)}</div>
    <dl>{states.map(([label, ns, color]) => <div key={label}>
      <dt><i style={{ background: "var(" + color + ")" }} />{label}</dt><dd>{seconds(ns)} s</dd>
    </div>)}</dl>
    <h4>Coolant during continuous rotation in READY</h4>
    {change ? <p>From <strong>{temp(change.first_c)}</strong> at {seconds(change.first_ns)} s to <strong>{temp(change.last_c)}</strong> at {seconds(change.last_ns)} s
      {" "}over {seconds(change.last_ns - change.first_ns)} s. These are the first and last readings in the longest eligible interval with at least two observations.</p>
      : <p>Change unavailable. Two coolant readings are needed during uninterrupted rotation in READY.</p>}
    <p>Across all rotation in READY, time-weighted engine speed was <strong>{r.mean_rotating_rpm == null ? "unavailable" : Math.round(r.mean_rotating_rpm) + " rpm"}</strong>.
      {" "}Mean coolant was <strong>{r.mean_rotating_c == null ? "unavailable" : temp(r.mean_rotating_c)}</strong> over {seconds(r.coolant_rotating_ns)} of {seconds(r.rotating_ready_ns)} s.</p>
    <h4>Full selection · gaps left blank</h4>
    {r.display_truncated && <Notice title="Trace display limited" tone="amber">Only the first 2,000 intervals per channel are plotted. Totals use all eligible observations.</Notice>}
    <EngineTrace title="Coolant" scope={r.scope} intervals={r.coolant} unit="degC" />
    <EngineTrace title="Engine speed" scope={r.scope} intervals={r.rpm} unit="rpm" />
    <p className="muted">Synthetic observations only. The illustrative rotation threshold is 100 rpm. Calculated load is unavailable. RPM cannot establish fueling, misfires or combustion.</p>
    <details><summary>Engine method and source</summary>
      <p>{r.method} · A reading expires at the next sample, freshness deadline or epoch end. READY must be explicit. Missing RPM in READY counts as unknown.</p>
      <p>{r.scope.session_id} · epoch {r.scope.connection_epoch} · [{r.scope.start_ns}, {r.scope.end_ns}) ns</p>
      <p>Configuration {r.configuration.epoch_id}</p><p>Raw SHA-256 {r.raw_sha256}</p>
    </details>
  </div>;
}
