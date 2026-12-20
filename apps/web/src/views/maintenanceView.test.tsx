import { afterEach, describe, expect, it, vi } from "vitest";
import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { ApiError } from "../api";
import { AppContext, type AppContextValue } from "../context";
import { DEFAULT_SETTINGS } from "../format";
import type { MaintenanceCatalogue, HistoryCandidate } from "../generated/maintenance-catalogue";
import type { MaintenanceContext } from "../generated/maintenance-context";
import type { MaintenanceEvidence, MaintenanceItem, MaintenanceObservation, MaintenanceView } from "../generated/maintenance-view";
import type { TransitionRequest } from "../generated/maintenance-transition-request";
import type { TransitionPreview } from "../generated/maintenance-transition-preview";
import { MaintenanceHistory, MaintenanceResultContext } from "./MaintenanceHistory";
import { buildObservation, evidenceKey, instantNs, observationDraft, occurrenceLabel, previewMatches, quantityLabel, quantityValue, timelineGroups, viewMatches } from "./maintenanceView";

afterEach(() => { cleanup(); sessionStorage.clear(); });
const hash = (n: number) => n.toString(16).padStart(64, "0");
const vehicle = "maintenance-synthetic-vehicle";
const configuration = { epoch_id: "synthetic-configuration", profile_hash: hash(1), profile_id: "simulation", decoder_version: "1", synthetic: true, vehicle_ref: vehicle };
const evidence: MaintenanceEvidence = { kind: "recording", ref_id: "synthetic-drive", sha256: hash(2), vehicle_ref: vehicle, configuration_epoch_id: configuration.epoch_id, label: "Synthetic supporting recording", source_kind: "synthetic" };
const observation: MaintenanceObservation = { kind: "replacement", description: "Synthetic component replacement", components: ["test component"], source: "mechanic", occurred: { precision: "date", date: "2026-01-01" }, configuration_effect: "reported_change", odometer: { basis: "unknown", value: null, unit: "km" }, evidence: [evidence] };
const item: MaintenanceItem = { root_entry_id: `me-${hash(3)}`, current_entry_id: `me-${hash(3)}`, revision_ids: [`me-${hash(3)}`], last_actor: "Test mechanic", latest_recorded_utc: "2026-02-10T00:00:00Z", observation, status: "active" };
const emptyView = (v = vehicle): MaintenanceView => ({ ledger: { head: { head_id: `mh-${hash(v === vehicle ? 4 : 5)}`, vehicle_ref: v, count: 0, tail_entry_id: null, entries: [] }, entries: [], items: [], transition_ids: [] }, evidence_availability: [], warnings: [] });
const view: MaintenanceView = { ledger: { head: { head_id: `mh-${hash(6)}`, vehicle_ref: vehicle, count: 1, tail_entry_id: item.current_entry_id }, entries: [{ entry_id: item.current_entry_id, vehicle_ref: vehicle, sequence: 1, previous_entry_id: null, previous_head_id: emptyView().ledger.head.head_id!, recorded_utc: item.latest_recorded_utc, actor: item.last_actor, operation: "create", observation }], items: [item], transition_ids: [] }, evidence_availability: [{ evidence, status: "verified" }], warnings: [] };
const candidate: HistoryCandidate = { source: { session_id: "synthetic-after", sha256: hash(7), source_mode: "simulation", integrity: "verified", profile_hash: hash(1), decoder_version: "1" }, configuration, acquisition_fingerprint: hash(8), scope: { session_id: "synthetic-after", connection_epoch: 1, start_ns: 0, end_ns: 10e9 }, scope_start_utc_ns: "1770681600000000000", scope_end_utc_ns: "1770681610000000000", recording_start_utc_ns: "1770681600000000000", recording_end_utc_ns: "1770681610000000000" };
const group = { partition_id: `hp-${hash(9)}`, configuration, label: "Original synthetic configuration", rationale: "Declared synthetic fixture", declared_by: "Test operator", created_utc: "2026-01-01T00:00:00Z" };
const catalogue: MaintenanceCatalogue = { vehicles: [{ vehicle_ref: vehicle, label: "Synthetic fixture" }], evidence: [evidence], recordings: [candidate], partitions: [group], excluded: {}, limitations: [] };
const request: TransitionRequest = { expected_head_id: view.ledger.head.head_id!, trigger_entry_id: item.current_entry_id, from_partition_id: group.partition_id, after_anchor: { scope: candidate.scope, expected_sha256: candidate.source.sha256 }, effective_at_utc: "2026-02-01T00:00:00.000000001Z", label: "Following synthetic configuration", actor: "Test operator", rationale: "Explicit synthetic boundary" };
const preview: TransitionPreview = { preview_id: `mt-${hash(10)}`, vehicle_ref: vehicle, request, from_partition: group, new_partition: { ...group, partition_id: `hp-${hash(11)}`, label: request.label }, anchor: candidate, created_utc: "2026-02-10T01:00:00Z", impacts: [], warnings: [] };
function ctx(get: ReturnType<typeof vi.fn>, post = vi.fn()) { return { api: { get, post }, notify: vi.fn(), goTo: vi.fn(), settings: DEFAULT_SETTINGS, theme: "light" } as unknown as AppContextValue; }
function deferred<T>() { let resolve!: (value: T) => void, reject!: (e: Error) => void; const promise = new Promise<T>((a, b) => { resolve = a; reject = b; }); return { promise, resolve, reject }; }
function mount(get: ReturnType<typeof vi.fn>, post = vi.fn()) { const context = ctx(get, post); return { ...render(<AppContext.Provider value={context}><MaintenanceHistory /></AppContext.Provider>), context }; }
function getView(value = view, listing = catalogue) { return vi.fn(async (path: string) => path.endsWith("/catalogue") ? listing : value); }
async function transitionForm() {
  fireEvent.click(await screen.findByRole("button", { name: "Review a configuration transition" }));
  fireEvent.change(screen.getByLabelText("Triggering change entry"), { target: { value: item.current_entry_id } });
  fireEvent.change(screen.getByLabelText("Original configuration group"), { target: { value: group.partition_id } });
  const anchor = screen.getByLabelText("After recording anchor") as HTMLSelectElement;
  fireEvent.change(anchor, { target: { value: anchor.options[1].value } });
  fireEvent.change(screen.getByLabelText("Declared transition instant (with timezone)"), { target: { value: request.effective_at_utc } });
  fireEvent.change(screen.getByLabelText("New configuration group label"), { target: { value: request.label } });
  fireEvent.change(screen.getByLabelText("Transition declared by"), { target: { value: request.actor } });
  fireEvent.change(screen.getByLabelText("Transition rationale"), { target: { value: request.rationale } });
}

