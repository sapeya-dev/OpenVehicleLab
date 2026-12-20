import { useEffect, useId, useMemo, useRef } from "react";
import type { BatteryInvestigation, BatteryScope, BatteryTrace } from "../generated/battery-investigation";
import { useApp } from "../context";
import { clipIntervals, displayGaps, intervalAt, intervalPath, plotValue, residualColor, signed } from "./batteryView";

const COLORS = ["--c1", "--c4", "--muted", "--c5", "--text"];
const timeText = (ns: number) => `${(ns / 1e9).toFixed(2)} s`;

export function BatteryPlots({ report, block, time, onTime, onBlock }: {
  report: BatteryInvestigation; block: number; time: number; onTime: (ns: number) => void; onBlock: (block: number) => void;
}) {
  const { settings, theme } = useApp();
  const canvas = useRef<HTMLCanvasElement>(null);
  const id = useId();
  const scope = report.scope;
  const span = scope.end_ns - scope.start_ns;
  const blockIndex = report.block_ids.indexOf(block);
  const selected = intervalAt(report.intervals, time);
  const maxResidual = useMemo(() => Math.max(1, ...report.intervals.flatMap(i => i.residuals_mv.map(Math.abs))), [report]);
  const percentage = (time - scope.start_ns) / span * 100;
  const rows = report.block_ids.length;
  const rowHeight = 25;

  useEffect(() => {
    const el = canvas.current;
    if (!el) return;
    const draw = () => {
      const width = el.clientWidth, height = rows * rowHeight;
      const ratio = window.devicePixelRatio || 1;
      el.width = Math.round(width * ratio); el.height = Math.round(height * ratio);
      const ctx = el.getContext("2d");
      if (!ctx) return;
      ctx.scale(ratio, ratio);
      for (const interval of clipIntervals(report.intervals, scope)) {
        const x = (interval.start_ns - scope.start_ns) / span * width;
        const w = (interval.end_ns - interval.start_ns) / span * width;
        interval.residuals_mv.forEach((v, index) => {
          ctx.fillStyle = residualColor(v, maxResidual, theme === "dark");
          ctx.fillRect(x, index * rowHeight, w, rowHeight - 1);
        });
      }
    };
    const resize = new ResizeObserver(draw); resize.observe(el); draw();
    return () => resize.disconnect();
  }, [report, scope, span, rows, maxResidual, theme]);

  const selectPoint = (element: HTMLElement, x: number, y?: number) => {
    const rect = element.getBoundingClientRect();
    const fraction = Math.max(0, Math.min(1, (x - rect.left) / rect.width));
    onTime(Math.min(scope.end_ns - 1, Math.round(scope.start_ns + fraction * span)));
    if (y !== undefined) onBlock(report.block_ids[Math.max(0, Math.min(rows - 1, Math.floor((y - rect.top) / rowHeight)))]);
  };

  const voltage: BatteryTrace = { signal_id: `Block ${block} raw voltage`, unit: "V", intervals: report.intervals
    .map(i => ({ start_ns: i.start_ns, end_ns: i.end_ns, value: i.voltages_v[blockIndex] })) };
  const current = report.traces.filter(t => t.signal_id === "hv_battery.current");
  const soc = report.traces.filter(t => t.signal_id === "hv_battery.soc");
  const temperatures = report.traces.filter(t => t.signal_id.startsWith("hv_battery.temperature.") || t.signal_id === "hv_battery.intake_temperature");
  const emptyText = report.display_truncated ? "No displayed interval; source detail may have been omitted." : "No eligible voltage interval at this time.";

  return <div className="battery-plots">
    <div className="battery-inspector">
      <label htmlFor={`${id}-block`}>Inspect block<select id={`${id}-block`} value={block} onChange={e => onBlock(Number(e.target.value))}>
        {report.block_ids.map(n => <option value={n} key={n}>Block {String(n).padStart(2, "0")}</option>)}
      </select></label>
      <label className="battery-time-control" htmlFor={`${id}-time`}>Shared time cursor · {timeText(time)}
        <input id={`${id}-time`} type="range" min={scope.start_ns} max={scope.end_ns - 1} step={Math.max(1, Math.floor(span / 1000))} value={time}
          onChange={e => onTime(Number(e.target.value))} aria-valuetext={timeText(time)} />
      </label>
      <div className="battery-cursor-reading" aria-live="polite" aria-atomic="true"><span>Block {String(block).padStart(2, "0")} at cursor</span>
        <strong>{selected ? `${signed(selected.residuals_mv[blockIndex])} mV` : "Not displayed"}</strong>
        <small>{selected ? `${selected.voltages_v[blockIndex].toFixed(3)} V · relative to this sweep’s median` : emptyText}</small>
      </div>
    </div>
    <figure className="battery-heatmap" aria-labelledby={`${id}-heat-title`}>
      <figcaption id={`${id}-heat-title`}><strong>Every block, over time</strong><span>Voltage minus the same sweep’s median · mV</span></figcaption>
      <div className="battery-heat-body">
        <div className="battery-block-labels" aria-hidden="true">{report.block_ids.map(n => <span key={n} data-selected={n === block}>{String(n).padStart(2, "0")}</span>)}</div>
        <div className="battery-heat-surface" style={{ height: rows * rowHeight }}
          onPointerDown={e => selectPoint(e.currentTarget, e.clientX, e.clientY)}
          onPointerMove={e => { if (e.buttons === 1) selectPoint(e.currentTarget, e.clientX, e.clientY); }}>
          <canvas ref={canvas} role="img" aria-label="Signed block residual heatmap. Use the block selector and shared time slider for exact values. Hatched areas have no displayed eligible interval." />
          <div className="battery-selected-row" style={{ top: blockIndex * rowHeight, height: rowHeight }} />
          <div className="battery-cursor" style={{ left: `${percentage}%` }} />
        </div>
      </div>
      <div className="battery-heat-axis"><span>{timeText(scope.start_ns)}</span><span>Recorded time · epoch {scope.connection_epoch}</span><span>{timeText(scope.end_ns)}</span></div>
      <div className="battery-legend"><span>Below median</span><span className="battery-color-scale" style={{ background: `linear-gradient(to right, ${residualColor(-maxResidual, maxResidual, theme === "dark")}, ${residualColor(0, maxResidual, theme === "dark")}, ${residualColor(maxResidual, maxResidual, theme === "dark")})` }} />
        <span>Above median</span><span>−{maxResidual.toFixed(0)} / 0 / +{maxResidual.toFixed(0)} mV</span><span className="battery-gap-key" /> <span>No displayed interval</span></div>
      <p className="muted">Color shows a relative voltage difference, not battery health. Select a block and move the shared time slider with the keyboard, or tap and drag the heatmap.</p>
    </figure>
    <div className="battery-trace-grid">
      <IntervalPlot title={`Block ${String(block).padStart(2, "0")} raw voltage`} traces={[voltage]} scope={scope} time={time} onTime={onTime} unit="V" />
      <IntervalPlot title="Signed battery current" subtitle="Positive: discharge · negative: charge" traces={current} scope={scope} time={time} onTime={onTime} unit="A" />
      <IntervalPlot title="State of charge" subtitle="Charge level, not capacity or health" traces={soc} scope={scope} time={time} onTime={onTime} unit="%" />
      <IntervalPlot title="Battery and intake temperatures" traces={temperatures} scope={scope} time={time} onTime={onTime} unit={settings.temp === "F" ? "°F" : "°C"} />
    </div>
    <p className="battery-chart-note">All charts share the same time axis. Lines show eligible held intervals only; no interpolation across missing or expired observations.</p>
  </div>;
}

