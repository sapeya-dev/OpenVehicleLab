import { afterEach, describe, expect, it, vi } from "vitest";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { AppContext, type AppContextValue } from "../context";
import { DEFAULT_SETTINGS } from "../format";
import { BatteryExplorer, CaseBatteryInvestigation } from "./BatteryInvestigation";
import type { BatteryInvestigation } from "../generated/battery-investigation";
import type { BatteryCaseEvidence } from "../generated/battery-case-evidence";
import type { DiagnosticCase } from "../generated/diagnostic-case";
import { batteryScope, caseBatteryMatches, clampBatteryTime, clipIntervals, displayGaps, intervalAt, intervalPath, investigationMatches, plotValue, thermalDifference } from "./batteryView";

afterEach(cleanup);

const scope = { session_id: "recorded", connection_epoch: 2, start_ns: 10e9, end_ns: 20e9 };
const report: BatteryInvestigation = {
  scope, source: { session_id: "recorded", sha256: "a".repeat(64), source_mode: "simulation", integrity: "verified", profile_hash: "profile", decoder_version: "1" },
  configuration: { epoch_id: "configuration", profile_hash: "profile", profile_id: "simulation", decoder_version: "1", synthetic: true, vehicle_ref: "synthetic" },
  block_ids: [1, 2], intervals: [{ start_ns: 10e9, end_ns: 12e9, sweep_id: "one", voltages_v: [15.1, 15.2], residuals_mv: [-50, 50] }],
  residuals: [], slopes: [], thermal: [], traces: [], strata: [], limitations: ["Synthetic fixture"], excluded_sweeps: {}, sweeps_total: 1, sweeps_used: 1,
  voltage_coverage: { eligible_s: 2, scope_s: 10, fraction: .2 },
};

