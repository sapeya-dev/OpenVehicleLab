import { useId, useState } from "react";
import type { HistoryComparison } from "../generated/history-comparison";
import { number, orderedTargets, percent, signed, timeFraction, utcLabel } from "./historyView";

/** Every glyph represents a recorded window. No lines interpolate between drives. */
export function HistoryPlots({ comparison }: { comparison: HistoryComparison }) {
  const targets = orderedTargets(comparison);
  const [block, setBlock] = useState(comparison.baseline.blocks[0]?.block ?? 1);
  const [targetId, setTargetId] = useState(targets[0]?.window.window_id);
  const target = targets.find(t => t.window.window_id === targetId) ?? targets[0];
  const reference = comparison.baseline.blocks.find(b => b.block === block);
  const detail = target?.blocks.find(b => b.block === block);
  const id = useId();
  if (!reference || !target) return <p>No block results are available in this saved comparison.</p>;
  const offset = (value: number) => value - reference.center_mv;
  const values = [0, offset(reference.minimum_mv), offset(reference.maximum_mv), ...targets.flatMap(t => {
    const b = t.blocks.find(v => v.block === block);
    return [b?.matched_delta_mv, b?.unmatched_delta_mv].filter((v): v is number => v != null);
  })];
  const low = Math.min(...values), high = Math.max(...values), padding = Math.max(2, (high - low) * .12);
  const min = low - padding, max = high + padding;
  const y = (value: number) => (max - value) / (max - min) * 260;
  const first = targets[0].window.scope_start_utc_ns, last = targets.at(-1)!.window.scope_start_utc_ns;
  const x = (ns: string) => 40 + timeFraction(ns, first, last) * 920;
  const rangeTop = y(offset(reference.maximum_mv)), rangeBottom = y(offset(reference.minimum_mv));
  const iqrTop = y(offset(reference.q75_mv)), iqrBottom = y(offset(reference.q25_mv));
  const largest = Math.max(1, ...target.blocks.flatMap(b => [Math.abs(b.matched_delta_mv ?? 0), Math.abs(b.unmatched_delta_mv ?? 0)]));

  return <div className="history-results">
    <div className="history-plot-heading"><div><span className="history-eyebrow">Recorded response over time</span><h3>What changed under the same conditions?</h3><p>Compare the relative block response with the accepted reference. A change in driving conditions can move the unmatched result.</p></div>
      <label>History block<select value={block} onChange={e => setBlock(Number(e.target.value))}>{comparison.baseline.blocks.map(b => <option key={b.block} value={b.block}>Block {String(b.block).padStart(2, "0")}</option>)}</select></label>
    </div>
    <figure className="history-trend" aria-labelledby={`${id}-title`}>
      <figcaption id={`${id}-title`}><strong>Block {String(block).padStart(2, "0")} · change from reference, mV</strong><span>Each measure uses its own corresponding reference center.</span></figcaption>
      <div className="history-trend-grid"><div className="history-y-axis" aria-hidden="true">{[0, .25, .5, .75, 1].map(f => <span key={f} style={{ top: `${f * 100}%` }}>{signed(max - (max - min) * f)}</span>)}</div>
        <div className="history-trend-surface" onClick={event => {
          const rect = event.currentTarget.getBoundingClientRect();
          const point = (event.clientX - rect.left) / rect.width * 1000;
          const nearest = targets.reduce((a, b) => Math.abs(x(a.window.scope_start_utc_ns) - point) <= Math.abs(x(b.window.scope_start_utc_ns) - point) ? a : b);
          setTargetId(nearest.window.window_id);
        }}><svg viewBox="0 0 1000 280" preserveAspectRatio="none" role="img" aria-label={`Block ${block} matched and unmatched changes; reference shading is descriptive, not a confidence interval. Select a recording below for exact values.`}>
          <rect x="0" y={rangeTop} width="1000" height={Math.max(1, rangeBottom - rangeTop)} className="history-range" />
          <rect x="0" y={iqrTop} width="1000" height={Math.max(1, iqrBottom - iqrTop)} className="history-iqr" />
          {[0, 65, 130, 195, 260].map(t => <line key={t} x1="0" x2="1000" y1={t} y2={t} className="history-grid-line" />)}
          <line x1="0" x2="1000" y1={y(0)} y2={y(0)} className="history-zero" />
          <line x1={x(target.window.scope_start_utc_ns)} x2={x(target.window.scope_start_utc_ns)} y1="0" y2="280" className="history-active-line" />
          {targets.map(t => {
            const b = t.blocks.find(v => v.block === block), px = x(t.window.scope_start_utc_ns);
            return <g key={t.window.window_id}>
              {b?.unmatched_delta_mv != null && <rect x={px - 6} y={y(b.unmatched_delta_mv) - 6} width="12" height="12" className="history-unmatched-point" />}
              {b?.matched_delta_mv != null ? <circle cx={px} cy={y(b.matched_delta_mv)} r="6" className="history-matched-point" />
                : <path d={`M${px - 6},265L${px + 6},277 M${px - 6},277L${px + 6},265`} className="history-absent-point" />}
            </g>;
          })}
        </svg></div>
      </div>
      <div className="history-date-axis"><span>{utcLabel(first)}</span><span>{utcLabel(last)}</span></div>
      <div className="history-legend"><span><i className="history-legend-matched" /> Condition matched</span><span><i className="history-legend-unmatched" /> Unmatched</span><span><i className="history-legend-range" /> Reference min–max / middle 50%</span><span>× Insufficient matched support</span></div>
      <p className="muted">Shading shows matched reference recording scores around their center. It is descriptive variability, not a confidence interval or a healthy range. Separate points never imply measurements between drives.</p>
    </figure>
    <div className="history-recording-picker" role="group" aria-label="Inspect history recording">{targets.map((t, i) => <button type="button" key={t.window.window_id} className="history-recording-button" aria-pressed={target.window.window_id === t.window.window_id} onClick={() => setTargetId(t.window.window_id)}>
      <strong>Recording {i + 1}</strong><span>{utcLabel(t.window.scope_start_utc_ns, false)}</span><small>{t.absence_reasons.length ? "Insufficient support" : `${percent(t.support.fraction)} matched`}</small>
    </button>)}</div>
    <div className="history-target-summary" aria-live="polite"><div><span>Condition-matched change</span><strong>{signed(detail?.matched_delta_mv)}{detail?.matched_delta_mv != null && " mV"}</strong><small>Fixed reference conditions and weights</small></div>
      <div><span>Unmatched change</span><strong>{signed(detail?.unmatched_delta_mv)}{detail?.unmatched_delta_mv != null && " mV"}</strong><small>Includes the observed driving mix</small></div>
      <div><span>Time in reference cells</span><strong>{percent(target.support.fraction)}</strong><small>{number(target.support.matched_s)} / {number(target.support.scope_s)} s of the full selected window</small></div>
    </div>
    {target.absence_reasons.length > 0 && <div className="notice" data-tone="amber"><strong>Matched comparison unavailable</strong><ul>{target.absence_reasons.map(reason => <li key={reason}>{reason}</li>)}</ul><p>Unmatched evidence, when present, does not replace a supported condition-matched result.</p></div>}
    <figure className="history-block-profile"><figcaption><strong>All blocks in the selected recording</strong><span>Change from reference · mV · select a block to inspect its history</span></figcaption>
      <div className="history-profile-scroll"><div className="history-profile-bars">{target.blocks.map(b => <button key={b.block} type="button" aria-pressed={block === b.block} aria-label={`Inspect block ${b.block}: matched ${signed(b.matched_delta_mv)}, unmatched ${signed(b.unmatched_delta_mv)} mV`} onClick={() => setBlock(b.block)}>
        <span className="history-bar-track">{([b.matched_delta_mv, b.unmatched_delta_mv] as const).map((v, i) => v == null ? <span key={i} className="history-bar-absence" style={{ left: i ? "60%" : "25%" }}>×</span> : <i key={i} className={i ? "history-unmatched-bar" : "history-matched-bar"} style={{ left: i ? "58%" : "20%", height: `${Math.abs(v) / largest * 46}%`, bottom: `${v >= 0 ? 50 : 50 - Math.abs(v) / largest * 46}%` }} />)}</span>
        <strong>{String(b.block).padStart(2, "0")}</strong>
      </button>)}</div></div>
    </figure>
    <div className="history-reference-stat"><strong>Block {block} reference variability</strong><span>Center {signed(reference.center_mv)} mV · min–max {signed(reference.minimum_mv)} to {signed(reference.maximum_mv)} mV · middle 50% {signed(reference.q25_mv)} to {signed(reference.q75_mv)} mV · sample SD {number(reference.sample_sd_mv)} mV.</span><p>One score per reference recording. Repeated observations within one drive do not increase the recording count.</p></div>
    <details className="history-details"><summary>Exact block values and selected-recording support</summary>
      <p>{target.window.report.source.session_id} · {utcLabel(target.window.scope_start_utc_ns)} · epoch {target.window.report.scope.connection_epoch}</p>
      <p>Eligible voltage: {percent(target.window.report.voltage_coverage.fraction)} ({number(target.window.report.voltage_coverage.eligible_s)} / {number(target.window.report.voltage_coverage.scope_s)} s). Matched support always uses the full selected window.</p>
      {target.support.missing_cells?.length ? <p>Missing fixed cells: {target.support.missing_cells.join("; ")}</p> : null}
      <div className="table-wrap"><table className="table"><caption>Selected recording: scores and differences in mV</caption><thead><tr><th>Block</th><th>Matched score</th><th>Matched change</th><th>Unmatched score</th><th>Unmatched change</th></tr></thead><tbody>{target.blocks.map(b => <tr key={b.block}><th scope="row">{b.block}</th><td>{signed(b.matched_mean_mv)}</td><td>{signed(b.matched_delta_mv)}</td><td>{signed(b.unmatched_mean_mv)}</td><td>{signed(b.unmatched_delta_mv)}</td></tr>)}</tbody></table></div>
      <h4>Excluded sweeps in this window</h4><ul>{Object.entries(target.window.report.excluded_sweeps).filter(([, n]) => n > 0).map(([reason, count]) => <li key={reason}>{reason.replaceAll("_", " ")}: {count}</li>)}</ul>
      {!Object.values(target.window.report.excluded_sweeps).some(n => n > 0) && <p>No excluded sweeps reported.</p>}
    </details>
  </div>;
}
