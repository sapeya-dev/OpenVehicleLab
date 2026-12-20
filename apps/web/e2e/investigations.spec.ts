import { expect, test, type Page } from "@playwright/test";
import AxeBuilder from "@axe-core/playwright";
import { api, stopCurrent } from "./helpers";
import type { InvestigationCatalogue } from "../src/generated/investigation-catalogue";
import type { InvestigationView } from "../src/generated/investigation-view";
import type { MaintenanceView } from "../src/generated/maintenance-view";

const base = "/api/v1/investigations";
const shots = process.env.TOYOTASCAN_QA_PREVIEWS ?? "../../output/previews";
const shotStyle = ".tabs-bar { position: static !important; } .toast { visibility: hidden !important; }";
async function json<T>(page: Page, path: string, body?: unknown): Promise<T> {
  const response = await api(page, path, body === undefined ? {} : { method: "POST", body });
  expect(response.ok(), await response.text()).toBe(true);
  return await response.json() as T;
}
async function save(page: Page, name: string, path: string) {
  const pending = page.waitForResponse(r => new URL(r.url()).pathname === path && r.request().method() === "POST");
  await page.getByRole("button", { name, exact: true }).click();
  const response = await pending;
  expect(response.status(), await response.text()).toBe(201);
  const view = await response.json() as InvestigationView;
  await expect(page.getByRole("region", { name: "Saved revision", exact: true })).toBeVisible();
  return view;
}
async function attribution(page: Page, reason: string) {
  await page.getByRole("textbox", { name: "Recorded by", exact: true }).fill("Synthetic browser operator");
  await page.getByRole("textbox", { name: "Reason for this revision", exact: true }).fill(reason);
}

