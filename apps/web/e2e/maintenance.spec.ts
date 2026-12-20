import { expect, test, type Page } from "@playwright/test";
import AxeBuilder from "@axe-core/playwright";
import { api, stopCurrent } from "./helpers";
import type { HistoryCatalogue, HistoryPartition } from "../src/generated/history-catalogue";
import type { AcceptedBaseline } from "../src/generated/history-baseline";
import type { HistoryComparison } from "../src/generated/history-comparison";
import type { HistoryIndex } from "../src/generated/history-index";
import type { MaintenanceCatalogue } from "../src/generated/maintenance-catalogue";
import type { MaintenanceView } from "../src/generated/maintenance-view";

const history = "/api/v1/drive-history";
const maintenance = "/api/v1/maintenance";
const shots = process.env.TOYOTASCAN_QA_PREVIEWS ?? "../../output/previews";
const title = "UI preserved maintenance comparison";

async function json<T>(page: Page, path: string, body?: unknown): Promise<T> {
  const response = await api(page, path, body === undefined ? {} : { method: "POST", body });
  expect(response.ok(), await response.text()).toBe(true);
  return await response.json() as T;
}

/** Both viewports exercise real mutations. The second continues the same declared chain. */
async function setup(page: Page) {
  const catalogue = await json<MaintenanceCatalogue>(page, `${maintenance}/catalogue`);
  const source = catalogue.recordings.find(c => c.source.session_id === "maintenance-before-1");
  expect(source, "Seed raw scripts/demo_maintenance_history.py recordings before running browser tests").toBeTruthy();
  const vehicle = source!.configuration.vehicle_ref;
  expect(vehicle).toBe("maintenance-demo-vehicle");
  const index = await json<HistoryIndex>(page, history);
  const saved = index.comparisons.find(c => c.title === title);
  if (saved) return { vehicle, comparison: await json<HistoryComparison>(page, `${history}/comparisons/${saved.comparison_id}`) };
  const raw = await json<HistoryCatalogue>(page, `${history}/catalogue`);
  const selection = (id: string) => {
    const c = raw.candidates.find(c => c.scope.session_id === id)!;
    expect(c, `Missing fixture ${id}`).toBeTruthy();
    return { scope: c.scope, expected_sha256: c.source.sha256 };
  };
  let group = raw.partitions.find(g => g.partition_id === source!.assigned_partition_id);
  if (!group) group = await json<HistoryPartition>(page, `${history}/partitions`, { anchor: selection("maintenance-before-1"), label: "UI original synthetic maintenance group", declared_by: "Browser operator", rationale: "Explicit unchanged synthetic configuration before the declared boundary." });
  const baseline = await json<AcceptedBaseline>(page, `${history}/baselines`, { partition_id: group.partition_id, references: [1, 2, 3].map(i => selection(`maintenance-before-${i}`)), title: "UI original maintenance reference", accepted_by: "Browser operator", rationale: "Three independent synthetic recordings, retained unchanged.", observed_reference_acknowledged: true });
  const comparison = await json<HistoryComparison>(page, `${history}/baselines/${baseline.baseline_id}/comparisons`, { partition_id: group.partition_id, targets: [selection("maintenance-after-1")], title, created_by: "Browser operator", unchanged_configuration_acknowledged: true });
  return { vehicle, comparison };
}

async function openMaintenance(page: Page, vehicle: string) {
  await page.getByRole("tab", { name: "Maintenance", exact: true }).click();
  await page.getByRole("combobox", { name: "Maintenance vehicle", exact: true }).selectOption(vehicle);
  await expect(page.getByRole("region", { name: "Vehicle timeline", exact: true })).toBeVisible();
}

async function saveEntry(page: Page, button: string, suffix = "/entries") {
  const response = page.waitForResponse(r => r.url().includes(maintenance) && r.url().endsWith(suffix) && r.request().method() === "POST");
  await page.getByRole("button", { name: button, exact: true }).click();
  const result = await response;
  expect(result.status(), await result.text()).toBe(201);
  return await result.json() as MaintenanceView;
}

