export type TempUnit = "C" | "F";

export interface Settings {
  temp: TempUnit;
  theme: "system" | "light" | "dark";
  contrast: boolean;
  engineering: boolean;
}

export const DEFAULT_SETTINGS: Settings = { temp: "C", theme: "system", contrast: false, engineering: false };

/** Convert a value for display. Stored and exported values stay SI/metric. */
export function display(value: number | null | undefined, unit: string, s: Pick<Settings, "temp">): { text: string; unit: string } {
  let u = unit;
  let v = value;
  if (unit === "degC") {
    u = s.temp === "F" ? "°F" : "°C";
    if (v != null && s.temp === "F") v = v * 9 / 5 + 32;
  } else if (unit === "%") {
    u = "%";
  } else if (unit === "km/h") {
    u = "km/h";
  }
  if (v == null || Number.isNaN(v)) return { text: "—", unit: u };
  return { text: fmt(v, unit), unit: u };
}

export function fmt(v: number, unit = ""): string {
  const digits = unit === "V" ? 3 : unit === "A" || unit === "%" ? 1 : unit === "rpm" ? 0 : Math.abs(v) < 10 ? 1 : 0;
  return v.toLocaleString(undefined, { minimumFractionDigits: digits, maximumFractionDigits: digits });
}

/** Threshold in display units (for chart reference lines). */
export function convertThreshold(v: number, unit: string, s: Pick<Settings, "temp">): number {
  return unit === "degC" && s.temp === "F" ? v * 9 / 5 + 32 : v;
}

export function age(ms: number | null | undefined, now = Date.now()): string {
  if (ms == null) return "no data";
  const s = Math.max(0, (now - ms) / 1000);
  if (s < 1.5) return "just now";
  if (s < 90) return `${Math.round(s)} s ago`;
  if (s < 5400) return `${Math.round(s / 60)} min ago`;
  return `${Math.round(s / 3600)} h ago`;
}

export function bytes(n: number): string {
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  return `${(n / 1024 / 1024).toFixed(1)} MB`;
}

export function seconds(ns: number): string {
  const s = ns / 1e9;
  const m = Math.floor(s / 60);
  return m ? `${m}:${String(Math.floor(s % 60)).padStart(2, "0")}` : `${s.toFixed(1)} s`;
}

export const QUALITY_TEXT: Record<string, string> = {
  valid: "Current", stale: "Stale — no recent value", missing: "No data", invalid: "Invalid", incomplete: "Incomplete",
};

export const EVIDENCE_TEXT: Record<string, string> = {
  synthetic: "Synthetic — simulator, not vehicle evidence",
  candidate: "Candidate — unverified decoding",
  cross_validated: "Cross-validated on this vehicle",
};

/**
 * Apply the temperature setting to free text from the backend (finding
 * explanations). "by +25.0 degC" and signed values are differences; other
 * values are absolute temperatures.
 */
export function localizeText(text: string, s: Pick<Settings, "temp">): string {
  return text.replace(/(by\s+)?([+-]?\d+(?:\.\d+)?)\s*degC/g, (_m, by: string | undefined, num: string) => {
    const signed = /^[+-]/.test(num);
    const digits = (num.split(".")[1] ?? "").length;
    let v = Number(num);
    if (s.temp === "F") v = by || signed ? v * 9 / 5 : v * 9 / 5 + 32;
    const out = (signed && v >= 0 ? "+" : "") + v.toFixed(digits);
    return `${by ?? ""}${out} ${s.temp === "F" ? "°F" : "°C"}`;
  });
}

const REASONS: [RegExp, string | ((...m: string[]) => string)][] = [
  [/^block_(\d+): (.*)$/, (_m, n, rest) => `block ${Number(n)}: ${plainReason(rest)}`],
  [/^sentinel_not_available.*$/, "the ECU answered “not available”"],
  [/^no_response: timeout.*$/, "no answer in time"],
  [/^no_response: no_data.*$/, "no answer"],
  [/^no_response: adapter_error.*$/, "the adapter reported an error"],
  [/^no_response.*$/, "no answer"],
  [/^negative_response.*$/, "the ECU refused the request"],
  [/^transport_reported_truncation$/, "the reply was cut short"],
  [/^unexpected_response_prefix.*$/, "the reply did not match the request"],
  [/^unexpected_responder.*$/, "the answer came from a different ECU"],
  [/^implausible_(high|low).*$/, "value outside the plausible range"],
  [/^payload_too_short.*$/, "the reply was too short"],
  [/^payload_trailing_bytes.*$/, "the reply had unexpected extra bytes"],
  [/^topology_mismatch.*$/, "the block count differs from the profile"],
  [/^time_skewed.*$/, "timestamp out of order"],
];

/** A quality reason in plain words. The raw code stays visible in the engineering view. */
export function plainReason(r: string): string {
  for (const [re, out] of REASONS) {
    const m = r.match(re);
    if (m) return typeof out === "string" ? out : out(...m);
  }
  return r.replace(/_/g, " ");
}

export function reasonsText(reasons: readonly string[] | null | undefined, engineering: boolean): string {
  if (!reasons?.length) return "";
  return engineering ? reasons.join("; ") : [...new Set(reasons.map(plainReason))].join("; ");
}
