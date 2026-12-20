import { afterEach, describe, expect, it, vi } from "vitest";
import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { AppContext, type AppContextValue } from "../context";
import { DEFAULT_SETTINGS } from "../format";
import { ApiError } from "../api";
import type { InvestigationCatalogue, InvestigationOrigin } from "../generated/investigation-catalogue";
import type { InvestigationIndex } from "../generated/investigation-index";
import type { ArtifactSnapshot, InvestigationRevision, InvestigationView } from "../generated/investigation-view";
import { Investigations } from "./Investigations";
import { artifactKey, buildDraft, checkOccurrence, eligibleArtifact, evidenceOptions, fromContent, fromOrigin, INVESTIGATIONS_API, restoredChoice, selectedRevision } from "./investigationView";

afterEach(() => { cleanup(); sessionStorage.clear(); });
const hash = (n: number) => n.toString(16).padStart(64, "0");
const id = (n: number) => `inv-${n.toString(16).padStart(32, "0")}`;
const configuration = { epoch_id: "synthetic-config", vehicle_ref: "investigation-synthetic", profile_id: "simulation", profile_hash: hash(1), decoder_version: "1", synthetic: true };
const artifact: ArtifactSnapshot = { kind: "case", ref_id: `case-${"1".repeat(24)}`, label: "Synthetic origin evidence", sha256: hash(2), vehicle_ref: configuration.vehicle_ref, configuration, source_kind: "synthetic", scope_basis: "recorded_configuration", spans: [{ session_id: "synthetic-recording", raw_sha256: hash(3), connection_epoch: 1, start_ns: 0, end_ns: 10e9, recording_start_utc_ns: "1767225600000000000", recording_end_utc_ns: "1767225610000000000" }], dependencies: [] };
const origin: InvestigationOrigin = { artifact, legacy_case: { case_id: artifact.ref_id, title: "Synthetic origin case", complaint: "Why did the synthetic observation differ?", hypothesis: "Load conditions may differ." } as InvestigationOrigin["legacy_case"] };
const checkpoint = { head_id: `mh-${hash(4)}`, vehicle_ref: configuration.vehicle_ref, count: 0, entries: [], tail_entry_id: null };
const revision: InvestigationRevision = { investigation_id: id(1), revision_id: `ir-${hash(5)}`, sequence: 1, previous_revision_id: null, previous_head_id: `ih-${hash(6)}`, scope: { configuration }, origin: artifact, maintenance_checkpoint: checkpoint, actor: "Synthetic operator", reason: "Record competing explanations.", recorded_utc: "2026-01-01T12:00:00Z", content: { title: "Existing investigation A", question: origin.legacy_case.complaint, status: "open", evidence: [{ evidence_id: "e-origin", artifact }], hypotheses: [{ hypothesis_id: "h-load", statement: "Load conditions may differ.", disposition: "open", evidence: [{ evidence_id: "e-origin", stance: "neutral", interpretation: "This snapshot alone does not distinguish the explanations." }] }], tests: [{ test_id: "t-review", plan: { plan_id: `ip-${hash(7)}`, title: "Review another recorded interval", description: "Compare an independent synthetic interval; record only.", expected_observations: "A condition-matched residual may remain unresolved.", hypothesis_ids: ["h-load"], execution_allowed: false }, status: "planned", result: null }], outcome: { disposition: "unresolved", summary: "Still unresolved.", evidence_ids: [] }, unresolved_questions: [] } };
const viewFor = (rev = revision): InvestigationView => ({ ledger: { head: { investigation_id: rev.investigation_id, head_id: `ih-${hash(rev.sequence + 10)}`, count: 1, revisions: [{ revision_id: rev.revision_id!, sha256: hash(8) }], tail_revision_id: rev.revision_id! }, revisions: [rev] }, selected_revision_id: rev.revision_id!, context: { captured_head_id: checkpoint.head_id, current_head: checkpoint, maintenance_status: "current", evidence: [{ evidence_id: "$origin", status: "verified", detail: "Exact current source verified." }, { evidence_id: "e-origin", status: "verified", detail: "Exact current source verified." }], warnings: [] } });
const view = viewFor();
const otherRevision = { ...revision, investigation_id: id(2), revision_id: `ir-${hash(20)}`, content: { ...revision.content, title: "Existing investigation B", question: "A different question for the second selection." } };
const otherView = viewFor(otherRevision);
const catalogue: InvestigationCatalogue = { origins: [origin], evidence: [artifact], partitions: [], maintenance_heads: [checkpoint], excluded: {}, limitations: [] };
const index: InvestigationIndex = { investigations: [revision, otherRevision].map(r => ({ investigation_id: r.investigation_id, head_id: viewFor(r).ledger.head.head_id!, revision_id: r.revision_id!, revision_count: 1, title: r.content.title, scope: r.scope, status: "open", outcome: "unresolved", recorded_utc: r.recorded_utc })), excluded: {} };
function deferred<T>() { let resolve!: (v: T) => void, reject!: (e: Error) => void; const promise = new Promise<T>((a, b) => { resolve = a; reject = b; }); return { promise, resolve, reject }; }
function getView(result = view, listing = catalogue) { return vi.fn(async (path: string) => path.endsWith("/catalogue") ? listing : path === INVESTIGATIONS_API ? index : path.includes(id(2)) ? otherView : result); }
function mount(get = getView(), post = vi.fn(), initialCaseId?: string) { const ctx = { api: { get, post }, settings: DEFAULT_SETTINGS, theme: "light", notify: vi.fn() } as unknown as AppContextValue; return render(<AppContext.Provider value={ctx}><Investigations initialCaseId={initialCaseId} /></AppContext.Provider>); }
async function openA() { fireEvent.click(await screen.findByRole("button", { name: /Existing investigation A/ })); await screen.findByRole("region", { name: "Saved revision" }); }
async function edit() { await openA(); await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Edit as a new revision" })); }); }

describe("investigation identity and uncertainty controls", () => {
  it("retains exact historical evidence when current source bytes change or disappear", () => {
    const changed = { ...artifact, sha256: hash(99), label: "Current changed source" };
    const options = evidenceOptions({ ...catalogue, evidence: [changed] }, revision.scope, [revision]);
    expect(options.map(artifactKey)).toEqual([artifactKey(artifact), artifactKey(changed)]);
    expect(evidenceOptions(null, revision.scope, [revision])).toEqual([artifact]);
    expect(restoredChoice(artifact, [revision]).evidence_id).toBe("e-origin");
    expect(fromContent(revision.content).evidence).toEqual([{ evidence_id: "e-origin", kind: artifact.kind, ref_id: artifact.ref_id, expected_sha256: artifact.sha256 }]);
  });
  it("filters different vehicle/configuration/group without inventing a configuration for maintenance", () => {
    expect(eligibleArtifact(artifact, revision.scope)).toBe(true);
    expect(eligibleArtifact({ ...artifact, vehicle_ref: "other" }, revision.scope)).toBe(false);
    expect(eligibleArtifact({ ...artifact, configuration: { ...configuration, profile_hash: hash(99) } }, revision.scope)).toBe(false);
    expect(eligibleArtifact({ ...artifact, kind: "maintenance_entry", configuration: null, scope_basis: "vehicle_reported_context" }, revision.scope)).toBe(true);
    expect(eligibleArtifact({ ...artifact, partition: { partition_id: `hp-${hash(10)}`, configuration, label: "Other group", rationale: "Declared", declared_by: "Operator", created_utc: "2026-01-01T00:00:00Z" } }, revision.scope)).toBe(false);
  });
  it("checks used identities across all revisions including removed records", () => {
    const removed: InvestigationRevision = { ...revision, content: { ...revision.content, evidence: [], hypotheses: [], tests: [] } };
    const d = fromContent(revision.content);
    d.hypotheses[0].statement = "A rebound statement";
    expect(() => buildDraft(d, [revision, removed])).toThrow("Reformulate");
    const plan = fromContent(revision.content); plan.tests[0].plan.description = "Changed procedure";
    expect(() => buildDraft(plan, [revision, removed])).toThrow("Replace a saved test plan");
    const evidence = fromContent(revision.content); evidence.evidence[0].expected_sha256 = hash(99);
    expect(() => buildDraft(evidence, [revision, removed])).toThrow("rebound");
  });
  it("requires the saved plan seal before results, evidence for observations, and explicit closure", () => {
    const d = fromContent(revision.content);
    d.tests[0].status = "reported"; d.tests[0].result = { plan_id: d.tests[0].plan.plan_id!, result: "inconclusive", summary: "Insufficient support.", reported_by: "Operator", occurred: { precision: "unknown" }, evidence_ids: [] };
    expect(() => buildDraft(d)).toThrow("Save the planned test");
    expect(buildDraft(d, [revision]).tests?.[0]?.result?.occurred).toEqual({ precision: "unknown" });
    d.tests[0].result.result = "reported_observation";
    expect(() => buildDraft(d, [revision])).toThrow("needs linked evidence");
    d.tests[0].result.evidence_ids = ["e-origin"]; expect(() => buildDraft(d, [revision])).not.toThrow();
    d.tests[0].result.result = "not_performed"; expect(() => buildDraft(d, [revision])).toThrow("cancelled");
    d.tests[0].status = "cancelled"; d.status = "closed"; expect(() => buildDraft(d, [revision])).toThrow("Close with");
    d.outcome.disposition = "inconclusive"; expect(buildDraft(d, [revision]).status).toBe("closed");
  });
  it("preserves unknown/date/instant precision and rejects malformed dates and graph references", () => {
    expect(() => checkOccurrence({ precision: "unknown" })).not.toThrow();
    expect(() => checkOccurrence({ precision: "date", date: "2026-01-01" })).not.toThrow();
    expect(() => checkOccurrence({ precision: "instant", instant_utc: "2026-01-01T00:00:00.000000001Z" })).not.toThrow();
    for (const o of [{ precision: "date" as const, date: "2026-02-30" }, { precision: "instant" as const, instant_utc: "2026-01-01T12:00:00" }]) expect(() => checkOccurrence(o)).toThrow();
    const d = fromContent(revision.content); d.evidence = [];
    expect(() => buildDraft(d, [revision])).toThrow("missing or repeated evidence");
    const duplicate = fromContent(revision.content); duplicate.evidence.push({ ...duplicate.evidence[0], evidence_id: "e-repeat" });
    expect(() => buildDraft(duplicate)).toThrow("only once");
  });
  it("never substitutes another selected investigation or revision", () => {
    expect(selectedRevision(view, id(1))).toEqual(revision);
    expect(() => selectedRevision(view, id(2))).toThrow("does not match");
    expect(() => selectedRevision(view, id(1), otherRevision.revision_id)).toThrow("does not match");
    expect(fromOrigin(origin).question).toBe(origin.legacy_case.complaint);
    expect(fromOrigin(origin).tests).toEqual([]);
  });
});

describe("investigation workspace request and revision guards", () => {
  it("loads a directly pinned revision without requesting unrelated evidence catalogues", async () => {
    const get = getView();
    const ctx = { api: { get }, settings: DEFAULT_SETTINGS, theme: "light", notify: vi.fn() } as unknown as AppContextValue;
    render(<AppContext.Provider value={ctx}><Investigations initialSelection={{ id: id(1), revision: revision.revision_id! }} /></AppContext.Provider>);
    await screen.findByText(revision.content.question);
    expect(get).toHaveBeenCalledWith(`${INVESTIGATIONS_API}/${id(1)}/revisions/${revision.revision_id}`);
    expect(get.mock.calls.some(([path]) => path.endsWith("/catalogue"))).toBe(false);
  });
  it("requests fresh evidence on edit while a pending catalogue does not block the saved draft", async () => {
    const pending = deferred<InvestigationCatalogue>(), get = getView();
    get.mockImplementation(async path => path.endsWith("/catalogue") ? pending.promise : path === INVESTIGATIONS_API ? index : view);
    mount(get); await openA();
    expect(get.mock.calls.some(([path]) => path.endsWith("/catalogue"))).toBe(false);
    fireEvent.click(screen.getByRole("button", { name: "Edit as a new revision" }));
    expect((await screen.findByRole("textbox", { name: "Question or symptom" }) as HTMLTextAreaElement).value).toBe(revision.content.question);
    expect(get.mock.calls.filter(([path]) => path.endsWith("/catalogue"))).toHaveLength(1);
    await act(async () => pending.reject(new Error("Fresh evidence unavailable")));
    await screen.findByText(/Fresh evidence unavailable/);
    expect((screen.getByRole("textbox", { name: "Question or symptom" }) as HTMLTextAreaElement).value).toBe(revision.content.question);
  });
  it("loads eligible origins when explicitly creating a new investigation", async () => {
    const get = getView(); mount(get);
    await screen.findByRole("button", { name: /Existing investigation A/ });
    expect(get.mock.calls.some(([path]) => path.endsWith("/catalogue"))).toBe(false);
    fireEvent.click(screen.getByRole("button", { name: "New from a saved case" }));
    await screen.findByRole("option", { name: /Synthetic origin case/ });
    expect(get.mock.calls.filter(([path]) => path.endsWith("/catalogue"))).toHaveLength(1);
  });
  it("reloads the committed view after saving without rescanning all raw evidence", async () => {
    const get = getView(), post = vi.fn(async () => view); mount(get, post); await edit();
    fireEvent.change(screen.getByRole("textbox", { name: "Recorded by" }), { target: { value: "Reviewer" } });
    fireEvent.change(screen.getByRole("textbox", { name: "Reason for this revision" }), { target: { value: "Save exact reasoning" } });
    fireEvent.click(screen.getByRole("button", { name: "Save new revision" }));
    await screen.findByRole("region", { name: "Saved revision" });
    expect(post).toHaveBeenCalledTimes(1);
    expect(get.mock.calls.filter(([path]) => path.endsWith("/catalogue"))).toHaveLength(1);
    expect(get.mock.calls.filter(([path]) => path === `${INVESTIGATIONS_API}/${id(1)}`).length).toBeGreaterThanOrEqual(2);
  });
  it("ignores a late previous-selection reply and clears previous content while loading", async () => {
    const first = deferred<InvestigationView>(), second = deferred<InvestigationView>();
    const get = getView(); get.mockImplementation(async path => path.endsWith("/catalogue") ? catalogue : path === INVESTIGATIONS_API ? index : path.includes(id(2)) ? second.promise : first.promise);
    mount(get);
    fireEvent.click(await screen.findByRole("button", { name: /Existing investigation A/ }));
    fireEvent.click(screen.getByRole("button", { name: /Existing investigation B/ }));
    await act(async () => second.resolve(otherView));
    expect(await screen.findByText(otherRevision.content.question)).toBeTruthy();
    await act(async () => first.resolve(view));
    expect(screen.queryByText(revision.content.question)).toBeNull();
    expect(screen.getByText(otherRevision.content.question)).toBeTruthy();
  });
  it("shows saved reasoning even when the fresh catalogue is unavailable", async () => {
    const get = getView(); get.mockImplementation(async path => { if (path.endsWith("/catalogue")) throw new Error("Raw catalogue unavailable"); return path === INVESTIGATIONS_API ? index : view; });
    mount(get); await openA();
    expect(screen.getByText(revision.content.question)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Refresh investigation catalogue" }));
    await screen.findByText(/Raw catalogue unavailable/);
    fireEvent.click(screen.getByRole("button", { name: "Edit as a new revision" }));
    expect(screen.getByLabelText(/Synthetic origin evidence.*Saved snapshot retained/)).toBeTruthy();
  });
  it("locks saved statements and plans, reformulates with a new ID, and keeps missing evidence", async () => {
    mount(getView({ ...view, context: { ...view.context, evidence: [{ evidence_id: "$origin", status: "missing", detail: "The original raw bytes are absent." }, { evidence_id: "e-origin", status: "missing", detail: "Saved snapshot retained." }] } }, { ...catalogue, evidence: [] }));
    await edit();
    expect((screen.getByRole("textbox", { name: "Hypothesis 1 statement" }) as HTMLTextAreaElement).readOnly).toBe(true);
    expect((screen.getByRole("textbox", { name: "Test 1 plan" }) as HTMLTextAreaElement).readOnly).toBe(true);
    fireEvent.click(screen.getByRole("button", { name: "Reformulate hypothesis 1" }));
    expect((screen.getByRole("combobox", { name: "Hypothesis 1 disposition" }) as HTMLSelectElement).value).toBe("withdrawn");
    expect((screen.getByRole("textbox", { name: "Hypothesis 2 statement" }) as HTMLTextAreaElement).readOnly).toBe(false);
    expect(screen.getByText("The original raw bytes are absent.")).toBeTruthy();
    expect(screen.getByText(/Saved snapshot retained · referenced by reasoning/)).toBeTruthy();
  });
  it("retains a conflicting draft without retries and posts exact reviewed heads", async () => {
    const post = vi.fn(async (_path: string, _body: unknown) => { throw new ApiError(409, "Head changed"); });
    mount(getView(), post); await edit();
    fireEvent.change(screen.getByRole("textbox", { name: "Recorded by" }), { target: { value: "Reviewer" } });
    fireEvent.change(screen.getByRole("textbox", { name: "Reason for this revision" }), { target: { value: "Keep the original evidence." } });
    fireEvent.click(screen.getByRole("button", { name: "Save new revision" }));
    await screen.findByText("Saved context changed — reload before saving");
    expect(post).toHaveBeenCalledTimes(1);
    expect(post.mock.calls[0][1]).toMatchObject({ expected_head_id: view.ledger.head.head_id, expected_maintenance_head_id: checkpoint.head_id, draft: { evidence: [{ evidence_id: "e-origin", expected_sha256: artifact.sha256 }] } });
    expect((screen.getByRole("button", { name: "Save new revision" }) as HTMLButtonElement).disabled).toBe(true);
    expect((screen.getByRole("textbox", { name: "Reason for this revision" }) as HTMLTextAreaElement).value).toBe("Keep the original evidence.");
  });
  it("keeps historical revisions read-only while showing their current context", async () => {
    const latest = { ...revision, sequence: 2, revision_id: `ir-${hash(30)}`, previous_revision_id: revision.revision_id!, content: { ...revision.content, title: "Later title" } };
    const historical = { ...view, ledger: { head: { ...view.ledger.head, count: 2, tail_revision_id: latest.revision_id, revisions: [...view.ledger.head.revisions, { revision_id: latest.revision_id, sha256: hash(31) }] }, revisions: [revision, latest] }, context: { ...view.context, maintenance_status: "extended" as const, current_head: { ...checkpoint, count: 1 }, warnings: ["Later maintenance does not rewrite this revision."] } };
    const get = getView(); get.mockImplementation(async path => path.endsWith("/catalogue") ? catalogue : path === INVESTIGATIONS_API ? index : path.includes("/revisions/") ? historical : { ...historical, selected_revision_id: latest.revision_id });
    mount(get); await openA();
    fireEvent.change(screen.getByRole("combobox", { name: "Revision to inspect" }), { target: { value: revision.revision_id } });
    await screen.findByText("Historical · read-only");
    expect(screen.queryByRole("button", { name: "Edit as a new revision" })).toBeNull();
    expect(screen.getByText("Later maintenance does not rewrite this revision.")).toBeTruthy();
  });
  it("does not accept a late save into a newly selected investigation", async () => {
    const pending = deferred<InvestigationView>(); const post = vi.fn(() => pending.promise);
    mount(getView(), post); await edit();
    fireEvent.change(screen.getByRole("textbox", { name: "Recorded by" }), { target: { value: "Reviewer" } });
    fireEvent.change(screen.getByRole("textbox", { name: "Reason for this revision" }), { target: { value: "Save then switch." } });
    fireEvent.click(screen.getByRole("button", { name: "Save new revision" }));
    fireEvent.click(screen.getByRole("button", { name: /Existing investigation B/ }));
    await screen.findByText(otherRevision.content.question);
    await act(async () => pending.resolve(view));
    expect(screen.queryByText(revision.content.question)).toBeNull();
    expect(screen.getByText(otherRevision.content.question)).toBeTruthy();
  });
  it("starts only the chosen saved case and cannot enter results for an unsaved plan", async () => {
    mount(getView(), vi.fn(), artifact.ref_id);
    const form = await screen.findByRole("region", { name: "New investigation" });
    expect((within(form).getByRole("textbox", { name: "Question or symptom" }) as HTMLTextAreaElement).value).toBe(origin.legacy_case.complaint);
    fireEvent.click(screen.getByRole("button", { name: "Add test plan" }));
    expect(screen.getByText(/Save this plan before recording a result/)).toBeTruthy();
    expect(screen.queryByRole("combobox", { name: "Test 1 report" })).toBeNull();
  });
});
