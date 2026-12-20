import type { ChartSeries } from "../components/Chart";

/** Display-only interpolation between adjacent observed points. Null boundaries
 * and source endpoints are retained; analytics always use the backend's intervals. */
export function comparisonOverlay(series: ChartSeries[]): ChartSeries[] {
  const xs = Array.from(new Set(series.flatMap(s => s.xs))).sort((a, b) => a - b);
  return series.map(s => {
    let i = -1;
    const ys = xs.map(t => {
      while (i + 1 < s.xs.length && s.xs[i + 1] <= t) i++;
      if (i < 0 || t > s.xs.at(-1)!) return null;
      if (s.xs[i] === t) return s.ys[i];
      const a = s.ys[i], b = s.ys[i + 1];
      if (a == null || b == null) return null;
      const dt = s.xs[i + 1] - s.xs[i];
      return dt > 0 ? a + (b - a) * (t - s.xs[i]) / dt : null;
    });
    return { ...s, xs, ys };
  });
}
