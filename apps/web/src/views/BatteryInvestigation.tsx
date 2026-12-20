import { useEffect, useRef, useState } from "react";
import { useApp } from "../context";
import { Badge, Notice, Panel } from "../components/ui";
import type { BatteryInvestigation as Investigation, BatteryScope } from "../generated/battery-investigation";
import type { BatteryCaseEvidence } from "../generated/battery-case-evidence";
import type { DiagnosticCase } from "../generated/diagnostic-case";
import { BatteryPlots } from "./BatteryPlots";
import { batteryScope, caseBatteryMatches, clampBatteryTime, investigationMatches, residualColor, signed, thermalDifference } from "./batteryView";

const number = (value: number | null, digits = 1) => value == null ? "Not available" : value.toFixed(digits);
const percent = (value: number) => `${(value * 100).toFixed(1)}%`;
const pretty = (value: string) => value.replaceAll("_", " ");
const scopeText = (scope: BatteryScope) => `Epoch ${scope.connection_epoch} · ${(scope.start_ns / 1e9).toFixed(2)}–${(scope.end_ns / 1e9).toFixed(2)} s`;

export function BatteryInvestigationPanel({ session, sha256, epoch, segments, start, end, eventLabel }: {
  session: string; sha256: string; epoch: number; segments: { connection_epoch: number; start_ns: number; end_ns: number }[];
  start: string; end: string; eventLabel?: string;
}) {
  const { api } = useApp();
  const [selection, setSelection] = useState("epoch");
  const [report, setReport] = useState<Investigation | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const request = useRef(0);
  useEffect(() => { setSelection(start || end ? "selected" : "epoch"); }, [session, epoch, start, end]);
  const scope = batteryScope(session, epoch, segments, start, end, selection === "selected");
  const scopeKey = scope ? `${scope.session_id}:${scope.connection_epoch}:${scope.start_ns}:${scope.end_ns}:${sha256}` : "invalid";
  useEffect(() => { request.current++; setReport(null); setError(null); setBusy(false); }, [scopeKey]);
  useEffect(() => () => { request.current++; }, []);

  async function investigate() {
    if (!scope) return;
    const id = ++request.current;
    setBusy(true); setError(null); setReport(null);
    const query = new URLSearchParams({ connection_epoch: String(scope.connection_epoch), start_ns: String(scope.start_ns), end_ns: String(scope.end_ns), expected_sha256: sha256 });
    try {
      const result = await api.get<Investigation>(`/api/v1/sessions/${encodeURIComponent(session)}/battery-investigation?${query}`);
      if (id !== request.current) return;
      if (!investigationMatches(result, scope, sha256)) throw new Error("Battery evidence differs from the selected drive or interval. Reload the recorded drive before continuing.");
      setReport(result);
    } catch (e) { if (id === request.current) setError((e as Error).message); }
    finally { if (id === request.current) setBusy(false); }
  }

  return <div className="battery-workspace"><Panel title="Battery investigation" sub="Look for relative patterns in recorded blocks, with driving conditions beside them">
    <div className="battery-intro"><p>Compare blocks from the same sweep, then inspect the current, charge level and temperatures at that moment. A relative difference can guide a follow-up investigation; it does not identify a failed block or measure battery health.</p><Badge tone="blue">Offline evidence</Badge></div>
    <div className="battery-scope-bar">
      <label>Battery analysis scope<select value={selection} onChange={e => setSelection(e.target.value)}>
        <option value="epoch">Whole selected connection epoch</option><option value="selected">{eventLabel ? `Event interval: ${eventLabel}` : "Selected evidence interval"}</option>
      </select></label>
      <p>{scope ? scopeText(scope) : "Enter a nonempty interval within the selected epoch above."}</p>
      <button type="button" className="button primary" disabled={busy || !scope} onClick={() => void investigate()}>{busy ? "Analyzing battery…" : "Investigate battery"}</button>
    </div>
    {error && <Notice tone="red" title="Battery analysis unavailable">{error}</Notice>}
    {report && scope && investigationMatches(report, scope, sha256) ? <BatteryExplorer key={scopeKey} report={report} /> : !busy && !error && <div className="battery-empty"><strong>One epoch. Every recorded block.</strong><p>Choose the scope, then calculate the residual heatmap and synchronized traces. Selected events use their captured bounds; requested prehistory is never filled in.</p></div>}
  </Panel></div>;
}