async function fillTransition(page: Page, trigger: string, group: string, anchorName: string, boundary: string, label: string) {
  await page.getByRole("button", { name: "Review a configuration transition", exact: true }).click();
  await page.getByRole("combobox", { name: "Triggering change entry", exact: true }).selectOption(trigger);
  await page.getByRole("combobox", { name: "Original configuration group", exact: true }).selectOption(group);
  const anchor = page.getByRole("combobox", { name: "After recording anchor", exact: true });
  const value = await anchor.getByRole("option").filter({ hasText: anchorName }).getAttribute("value");
  await anchor.selectOption(value!);
  await page.getByRole("textbox", { name: "Declared transition instant (with timezone)", exact: true }).fill(boundary);
  await page.getByRole("textbox", { name: "New configuration group label", exact: true }).fill(label);
  await page.getByRole("textbox", { name: "Transition declared by", exact: true }).fill("Browser mechanic");
  await page.getByRole("textbox", { name: "Transition rationale", exact: true }).fill("Explicit synthetic configuration declaration; no physical repair or causal effect is claimed.");
  const response = page.waitForResponse(r => r.url().endsWith("/transitions/preview") && r.request().method() === "POST");
  await page.getByRole("button", { name: "Preview transition", exact: true }).click();
  const result = await response;
  expect(result.ok(), await result.text()).toBe(true);
  await expect(page.getByRole("region", { name: "Transition preview", exact: true })).toBeVisible();
}

