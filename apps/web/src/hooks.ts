import { useEffect } from "react";
import { useApp, useLive } from "./context";
import type { ChartSeries } from "./components/Chart";
import { convertThreshold } from "./format";

const requested = new Map<string, Set<string>>(); // session -> signals with history loaded

/** Load chart history for signals once per session (live data appends after). */
export function useHistory(signals: string[]): void {
  const { api, store } = useApp();
  const st = useLive();
  const sid = st.sessionId;
  const key = signals.join(",");
  useEffect(() => {
    if (!sid) return;
    const done = requested.get(sid) ?? new Set<string>();
    requested.set(sid, done);
    for (const s of signals) {
      if (done.has(s)) continue;
      done.add(s);
      api.samples(sid, s, 600).then((r) => store.applyHistory(s, r.buckets, sid)).catch(() => done.delete(s));
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [sid, key]);
}

/** Series for charts, converted to display units. */
export function useSeries(defs: { id: string; label: string; color: string; dash?: boolean }[]): ChartSeries[] {
  const { settings } = useApp();
  const st = useLive();
  useHistory(defs.map((d) => d.id));
  return defs.map((d) => {
    const s = st.series[d.id] ?? { xs: [], ys: [] };
    const unit = st.latest[d.id]?.unit ?? "";
    const ys = unit === "degC" && settings.temp === "F" ? s.ys.map((v) => (v == null ? null : convertThreshold(v, unit, settings))) : s.ys;
    // Extend every line to the latest session time so a signal that stopped shows a visible gap.
    const end = st.lastTns / 1e9;
    const lastX = s.xs[s.xs.length - 1];
    if (lastX !== undefined && end > lastX + 1) return { label: d.label, color: d.color, dash: d.dash, xs: [...s.xs, end], ys: [...ys, null] };
    return { label: d.label, color: d.color, dash: d.dash, xs: s.xs, ys };
  });
}