export function BatteryExplorer({ report }: { report: Investigation }) {
  const { settings } = useApp();
  const [selectedBlock, setBlock] = useState(report.block_ids[0] ?? 1);
  const [time, setTime] = useState(report.intervals[0]?.start_ns ?? report.scope.start_ns);
  // A role switch can supply another epoch before the reset effect runs.
  const block = report.block_ids.includes(selectedBlock) ? selectedBlock : report.block_ids[0] ?? 1;
  const cursor = clampBatteryTime(time, report.scope);
  useEffect(() => {
    setBlock(current => report.block_ids.includes(current) ? current : report.block_ids[0] ?? 1);
    setTime(report.intervals[0]?.start_ns ?? report.scope.start_ns);
  }, [report]);
  const residuals = report.residuals.filter(r => r.block === block);
  const slopes = report.slopes.filter(s => s.block === block);
  const tempUnit = settings.temp === "F" ? "°F" : "°C";
  const excluded = Object.entries(report.excluded_sweeps).filter(([, count]) => count > 0);
  return <div className="battery-explorer">
    <div className="battery-evidence-banner"><strong>{report.configuration.synthetic ? "Synthetic battery investigation" : "Recorded battery investigation"}</strong><span>No health assessment · block measurements, not individual modules</span></div>
    <div className="battery-metrics">
      <div><span>Eligible voltage coverage</span><strong>{percent(report.voltage_coverage.fraction)}</strong><small>{number(report.voltage_coverage.eligible_s)} / {number(report.voltage_coverage.scope_s)} s of the full requested window</small></div>
      <div><span>Coherent sweeps used</span><strong>{report.sweeps_used} <small>/ {report.sweeps_total}</small></strong><small>{report.block_ids.length} block positions per eligible sweep</small></div>
      <div><span>Scope</span><strong>{number((report.scope.end_ns - report.scope.start_ns) / 1e9)} s</strong><small>{scopeText(report.scope)}</small></div>
    </div>
    {(report.display_truncated || report.traces.some(t => t.display_truncated)) && <Notice tone="amber" title="Displayed detail is truncated">Calculations use the original eligible intervals. The bounded charts omit some detail; blank areas may be omitted display intervals and must not be read as zero or as proof of a recording gap.</Notice>}
    {!report.intervals.length && <Notice tone="amber" title="No eligible block intervals">There is no coherent voltage evidence to plot in this scope. Coverage and exclusions below explain the absence; no block ranking is available.</Notice>}
    {report.block_ids.length > 0 && <BatteryPlots report={report} block={block} time={cursor} onBlock={setBlock} onTime={setTime} />}
    <div className="battery-thermal-summary">{report.thermal.map(metric => <div key={metric.metric}>
      <span>{metric.metric === "temperature_spread" ? "Battery temperature spread" : "Battery minus intake temperature"}</span>
      <strong>{metric.mean === null ? "Not available" : `${number(thermalDifference(metric.mean, settings))} ${tempUnit}`}</strong>
      <small>{percent(metric.coverage.fraction)} eligible · {number(metric.coverage.eligible_s)} / {number(metric.coverage.scope_s)} s</small>
      <p>{metric.absence_reason ?? (metric.metric === "temperature_spread" ? "Duration-weighted difference between battery sensors; intake is not required." : "Duration-weighted battery–intake difference; valid intake and battery channels are both required.")}</p>
    </div>)}</div>
    <details className="battery-methods"><summary>Mechanic detail: block {String(block).padStart(2, "0")} · methods, coverage and limits</summary>
      <h4>Residuals by load direction</h4><p>A residual is the block voltage minus the median of its own coherent sweep. These means are weighted by eligible duration. Charging, discharge and rest remain separate.</p>
      {residuals.length ? <div className="table-wrap"><table className="table"><caption>Block {block} relative voltage by current band</caption><thead><tr><th>Direction / current band</th><th>Mean residual</th><th>Range</th><th>Eligible coverage</th><th>Absence</th></tr></thead><tbody>{residuals.map((r, i) => <tr key={i}><td>{pretty(r.direction)} · {r.current_band}</td><td>{signed(r.mean_mv)} mV</td><td>{signed(r.min_mv)} to {signed(r.max_mv)} mV</td><td>{percent(r.coverage.fraction)} · {number(r.coverage.eligible_s)} / {number(r.coverage.scope_s)} s</td><td>{r.absence_reason ?? "Available"}</td></tr>)}</tbody></table></div> : <p>No eligible load-direction residual summaries.</p>}
      <h4>Exploratory load response</h4><p>Relative residual change per ampere, separated by direction, SOC and temperature band. This is not laboratory internal resistance; fit error describes the fitted data, not statistical confidence.</p>
      {slopes.length ? <div className="table-wrap"><table className="table"><caption>Block {block} load-response cohorts</caption><thead><tr><th>Direction / conditions</th><th>Relative slope</th><th>Fit error</th><th>Current range</th><th>Eligible coverage</th><th>Limits / absence</th></tr></thead><tbody>{slopes.map((s, i) => <tr key={i}><td>{pretty(s.direction)}<br />SOC {s.soc_band}<br />Temperature {s.temperature_band}</td><td>{s.slope_mv_per_a == null ? "Not available" : `${signed(s.slope_mv_per_a, 3)} mV/A`}</td><td>{s.fit_rmse_mv == null ? "Not available" : `${number(s.fit_rmse_mv, 2)} mV RMSE`}</td><td>{number(s.current_range_a)} A</td><td>{percent(s.coverage.fraction)} · {number(s.coverage.eligible_s)} / {number(s.coverage.scope_s)} s</td><td>{s.absence_reason ?? s.interpretation ?? "Exploratory relative response"}</td></tr>)}</tbody></table></div> : <p>No eligible load-response cohort. A slope is not fabricated when coverage or current variation is insufficient.</p>}
      <h4>Excluded sweeps</h4>{excluded.length ? <ul>{excluded.map(([reason, count]) => <li key={reason}>{pretty(reason)}: {count}</li>)}</ul> : <p>No excluded sweeps reported.</p>}
      <h4>Method limitations</h4><ul>{report.limitations.map((limit, i) => <li key={i}>{limit}</li>)}</ul>
      <p>Thermal bands retain their canonical °C definitions even when chart temperatures are displayed in °F.</p>
    </details>
    <details className="battery-provenance"><summary>Battery evidence provenance</summary><dl>
      <dt>Raw recording SHA-256</dt><dd className="mono">{report.source.sha256}</dd><dt>Source</dt><dd>{report.source.source_mode} · {report.source.integrity} · {report.source.session_id}</dd>
      <dt>Method</dt><dd>{report.method_version ?? "battery-investigation-1"}</dd><dt>Configuration epoch</dt><dd className="mono">{report.configuration.epoch_id}</dd>
      <dt>Profile / decoder</dt><dd>{report.configuration.profile_id} · {report.configuration.decoder_version}</dd><dt>Profile hash</dt><dd className="mono">{report.configuration.profile_hash}</dd>
      <dt>Calibration observations</dt><dd>{report.configuration.calibrations?.join(" · ") || "None recorded"}</dd><dt>Scope</dt><dd>{scopeText(report.scope)} · half-open [start, end)</dd>
    </dl></details>
  </div>;
}