for (const viewport of [{ name: "desktop", width: 1440, height: 1000 }, { name: "tablet", width: 820, height: 1180 }]) {
  test(`${viewport.name} maintains an immutable audit trail and explicitly accepts a fresh configuration transition`, async ({ page }) => {
    await page.setViewportSize({ width: viewport.width, height: viewport.height });
    await page.goto("/"); await stopCurrent(page);
    const { vehicle, comparison } = await setup(page);
    const path = `${maintenance}/vehicles/${encodeURIComponent(vehicle)}`;
    const originalResult = await (await api(page, `${history}/comparisons/${comparison.comparison_id}`)).text();
    const originalReference = await (await api(page, `${history}/baselines/${comparison.baseline.baseline_id}`)).text();
    await openMaintenance(page, vehicle);
    const description = `${viewport.name} synthetic inspection entered later`;
    await page.getByRole("combobox", { name: "Entry type", exact: true }).selectOption("inspection");
    await page.getByRole("textbox", { name: "Work or observation", exact: true }).fill(description);
    await page.getByRole("combobox", { name: "Occurrence precision", exact: true }).selectOption("date");
    await page.getByLabel("Occurrence date", { exact: true }).fill("2026-01-05");
    await page.getByRole("combobox", { name: "Odometer basis", exact: true }).selectOption("unknown");
    await expect(page.getByRole("spinbutton", { name: "Odometer value", exact: true })).toBeDisabled();
    await page.getByText("Additional quantities and reported expectation", { exact: true }).click();
    await page.getByRole("button", { name: "Add a quantity", exact: true }).click();
    await page.getByRole("textbox", { name: "Quantity 1 name", exact: true }).fill("Reported fluid amount");
    await page.getByRole("combobox", { name: "Quantity 1 basis", exact: true }).selectOption("estimated");
    await page.getByRole("spinbutton", { name: "Quantity 1 value", exact: true }).fill("2.5");
    await page.getByRole("textbox", { name: "Quantity 1 unit", exact: true }).fill("L");
    await page.getByText("Link recorded evidence (0 selected)", { exact: true }).click();
    await page.getByRole("checkbox", { name: /recording .*maintenance-before-1/ }).check();
    await page.getByRole("textbox", { name: "Recorded by", exact: true }).fill("Browser owner");
    let view = await saveEntry(page, "Save entry");
    const originalEntry = view.ledger.entries.at(-1)!;
    expect(originalEntry.observation?.occurred).toMatchObject({ precision: "date", date: "2026-01-05" });
    expect(originalEntry.observation?.odometer).toEqual({ basis: "unknown", value: null, unit: "km" });
    expect(originalEntry.observation?.quantities?.[0].quantity).toEqual({ basis: "estimated", value: 2.5, unit: "L" });
    expect(originalEntry.observation?.evidence?.[0].ref_id).toBe("maintenance-before-1");
    let card = page.getByRole("article", { name: description, exact: true });
    await expect(card).toContainText("time and timezone unknown");
    await expect(card).toContainText("Unknown km");
    await expect(card).toContainText("2.5 L · estimated");
    await expect(card).toContainText("exact linked content verified");
    await expect(card).toContainText(originalEntry.recorded_utc);
    await card.getByRole("button", { name: "Correct entry", exact: true }).click();
    const correction = `${viewport.name} clarified synthetic inspection`;
    await page.getByRole("textbox", { name: "Work or observation", exact: true }).fill(correction);
    await page.getByRole("textbox", { name: "Recorded by", exact: true }).fill("Browser mechanic");
    await page.getByRole("textbox", { name: "Correction reason", exact: true }).fill("Clarified the original report without changing its evidence.");
    view = await saveEntry(page, "Save correction");
    expect(view.ledger.entries.at(-1)?.target_entry_id).toBe(originalEntry.entry_id);
    expect(view.ledger.entries.find(e => e.entry_id === originalEntry.entry_id)).toEqual(originalEntry);
    expect(view.ledger.entries.at(-1)?.observation?.evidence).toEqual(originalEntry.observation?.evidence);
    card = page.getByRole("article", { name: correction, exact: true });
    await card.getByRole("button", { name: "Retract entry", exact: true }).click();
    await page.getByRole("textbox", { name: "Recorded by", exact: true }).fill("Browser owner");
    await page.getByRole("textbox", { name: "Retraction reason", exact: true }).fill("Duplicate synthetic note; retain the complete audit.");
    view = await saveEntry(page, "Append retraction");
    await expect(page.getByRole("article", { name: correction, exact: true })).toContainText("Retracted · retained in audit");
    await page.getByRole("button", { name: "Audit history", exact: true }).click();
    await expect(page.getByRole("article", { name: `Audit record ${originalEntry.sequence}`, exact: true })).toContainText(description);
    await expect(page.getByRole("article", { name: `Audit record ${view.ledger.entries.at(-1)!.sequence}`, exact: true })).toContainText("Duplicate synthetic note");
    await page.getByRole("button", { name: "Mechanic view", exact: true }).click();
    await expect(page.getByRole("article", { name: `Audit record ${originalEntry.sequence}`, exact: true })).toContainText(originalEntry.observation!.evidence![0].sha256);
    await page.getByRole("region", { name: "Vehicle timeline", exact: true }).screenshot({ path: `${shots}/maintenance-${viewport.name}-audit.png`, style: ".tabs-bar { position: static !important; } .toast { visibility: hidden !important; }" });

    await page.getByRole("button", { name: "New entry", exact: true }).click();
    const changeLabel = `${viewport.name} reported synthetic component change`;
    await page.getByRole("combobox", { name: "Entry type", exact: true }).selectOption("replacement");
    await page.getByRole("textbox", { name: "Work or observation", exact: true }).fill(changeLabel);
    await page.getByRole("textbox", { name: "Components (comma separated)", exact: true }).fill("synthetic battery component");
    await page.getByRole("combobox", { name: "Configuration effect", exact: true }).selectOption("reported_change");
    await page.getByRole("textbox", { name: "Recorded by", exact: true }).fill("Browser mechanic");
    view = await saveEntry(page, "Save entry");
    const trigger = view.ledger.entries.at(-1)!;
    expect(trigger.observation?.occurred.precision).toBe("unknown");
    const transitions = view.ledger.entries.flatMap(e => e.transition ? [e.transition] : []);
    const group = transitions.at(-1)?.new_partition.partition_id ?? comparison.baseline.partition.partition_id;
    const anchor = `maintenance-after-${2 + transitions.length}`;
    const boundary = transitions.length === 0 ? "2026-02-01T00:00:00Z" : new Date(Date.UTC(2026, 1, 10 + transitions.length, 12)).toISOString();
    const groupLabel = `${viewport.name} following synthetic group`;
    await fillTransition(page, trigger.entry_id!, group!, anchor, boundary, groupLabel);
    let preview = page.getByRole("region", { name: "Transition preview", exact: true });
    await expect(preview.getByRole("button", { name: "Accept transition and preserve history", exact: true })).toBeDisabled();
    await expect(preview).toContainText(anchor);

    // Real concurrent append makes the displayed preview stale; acceptance must fail visibly.
    view = await json<MaintenanceView>(page, `${path}/entries`, { expected_head_id: view.ledger.head.head_id, operation: "create", actor: "Concurrent browser operator", observation: { kind: "observation", occurred: { precision: "unknown" }, description: `${viewport.name} concurrent synthetic note`, source: "owner" } });
    await preview.getByRole("checkbox", { name: /I acknowledge that historical results/ }).check();
    const rejected = page.waitForResponse(r => r.url().endsWith("/transitions") && r.request().method() === "POST");
    await preview.getByRole("button", { name: "Accept transition and preserve history", exact: true }).click();
    expect((await rejected).status()).toBe(409);
    await expect(page.getByText("History changed — refresh required", { exact: true })).toBeVisible();
    await expect(preview).toHaveCount(0);
    expect((await json<MaintenanceView>(page, path)).ledger.transition_ids).toHaveLength(transitions.length);
    await page.getByRole("button", { name: "Refresh maintenance", exact: true }).click();
    await expect(page.getByRole("article", { name: `${viewport.name} concurrent synthetic note`, exact: true })).toBeVisible();
    await fillTransition(page, trigger.entry_id!, group!, anchor, boundary, groupLabel);
    preview = page.getByRole("region", { name: "Transition preview", exact: true });
    await preview.getByRole("checkbox", { name: /I acknowledge that historical results/ }).check();
    const a11y = await new AxeBuilder({ page }).include(".maintenance-workspace").withTags(["wcag2a", "wcag2aa", "wcag21aa"]).analyze();
    expect(a11y.violations.filter(v => ["serious", "critical"].includes(v.impact ?? ""))).toEqual([]);
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    const accept = preview.getByRole("button", { name: "Accept transition and preserve history", exact: true });
    const bounds = (await accept.boundingBox())!;
    expect(bounds.width).toBeGreaterThanOrEqual(44); expect(bounds.height).toBeGreaterThanOrEqual(44);
    await page.getByRole("region", { name: "Review a new configuration group", exact: true }).screenshot({ path: `${shots}/maintenance-${viewport.name}-transition.png`, style: ".tabs-bar { position: static !important; } .toast { visibility: hidden !important; }" });
    await accept.focus();
    const accepted = page.waitForResponse(r => r.url().endsWith("/transitions") && r.request().method() === "POST");
    await accept.press("Enter");
    const response = await accepted;
    expect(response.status(), await response.text()).toBe(201);
    view = await response.json() as MaintenanceView;
    expect(view.ledger.transition_ids).toHaveLength(transitions.length + 1);
    expect(view.ledger.entries.at(-1)?.preserve_historical_results_acknowledged).toBe(true);
    expect(view.ledger.entries.find(e => e.entry_id === originalEntry.entry_id)).toEqual(originalEntry);
    expect(await (await api(page, `${history}/comparisons/${comparison.comparison_id}`)).text()).toBe(originalResult);
    expect(await (await api(page, `${history}/baselines/${comparison.baseline.baseline_id}`)).text()).toBe(originalReference);

    await page.reload();
    await page.getByRole("button", { name: "Audit history", exact: true }).click();
    await expect(page.getByRole("article", { name: `Audit record ${view.ledger.entries.at(-1)!.sequence}`, exact: true })).toContainText(groupLabel);
    await page.getByRole("tab", { name: "Drive history", exact: true }).click();
    await page.getByRole("combobox", { name: "Saved comparison", exact: true }).selectOption(comparison.comparison_id!);
    const context = page.getByRole("region", { name: "Current maintenance context", exact: true });
    await expect(context).toContainText("Review current context");
    await expect(context).toContainText("Saved numerical evidence remains unchanged");
    await expect(page.getByRole("region", { name: title, exact: true })).toBeVisible();
    await context.screenshot({ path: `${shots}/maintenance-${viewport.name}-saved-context.png`, style: ".tabs-bar { position: static !important; } .toast { visibility: hidden !important; }" });
    await context.getByRole("button", { name: "Review maintenance", exact: true }).click();
    await expect(page.getByRole("combobox", { name: "Maintenance vehicle", exact: true })).toHaveValue(vehicle);
  });
}
