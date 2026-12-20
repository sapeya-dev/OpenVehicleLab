import { useEffect, useRef } from "react";
import uPlot from "uplot";
import "uplot/dist/uPlot.min.css";

export interface ChartSeries {
  label: string;
  xs: number[];
  ys: (number | null)[];
  color: string; // CSS variable name, e.g. "--c1"
  dash?: boolean;
}

export interface ReferenceLine { value: number; label: string }

interface Props {
  title: string;
  unit: string;
  series: ChartSeries[];
  height?: number;
  refs?: ReferenceLine[];
  syncKey?: string;
  theme: string; // re-create on theme change so colors follow CSS variables
}

function cssVar(el: Element, name: string): string {
  return getComputedStyle(el).getPropertyValue(name).trim() || "#888";
}

/** Merge series with different timestamps onto one x axis; absent = null (a gap). */
export function align(series: ChartSeries[]): uPlot.AlignedData {
  if (series.length === 1) {
    const { xs, ys } = series[0];
    if (xs.every((x, i) => i === 0 || xs[i - 1] <= x)) return [xs, ys] as uPlot.AlignedData;
    // uPlot draws in array order; unsorted points would draw lines back across the chart.
    const order = xs.map((_, i) => i).sort((a, b) => xs[a] - xs[b]);
    return [order.map((i) => xs[i]), order.map((i) => ys[i])] as uPlot.AlignedData;
  }
  const xs = Array.from(new Set(series.flatMap((s) => s.xs))).sort((a, b) => a - b);
  const index = new Map(xs.map((x, i) => [x, i]));
  const cols = series.map((s) => {
    const col: (number | null)[] = new Array(xs.length).fill(null);
    s.xs.forEach((x, i) => { col[index.get(x)!] = s.ys[i]; });
    return col;
  });
  return [xs, ...cols] as uPlot.AlignedData;
}

export function Chart({ title, unit, series, height = 180, refs = [], syncKey = "ts", theme }: Props) {
  const host = useRef<HTMLDivElement>(null);
  const plot = useRef<uPlot | null>(null);
  const refsRef = useRef(refs);
  refsRef.current = refs;

  useEffect(() => {
    const el = host.current;
    if (!el) return;
    const ink = cssVar(el, "--muted");
    const grid = cssVar(el, "--line");
    const opts: uPlot.Options = {
      width: Math.max(200, el.clientWidth),
      height,
      title: undefined,
      cursor: { sync: { key: syncKey, setSeries: false }, drag: { x: false, y: false }, points: { size: 6 } },
      legend: { live: true },
      scales: { x: { time: false } },
      axes: [
        { stroke: ink, grid: { stroke: grid, width: 1 }, ticks: { stroke: grid }, values: (_u, v) => v.map((s) => fmtTime(s)) },
        { stroke: ink, grid: { stroke: grid, width: 1 }, ticks: { stroke: grid }, label: unit, labelSize: 16, size: 56 },
      ],
      series: [
        { label: "t", value: (_u, v) => (v == null ? "—" : fmtTime(v)) },
        ...series.map((s) => ({
          label: s.label,
          stroke: cssVar(el, s.color),
          width: 2,
          dash: s.dash ? [6, 4] : undefined,
          spanGaps: false,
          points: { show: false },
          value: (_u: uPlot, v: number | null) => (v == null ? "—" : `${round(v)} ${unit}`),
        })),
      ],
      hooks: {
        draw: [
          (u) => {
            const ctx = u.ctx;
            const color = cssVar(el, "--amber");
            for (const r of refsRef.current) {
              const y = u.valToPos(r.value, "y", true);
              if (y < u.bbox.top || y > u.bbox.top + u.bbox.height) continue;
              ctx.save();
              ctx.strokeStyle = color;
              ctx.setLineDash([4, 4]);
              ctx.lineWidth = 1 * devicePixelRatio;
              ctx.beginPath();
              ctx.moveTo(u.bbox.left, y);
              ctx.lineTo(u.bbox.left + u.bbox.width, y);
              ctx.stroke();
              ctx.fillStyle = color;
              ctx.font = `${11 * devicePixelRatio}px system-ui, sans-serif`;
              ctx.fillText(r.label, u.bbox.left + 6 * devicePixelRatio, y - 4 * devicePixelRatio);
              ctx.restore();
            }
          },
        ],
      },
    };
    const p = new uPlot(opts, align(series), el);
    plot.current = p;
    const ro = new ResizeObserver(() => p.setSize({ width: Math.max(200, el.clientWidth), height }));
    ro.observe(el);
    return () => { ro.disconnect(); p.destroy(); plot.current = null; };
    // Series identity (labels/colors) and theme define the plot; data updates below.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [theme, height, unit, syncKey, series.map((s) => s.label + s.color).join("|")]);

  useEffect(() => {
    plot.current?.setData(align(series));
  });

  const empty = series.every((s) => !s.ys.some((v) => v !== null));
  return (
    <figure className="chart" aria-label={`${title} chart (${unit})`}>
      <div ref={host} className="chart-host" />
      {empty && <figcaption className="chart-empty">No valid samples yet</figcaption>}
    </figure>
  );
}

function round(v: number): string {
  return Math.abs(v) >= 100 ? v.toFixed(0) : Math.abs(v) >= 10 ? v.toFixed(1) : v.toFixed(3);
}

function fmtTime(s: number): string {
  const m = Math.floor(s / 60);
  const sec = Math.floor(s % 60);
  return m ? `${m}:${String(sec).padStart(2, "0")}` : `${sec}s`;
}