export function CaseBatteryInvestigation({ diagnostic }: { diagnostic: DiagnosticCase }) {
  // Case evidence must disappear synchronously when the owner changes, including
  // while the next request is pending or fails. A keyed child resets every state.
  return <CaseBatteryContent key={diagnostic.case_id} diagnostic={diagnostic} />;
}

function CaseBatteryContent({ diagnostic }: { diagnostic: DiagnosticCase }) {
  const { api, notify, theme } = useApp();
  const [analyses, setAnalyses] = useState<BatteryCaseEvidence[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [selected, setSelected] = useState(0);
  const [role, setRole] = useState<"comparison" | "symptom">("symptom");
  const request = useRef(0);
  useEffect(() => {
    const id = ++request.current;
    api.get<{ analyses: BatteryCaseEvidence[] }>(`/api/v1/cases/${diagnostic.case_id}/battery-investigation`).then(result => {
      if (id !== request.current) return;
      if (!result.analyses.every(e => caseBatteryMatches(e, diagnostic))) throw new Error("Saved battery evidence differs from this case’s source hashes or windows.");
      setAnalyses(result.analyses);
    }).catch(e => { if (id === request.current) setError(e.message); });
    return () => { request.current++; };
  }, [api, diagnostic]);

  async function save() {
    const id = ++request.current;
    setBusy(true); setError(null);
    try {
      const result = await api.post<BatteryCaseEvidence>(`/api/v1/cases/${diagnostic.case_id}/battery-investigation`, {});
      if (id !== request.current) return;
      if (!caseBatteryMatches(result, diagnostic)) throw new Error("Battery comparison differs from the open case. Reopen the case before continuing.");
      setAnalyses(previous => [result, ...(previous ?? []).filter(e => JSON.stringify(e) !== JSON.stringify(result))]);
      setSelected(0); notify("Battery comparison saved with this case");
    } catch (e) { if (id === request.current) setError((e as Error).message); }
    finally { if (id === request.current) setBusy(false); }
  }
  const evidence = analyses?.[selected];
  const assessment = evidence?.assessment;
  const scale = Math.max(1, ...(assessment?.differences.map(d => Math.abs(d.difference_mv)) ?? []));
  return <section className="battery-workspace battery-case" aria-label="Case battery investigation">
    <div className="battery-case-head"><div><h3>Battery comparison</h3><p>Compare the case’s saved windows under shared current, charge-level and temperature conditions. Results are saved as immutable evidence; the original case remains unchanged.</p></div><button type="button" className="button primary" disabled={busy} onClick={() => void save()}>{busy ? "Calculating and saving…" : "Analyze and save battery comparison"}</button></div>
    {error && <Notice tone="red" title="Case battery evidence unavailable">{error}</Notice>}
    {analyses === null && !error && <p role="status">Loading saved battery evidence…</p>}
    {analyses?.length === 0 && <p className="battery-empty">No battery comparison has been saved for this case yet.</p>}
    {!!analyses?.length && <label className="battery-saved-choice">Saved battery analysis<select value={selected} onChange={e => setSelected(Number(e.target.value))}>{analyses.map((item, i) => <option key={i} value={i}>{i + 1} · {item.comparison.method_version ?? "battery-investigation-1"} · {item.assessment.status === "comparable" ? "Shared conditions available" : "Insufficient shared support"}</option>)}</select></label>}
    {evidence && assessment && <>
      <div className="battery-comparison-summary"><h4>{assessment.status === "comparable" ? "Comparison on shared conditions" : "Insufficient shared support"}</h4><p>{number(assessment.common_support_s)} s common support across {assessment.matched_strata} matched condition bands. Comparison window: {percent(assessment.comparison_fraction)} supported · symptom window: {percent(assessment.symptom_fraction)} supported.</p>
        <p>Each fraction uses its full requested window. Common support uses the smaller eligible duration in each shared band; coarse matching does not remove every confounding factor.</p>
        {assessment.reasons.length > 0 && <ul>{assessment.reasons.map((reason, i) => <li key={i}>{reason}</li>)}</ul>}
      </div>
      {assessment.status === "comparable" && assessment.differences.length > 0 ? <figure className="battery-difference-chart"><figcaption><strong>Relative residual change by block</strong><span>Symptom minus comparison · mV · blue below, purple above</span></figcaption><div className="battery-difference-bars">{assessment.differences.map(d => <div key={d.block} className="battery-difference-column"><div className="battery-difference-track"><span style={{ bottom: `${d.difference_mv >= 0 ? 50 : 50 - Math.abs(d.difference_mv) / scale * 48}%`, height: `${Math.abs(d.difference_mv) / scale * 48}%`, background: residualColor(d.difference_mv, scale, theme === "dark") }} /></div><strong>{String(d.block).padStart(2, "0")}</strong><span>{signed(d.difference_mv)}</span></div>)}</div><p className="muted">Relative voltage response only; no block is classified as good or failed.</p><details><summary>Exact matched block values</summary><div className="table-wrap"><table className="table"><thead><tr><th>Block</th><th>Comparison residual</th><th>Symptom residual</th><th>Difference</th></tr></thead><tbody>{assessment.differences.map(d => <tr key={d.block}><td>{d.block}</td><td>{signed(d.comparison_mean_mv)} mV</td><td>{signed(d.symptom_mean_mv)} mV</td><td>{signed(d.difference_mv)} mV</td></tr>)}</tbody></table></div></details></figure> : <Notice tone="amber" title="No comparative block values">The evidence does not support a condition-matched numerical comparison. Inspect either window below without interpreting absence as zero difference.</Notice>}
      <div className="battery-role-choice" role="group" aria-label="Saved battery window"><button type="button" className="button" aria-pressed={role === "comparison"} onClick={() => setRole("comparison")}>Comparison window</button><button type="button" className="button" aria-pressed={role === "symptom"} onClick={() => setRole("symptom")}>Symptom window</button></div>
      <BatteryExplorer key={selected} report={evidence[role]} />
      <details className="battery-provenance"><summary>Saved comparison identity</summary><p className="mono">Case SHA-256: {evidence.case_sha256}</p><p className="mono">Comparison window: {evidence.comparison_window_id}</p><p className="mono">Symptom window: {evidence.symptom_window_id}</p><p>Comparison method: {assessment.method ?? "Condition-matched relative residuals"}</p></details>
    </>}
  </section>;
}