for (const viewport of [{ name: "desktop", width: 1440, height: 1000, origin: "Synthetic investigation origin" }, { name: "tablet", width: 820, height: 1180, origin: "Synthetic tablet investigation origin" }]) {
  test(`${viewport.name} preserves investigation revisions, evidence stances, inert plans and changed maintenance context`, async ({ page }) => {
    await page.setViewportSize({ width: viewport.width, height: viewport.height });
    await page.goto("/"); await stopCurrent(page);
    const catalogue = await json<InvestigationCatalogue>(page, `${base}/catalogue`);
    const origin = catalogue.origins.find(o => o.legacy_case.title === viewport.origin && o.artifact.vehicle_ref === "investigation-demo-vehicle");
    expect(origin, "Seed scripts/demo_investigation_case.py raw and legacy origins before this browser workflow").toBeTruthy();
    const battery = catalogue.evidence.find(e => e.kind === "battery_case" && e.ref_id.startsWith(origin!.artifact.ref_id));
    const later = catalogue.evidence.find(e => e.kind === "recording" && e.ref_id === "investigation-after");
    expect(battery).toBeTruthy(); expect(later).toBeTruthy();
    const legacyBefore = await (await api(page, `/api/v1/cases/${origin!.artifact.ref_id}`)).text();
    await page.getByRole("tab", { name: "Drive review", exact: true }).click();
    await page.getByRole("region", { name: "Saved diagnostic cases", exact: true }).getByRole("button", { name: viewport.origin, exact: true }).click();
    await page.getByRole("button", { name: "Start investigation from this case", exact: true }).click();
    await expect(page.getByRole("tab", { name: "Investigations", exact: true })).toHaveAttribute("aria-selected", "true");
    await expect(page.getByRole("combobox", { name: "Origin saved case", exact: true })).toHaveValue(origin!.artifact.ref_id);
    await expect(page.getByRole("combobox", { name: "Declared configuration group", exact: true })).toHaveValue("");
    const title = `${viewport.name} synthetic competing explanations`;
    await page.getByRole("textbox", { name: "Investigation title", exact: true }).fill(title);
    await page.getByRole("textbox", { name: "Question or symptom", exact: true }).fill("Can recorded operating conditions explain the observed synthetic residual?");
    const picker = page.locator(".investigation-evidence-picker");
    await picker.locator(".investigation-evidence-choice").filter({ hasText: battery!.ref_id }).getByRole("checkbox").check();
    await picker.locator(".investigation-evidence-choice").filter({ hasText: later!.ref_id }).getByRole("checkbox").check();
    const h1 = "Variation follows recorded operating conditions.";
    const h2 = "A relative block difference persists across comparable conditions.";
    await page.getByRole("textbox", { name: "Hypothesis 1 statement", exact: true }).fill(h1);
    await page.getByRole("button", { name: "Add hypothesis", exact: true }).click();
    await page.getByRole("textbox", { name: "Hypothesis 2 statement", exact: true }).fill(h2);
    await page.getByRole("combobox", { name: "Add evidence to hypothesis 1", exact: true }).selectOption({ label: origin!.artifact.label });
    await page.getByRole("textbox", { name: "Hypothesis 1 evidence 1 interpretation", exact: true }).fill("The origin records the question but does not distinguish the explanations alone.");
    await page.getByRole("combobox", { name: "Add evidence to hypothesis 1", exact: true }).selectOption({ label: later!.label });
    await page.getByRole("combobox", { name: "Hypothesis 1 evidence 2 stance", exact: true }).selectOption("supporting");
    await page.getByRole("textbox", { name: "Hypothesis 1 evidence 2 interpretation", exact: true }).fill("This independent synthetic drive provides recorded operating context consistent with this explanation.");
    await page.getByRole("combobox", { name: "Add evidence to hypothesis 2", exact: true }).selectOption({ label: battery!.label });
    await page.getByRole("combobox", { name: "Hypothesis 2 evidence 1 stance", exact: true }).selectOption("contradicting");
    await page.getByRole("textbox", { name: "Hypothesis 2 evidence 1 interpretation", exact: true }).fill("The selected analysis has insufficient shared support to establish persistence; this challenges the proposed interpretation.");
    const planNames = ["Review recorded conditions", "Seek additional recorded support", "Deferred physical inspection"];
    for (const [i, name] of planNames.entries()) {
      const n = i + 1;
      await page.getByRole("button", { name: "Add test plan", exact: true }).click();
      await page.getByRole("textbox", { name: `Test ${n} title`, exact: true }).fill(name);
      await page.getByRole("textbox", { name: `Test ${n} plan`, exact: true }).fill(`Record-only proposal ${n}: inspect saved synthetic evidence. Text such as 'echo diagnostic' is inert.`);
      await page.getByRole("textbox", { name: `Test ${n} expected observations`, exact: true }).fill("Report the available support and uncertainty; make no health or repair-success claim.");
      await page.getByRole("group", { name: `Test ${n} hypotheses`, exact: true }).getByRole("checkbox", { name: h1, exact: true }).check();
      await expect(page.getByRole("combobox", { name: `Test ${n} report`, exact: true })).toHaveCount(0);
    }
    await page.getByRole("button", { name: "Add unresolved question", exact: true }).click();
    await page.getByRole("textbox", { name: "Unresolved question 1", exact: true }).fill("No real vehicle, physical inspection or causal effect has been assessed.");
    await attribution(page, "Begin an explicit synthetic investigation with competing explanations and planned records.");
    const first = await save(page, "Create investigation", base);
    const firstRevision = first.ledger.revisions[0];
    const investigation = first.ledger.head.investigation_id;
    const revisionPath = `${base}/${investigation}/revisions`;
    expect(firstRevision.origin.sha256).toBe(origin!.artifact.sha256);
    expect(firstRevision.scope.partition ?? null).toBeNull();
    expect(firstRevision.content.evidence).toHaveLength(3);
    expect(firstRevision.content.hypotheses?.flatMap(h => h.evidence?.map(e => e.stance))).toEqual(["neutral", "supporting", "contradicting"]);
    expect(firstRevision.content.tests?.every(t => /^ip-[a-f0-9]{64}$/.test(t.plan.plan_id!) && t.plan.execution_allowed === false && t.result == null)).toBe(true);
    const historicalBefore = await json<InvestigationView>(page, `${revisionPath}/${firstRevision.revision_id}`);
    await page.getByRole("button", { name: "Edit as a new revision", exact: true }).click();
    await expect(page.getByRole("textbox", { name: "Hypothesis 1 statement", exact: true })).toHaveAttribute("readonly", "");
    await expect(page.getByRole("textbox", { name: "Test 1 plan", exact: true })).toHaveAttribute("readonly", "");
    const reports = ["reported_observation", "inconclusive", "not_performed"];
    for (const [i, report] of reports.entries()) {
      const n = i + 1;
      await page.getByRole("combobox", { name: `Test ${n} report`, exact: true }).selectOption(report);
      await page.getByRole("textbox", { name: `Test ${n} result summary`, exact: true }).fill(n === 1 ? "Reviewed the existing synthetic case; no new physical measurement was made." : n === 2 ? "Additional comparable support remains insufficient." : "This proposed inspection was not performed.");
      await page.getByRole("textbox", { name: `Test ${n} result reported by`, exact: true }).fill("Synthetic browser mechanic");
    }
    await page.getByRole("group", { name: "Test 1 result evidence", exact: true }).getByRole("checkbox", { name: origin!.artifact.label, exact: true }).check();
    await page.getByRole("combobox", { name: "Test 1 occurrence precision", exact: true }).selectOption("date");
    await page.getByLabel("Test 1 occurrence date", { exact: true }).fill("2026-03-01");
    await page.getByRole("combobox", { name: "Outcome disposition", exact: true }).selectOption("inconclusive");
    await page.getByRole("combobox", { name: "Investigation status", exact: true }).selectOption("closed");
    await page.getByRole("textbox", { name: "Outcome summary", exact: true }).fill("Inconclusive: recorded synthetic evidence does not establish diagnosis or repair success.");
    await attribution(page, "Record reviewed evidence, unresolved support and an explicitly unperformed inspection.");
    const second = await save(page, "Save new revision", revisionPath);
    expect(second.ledger.revisions[0]).toEqual(firstRevision);
    expect(second.ledger.revisions[1].content.tests?.map(t => t.result?.result)).toEqual(reports);
    expect(second.ledger.revisions[1].content.tests?.[0]?.result?.occurred).toEqual({ precision: "date", date: "2026-03-01", instant_utc: null });
    expect(second.ledger.revisions[1].content.tests?.[1]?.result?.occurred.precision).toBe("unknown");
    expect(second.ledger.revisions[1].content.status).toBe("closed");
    await page.getByRole("button", { name: "Mechanic view", exact: true }).click();
    await expect(page.getByRole("region", { name: "Evidence and provenance", exact: true })).toContainText(battery!.sha256);
    const sourceSection = page.getByRole("region", { name: "Competing hypotheses", exact: true });
    await expect(sourceSection).toContainText("Supporting"); await expect(sourceSection).toContainText("Contradicting"); await expect(sourceSection).toContainText("Neutral");
    await sourceSection.screenshot({ path: `${shots}/investigations-${viewport.name}-reasoning.png`, style: shotStyle });
    const maintenancePath = `/api/v1/maintenance/vehicles/${encodeURIComponent(configurationVehicle(first))}`;
    const maintenance = await json<MaintenanceView>(page, maintenancePath);
    await json<MaintenanceView>(page, `${maintenancePath}/entries`, { operation: "create", expected_head_id: maintenance.ledger.head.head_id, actor: "Synthetic browser owner", observation: { kind: "observation", description: `${viewport.name} later context report; no observed configuration change`, source: "owner", occurred: { precision: "date", date: "2026-01-01" }, configuration_effect: "not_assessed", components: [], evidence: [], quantities: [], odometer: null } });
    await page.getByRole("button", { name: "Reload selected revision", exact: true }).click();
    await expect(page.getByRole("region", { name: "Current maintenance context", exact: true })).toContainText("Context needs review");
    await expect(page.getByRole("region", { name: "Reported outcome and open questions", exact: true })).toContainText("Inconclusive: recorded synthetic evidence");
    await page.getByRole("combobox", { name: "Revision to inspect", exact: true }).selectOption(firstRevision.revision_id!);
    await expect(page.getByText("Historical · read-only", { exact: true })).toBeVisible();
    await expect(page.getByRole("button", { name: "Edit as a new revision", exact: true })).toHaveCount(0);
    const historicalAfter = await json<InvestigationView>(page, `${revisionPath}/${firstRevision.revision_id}`);
    expect(historicalAfter.ledger.revisions[0]).toEqual(historicalBefore.ledger.revisions[0]);
    expect(historicalAfter.context.maintenance_status).toBe("extended");
    expect(await (await api(page, `/api/v1/cases/${origin!.artifact.ref_id}`)).text()).toBe(legacyBefore);
    const revisionSelect = page.getByRole("combobox", { name: "Revision to inspect", exact: true });
    await revisionSelect.focus(); await revisionSelect.press("Home");
    await expect(revisionSelect).toHaveValue(second.selected_revision_id);
    await expect(page.getByRole("button", { name: "Edit as a new revision", exact: true })).toBeVisible();
    await page.reload();
    await expect(page.getByRole("region", { name: title, exact: true })).toBeVisible();
    await expect(page.getByRole("region", { name: "Planned tests and reported results", exact: true })).toContainText("Not performed");
    const workspace = page.locator(".investigation-workspace");
    const accessibility = await new AxeBuilder({ page }).include(".investigation-workspace").withTags(["wcag2a", "wcag2aa", "wcag21aa"]).analyze();
    expect(accessibility.violations.filter(v => ["serious", "critical"].includes(v.impact ?? ""))).toEqual([]);
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    for (const button of await workspace.locator("button:visible, select:visible").all()) {
      const box = await button.boundingBox(); expect(box).not.toBeNull();
      expect(box!.width).toBeGreaterThanOrEqual(44); expect(box!.height).toBeGreaterThanOrEqual(44);
    }
    await workspace.screenshot({ path: `${shots}/investigations-${viewport.name}-saved.png`, style: shotStyle });
  });
}

function configurationVehicle(view: InvestigationView) { return view.ledger.revisions[0].scope.configuration.vehicle_ref; }