function IntervalPlot({ title, subtitle, traces, scope, time, onTime, unit }: {
  title: string; subtitle?: string; traces: BatteryTrace[]; scope: BatteryScope; time: number; onTime: (ns: number) => void; unit: string;
}) {
  const { settings } = useApp();
  const id = useId();
  const series = useMemo(() => traces.map(t => ({ ...t, intervals: t.intervals.map(i => ({ ...i, value: plotValue(i.value, t.unit, settings) })) })), [traces, settings.temp]);
  const values = series.flatMap(t => t.intervals.map(i => i.value));
  const low = values.length ? Math.min(...values) : 0, high = values.length ? Math.max(...values) : 1;
  const padding = Math.max((high - low) * .08, unit === "V" ? .01 : .5);
  const min = low - padding, max = high + padding;
  const x = (time - scope.start_ns) / (scope.end_ns - scope.start_ns) * 1000;
  const gaps = displayGaps(series.flatMap(trace => trace.intervals), scope);
  const name = (s: string) => s.startsWith("hv_battery.temperature.") ? s.split(".").at(-1)! : s === "hv_battery.intake_temperature" ? "Intake" : title;
  return <figure className="battery-interval-plot" aria-labelledby={`${id}-title`}>
    <figcaption id={`${id}-title`}><strong>{title}</strong>{subtitle && <span>{subtitle}</span>}</figcaption>
    <div className="battery-plot-values">{series.length ? series.map((trace, i) => {
      const at = intervalAt(trace.intervals, time);
      return <span key={trace.signal_id} style={{ borderColor: `var(${COLORS[i % COLORS.length]})` }}><span>{series.length > 1 ? name(trace.signal_id) : "At cursor"}</span> <strong>{at ? `${at.value.toFixed(unit === "V" ? 3 : 1)} ${unit}` : "No displayed value"}</strong></span>;
    }) : <span>No eligible trace supplied</span>}</div>
    <div className="battery-plot-surface" onPointerDown={e => {
      const r = e.currentTarget.getBoundingClientRect();
      onTime(Math.min(scope.end_ns - 1, Math.max(scope.start_ns, Math.round(scope.start_ns + (e.clientX - r.left) / r.width * (scope.end_ns - scope.start_ns)))));
    }}>
      <svg viewBox="0 0 1000 120" preserveAspectRatio="none" role="img" aria-label={`${title}; gaps are not connected; use shared time cursor for values`}>
        <defs><pattern id={`${id}-gap`} patternUnits="userSpaceOnUse" width="9" height="9"><path d="M-2,2L2,-2 M0,9L9,0 M7,11L11,7" stroke="var(--line)" strokeWidth="2" /></pattern></defs>
        {gaps.map((gap, i) => <rect key={i} x={(gap.start_ns - scope.start_ns) / (scope.end_ns - scope.start_ns) * 1000} y="0" width={(gap.end_ns - gap.start_ns) / (scope.end_ns - scope.start_ns) * 1000} height="120" fill={`url(#${id}-gap)`} />)}
        {[0, 250, 500, 750, 1000].map(v => <line key={v} x1={v} x2={v} y1="0" y2="120" className="battery-grid-line" />)}
        {[30, 60, 90].map(v => <line key={v} x1="0" x2="1000" y1={v} y2={v} className="battery-grid-line" />)}
        {series.map((trace, i) => <path key={trace.signal_id} d={intervalPath(trace.intervals, scope, min, max)} fill="none" stroke={`var(${COLORS[i % COLORS.length]})`} strokeWidth="1.7" vectorEffect="non-scaling-stroke" />)}
        <line x1={x} x2={x} y1="0" y2="120" className="battery-svg-cursor" />
      </svg>
      <span className="battery-y-max">{high.toFixed(unit === "V" ? 3 : 1)} {unit}</span><span className="battery-y-min">{low.toFixed(unit === "V" ? 3 : 1)} {unit}</span>
    </div>
    <div className="battery-plot-axis"><span>{timeText(scope.start_ns)}</span><span>{timeText(scope.end_ns)}</span></div>
    {traces.some(t => t.display_truncated) && <p className="battery-truncation">Displayed trace is truncated; uncovered chart areas may be omitted detail.</p>}
  </figure>;
}
