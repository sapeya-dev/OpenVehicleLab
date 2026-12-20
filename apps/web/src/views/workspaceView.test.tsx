import { afterEach, describe, expect, it, vi } from "vitest";
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { AppContext, type AppContextValue } from "../context";
import { DEFAULT_SETTINGS } from "../format";
import type { ArtifactSnapshot, InvestigationRevision, InvestigationView, WorkspaceDrive, WorkspaceEvidence, WorkspaceTrace } from "../generated/workspace-evidence";
import type { InvestigationIndex } from "../generated/investigation-index";
import { Workspace } from "./Workspace";
import { atTime, checkedProjection, checkDrive, intervalPaths, navKey, pinLatest, readSelection, saveSelection, spanKey, validSelection, WORKSPACE_API, WORKSPACE_STORAGE, workspacePath } from "./workspaceView";

afterEach(() => { cleanup(); sessionStorage.clear(); });
const hash = (n: number) => n.toString(16).padStart(64, "0");
const id = `inv-${"1".repeat(32)}`, rid = `ir-${hash(1)}`;
const configuration = { epoch_id: "synthetic-config", vehicle_ref: "workspace-fixture", profile_id: "simulation", profile_hash: hash(2), decoder_version: "1", synthetic: true };
const span = { session_id: "synthetic-recorded-drive", raw_sha256: hash(3), connection_epoch: 2, start_ns: 5e9, end_ns: 10e9, recording_start_utc_ns: "1767225600000000000", recording_end_utc_ns: "1767225610000000000" };
const artifact: ArtifactSnapshot = { kind: "recording", ref_id: span.session_id, sha256: span.raw_sha256, label: "First selected drive", vehicle_ref: configuration.vehicle_ref, configuration, spans: [span], dependencies: [], source_kind: "synthetic", scope_basis: "recorded_configuration" };
const other: ArtifactSnapshot = { ...artifact, ref_id: "another-drive", sha256: hash(4), label: "Second selected drive", spans: [{ ...span, session_id: "another-drive", raw_sha256: hash(4) }] };
const checkpoint = { head_id: `mh-${hash(5)}`, vehicle_ref: configuration.vehicle_ref, count: 0, entries: [], tail_entry_id: null };
const revision: InvestigationRevision = { investigation_id: id, revision_id: rid, sequence: 1, previous_revision_id: null, previous_head_id: `ih-${hash(6)}`, scope: { configuration }, origin: { ...artifact, kind: "case", ref_id: `case-${"1".repeat(24)}`, label: "Origin saved case" }, maintenance_checkpoint: checkpoint, actor: "Synthetic owner", reason: "Keep this question pinned.", recorded_utc: "2026-01-01T12:00:00Z", content: { title: "Pinned synthetic investigation", question: "What does this exact recorded interval establish?", status: "open", evidence: [{ evidence_id: "e-drive", artifact }, { evidence_id: "e-other", artifact: other }], hypotheses: [{ hypothesis_id: "h-context", statement: "Conditions may differ.", evidence: [{ evidence_id: "e-drive", stance: "neutral", interpretation: "This interval alone cannot choose a cause." }] }], tests: [], outcome: { disposition: "inconclusive", summary: "Insufficient independent support.", evidence_ids: [] }, unresolved_questions: [] } };
const view: InvestigationView = { ledger: { head: { investigation_id: id, head_id: `ih-${hash(7)}`, count: 1, tail_revision_id: rid, revisions: [{ revision_id: rid, sha256: hash(8) }] }, revisions: [revision] }, selected_revision_id: rid, context: { captured_head_id: checkpoint.head_id, current_head: checkpoint, maintenance_status: "current", evidence: ["$origin", "e-drive", "e-other"].map(evidence_id => ({ evidence_id, status: "verified", detail: "Exact linked bytes verified." })), warnings: [] } };
const trace: WorkspaceTrace = { signal_id: "hv_battery.current", unit: "A", intervals: [{ start_ns: 5e9, end_ns: 6e9, value: 0 }, { start_ns: 8e9, end_ns: 10e9, value: -5 }] };
const drive: WorkspaceDrive = { span, traces: [trace] };
const projection: WorkspaceEvidence = { investigation: view, evidence_id: "e-drive", artifact, status: "verified", detail: view.context.evidence[1].detail, drives: [drive] };
const projectionOther: WorkspaceEvidence = { ...projection, evidence_id: "e-other", artifact: other, drives: [{ span: other.spans![0], traces: [trace] }] };
const selection = { investigationId: id, revisionId: rid, evidenceId: "e-drive" };
const index: InvestigationIndex = { investigations: [{ investigation_id: id, head_id: view.ledger.head.head_id!, revision_id: rid, revision_count: 1, title: revision.content.title, scope: revision.scope, status: "open", outcome: "inconclusive", recorded_utc: revision.recorded_utc }], excluded: {} };
function deferred<T>() { let resolve!: (value: T) => void, reject!: (e: Error) => void; const promise = new Promise<T>((a, b) => { resolve = a; reject = b; }); return { promise, resolve, reject }; }
const normalGet = () => vi.fn(async (path: string): Promise<unknown> => path === WORKSPACE_API ? index : path.endsWith("/e-other") ? projectionOther : path.includes("/workspace/") ? projection : view);
function mount(get = normalGet(), initial: typeof selection | undefined = selection, onReturn = vi.fn()) {
  const ctx = { api: { get }, settings: DEFAULT_SETTINGS, theme: "light" } as unknown as AppContextValue;
  const ui = (next = initial) => <AppContext.Provider value={ctx}><Workspace initial={next} onReturn={onReturn} /></AppContext.Provider>;
  return { ...render(ui()), ui, onReturn, get };
}

