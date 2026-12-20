import { afterEach, describe, expect, it, vi } from "vitest";
import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { AppContext, type AppContextValue } from "../context";
import { DEFAULT_SETTINGS } from "../format";
import type { HistoryCandidate, HistoryCatalogue, HistoryPartition } from "../generated/history-catalogue";
import type { AcceptedBaseline, HistoryWindow } from "../generated/history-baseline";
import type { HistoryComparison, HistoryTarget } from "../generated/history-comparison";
import type { HistoryIndex } from "../generated/history-index";
import { DriveHistory } from "./DriveHistory";
import { HistoryPlots } from "./HistoryPlots";
import { baselineMatches, candidateKey, candidateProblem, compareNs, comparisonMatches, draftFor, HISTORY_API, selectionFor, timeFraction, utcLabel } from "./historyView";

afterEach(cleanup);
const hash = (i: number) => i.toString(16).padStart(64, "0");
const configuration = { epoch_id: "synthetic-configuration", profile_hash: hash(99), profile_id: "simulation", decoder_version: "1", synthetic: true, vehicle_ref: "synthetic-vehicle" };
const group: HistoryPartition = { partition_id: `hp-${hash(100)}`, configuration, created_utc: "2026-11-30T00:00:00Z", declared_by: "Operator", label: "Unchanged synthetic pack", rationale: "Synthetic fixtures with one declared configuration." };
const candidate = (i: number): HistoryCandidate => {
  const start = 1795996800000000000n + BigInt(i) * 20_000_000_000n;
  return { source: { session_id: `drive-${i}`, sha256: hash(i), source_mode: "simulation", integrity: "verified", profile_hash: hash(99), decoder_version: "1" }, configuration,
    acquisition_fingerprint: hash(200 + i), recording_start_utc_ns: String(start), recording_end_utc_ns: String(start + 15_000_000_000n), scope_start_utc_ns: String(start), scope_end_utc_ns: String(start + 10_000_000_000n),
    scope: { session_id: `drive-${i}`, connection_epoch: 1, start_ns: 0, end_ns: 10e9 } };
};
const window = (i: number): HistoryWindow => {
  const c = candidate(i);
  return { window_id: `hw-${hash(i)}`, partition_id: group.partition_id!, acquisition_fingerprint: c.acquisition_fingerprint,
    recording_start_utc_ns: c.recording_start_utc_ns, recording_end_utc_ns: c.recording_end_utc_ns, scope_start_utc_ns: c.scope_start_utc_ns, scope_end_utc_ns: c.scope_end_utc_ns,
    report: { source: c.source, scope: c.scope, configuration, block_ids: [1, 9], intervals: [], traces: [], residuals: [], slopes: [], thermal: [], strata: [], limitations: ["Synthetic test fixture"], excluded_sweeps: {}, sweeps_used: 0, sweeps_total: 0, voltage_coverage: { eligible_s: 10, scope_s: 10, fraction: 1 } } };
};
const baseline: AcceptedBaseline = { baseline_id: `hb-${hash(300)}`, title: "Three recorded references", accepted_by: "Operator", accepted_utc: "2026-11-30T01:00:00Z", rationale: "Explicit synthetic reference", partition: group,
  references: [window(1), window(2), window(3)], cells: [{ direction: "discharge", current_band: "0–10 A", soc_band: "50–60%", temperature_band: "10–20", weight: 1 }],
  support: [1, 2, 3].map(i => ({ window_id: window(i).window_id!, scope_s: 10, matched_s: 10, fraction: 1 })),
  blocks: [1, 9].map(block => ({ block, center_mv: 0, recording_scores_mv: [-2, 0, 2], minimum_mv: -2, q25_mv: -1, median_mv: 0, q75_mv: 1, maximum_mv: 2, sample_sd_mv: 2, unmatched_center_mv: 0 })), limitations: ["No health inference"] };
const target = (i: number, absent = false): HistoryTarget => ({ window: window(i), support: { window_id: window(i).window_id!, scope_s: 10, matched_s: absent ? 2 : 10, fraction: absent ? .2 : 1, missing_cells: absent ? ["discharge / 0–10 A"] : [] },
  blocks: [1, 9].map(block => ({ block, matched_mean_mv: absent ? null : block === 9 ? 30 : 0, matched_delta_mv: absent ? null : block === 9 ? 30 : 0, unmatched_mean_mv: block === 9 ? 80 : 0, unmatched_delta_mv: block === 9 ? 80 : 0 })), absence_reasons: absent ? ["A frozen condition cell is missing"] : [] });
const comparison: HistoryComparison = { comparison_id: `hc-${hash(400)}`, baseline, title: "Later recorded response", created_by: "Operator", created_utc: "2026-11-30T02:00:00Z", targets: [target(4), target(5, true)], limitations: ["Synthetic fixture; no causal inference"] };
const catalogue: HistoryCatalogue = { candidates: [1, 2, 3, 4, 5].map(candidate), partitions: [group], excluded: {}, limitations: [] };
const index: HistoryIndex = { baselines: [{ baseline_id: baseline.baseline_id!, title: baseline.title, partition_id: group.partition_id!, vehicle_ref: configuration.vehicle_ref, reference_count: 3, accepted_utc: baseline.accepted_utc }], comparisons: [{ comparison_id: comparison.comparison_id!, baseline_id: baseline.baseline_id!, title: comparison.title, created_utc: comparison.created_utc, target_count: 2, abstaining_count: 1 }] };