describe("maintenance declarations retain uncertainty and exact identity", () => {
  it("keeps measured zero, estimated values, unknown values and absent quantities distinct", () => {
    expect(quantityValue({ basis: "measured", value: "0", unit: "km" }, true)).toEqual({ basis: "measured", value: 0, unit: "km" });
    expect(quantityValue({ basis: "estimated", value: "2.5", unit: "L" })).toEqual({ basis: "estimated", value: 2.5, unit: "L" });
    expect(quantityValue({ basis: "unknown", value: "123", unit: "km" }, true)).toEqual({ basis: "unknown", value: null, unit: "km" });
    expect(quantityValue({ basis: "not_recorded", value: "123", unit: "km" }, true)).toBeNull();
    for (const value of ["", "NaN", "Infinity", "-1"]) expect(() => quantityValue({ basis: "measured", value, unit: "km" }, true)).toThrow();
    expect(quantityLabel(null)).toBe("Not recorded");
    expect(quantityLabel({ basis: "unknown", value: null, unit: "L" })).toBe("Unknown L");
  });
  it("rejects invented instants and preserves nanoseconds and timezone equivalence", () => {
    expect(instantNs("2026-02-01T00:00:00.000000001Z")! - instantNs("2026-02-01T00:00:00Z")!).toBe(1n);
    expect(instantNs("2026-01-31T14:00:00.000000001-10:00")).toBe(instantNs(request.effective_at_utc));
    for (const value of ["2026-02-30T00:00:00Z", "2026-02-01", "2026-02-01T00:00:00", "2026-02-01T24:00:00Z", "2026-02-01T00:00:00.1234567890Z"]) expect(instantNs(value)).toBeNull();
    const draft = observationDraft(observation);
    expect(buildObservation(draft).occurred).toEqual({ precision: "date", date: "2026-01-01" });
    expect(occurrenceLabel(buildObservation(draft).occurred)).toContain("time and timezone unknown");
    expect(() => buildObservation({ ...draft, date: "2026-02-30" })).toThrow();
    expect(buildObservation({ ...draft, precision: "unknown" }).occurred).toEqual({ precision: "unknown" });
  });
  it("keeps correction evidence hashes, unknown quantities and occurrence separate from recorded time", () => {
    const copied = buildObservation(observationDraft(observation));
    expect(copied.evidence).toEqual([{ kind: evidence.kind, ref_id: evidence.ref_id, expected_sha256: evidence.sha256 }]);
    expect(copied.odometer).toEqual(observation.odometer);
    const unknown = { ...item, observation: { ...observation, occurred: { precision: "unknown" as const } } };
    expect(timelineGroups([unknown, item]).map(([key]) => key)).toEqual(["2026-01-01", "Occurrence unknown"]);
    expect(evidenceKey(evidence)).not.toBe(evidenceKey({ ...evidence, sha256: hash(100) }));
  });
  it("rejects another vehicle/head/anchor or one-nanosecond different preview", () => {
    expect(viewMatches(view, vehicle)).toBe(true);
    expect(viewMatches(view, "different")).toBe(false);
    expect(previewMatches(preview, request, vehicle)).toBe(true);
    expect(previewMatches({ ...preview, anchor: { ...candidate, source: { ...candidate.source, sha256: hash(102) } } }, request, vehicle)).toBe(false);
    for (const changed of [{ ...request, expected_head_id: "other" }, { ...request, effective_at_utc: "2026-02-01T00:00:00.000000002Z" }, { ...request, after_anchor: { ...request.after_anchor, expected_sha256: hash(101) } }]) expect(previewMatches(preview, changed, vehicle)).toBe(false);
  });
});