describe("bounded workspace identity and trace controls", () => {
  it("stores identities only, rejects excessive or foreign navigation, and tolerates denied storage", () => {
    saveSelection(selection); expect(readSelection()).toEqual(selection);
    expect(JSON.parse(sessionStorage.getItem(WORKSPACE_STORAGE)!)).toEqual(selection);
    for (const invalid of [{ ...selection, evidenceId: "../raw" }, { ...selection, revisionId: "latest" }, { ...selection, payload: {} }, [], { ...selection, investigationId: "inv-wrong" }]) expect(validSelection(invalid)).toBe(false);
    sessionStorage.setItem(WORKSPACE_STORAGE, "x".repeat(301)); expect(readSelection()).toBeNull(); expect(sessionStorage.getItem(WORKSPACE_STORAGE)).toBeNull();
    expect(() => saveSelection(selection, { setItem() { throw new Error("Storage denied"); } })).not.toThrow();
    expect(readSelection({ getItem() { throw new Error("Storage denied"); }, removeItem() {} })).toBeNull();
  });
  it("pins latest only from a coherent initial response and encodes the reserved origin", () => {
    expect(pinLatest(view, id)).toEqual({ investigationId: id, revisionId: rid, evidenceId: "$origin" });
    expect(() => pinLatest({ ...view, selected_revision_id: `ir-${hash(99)}` }, id)).toThrow();
    expect(workspacePath({ ...selection, evidenceId: "$origin" }).endsWith("/workspace/%24origin")).toBe(true);
    expect(navKey(selection)).not.toBe(navKey({ ...selection, evidenceId: "e-other" }));
  });
  it("requires the entire navigation tuple, saved snapshot, context and correct payload kind", () => {
    expect(checkedProjection(projection, selection, revision)).toBe(projection);
    const mutations: ((p: WorkspaceEvidence) => void)[] = [p => { p.evidence_id = "e-other"; }, p => { p.investigation.selected_revision_id = `ir-${hash(99)}`; }, p => { p.artifact.sha256 = hash(99); }, p => { p.artifact.vehicle_ref = "other"; }, p => { p.investigation.context.evidence[1].status = "changed"; }, p => { p.legacy_case = {} as NonNullable<WorkspaceEvidence["legacy_case"]>; }];
    for (const mutate of mutations) { const bad = structuredClone(projection); mutate(bad); expect(() => checkedProjection(bad, selection, revision)).toThrow(); }
  });
  it("retains unavailable snapshots but rejects any injected numerical payload or traces", () => {
    for (const status of ["missing", "changed", "unavailable", "incompatible"] as const) {
      const absent = structuredClone(projection); absent.status = status; absent.drives = []; absent.investigation.context.evidence[1].status = status;
      expect(checkedProjection(absent, selection).artifact).toEqual(artifact);
      absent.drives = [drive]; expect(() => checkedProjection(absent, selection)).toThrow("withheld");
    }
  });
  it("rejects other epochs/hashes/windows, missing or repeated spans, overlaps and nonfinite values", () => {
    for (const spanChange of [{ connection_epoch: 1 }, { raw_sha256: hash(99) }, { start_ns: 4e9 }, { end_ns: 11e9 }]) {
      const bad = structuredClone(projection); bad.drives![0].span = { ...span, ...spanChange }; expect(() => checkedProjection(bad, selection)).toThrow();
    }
    expect(() => checkedProjection({ ...projection, drives: [] }, selection)).toThrow();
    expect(() => checkedProjection({ ...projection, drives: [drive, drive] }, selection)).toThrow();
    for (const interval of [{ start_ns: 4e9, end_ns: 6e9, value: 3 }, { start_ns: 5e9, end_ns: 11e9, value: 3 }, { start_ns: 5e9, end_ns: 6e9, value: Infinity }]) expect(() => checkDrive({ span, traces: [{ ...trace, intervals: [interval] }] })).toThrow();
    expect(() => checkDrive({ span, traces: [{ ...trace, intervals: [...trace.intervals, { start_ns: 9e9, end_ns: 10e9, value: 3 }] }] })).toThrow();
  });
  it("plots separate half-open held segments and preserves zero, gaps and endpoint absence", () => {
    expect(atTime(trace, 5e9)).toBe(0); expect(atTime(trace, 6e9)).toBeNull(); expect(atTime(trace, 7e9)).toBeNull(); expect(atTime(trace, 8e9)).toBe(-5); expect(atTime(trace, 10e9)).toBeNull();
    const graph = intervalPaths(trace.intervals, span); expect(graph.paths).toHaveLength(2); expect(graph.paths.every(p => /^M[^M]+H[^M]+$/.test(p))).toBe(true);
    expect(graph.paths[0]).toContain("H200"); expect(graph.paths[1]).toMatch(/^M600,/);
    expect(intervalPaths([{ start_ns: 5e9, end_ns: 6e9, value: 0 }], span, v => v * 9 / 5 + 32).low).toBe(31);
  });
});