function context(get: ReturnType<typeof vi.fn>, post = vi.fn()) {
  return { api: { get, post }, notify: vi.fn(), settings: DEFAULT_SETTINGS, theme: "light" } as unknown as AppContextValue;
}
function deferred<T>() {
  let resolve!: (value: T) => void, reject!: (reason: Error) => void;
  const promise = new Promise<T>((a, b) => { resolve = a; reject = b; });
  return { promise, resolve, reject };
}

describe("history selection and exact clocks", () => {
  it("orders absolute nanoseconds without losing the differences above Number precision", () => {
    const start = "1795996800000000000", middle = "1795996800000000001", end = "1795996800000000002";
    expect(Number(start)).toBe(Number(end));
    expect(compareNs(start, middle)).toBe(-1);
    expect(compareNs(end, middle)).toBe(1);
    expect(timeFraction(middle, start, end)).toBe(.5);
    expect(utcLabel(start)).toMatch(/2026-11-30.*UTC/);
  });
  it("retains exact single-epoch nanoseconds and rejects empty, reversed or crossing scopes", () => {
    const c = candidate(1);
    expect(selectionFor(c, { key: candidateKey(c), start: "0.000000001", end: "9.999999999" })?.scope).toEqual({ ...c.scope, start_ns: 1, end_ns: 9999999999 });
    for (const [start, end] of [["", "10"], ["0", "11"], ["-1", "8"], ["5", "5"], ["NaN", "10"]]) expect(selectionFor(c, { key: candidateKey(c), start, end })).toBeNull();
  });
  it("rejects copied acquisitions, other configurations/partitions and overlapping whole recordings", () => {
    const a = candidate(1), b = candidate(2);
    expect(candidateProblem(b, group, [a])).toBeNull();
    expect(candidateProblem({ ...b, acquisition_fingerprint: a.acquisition_fingerprint }, group, [a])).toMatch(/copied acquisitions/);
    expect(candidateProblem({ ...b, source: { ...b.source, sha256: a.source.sha256 } }, group, [a])).toMatch(/copied acquisitions/);
    expect(candidateProblem({ ...b, recording_start_utc_ns: a.recording_start_utc_ns }, group, [a])).toMatch(/Whole recording times overlap/);
    expect(candidateProblem({ ...b, configuration: { ...configuration, decoder_version: "2" } }, group, [])).toMatch(/Different observed/);
    expect(candidateProblem({ ...b, assigned_partition_id: "another" }, group, [])).toMatch(/another configuration group/);
  });
  it("excludes reference acquisitions and earlier recordings from later targets", () => {
    expect(candidateProblem(candidate(1), group, [], baseline)).toMatch(/already part of the reference/);
    expect(candidateProblem(candidate(0), group, [], baseline)).toMatch(/before all reference/);
    expect(candidateProblem(candidate(4), group, [], baseline)).toBeNull();
  });
  it("rejects responses for another source hash, window or reference", () => {
    const selections = [1, 2, 3].map(i => selectionFor(candidate(i), draftFor(candidate(i)))!);
    expect(baselineMatches(baseline, group, selections)).toBe(true);
    expect(baselineMatches(baseline, group, [{ ...selections[0], expected_sha256: hash(999) }, ...selections.slice(1)])).toBe(false);
    const targets = [4, 5].map(i => selectionFor(candidate(i), draftFor(candidate(i)))!);
    expect(comparisonMatches(comparison, baseline, targets)).toBe(true);
    expect(comparisonMatches({ ...comparison, baseline: { ...baseline, baseline_id: "other" } }, baseline, targets)).toBe(false);
    expect(comparisonMatches(comparison, baseline, [{ ...targets[0], scope: { ...targets[0].scope, end_ns: 9e9 } }, targets[1]])).toBe(false);
  });
});