describe("battery evidence selection and plotting", () => {
  it("uses one epoch and preserves exact selected nanosecond bounds", () => {
    const segments = [{ connection_epoch: 1, start_ns: 0, end_ns: 8e9 }, { connection_epoch: 2, start_ns: 10e9, end_ns: 20e9 }];
    expect(batteryScope("recorded", 2, segments, "", "", false)).toEqual(scope);
    expect(batteryScope("recorded", 2, segments, "10.000000001", "19.999999999", true)).toEqual({ ...scope, start_ns: 10000000001, end_ns: 19999999999 });
    for (const [start, end] of [["", "12"], ["9", "12"], ["12", "21"], ["12", "12"], ["NaN", "15"]]) {
      expect(batteryScope("recorded", 2, segments, start, end, true)).toBeNull();
    }
    expect(batteryScope("recorded", 3, segments, "10", "12", false)).toBeNull();
  });

  it("does not borrow neighboring values at half-open ends or inside gaps", () => {
    const intervals = [{ start_ns: 0, end_ns: 2, value: 10 }, { start_ns: 4, end_ns: 5, value: 20 }];
    expect(intervalAt(intervals, 0)?.value).toBe(10);
    expect(intervalAt(intervals, 1.999)?.value).toBe(10);
    for (const t of [-1, 2, 3, 5]) expect(intervalAt(intervals, t)).toBeNull();
    expect(intervalAt(intervals, 4)?.value).toBe(20);
  });

  it("keeps a shared cursor inside a newly selected report's half-open scope", () => {
    expect(clampBatteryTime(5e9, scope)).toBe(10e9);
    expect(clampBatteryTime(25e9, scope)).toBe(20e9 - 1);
    expect(clampBatteryTime(12e9, scope)).toBe(12e9);
  });

  it("clips supplied holds without drawing an interpolated bridge or changing evidence", () => {
    const intervals = [{ start_ns: 0, end_ns: 3, value: 10 }, { start_ns: 6, end_ns: 10, value: 20 }];
    expect(clipIntervals(intervals, { start_ns: 1, end_ns: 8 })).toEqual([{ start_ns: 1, end_ns: 3, value: 10 }, { start_ns: 6, end_ns: 8, value: 20 }]);
    expect(intervalPath(intervals, { start_ns: 0, end_ns: 10 }, 0, 20, 100, 100)).toBe("M0.00,50.00H30.00 M60.00,0.00H100.00");
    expect(intervals[0].start_ns).toBe(0);
  });

  it("converts absolute temperatures and thermal differences with distinct rules", () => {
    expect(plotValue(20, "degC", { temp: "F" })).toBe(68);
    expect(thermalDifference(5, { temp: "F" })).toBe(9);
    expect(thermalDifference(-5, { temp: "F" })).toBe(-9);
    expect(thermalDifference(null, { temp: "F" })).toBeNull();
    expect(plotValue(15.2, "V", { temp: "F" })).toBe(15.2);
    expect(plotValue(-20, "A", { temp: "F" })).toBe(-20);
  });

  it("hatches only time ranges with no displayed trace, merging overlapping channels", () => {
    expect(displayGaps([{ start_ns: 1, end_ns: 3 }, { start_ns: 2, end_ns: 5 }, { start_ns: 7, end_ns: 12 }], { start_ns: 0, end_ns: 10 }))
      .toEqual([{ start_ns: 0, end_ns: 1 }, { start_ns: 5, end_ns: 7 }]);
  });

  it("discloses bounded display omissions and absent calculations without invented values", () => {
    const render = (value: BatteryInvestigation) => renderToStaticMarkup(createElement(AppContext.Provider,
      { value: { settings: DEFAULT_SETTINGS, theme: "light" } as AppContextValue }, createElement(BatteryExplorer, { report: value })));
    const truncated = render({ ...report, display_truncated: true });
    expect(truncated).toContain("Displayed detail is truncated");
    expect(truncated).toContain("must not be read as zero");
    const missing = render({ ...report, intervals: [], sweeps_used: 0, voltage_coverage: { eligible_s: 0, scope_s: 10, fraction: 0 }, excluded_sweeps: { missing_block: 1 } });
    expect(missing).toContain("No eligible block intervals");
    expect(missing).toContain("No eligible load-response cohort");
    expect(missing).toContain("No eligible trace supplied");
  });

  it("rejects an otherwise valid response for another raw snapshot, scope or epoch", () => {
    expect(investigationMatches(report, scope, report.source.sha256)).toBe(true);
    expect(investigationMatches(report, scope, "b".repeat(64))).toBe(false);
    expect(investigationMatches(report, { ...scope, connection_epoch: 1 }, report.source.sha256)).toBe(false);
    expect(investigationMatches(report, { ...scope, start_ns: scope.start_ns + 1 }, report.source.sha256)).toBe(false);
    expect(investigationMatches({ ...report, source: { ...report.source, session_id: "other" } }, scope, report.source.sha256)).toBe(false);
  });

  it("binds saved comparison reports to both case roles and configuration", () => {
    const diagnostic = { case_id: "case", configuration_epoch_id: "configuration", windows: [
      { window_id: "comparison-id", raw_sha256: report.source.sha256, spec: { ...scope, role: "comparison" } },
      { window_id: "symptom-id", raw_sha256: report.source.sha256, spec: { ...scope, role: "symptom" } },
    ] } as DiagnosticCase;
    const evidence = { case_id: "case", comparison_window_id: "comparison-id", symptom_window_id: "symptom-id", comparison: report, symptom: report } as BatteryCaseEvidence;
    expect(caseBatteryMatches(evidence, diagnostic)).toBe(true);
    expect(caseBatteryMatches({ ...evidence, symptom_window_id: "comparison-id" }, diagnostic)).toBe(false);
    expect(caseBatteryMatches({ ...evidence, symptom: { ...report, configuration: { ...report.configuration, epoch_id: "other" } } }, diagnostic)).toBe(false);
  });

  it("clears the previous case while its replacement loads or fails and ignores a late save", async () => {
    const diagnostic = (id: string) => ({ case_id: id, configuration_epoch_id: "configuration", windows: [
      { window_id: `${id}-comparison`, raw_sha256: report.source.sha256, spec: { ...scope, role: "comparison" } },
      { window_id: `${id}-symptom`, raw_sha256: report.source.sha256, spec: { ...scope, role: "symptom" } },
    ] } as DiagnosticCase);
    const emptyReport = { ...report, block_ids: [], intervals: [], sweeps_used: 0, voltage_coverage: { eligible_s: 0, scope_s: 10, fraction: 0 } };
    const evidence = (id: string, reason: string): BatteryCaseEvidence => ({
      case_id: id, case_sha256: "c".repeat(64), comparison_window_id: `${id}-comparison`, symptom_window_id: `${id}-symptom`,
      comparison: emptyReport, symptom: emptyReport,
      assessment: { status: "insufficient_support", common_support_s: 0, matched_strata: 0, comparison_fraction: 0, symptom_fraction: 0, differences: [], reasons: [reason] },
    });
    let rejectRead!: (reason: Error) => void;
    let finishSave!: (value: BatteryCaseEvidence) => void;
    const pendingRead = new Promise<{ analyses: BatteryCaseEvidence[] }>((_, reject) => { rejectRead = reject; });
    const pendingSave = new Promise<BatteryCaseEvidence>(resolve => { finishSave = resolve; });
    const get = vi.fn(async (path: string) => path.includes("/second/") ? pendingRead : path.includes("/third/")
      ? { analyses: [evidence("third", "Third case support is absent")] }
      : { analyses: [evidence("first", "First analysis"), evidence("first", "Previous case support is absent")] });
    const notify = vi.fn();
    const context = { api: { get, post: vi.fn(() => pendingSave) }, notify, settings: DEFAULT_SETTINGS, theme: "light" } as unknown as AppContextValue;
    const view = (id: string) => createElement(AppContext.Provider, { value: context }, createElement(CaseBatteryInvestigation, { diagnostic: diagnostic(id) }));
    const result = render(view("first"));
    await screen.findByText("First analysis");
    fireEvent.change(screen.getByRole("combobox", { name: "Saved battery analysis" }), { target: { value: "1" } });
    expect(screen.getByText("Previous case support is absent")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Analyze and save battery comparison" }));
    expect((screen.getByRole("button", { name: "Calculating and saving…" }) as HTMLButtonElement).disabled).toBe(true);

    result.rerender(view("second"));
    expect(screen.getByRole("status").textContent).toContain("Loading saved battery evidence");
    expect(screen.queryByText("Previous case support is absent")).toBeNull();
    expect(screen.queryByRole("combobox", { name: "Saved battery analysis" })).toBeNull();
    expect((screen.getByRole("button", { name: "Analyze and save battery comparison" }) as HTMLButtonElement).disabled).toBe(false);
    await act(async () => { finishSave(evidence("first", "Late saved evidence")); });
    expect(screen.queryByText("Late saved evidence")).toBeNull();
    expect(notify).not.toHaveBeenCalled();
    await act(async () => { rejectRead(new Error("Second case could not be loaded")); });
    expect(screen.getByText("Second case could not be loaded")).toBeTruthy();
    expect(screen.queryByText("Previous case support is absent")).toBeNull();

    result.rerender(view("third"));
    await screen.findByText("Third case support is absent");
    expect(screen.queryByText("Second case could not be loaded")).toBeNull();
    expect((screen.getByRole("combobox", { name: "Saved battery analysis" }) as HTMLSelectElement).value).toBe("0");
  });
});
