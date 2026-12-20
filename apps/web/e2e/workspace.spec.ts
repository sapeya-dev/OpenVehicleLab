import { expect, test, type Page } from "@playwright/test";
import AxeBuilder from "@axe-core/playwright";
import { api, stopCurrent } from "./helpers";
import type { AcceptedBaseline, ArtifactSnapshot, DiagnosticCase, HistoryComparison, HistoryPartition, InvestigationView, WorkspaceEvidence } from "../src/generated/workspace-evidence";
import type { HistoryCatalogue } from "../src/generated/history-catalogue";
import type { InvestigationCatalogue } from "../src/generated/investigation-catalogue";
import type { MaintenanceView } from "../src/generated/maintenance-view";
import { WORKSPACE_STORAGE, workspacePath } from "../src/views/workspaceView";

const base = "/api/v1/investigations", history = "/api/v1/drive-history";
const shots = process.env.TOYOTASCAN_QA_PREVIEWS ?? "../../output/previews";
const shotStyle = ".tabs-bar { position: static !important; } .toast { visibility: hidden !important; }";
async function json<T>(page: Page, path: string, body?: unknown): Promise<T> {
  const response = await api(page, path, body === undefined ? {} : { method: "POST", body });
  expect(response.ok(), await response.text()).toBe(true);
  return await response.json() as T;
}
const choice = (a: ArtifactSnapshot) => ({ kind: a.kind, ref_id: a.ref_id, expected_sha256: a.sha256 });
const references = ["history-reference-1", "history-reference-2", "history-reference-3"];

/** Real saved sources and six real artifact kinds; no intercepted API payloads. */
async function seed(page: Page, label: string) {
  const catalogue = await json<HistoryCatalogue>(page, `${history}/catalogue`);
  const source = (id: string) => {
    const item = catalogue.candidates.find(c => c.source.session_id === id);
    expect(item, `Seed raw history fixtures before the workspace browser control: ${id}`).toBeTruthy();
    return item!;
  };
  const select = (id: string) => ({ scope: source(id).scope, expected_sha256: source(id).source.sha256 });
  const first = source(references[0]);
  let group = catalogue.partitions.find(p => p.partition_id === first.assigned_partition_id);
  if (!group) group = await json<HistoryPartition>(page, `${history}/partitions`, { anchor: select(references[0]), label: "Workspace synthetic observed configuration", declared_by: "Synthetic workspace operator", rationale: "These raw fixtures declare the same configuration; no physical repair is inferred." });
  const baseline = await json<AcceptedBaseline>(page, `${history}/baselines`, { partition_id: group.partition_id, references: references.map(select), title: `${label} workspace reference`, accepted_by: "Synthetic workspace operator", rationale: "Three distinct recorded synthetic references; no health qualification.", observed_reference_acknowledged: true });
  const comparison = await json<HistoryComparison>(page, `${history}/baselines/${baseline.baseline_id}/comparisons`, { partition_id: group.partition_id, targets: ["history-observed-shift", "history-missing-cell"].map(select), title: `${label} workspace comparison`, created_by: "Synthetic workspace operator", unchanged_configuration_acknowledged: true });
  const diagnostic = await json<DiagnosticCase>(page, "/api/v1/cases", { sessions: [references[0]], title: `${label} workspace origin`, complaint: "Review the synthetic relative response under recorded operating conditions.", hypothesis: "Recorded conditions may explain the difference; cause is unresolved.", windows: [{ ...first.scope, start_ns: 0, end_ns: 5e9, role: "comparison", label: "Synthetic lower-current interval" }, { ...first.scope, start_ns: 5e9, end_ns: 10e9, role: "symptom", label: "Synthetic higher-current interval" }] });
  await json(page, `/api/v1/cases/${diagnostic.case_id}/battery-investigation`, {});
  const maintenancePath = `/api/v1/maintenance/vehicles/${encodeURIComponent(first.configuration.vehicle_ref)}`;
  const maintenance = await json<MaintenanceView>(page, maintenancePath);
  const note = await json<MaintenanceView>(page, `${maintenancePath}/entries`, { operation: "create", expected_head_id: maintenance.ledger.head.head_id, actor: "Synthetic workspace owner", observation: { kind: "observation", description: `${label} reported context; occurrence unknown`, source: "owner", occurred: { precision: "unknown" }, configuration_effect: "not_assessed" } });
  const noteId = note.ledger.entries.at(-1)!.entry_id!;
  const library = await json<InvestigationCatalogue>(page, `${base}/catalogue`);
  const origin = library.origins.find(o => o.artifact.ref_id === diagnostic.case_id)!.artifact;
  const lookup = (kind: ArtifactSnapshot["kind"], id: string, prefix = false) => {
    const item = library.evidence.find(e => e.kind === kind && (prefix ? e.ref_id.startsWith(id + ".") : e.ref_id === id));
    expect(item, `${kind} ${id} must be a real eligible artifact`).toBeTruthy(); return item!;
  };
  const artifacts = [lookup("recording", references[0]), origin, lookup("battery_case", diagnostic.case_id, true), lookup("baseline", baseline.baseline_id!), lookup("comparison", comparison.comparison_id!), lookup("maintenance_entry", noteId)];
  const draft = { title: `${label} workspace question A`, question: "Can these exact synthetic records distinguish operating context from a relative block difference?", evidence: artifacts.map(a => ({ evidence_id: a.kind, ...choice(a) })), hypotheses: [{ hypothesis_id: "context", statement: "Recorded conditions may explain the relative response.", evidence: [{ evidence_id: "recording", stance: "neutral", interpretation: "A single recording cannot establish a causal explanation." }] }], outcome: { disposition: "inconclusive", summary: "These synthetic records do not establish health or causal repair success." }, unresolved_questions: ["Additional comparable observations remain necessary."], tests: [] };
  const request = { origin: choice(origin), partition_id: group.partition_id, expected_maintenance_head_id: note.ledger.head.head_id, actor: "Synthetic workspace owner", reason: "Keep six kinds of evidence in one immutable question.", draft };
  const firstView = await json<InvestigationView>(page, base, request);
  const originB = library.origins.find(o => o.legacy_case.title === (label === "desktop" ? "Synthetic investigation origin" : "Synthetic tablet investigation origin"))!.artifact;
  const secondArtifact = lookup("recording", "investigation-before");
  const maintenanceB = await json<MaintenanceView>(page, `/api/v1/maintenance/vehicles/${encodeURIComponent(originB.vehicle_ref)}`);
  const secondView = await json<InvestigationView>(page, base, { ...request, origin: choice(originB), partition_id: null, expected_maintenance_head_id: maintenanceB.ledger.head.head_id, draft: { ...draft, title: `${label} workspace question B`, question: "A second saved question uses a different synthetic vehicle and exact recorded evidence.", evidence: [{ evidence_id: "recording", ...choice(secondArtifact) }] } });
  return { firstView, secondView, secondArtifact, artifacts, draft, maintenancePath, note, diagnostic, comparison, baseline };
}