describe("history workspace evidence lifecycle", () => {
  it("keeps insufficient-support targets visible without matched glyphs or interpolating lines", () => {
    render(<AppContext.Provider value={context(vi.fn())}><HistoryPlots comparison={comparison} /></AppContext.Provider>);
    fireEvent.change(screen.getByRole("combobox", { name: "History block" }), { target: { value: "9" } });
    expect(document.querySelectorAll(".history-matched-point")).toHaveLength(1);
    expect(document.querySelectorAll(".history-absent-point")).toHaveLength(1);
    expect(document.querySelector(".history-trend polyline")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: /Recording 2/ }));
    expect(screen.getByText("A frozen condition cell is missing")).toBeTruthy();
    const summary = document.querySelector(".history-target-summary")!;
    expect(summary.textContent).toContain("Not available");
    expect(summary.textContent).toContain("+80.0 mV");
    expect(summary.textContent).toContain("2.0 / 10.0 s");
    expect(screen.getByText(/not a confidence interval or a healthy range/)).toBeTruthy();
  });
  it("clears old plots while opening another reference and ignores late saved-run replies", async () => {
    const slow = deferred<HistoryComparison>(), failed = deferred<AcceptedBaseline>();
    const second = { ...comparison, comparison_id: `hc-${hash(401)}`, title: "Current selected comparison" };
    const listing = { ...index, comparisons: [...index.comparisons, { ...index.comparisons[0], comparison_id: second.comparison_id!, title: second.title }] };
    const get = vi.fn(async (path: string) => path.endsWith("/catalogue") ? catalogue : path === HISTORY_API ? listing
      : path.includes(`/comparisons/${comparison.comparison_id}`) ? slow.promise : path.includes("/comparisons/") ? second : failed.promise);
    render(<AppContext.Provider value={context(get)}><DriveHistory /></AppContext.Provider>);
    const picker = await screen.findByRole("combobox", { name: "Saved comparison" });
    fireEvent.change(picker, { target: { value: comparison.comparison_id } });
    fireEvent.change(picker, { target: { value: second.comparison_id } });
    await screen.findByRole("region", { name: second.title });
    await act(async () => { slow.resolve(comparison); });
    expect(screen.queryByRole("region", { name: comparison.title })).toBeNull();
    fireEvent.change(screen.getByRole("combobox", { name: "Saved reference" }), { target: { value: baseline.baseline_id } });
    expect(screen.queryByRole("region", { name: second.title })).toBeNull();
    expect(screen.getByText("Loading the selected evidence…")).toBeTruthy();
    await act(async () => { failed.reject(new Error("Reference source validation failed")); });
    expect(screen.getByText("Reference source validation failed")).toBeTruthy();
    expect(document.querySelector(".history-trend")).toBeNull();
  });
  it("abandons a pending acceptance when a new reference draft is started", async () => {
    const save = deferred<AcceptedBaseline>();
    const get = vi.fn(async (path: string) => path.endsWith("/catalogue") ? catalogue : index);
    const post = vi.fn((_path: string, _body: unknown) => save.promise), ctx = context(get, post);
    render(<AppContext.Provider value={ctx}><DriveHistory /></AppContext.Provider>);
    fireEvent.change(await screen.findByRole("combobox", { name: "Configuration group" }), { target: { value: group.partition_id } });
    for (const i of [1, 2, 3]) fireEvent.click(screen.getByRole("checkbox", { name: `Select reference drive-${i} epoch 1` }));
    fireEvent.change(screen.getByLabelText("Reference title"), { target: { value: "Accepted draft" } });
    fireEvent.change(screen.getByLabelText("Accepting operator"), { target: { value: "Operator" } });
    fireEvent.change(screen.getByLabelText("Reference rationale"), { target: { value: "Useful synthetic comparison" } });
    const accept = screen.getByRole("button", { name: "Accept and save reference" }) as HTMLButtonElement;
    expect(accept.disabled).toBe(true);
    fireEvent.click(screen.getByRole("checkbox", { name: /I accept these recordings/ }));
    fireEvent.click(accept);
    expect(post.mock.calls[0][0]).toBe(`${HISTORY_API}/baselines`);
    expect(post.mock.calls[0][1]).toMatchObject({ observed_reference_acknowledged: true, partition_id: group.partition_id });
    fireEvent.click(screen.getByRole("button", { name: "New reference" }));
    expect((screen.getByRole("combobox", { name: "Configuration group" }) as HTMLSelectElement).value).toBe("");
    await act(async () => { save.resolve(baseline); });
    expect(screen.queryByRole("region", { name: `Observed reference: ${baseline.title}` })).toBeNull();
    expect(ctx.notify).not.toHaveBeenCalled();
  });
  it("requires a fresh acceptance acknowledgment after reference windows change", async () => {
    const get = vi.fn(async (path: string) => path.endsWith("/catalogue") ? catalogue : index);
    render(<AppContext.Provider value={context(get)}><DriveHistory /></AppContext.Provider>);
    fireEvent.change(await screen.findByRole("combobox", { name: "Configuration group" }), { target: { value: group.partition_id } });
    fireEvent.click(screen.getByRole("checkbox", { name: "Select reference drive-1 epoch 1" }));
    const ack = screen.getByRole("checkbox", { name: /I accept these recordings/ }) as HTMLInputElement;
    fireEvent.click(ack);
    expect(ack.checked).toBe(true);
    fireEvent.change(screen.getByLabelText("reference drive-1 window end seconds"), { target: { value: "11" } });
    expect(ack.checked).toBe(false);
    expect(screen.getByRole("alert").textContent).toContain("wholly inside this epoch");
    const section = screen.getByRole("region", { name: "2 · Accept an observed reference" });
    expect((within(section).getByRole("button", { name: "Accept and save reference" }) as HTMLButtonElement).disabled).toBe(true);
  });
});
