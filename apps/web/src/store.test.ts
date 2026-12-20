import { describe, expect, it } from "vitest";
import { attentionItems, LiveStore, sweepView } from "./store";
import { checkSeq, type BatchMessage } from "./stream";
import { age, display } from "./format";
import type { FindingRec, Measurement, Sweep } from "./api";

const m = (signal_id: string, t_s: number, value: number | null, quality = "valid", extra: Partial<Measurement> = {}): Measurement => ({
  record: "m", signal_id, value, unit: "degC", quality: quality as Measurement["quality"], reasons: [], evidence: "synthetic",
  t_ns: Math.round(t_s * 1e9), epoch: 1, sweep_id: null, ...extra,
});
const batch = (seq: number, records: unknown[], session_id = "s1", extra: Partial<BatchMessage> = {}): BatchMessage =>
  ({ type: "batch", seq, session_id, records: records as BatchMessage["records"], ...extra });
const OK = { gap: false, missing: 0 };

describe("checkSeq", () => {
  it("accepts consecutive batches", () => {
    expect(checkSeq(null, { seq: 5 })).toEqual({ gap: false, missing: 0 });
    expect(checkSeq(5, { seq: 6 })).toEqual({ gap: false, missing: 0 });
  });
  it("reports skipped and server-dropped batches", () => {
    expect(checkSeq(5, { seq: 9 })).toEqual({ gap: true, missing: 3 });
    expect(checkSeq(5, { seq: 6, dropped_batches: 2 })).toEqual({ gap: true, missing: 2 });
  });
});

describe("LiveStore series", () => {
  it("draws invalid values as gaps, never as zero or a held value", () => {
    const s = new LiveStore();
    s.setFreshness({ a: 3000 });
    s.applyBatch(batch(1, [m("a", 1, 10), m("a", 2, null, "missing"), m("a", 3, 12)]), OK);
    expect(s.state.series.a.ys).toEqual([10, null, 12]);
    expect(s.state.latest.a.value).toBe(12);
  });
  it("breaks the line when samples are further apart than the freshness limit", () => {
    const s = new LiveStore();
    s.setFreshness({ a: 2000 });
    s.applyBatch(batch(1, [m("a", 1, 10), m("a", 10, 11)]), OK);
    expect(s.state.series.a.ys).toEqual([10, null, 11]);
  });
  it("breaks every line on a stream gap and on an epoch change", () => {
    const s = new LiveStore();
    s.setFreshness({ a: 10000, b: 10000 });
    s.applyBatch(batch(1, [m("a", 1, 1), m("b", 1, 2)]), OK);
    s.applyBatch(batch(3, [m("a", 2, 1)]), { gap: true, missing: 1 });
    expect(s.state.series.a.ys).toEqual([1, null, 1]);
    expect(s.state.series.b.ys).toEqual([2, null]);
    expect(s.state.streamGaps).toBe(1);
    s.applyBatch(batch(4, [m("a", 3, 5, "valid", { epoch: 2 })]), OK);
    expect(s.state.series.a.ys.slice(-2)).toEqual([null, 5]);
  });
  it("resets when a new session starts", () => {
    const s = new LiveStore();
    s.applyBatch(batch(1, [m("a", 1, 1)]), OK);
    s.applyBatch(batch(2, [m("b", 1, 1)], "s2"), OK);
    expect(Object.keys(s.state.series)).toEqual(["b"]);
    expect(s.state.sessionId).toBe("s2");
  });
  it("marks a signal stale from a stale event", () => {
    const s = new LiveStore();
    s.applyBatch(batch(1, [m("a", 1, 1), { record: "event", kind: "signal_stale", signal_id: "a", detail: "no value for 6 s", monotonic_ns: 7e9, epoch: 1, wall_utc: "" }]), OK);
    expect(s.state.latest.a.quality).toBe("stale");
  });
  it("seeds history from buckets with gaps", () => {
    const s = new LiveStore();
    s.setFreshness({ a: 3000 });
    s.applyHistory("a", [
      { t0_ns: 0, t1_ns: 1e9, count: 1, invalid: 0, last: 1 },
      { t0_ns: 1e9, t1_ns: 2e9, count: 0, invalid: 0, last: null },
      { t0_ns: 2e9, t1_ns: 3e9, count: 0, invalid: 2, last: null },
      { t0_ns: 9e9, t1_ns: 10e9, count: 1, invalid: 0, last: 3 },
    ]);
    expect(s.state.series.a.ys).toEqual([1, null, 3]);
  });
  it("ignores history that arrives after the session changed", () => {
    const s = new LiveStore();
    s.applyBatch(batch(1, [m("a", 1, 1)]), OK);
    s.applyHistory("a", [{ t0_ns: 16e9, t1_ns: 18e9, count: 1, invalid: 0, last: 21 }], "an-earlier-session");
    expect(s.state.series.a.ys).toEqual([1]);
  });
});