describe("maintenance workspace request boundaries", () => {
  it("does not display a prior vehicle ledger after a slow response or failed switch", async () => {
    const pending = deferred<MaintenanceView>(), second = deferred<MaintenanceView>();
    const listing = { ...catalogue, vehicles: [...catalogue.vehicles, { vehicle_ref: "second-vehicle", label: "Second fixture" }] };
    const get = vi.fn((path: string) => path.endsWith("/catalogue") ? Promise.resolve(listing) : path.endsWith(vehicle) ? pending.promise : second.promise);
    mount(get);
    const picker = await screen.findByRole("combobox", { name: "Maintenance vehicle" });
    fireEvent.change(picker, { target: { value: vehicle } });
    fireEvent.change(picker, { target: { value: "second-vehicle" } });
    await act(async () => { pending.resolve(view); second.reject(new Error("Second ledger unavailable")); });
    expect(screen.queryByText(observation.description)).toBeNull();
    expect(screen.getByRole("alert").textContent).toContain("Second ledger unavailable");
  });
  it("preserves an unavailable historical link when preparing a correction", async () => {
    const missing = { ...view, evidence_availability: [{ evidence, status: "missing" as const, reason: "Raw file absent" }] };
    const post = vi.fn().mockRejectedValue(new Error("Historical evidence is missing"));
    mount(getView(missing, { ...catalogue, evidence: [] }), post);
    fireEvent.click(await screen.findByRole("button", { name: "Correct entry" }));
    fireEvent.change(screen.getByLabelText("Recorded by"), { target: { value: "Editor" } });
    fireEvent.change(screen.getByLabelText("Correction reason"), { target: { value: "Clarify reported wording" } });
    fireEvent.click(screen.getByRole("button", { name: "Save correction" }));
    await screen.findByText("Historical evidence is missing");
    expect(post.mock.calls[0][1].observation.evidence).toEqual([{ kind: evidence.kind, ref_id: evidence.ref_id, expected_sha256: evidence.sha256 }]);
    expect(screen.getByText(/missing; preserved historical link/)).toBeTruthy();
    expect(screen.getByText(/Current availability: missing/)).toBeTruthy();
  });
  it("requires an explicit refresh after a stale ledger instead of retrying a write", async () => {
    const post = vi.fn().mockRejectedValue(new ApiError(409, "Head changed since edit"));
    mount(getView(emptyView()), post);
    fireEvent.change(await screen.findByLabelText("Work or observation"), { target: { value: "Synthetic observation" } });
    fireEvent.change(screen.getByLabelText("Recorded by"), { target: { value: "Editor" } });
    fireEvent.click(screen.getByRole("button", { name: "Save entry" }));
    await screen.findByText("History changed — refresh required");
    expect((screen.getByLabelText("Work or observation") as HTMLTextAreaElement).disabled || (screen.getByLabelText("Work or observation").closest("fieldset") as HTMLFieldSetElement).disabled).toBe(true);
    fireEvent.click(screen.getByRole("button", { name: "Save entry" }));
    expect(post).toHaveBeenCalledTimes(1);
  });
  it("abandons a pending mutation when starting a new entry draft", async () => {
    const pending = deferred<MaintenanceView>(), post = vi.fn(() => pending.promise);
    const { context } = mount(getView(emptyView()), post);
    fireEvent.change(await screen.findByLabelText("Work or observation"), { target: { value: observation.description } });
    fireEvent.change(screen.getByLabelText("Recorded by"), { target: { value: "Editor" } });
    fireEvent.click(screen.getByRole("button", { name: "Save entry" }));
    fireEvent.click(screen.getByRole("button", { name: "New entry" }));
    await act(async () => pending.resolve(view));
    expect((screen.getByLabelText("Work or observation") as HTMLTextAreaElement).value).toBe("");
    expect(screen.queryByRole("article", { name: observation.description })).toBeNull();
    expect(context.notify).not.toHaveBeenCalled();
  });
  it("drops a late preview after a declaration edit and clears acceptance on later edits", async () => {
    const pending = deferred<TransitionPreview>(), post = vi.fn().mockImplementationOnce(() => pending.promise).mockResolvedValue(preview);
    mount(getView(), post); await transitionForm();
    fireEvent.click(screen.getByRole("button", { name: "Preview transition" }));
    fireEvent.change(screen.getByLabelText("Transition rationale"), { target: { value: "Changed declaration" } });
    await act(async () => pending.resolve(preview));
    expect(screen.queryByRole("region", { name: "Transition preview" })).toBeNull();
    fireEvent.change(screen.getByLabelText("Transition rationale"), { target: { value: request.rationale } });
    fireEvent.click(screen.getByRole("button", { name: "Preview transition" }));
    const region = await screen.findByRole("region", { name: "Transition preview" });
    expect((within(region).getByRole("button", { name: "Accept transition and preserve history" }) as HTMLButtonElement).disabled).toBe(true);
    fireEvent.click(within(region).getByRole("checkbox"));
    fireEvent.change(screen.getByLabelText("Declared transition instant (with timezone)"), { target: { value: "2026-02-02T00:00:00Z" } });
    expect(screen.queryByRole("region", { name: "Transition preview" })).toBeNull();
    expect(post).toHaveBeenCalledTimes(2);
  });
  it("removes a rejected stale preview and cannot accept it again", async () => {
    const post = vi.fn().mockResolvedValueOnce(preview).mockRejectedValueOnce(new ApiError(409, "Preview head changed"));
    mount(getView(), post); await transitionForm();
    fireEvent.click(screen.getByRole("button", { name: "Preview transition" }));
    const region = await screen.findByRole("region", { name: "Transition preview" });
    fireEvent.click(within(region).getByRole("checkbox"));
    fireEvent.click(within(region).getByRole("button", { name: "Accept transition and preserve history" }));
    await screen.findByText("History changed — refresh required");
    expect(screen.queryByRole("region", { name: "Transition preview" })).toBeNull();
    expect(post.mock.calls[1][1]).toEqual({ preview, preserve_historical_results_acknowledged: true });
  });
  it("offers the newly accepted terminal group without refreshing the older catalogue", async () => {
    const transitionId = `me-${hash(12)}`;
    const accepted: MaintenanceView = { ...view, ledger: { ...view.ledger,
      head: { ...view.ledger.head, head_id: `mh-${hash(13)}`, count: 2, tail_entry_id: transitionId },
      entries: [...view.ledger.entries, { entry_id: transitionId, sequence: 2, vehicle_ref: vehicle, previous_entry_id: item.current_entry_id, previous_head_id: view.ledger.head.head_id!, actor: request.actor, recorded_utc: preview.created_utc, operation: "transition", transition: preview, preserve_historical_results_acknowledged: true }],
      transition_ids: [transitionId] } };
    const get = getView(), post = vi.fn().mockResolvedValueOnce(preview).mockResolvedValueOnce(accepted);
    mount(get, post); await transitionForm();
    expect((screen.getByLabelText("New configuration group label") as HTMLInputElement).maxLength).toBe(120);
    fireEvent.click(screen.getByRole("button", { name: "Preview transition" }));
    const region = await screen.findByRole("region", { name: "Transition preview" });
    fireEvent.click(within(region).getByRole("checkbox"));
    fireEvent.click(within(region).getByRole("button", { name: "Accept transition and preserve history" }));
    await screen.findByRole("region", { name: "Add a maintenance entry" });
    fireEvent.click(screen.getByRole("button", { name: "Review a configuration transition" }));
    const picker = screen.getByLabelText("Original configuration group") as HTMLSelectElement;
    const terminal = within(picker).getByRole("option", { name: preview.new_partition.label }) as HTMLOptionElement;
    expect(terminal.disabled).toBe(false);
    fireEvent.change(picker, { target: { value: preview.new_partition.partition_id } });
    expect(picker.value).toBe(preview.new_partition.partition_id);
    expect(get.mock.calls.filter(call => call[0].endsWith("/catalogue"))).toHaveLength(1);
  });
  it("clears current context immediately on result switches and ignores late replies", async () => {
    const slow = deferred<MaintenanceContext>(), failure = deferred<MaintenanceContext>();
    const get = vi.fn().mockImplementationOnce(() => slow.promise).mockImplementationOnce(() => failure.promise), context = ctx(get);
    const { rerender } = render(<AppContext.Provider value={context}><MaintenanceResultContext kind="baseline" resultId="first-result" vehicleRef={vehicle} /></AppContext.Provider>);
    rerender(<AppContext.Provider value={context}><MaintenanceResultContext kind="comparison" resultId="second-result" vehicleRef={vehicle} /></AppContext.Provider>);
    await act(async () => { slow.resolve({ vehicle_ref: vehicle, result_id: "first-result", current_head_id: view.ledger.head.head_id!, status: "review_required", observations: [item], transition_ids: [], warnings: ["Old result warning"] }); failure.reject(new Error("Current context unavailable")); });
    expect(screen.queryByText("Old result warning")).toBeNull();
    expect(screen.getByText(/saved result remains available below/)).toBeTruthy();
    expect(screen.queryByText(observation.description)).toBeNull();
  });
});