for (const viewport of [{ name: "desktop", width: 1440, height: 1000 }, { name: "tablet", width: 820, height: 1180 }]) {
  test(`${viewport.name} keeps exact workspace revisions and all six evidence kinds through refresh, context changes and return`, async ({ page }) => {
    await page.setViewportSize(viewport); await page.goto("/"); await stopCurrent(page);
    const fixture = await seed(page, viewport.name), first = fixture.firstView.ledger.revisions[0];
    const tuple = { investigationId: first.investigation_id, revisionId: first.revision_id!, evidenceId: "$origin" };
    const legacyBefore = await (await api(page, `/api/v1/cases/${fixture.diagnostic.case_id}`)).text();
    await page.getByRole("tab", { name: "Investigations", exact: true }).click();
    await page.getByRole("region", { name: "Investigation library", exact: true }).getByRole("button").filter({ has: page.getByText(`${viewport.name} workspace question A`, { exact: true }) }).click();
    await page.getByRole("button", { name: "Explore this revision in Workspace", exact: true }).click();
    await expect(page.getByRole("tab", { name: "Workspace", exact: true })).toHaveAttribute("aria-selected", "true");
    const workspace = page.locator(".evidence-workspace");
    const pinned = page.getByRole("region", { name: "Pinned question", exact: true });
    await expect(pinned).toContainText(first.content.question);
    await expect(page.getByRole("region", { name: "Saved drive case", exact: true })).toBeVisible();
    // Append a later revision after entering the workspace: every subsequent read stays pinned.
    const later = await json<InvestigationView>(page, `${base}/${first.investigation_id}/revisions`, { expected_head_id: fixture.firstView.ledger.head.head_id, expected_maintenance_head_id: fixture.note.ledger.head.head_id, actor: "Synthetic workspace mechanic", reason: "A later question must not replace an open earlier workspace.", draft: { ...fixture.draft, question: "Later revision question, deliberately different from the pinned question." } });
    expect(later.selected_revision_id).not.toBe(first.revision_id);
    const inspect = async (kind: ArtifactSnapshot["kind"]) => {
      const a = fixture.artifacts.find(a => a.kind === kind)!;
      await page.getByRole("button", { name: `Inspect ${a.label}`, exact: true }).click();
      await expect(page.getByRole("region", { name: "Selected evidence", exact: true })).toContainText(a.label);
      const loaded = await json<WorkspaceEvidence>(page, workspacePath({ ...tuple, evidenceId: kind }));
      expect(loaded.investigation.selected_revision_id).toBe(tuple.revisionId); expect(loaded.evidence_id).toBe(kind); expect(loaded.artifact).toEqual(first.content.evidence!.find(e => e.evidence_id === kind)!.artifact);
      return loaded;
    };
    await inspect("recording");
    const drive = page.getByRole("region", { name: "Exact recorded drive span", exact: true });
    await expect(drive.getByRole("combobox", { name: "Recorded span", exact: true })).toContainText("history-reference-1 · epoch 1 · [0, 10) s");
    await expect(drive.getByText("Selected channels without eligible observations", { exact: true })).toBeVisible();
    await expect(drive.getByRole("figure", { name: "HV battery current recorded trace", exact: true })).toContainText("A");
    await page.getByRole("button", { name: "Mechanic view", exact: true }).click();
    await expect(page.getByRole("region", { name: "Selected evidence", exact: true })).toContainText(fixture.artifacts[0].sha256);
    await drive.screenshot({ path: `${shots}/workspace-${viewport.name}-drive.png`, style: shotStyle });
    await inspect("case");
    const spanSelect = drive.getByRole("combobox", { name: "Recorded span", exact: true });
    await spanSelect.focus(); await spanSelect.press("End"); await spanSelect.press("Enter");
    await expect(spanSelect).toHaveValue(new RegExp(":1:5000000000:10000000000$"));
    await expect(drive.getByRole("slider", { name: "Recorded time cursor", exact: true })).toHaveAttribute("min", "5000000000");
    await page.getByRole("button", { name: "Refresh current context", exact: true }).click();
    await expect(page.getByText("Maintenance checkpoint still current", { exact: true })).toBeVisible();
    await expect(spanSelect).toHaveValue(new RegExp(":1:5000000000:10000000000$"));
    await inspect("battery_case");
    await page.getByRole("combobox", { name: "Battery evidence window", exact: true }).selectOption("symptom");
    await expect(page.getByRole("region", { name: "Saved battery evidence", exact: true })).toContainText("history-reference-1");
    await expect(page.getByRole("combobox", { name: "Battery evidence window", exact: true })).toHaveValue("symptom");
    await inspect("baseline");
    await expect(page.getByRole("region", { name: "Accepted observed reference", exact: true })).toContainText("3 distinct recorded references");
    await expect(page.getByRole("table", { name: "Fixed global condition weights", exact: true })).toBeVisible();
    const comparison = await inspect("comparison");
    expect(comparison.comparison).toEqual(fixture.comparison);
    const historyPanel = page.getByRole("region", { name: "Saved history comparison", exact: true });
    await historyPanel.getByRole("combobox", { name: "History block", exact: true }).selectOption("9");
    await historyPanel.getByRole("button", { name: /Recording 1/ }).click();
    await expect(historyPanel.locator(".history-target-summary")).toContainText("+8.0 mV");
    const absent = historyPanel.getByRole("button", { name: /Recording 2/ }); await absent.focus(); await absent.press("Enter");
    await expect(historyPanel).toContainText("Matched comparison unavailable");
    await expect(historyPanel.locator(".history-absent-point")).toHaveCount(1);
    await page.getByRole("button", { name: "Owner view", exact: true }).click();
    await expect(absent).toHaveAttribute("aria-pressed", "true");
    await historyPanel.screenshot({ path: `${shots}/workspace-${viewport.name}-history.png`, style: shotStyle });
    const accessibility = await new AxeBuilder({ page }).include(".evidence-workspace").withTags(["wcag2a", "wcag2aa", "wcag21aa"]).analyze();
    expect(accessibility.violations.filter(v => ["serious", "critical"].includes(v.impact ?? ""))).toEqual([]);
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    const bounds = await workspace.boundingBox(), sourceBadge = await workspace.getByText("Synthetic · read-only", { exact: true }).boundingBox();
    expect(bounds).not.toBeNull(); expect(sourceBadge).not.toBeNull();
    expect(sourceBadge!.x + sourceBadge!.width).toBeLessThanOrEqual(bounds!.x + bounds!.width + 1);
    for (const control of await workspace.locator("button:visible, select:visible").all()) { const box = await control.boundingBox(); expect(box).not.toBeNull(); expect(box!.width).toBeGreaterThanOrEqual(44); expect(box!.height).toBeGreaterThanOrEqual(44); }
    await inspect("maintenance_entry");
    await expect(page.getByRole("region", { name: "Historical maintenance report", exact: true })).toContainText("Occurrence unknown");
    const current = await json<MaintenanceView>(page, fixture.maintenancePath);
    await json<MaintenanceView>(page, `${fixture.maintenancePath}/entries`, { operation: "retract", expected_head_id: current.ledger.head.head_id, target_entry_id: fixture.note.ledger.entries.at(-1)!.entry_id, actor: "Synthetic workspace owner", reason: "Withdraw this report without rewriting the saved investigation." });
    await page.getByRole("button", { name: "Refresh current context", exact: true }).click();
    await expect(page.getByText("This reported entry is retracted", { exact: true })).toBeVisible();
    await expect(page.getByText("Maintenance context needs review", { exact: true })).toBeVisible();
    await expect(pinned).toContainText(first.content.question);
    await workspace.screenshot({ path: `${shots}/workspace-${viewport.name}-context.png`, style: shotStyle });
    await page.getByRole("button", { name: "Return to pinned revision", exact: true }).click();
    await expect(page.getByRole("combobox", { name: "Revision to inspect", exact: true })).toHaveValue(first.revision_id!);
    await expect(page.getByText("Historical · read-only", { exact: true })).toBeVisible();
    // A new handoff must not remain sticky after choosing another investigation/evidence tuple.
    await page.getByRole("button", { name: "Explore this revision in Workspace", exact: true }).click();
    await expect(pinned).toContainText(first.content.question);
    const second = fixture.secondView.ledger.revisions[0];
    await page.getByRole("combobox", { name: "Workspace investigation", exact: true }).selectOption(second.investigation_id);
    await expect(pinned).toContainText(second.content.question);
    await page.getByRole("button", { name: `Inspect ${fixture.secondArtifact.label}`, exact: true }).click();
    await expect(pinned).toContainText(fixture.secondArtifact.vehicle_ref);
    await expect(pinned).not.toContainText(first.scope.configuration.vehicle_ref);
    await expect(drive).toBeVisible();
    const savedTuple = { investigationId: second.investigation_id, revisionId: second.revision_id!, evidenceId: "recording" };
    await expect.poll(() => page.evaluate(key => JSON.parse(sessionStorage.getItem(key)!), WORKSPACE_STORAGE)).toEqual(savedTuple);
    await page.getByRole("tab", { name: "Drive review", exact: true }).click(); await page.getByRole("tab", { name: "Workspace", exact: true }).click();
    await expect(pinned).toContainText(second.content.question); await expect(drive).toBeVisible();
    await page.reload(); await expect(pinned).toContainText(second.content.question); await expect(drive).toBeVisible();
    await page.getByRole("button", { name: "Glance view", exact: true }).click(); await page.getByRole("button", { name: "Exit glance view", exact: true }).click();
    await expect(pinned).toContainText(second.content.question); await expect(drive).toBeVisible();
    await page.getByRole("button", { name: "Return to pinned revision", exact: true }).click();
    await expect(page.getByRole("combobox", { name: "Revision to inspect", exact: true })).toHaveValue(second.revision_id!);
    expect(await (await api(page, `/api/v1/cases/${fixture.diagnostic.case_id}`)).text()).toBe(legacyBefore);
    expect((await json<InvestigationView>(page, `${base}/${first.investigation_id}/revisions/${first.revision_id}`)).ledger.revisions[0]).toEqual(first);
  });
}