const sweep = (complete: boolean): Sweep => ({
  record: "battery_sweep", sweep_id: "sw1", query_id: "q", expected_blocks: 17, received_blocks: complete ? 17 : 16,
  declared_blocks: 17, missing_positions: complete ? [] : [15], complete, quality: complete ? "valid" : "incomplete",
  quality_reasons: [], span_ms: 50, source_atomicity: "single_response", exchange_seq: 1,
  timestamps: { request_started_monotonic_ns: 0, response_completed_monotonic_ns: 1e9, received_utc: "", timestamp_quality: "synthetic_virtual_clock" },
} as unknown as Sweep);
const blockId = (i: number) => `hv_battery.block_voltage.${String(i + 1).padStart(2, "0")}`;

describe("battery sweep", () => {
  it("keeps showing the previous sweep while the next one's blocks are still arriving", () => {
    const s = new LiveStore();
    const blocks = (id: string, v: number) => Array.from({ length: 17 }, (_, i) => m(blockId(i), 1, v, "valid", { unit: "V", sweep_id: id }));
    s.applyBatch(batch(1, [sweep(true), ...blocks("sw1", 15.4)]), OK);
    const next = blocks("sw2", 15.5);
    s.applyBatch(batch(2, [{ ...sweep(true), sweep_id: "sw2" }, ...next.slice(0, 10)]), OK);
    expect(s.state.sweep?.sweep_id).toBe("sw1");
    expect(Object.keys(s.state.sweepBlocks)).toHaveLength(17);
    s.applyBatch(batch(3, next.slice(10)), OK);
    expect(s.state.sweep?.sweep_id).toBe("sw2");
    expect(Object.values(s.state.sweepBlocks).every((b) => b.value === 15.5)).toBe(true);
  });
  it("computes spread only from a complete sweep", () => {
    const s = new LiveStore();
    const blocks = Array.from({ length: 17 }, (_, i) => m(blockId(i), 1, i === 8 ? 15.1 : 15.4, "valid", { unit: "V", sweep_id: "sw1" }));
    s.applyBatch(batch(1, [sweep(true), ...blocks]), OK);
    const v = sweepView(s.state);
    expect(v.complete).toBe(true);
    expect(v.min?.n).toBe(9);
    expect(v.spread).toBeCloseTo(0.3);
  });
  it("withholds spread and flags the missing block when incomplete", () => {
    const s = new LiveStore();
    const blocks = Array.from({ length: 17 }, (_, i) =>
      m(blockId(i), 1, i === 14 ? null : 15.4, i === 14 ? "missing" : "valid", { unit: "V", sweep_id: "sw1" }));
    s.applyBatch(batch(1, [sweep(false), ...blocks]), OK);
    const v = sweepView(s.state);
    expect(v.spread).toBeNull();
    expect(v.blocks[14]).toMatchObject({ n: 15, value: null, quality: "missing" });
    expect(attentionItems(s.state).find((a) => a.id === "sweep")?.detail).toContain("missing block 15");
  });
});

