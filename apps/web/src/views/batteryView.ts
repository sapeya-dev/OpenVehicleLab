import type { BatteryInvestigation, BatteryScope, BatteryTraceInterval } from "../generated/battery-investigation";
import type { BatteryCaseEvidence } from "../generated/battery-case-evidence";
import type { DiagnosticCase } from "../generated/diagnostic-case";
import type { Settings } from "../format";

type Bounds = Pick<BatteryTraceInterval, "start_ns" | "end_ns">;

export function clampBatteryTime(time: number, scope: Bounds) {
  return Math.max(scope.start_ns, Math.min(scope.end_ns - 1, time));
}

export function batteryScope(session: string, epoch: number, segments: (Bounds & { connection_epoch: number })[],
  start: string, end: string, selected: boolean): BatteryScope | null {
  const segment = segments.find(s => s.connection_epoch === epoch);
  if (!segment) return null;
  const a = selected ? Math.round(Number(start) * 1e9) : segment.start_ns;
  const b = selected ? Math.round(Number(end) * 1e9) : segment.end_ns;
  if (selected && (!start.trim() || !end.trim())) return null;
  if (!Number.isSafeInteger(a) || !Number.isSafeInteger(b) || a < segment.start_ns || b > segment.end_ns || b <= a) return null;
  return { session_id: session, connection_epoch: epoch, start_ns: a, end_ns: b };
}

export function sameBatteryScope(a: BatteryScope, b: BatteryScope) {
  return a.session_id === b.session_id && a.connection_epoch === b.connection_epoch && a.start_ns === b.start_ns && a.end_ns === b.end_ns;
}

export function investigationMatches(report: BatteryInvestigation, scope: BatteryScope, sha: string) {
  return sameBatteryScope(report.scope, scope) && report.source.session_id === scope.session_id && report.source.sha256 === sha;
}

export function caseBatteryMatches(evidence: BatteryCaseEvidence, diagnostic: DiagnosticCase) {
  return evidence.case_id === diagnostic.case_id && (["comparison", "symptom"] as const).every(role => {
    const window = diagnostic.windows.find(w => w.spec.role === role);
    return !!window && evidence[`${role}_window_id`] === window.window_id &&
      investigationMatches(evidence[role], window.spec, window.raw_sha256) &&
      evidence[role].configuration.epoch_id === diagnostic.configuration_epoch_id;
  });
}

/** Half-open eligible intervals: a cursor in a gap never borrows its neighbor. */
export function intervalAt<T extends Bounds>(intervals: T[], time: number): T | null {
  let lo = 0, hi = intervals.length;
  while (lo < hi) {
    const mid = (lo + hi) >>> 1;
    if (intervals[mid].start_ns <= time) lo = mid + 1; else hi = mid;
  }
  const found = intervals[lo - 1];
  return found && time < found.end_ns ? found : null;
}

export function clipIntervals<T extends Bounds>(intervals: T[], scope: Bounds): T[] {
  return intervals.filter(v => v.end_ns > scope.start_ns && v.start_ns < scope.end_ns)
    .map(v => ({ ...v, start_ns: Math.max(v.start_ns, scope.start_ns), end_ns: Math.min(v.end_ns, scope.end_ns) }));
}

export function displayGaps(intervals: Bounds[], scope: Bounds): Bounds[] {
  const gaps: Bounds[] = [];
  let cursor = scope.start_ns;
  for (const interval of clipIntervals(intervals, scope).sort((a, b) => a.start_ns - b.start_ns)) {
    if (interval.start_ns > cursor) gaps.push({ start_ns: cursor, end_ns: interval.start_ns });
    cursor = Math.max(cursor, interval.end_ns);
  }
  if (cursor < scope.end_ns) gaps.push({ start_ns: cursor, end_ns: scope.end_ns });
  return gaps;
}

/** Separate horizontal strokes show the supplied hold intervals, without interpolation. */
export function intervalPath(intervals: BatteryTraceInterval[], scope: Bounds, min: number, max: number, width = 1000, height = 120) {
  const span = scope.end_ns - scope.start_ns;
  if (span <= 0 || max <= min) return "";
  return clipIntervals(intervals, scope).filter(i => Number.isFinite(i.value)).map(i => {
    const y = height - (i.value - min) / (max - min) * height;
    return `M${((i.start_ns - scope.start_ns) / span * width).toFixed(2)},${y.toFixed(2)}H${((i.end_ns - scope.start_ns) / span * width).toFixed(2)}`;
  }).join(" ");
}

export function plotValue(value: number, unit: string, settings: Pick<Settings, "temp">) {
  return unit === "degC" && settings.temp === "F" ? value * 9 / 5 + 32 : value;
}

/** Thermal spread and battery-minus-intake are differences, with no Fahrenheit offset. */
export function thermalDifference(value: number | null, settings: Pick<Settings, "temp">) {
  return value === null ? null : settings.temp === "F" ? value * 9 / 5 : value;
}

export function signed(value: number | null | undefined, digits = 1) {
  return value == null || !Number.isFinite(value) ? "—" : `${value > 0 ? "+" : ""}${value.toFixed(digits)}`;
}

/** Blue/purple encode signed relative differences, never a health classification. */
export function residualColor(value: number, scale: number, dark = false) {
  const magnitude = Math.min(1, Math.abs(value) / Math.max(1, scale));
  return `hsl(${value < 0 ? 211 : 274} 62% ${dark ? 24 + magnitude * 43 : 97 - magnitude * 53}%)`;
}