describe("workspace navigation and availability", () => {
  it("persists explicit navigation before a pending or failed request and keeps content after the handoff is consumed", async () => {
    saveSelection({ ...selection, evidenceId: "e-other" });
    const pending = deferred<WorkspaceEvidence>(), get = normalGet();
    get.mockImplementation(async path => path === WORKSPACE_API ? index : pending.promise);
    const ctx = { api: { get }, settings: DEFAULT_SETTINGS, theme: "light" } as unknown as AppContextValue;
    const renderUi = (initial?: typeof selection) => <AppContext.Provider value={ctx}><Workspace initial={initial} onReturn={vi.fn()} /></AppContext.Provider>;
    const mounted = render(renderUi(selection));
    expect(readSelection()).toEqual(selection);
    mounted.rerender(renderUi());
    await act(async () => pending.reject(new Error("Selected source unavailable")));
    await screen.findByText(/Selected source unavailable/);
    mounted.unmount();
    get.mockImplementation(async path => path === WORKSPACE_API ? index : projection);
    const next = render(renderUi());
    await screen.findByRole("region", { name: "Exact recorded drive span" });
    expect(get.mock.calls.at(-1)![0]).toBe(workspacePath(selection));
    next.rerender(renderUi(selection));
    await screen.findByRole("region", { name: "Exact recorded drive span" });
    next.rerender(renderUi());
    expect(screen.getByRole("region", { name: "Exact recorded drive span" })).toBeTruthy();
  });
  it("resolves a library choice once, then refreshes the pinned revision rather than latest", async () => {
    const get = normalGet(), ctx = { api: { get }, settings: DEFAULT_SETTINGS, theme: "light" } as unknown as AppContextValue;
    const origin = { ...projection, evidence_id: "$origin", artifact: revision.origin, legacy_case: { case_id: revision.origin.ref_id, vehicle_ref: configuration.vehicle_ref, complaint: "Recorded question", windows: [], comparison: {} } } as unknown as WorkspaceEvidence;
    // A missing origin still pins the selected revision and never substitutes a linked drive.
    const missing = { ...origin, status: "missing", legacy_case: null, drives: [], investigation: structuredClone(view) } as WorkspaceEvidence;
    missing.investigation.context.evidence[0].status = "missing";
    get.mockImplementation(async path => path === WORKSPACE_API ? index : path.includes("/workspace/") ? missing : view);
    render(<AppContext.Provider value={ctx}><Workspace onReturn={vi.fn()} /></AppContext.Provider>);
    await screen.findByRole("option", { name: /Pinned synthetic investigation/ });
    fireEvent.change(screen.getByRole("combobox", { name: "Workspace investigation" }), { target: { value: id } });
    await screen.findByText("Recorded values withheld");
    fireEvent.click(screen.getByRole("button", { name: "Refresh current context" }));
    await screen.findByText("Recorded values withheld");
    expect(get.mock.calls.filter(([p]) => p === `${WORKSPACE_API}/${id}`)).toHaveLength(1);
    expect(get.mock.calls.filter(([p]) => p === workspacePath({ ...selection, evidenceId: "$origin" }))).toHaveLength(2);
  });
  it("renders a directly pinned revision when the library fails and returns its exact identity", async () => {
    const get = normalGet(); get.mockImplementation(async path => { if (path === WORKSPACE_API) throw new Error("Index unavailable"); return projection; });
    const { onReturn } = mount(get);
    await screen.findByRole("region", { name: "Exact recorded drive span" });
    expect(screen.getByText(revision.content.question)).toBeTruthy(); expect(screen.getByText(/Index unavailable/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Return to pinned revision" })); expect(onReturn).toHaveBeenCalledWith(id, rid);
  });
  it("clears old traces on evidence switch and ignores a late prior request", async () => {
    const late = deferred<WorkspaceEvidence>(); let requests = 0;
    const get = normalGet(); get.mockImplementation(async path => path === WORKSPACE_API ? index : path.endsWith("/e-other") ? projectionOther : ++requests === 1 ? projection : late.promise);
    mount(get); await screen.findByRole("region", { name: "Exact recorded drive span" });
    fireEvent.click(screen.getByRole("button", { name: "Refresh current context" }));
    fireEvent.click(screen.getByRole("button", { name: "Inspect Second selected drive" }));
    await screen.findByRole("option", { name: /another-drive · epoch 2/ });
    await act(async () => late.resolve(projection));
    expect((screen.getByRole("combobox", { name: "Recorded span" }) as HTMLSelectElement).value).toBe(spanKey(other.spans![0]));
    expect(JSON.parse(sessionStorage.getItem(WORKSPACE_STORAGE)!).evidenceId).toBe("e-other");
  });
  it("rejects a late old-tuple response after a new direct initial selection", async () => {
    const pending = deferred<WorkspaceEvidence>();
    const get = normalGet(); get.mockImplementation(async path => path === WORKSPACE_API ? index : path.endsWith("/e-other") ? projectionOther : pending.promise);
    const mounted = mount(get);
    mounted.rerender(mounted.ui({ ...selection, evidenceId: "e-other" }));
    await screen.findByRole("region", { name: "Exact recorded drive span" });
    await act(async () => pending.resolve(projection));
    expect((screen.getByRole("combobox", { name: "Recorded span" }) as HTMLSelectElement).value).toBe(spanKey(other.spans![0]));
  });
  it("refreshes the same revision/evidence, withholds changed data and keeps saved reasoning", async () => {
    const missing = structuredClone(projectionOther); missing.status = "changed"; missing.drives = []; missing.investigation.context.evidence[2].status = "changed";
    const get = normalGet(); mount(get);
    await screen.findByRole("region", { name: "Exact recorded drive span" });
    fireEvent.click(screen.getByRole("button", { name: "Inspect Second selected drive" }));
    await screen.findByRole("option", { name: /another-drive · epoch 2/ });
    get.mockImplementation(async path => path === WORKSPACE_API ? index : missing);
    fireEvent.click(screen.getByRole("button", { name: "Refresh current context" }));
    await screen.findByText("Recorded values withheld");
    expect(screen.queryByRole("region", { name: "Exact recorded drive span" })).toBeNull();
    expect(screen.getByText(revision.content.question)).toBeTruthy();
    expect(get.mock.calls.at(-1)![0]).toBe(workspacePath({ ...selection, evidenceId: "e-other" }));
  });
  it("changes owner/mechanic detail without changing payload, pin or requests", async () => {
    const { get, onReturn } = mount(); await screen.findByRole("region", { name: "Exact recorded drive span" });
    const count = get.mock.calls.length;
    fireEvent.click(screen.getByRole("button", { name: "Mechanic view" }));
    expect(screen.getByText(`Revision: ${rid}`)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Owner view" }));
    fireEvent.click(screen.getByRole("button", { name: "Return to pinned revision" }));
    expect(get.mock.calls).toHaveLength(count); expect(onReturn).toHaveBeenCalledWith(id, rid);
  });
  it("makes missing channels and truncated display explicit without converting absence to zero", async () => {
    const capped = { ...projection, drives: [{ span, traces: [{ ...trace, display_truncated: true }] }] };
    const get = normalGet(); get.mockImplementation(async path => path === WORKSPACE_API ? index : capped);
    mount(get); await screen.findByText("Displayed drive intervals are truncated");
    expect(screen.getByText("Selected channels without eligible observations")).toBeTruthy();
    fireEvent.change(screen.getByRole("slider", { name: "Recorded time cursor" }), { target: { value: 7e9 } });
    expect(screen.getAllByText("Unavailable at cursor")).toHaveLength(8);
    expect(screen.getAllByText("No eligible observations in this exact span")).toHaveLength(7);
  });
});