describe("stale sweep", () => {
  it("a disconnect makes the stored sweep history: no spread, flagged stale", () => {
    const s = new LiveStore();
    const sw = { record: "battery_sweep", sweep_id: "x", complete: true, expected_blocks: 2, received_blocks: 2, missing_positions: [], quality: "valid", t_ns: 1e9, epoch: 1 };
    const blocks = [1, 2].map((n) => m(`hv_battery.block_voltage.0${n}`, 1, 15 + n / 10, "valid", { sweep_id: "x", unit: "V" }));
    s.applyBatch(batch(1, [sw, ...blocks]), OK);
    expect(sweepView(s.state, 2).spread).not.toBeNull();
    s.applyBatch(batch(2, [{ record: "event", kind: "disconnected", monotonic_ns: 2e9, epoch: 1, wall_utc: "" }]), OK);
    const v = sweepView(s.state, 2);
    expect(v.stale).toBe(true);
    expect(v.spread).toBeNull();
  });
});

describe("attention", () => {
  it("shows findings with basis and gate, critical first; no score", () => {
    const s = new LiveStore();
    const f = (rule_id: string, proposed: string): FindingRec => ({
      record: "finding", rule_id, rule_version: "0.1.0", title: rule_id, state: "raised", proposed, assessment: "unknown",
      basis: "illustrative", gate_reason: "synthetic simulator data", signals: [], value: 1, unit: null, threshold: null,
      explanation: "x", context: {}, since_ns: 0, t_ns: 1, epoch: 1,
    } as unknown as FindingRec);
    s.applyBatch(batch(1, [f("coolant.high", "advisory"), f("mil.on", "critical")]), OK);
    const items = attentionItems(s.state);
    expect(items.map((i) => i.id)).toEqual(["finding-mil.on", "finding-coolant.high"]);
    expect(items[1]).toMatchObject({ tone: "amber", basis: "illustrative", gate: "synthetic simulator data", area: "engine" });
  });
  it("cleared findings leave the list", () => {
    const s = new LiveStore();
    const f = { record: "finding", rule_id: "coolant.high", rule_version: "1", title: "t", state: "cleared", proposed: "unknown",
                assessment: "unknown", basis: "illustrative", explanation: "x", since_ns: 0, t_ns: 1, epoch: 1 };
    s.applyBatch(batch(1, [f]), OK);
    expect(attentionItems(s.state)).toEqual([]);
  });
  it("a signal that stopped answering stays flagged after later no-reply samples", () => {
    const s = new LiveStore();
    s.applyBatch(batch(1, [m("hv_battery.temperature.TB1", 1, 30), { record: "event", kind: "signal_stale", signal_id: "hv_battery.temperature.TB1", detail: "", monotonic_ns: 7e9, epoch: 1, wall_utc: "" },
                           m("hv_battery.temperature.TB1", 8, null, "missing")]), OK);
    const item = attentionItems(s.state).find((i) => i.id === "stale");
    expect(item?.title).toBe("1 signal not current");
    expect(item?.detail).toContain("not a healthy reading");
  });
});

describe("format", () => {
  it("converts temperature for display only", () => {
    expect(display(100, "degC", { temp: "F" })).toEqual({ text: "212", unit: "°F" });
    expect(display(null, "degC", { temp: "C" }).text).toBe("—");
  });
  it("describes data age", () => {
    expect(age(null)).toBe("no data");
    expect(age(1000, 31_000)).toBe("30 s ago");
  });
});

describe("plain language", async () => {
  const { localizeText, plainReason } = await import("./format");
  it("converts temperatures in explanations, differences without the offset", () => {
    expect(localizeText("TB2 changed by +25.0 degC between samples", { temp: "F" })).toBe("TB2 changed by +45.0 °F between samples");
    expect(localizeText("Coolant 106 degC above the illustrative 104 degC", { temp: "F" })).toBe("Coolant 223 °F above the illustrative 219 °F");
    expect(localizeText("differ by 7.0 degC", { temp: "C" })).toBe("differ by 7.0 °C");
  });
  it("turns reason codes into words", () => {
    expect(plainReason("block_15: sentinel_not_available: raw 65535")).toBe("block 15: the ECU answered “not available”");
    expect(plainReason("no_response: timeout (no prompt within 2.0 s)")).toBe("no answer in time");
    expect(plainReason("something_new")).toBe("something new");
  });
});
