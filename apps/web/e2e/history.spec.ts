import { expect, test, type Page } from "@playwright/test";
import AxeBuilder from "@axe-core/playwright";
import { api, stopCurrent } from "./helpers";
import type { AcceptedBaseline } from "../src/generated/history-baseline";
import type { HistoryCatalogue, HistoryPartition } from "../src/generated/history-catalogue";
import type { HistoryComparison } from "../src/generated/history-comparison";
import type { HistoryIndex } from "../src/generated/history-index";

const prefix = "/api/v1/drive-history";
const shots = process.env.TOYOTASCAN_QA_PREVIEWS ?? "../../output/previews";
const references = ["history-reference-1", "history-reference-2", "history-reference-3"];
const targets = ["history-low-load-mix", "history-high-load-mix", "history-observed-shift", "history-missing-cell"];
const title = "UI synthetic driving comparison";

async function catalogue(page: Page) {
  const response = await api(page, `${prefix}/catalogue`);
  expect(response.ok(), await response.text()).toBe(true);
  const result = await response.json() as HistoryCatalogue;
  for (const id of [...references, ...targets, "history-other-vehicle"]) {
    expect(result.candidates.some(c => c.source.session_id === id), `Seed the browser sessions with raw scripts/demo_drive_history.py fixtures; missing ${id}`).toBe(true);
  }
  return result;
}

/** The tablet can run alone. Setup uses real APIs and the same recorded bytes. */
async function ensureComparison(page: Page) {
  const list = await (await api(page, prefix)).json() as HistoryIndex;
  const saved = list.comparisons.find(c => c.title === title);
  if (saved) return await (await api(page, `${prefix}/comparisons/${saved.comparison_id}`)).json() as HistoryComparison;
  const sources = await catalogue(page);
  const select = (id: string) => {
    const c = sources.candidates.find(candidate => candidate.source.session_id === id)!;
    return { scope: c.scope, expected_sha256: c.source.sha256 };
  };
  const assigned = sources.candidates.find(c => c.source.session_id === references[0])!.assigned_partition_id;
  let group = sources.partitions.find(g => g.partition_id === assigned);
  if (!group) {
    const response = await api(page, `${prefix}/partitions`, { method: "POST", body: { anchor: select(references[0]), label: "UI unchanged synthetic pack", declared_by: "Browser operator", rationale: "Synthetic fixture with one declared unchanged configuration." } });
    expect(response.status(), await response.text()).toBe(201);
    group = await response.json() as HistoryPartition;
  }
  const accepted = await api(page, `${prefix}/baselines`, { method: "POST", body: { partition_id: group.partition_id, references: references.map(select), title: "UI observed reference", accepted_by: "Browser operator", rationale: "Three recorded synthetic references for the browser control.", observed_reference_acknowledged: true } });
  expect(accepted.status(), await accepted.text()).toBe(201);
  const baseline = await accepted.json() as AcceptedBaseline;
  const compared = await api(page, `${prefix}/baselines/${baseline.baseline_id}/comparisons`, { method: "POST", body: { partition_id: group.partition_id, targets: targets.map(select), title, created_by: "Browser operator", unchanged_configuration_acknowledged: true } });
  expect(compared.status(), await compared.text()).toBe(201);
  return await compared.json() as HistoryComparison;
}

test("desktop accepts distinct recorded references and saves fixed-weight history with truthful missing support", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.goto("/"); await stopCurrent(page);
  const sources = await catalogue(page);
  await page.getByRole("tab", { name: "Drive history", exact: true }).click();
  const first = sources.candidates.find(c => c.source.session_id === references[0])!;
  let group = sources.partitions.find(g => g.partition_id === first.assigned_partition_id);
  if (group) {
    await page.getByRole("combobox", { name: "Configuration group", exact: true }).selectOption(group.partition_id!);
  } else {
    const anchor = page.getByRole("combobox", { name: "Configuration anchor", exact: true });
    const value = await anchor.getByRole("option").filter({ hasText: references[0] }).getAttribute("value");
    await anchor.selectOption(value!);
    await page.getByLabel("Group label", { exact: true }).fill("UI unchanged synthetic pack");
    await page.getByLabel("Declaring operator", { exact: true }).fill("Browser operator");
    await page.getByLabel("Configuration rationale", { exact: true }).fill("Synthetic fixture with one declared unchanged configuration.");
    const response = page.waitForResponse(r => r.url().endsWith(`${prefix}/partitions`) && r.request().method() === "POST");
    await page.getByRole("button", { name: "Create configuration group", exact: true }).click();
    expect((await response).status()).toBe(201);
    group = await (await response).json() as HistoryPartition;
    // Creating a declaration alone must not assign the source.
    expect((await catalogue(page)).candidates.find(c => c.source.session_id === references[0])!.assigned_partition_id).toBeNull();
  }
  for (const id of references) await page.getByRole("checkbox", { name: `Select reference ${id} epoch 1`, exact: true }).check();
  await expect(page.getByRole("checkbox", { name: "Select reference history-other-vehicle epoch 1", exact: true })).toBeDisabled();
  await page.getByLabel("Reference title", { exact: true }).fill("UI observed reference");
  await page.getByLabel("Accepting operator", { exact: true }).fill("Browser operator");
  await page.getByLabel("Reference rationale", { exact: true }).fill("Three recorded synthetic references for the browser control.");
  const accept = page.getByRole("button", { name: "Accept and save reference", exact: true });
  await expect(accept).toBeDisabled();
  await page.getByRole("checkbox", { name: /I accept these recordings/ }).check();
  const acceptedResponse = page.waitForResponse(r => r.url().endsWith(`${prefix}/baselines`) && r.request().method() === "POST");
  await accept.click();
  const accepted = await acceptedResponse;
  expect(accepted.status(), await accepted.text()).toBe(201);
  const baseline = await accepted.json() as AcceptedBaseline;
  expect(baseline.references).toHaveLength(3);
  expect(new Set(baseline.references.map(w => w.acquisition_fingerprint)).size).toBe(3);
  expect(baseline.cells.map(c => c.weight)).toEqual([.5, .5]);
  const baselineBefore = await (await api(page, `${prefix}/baselines/${baseline.baseline_id}`)).text();

  await expect(page.getByRole("checkbox", { name: "Select target history-reference-1 epoch 1", exact: true })).toBeDisabled();
  for (const id of targets) await page.getByRole("checkbox", { name: `Select target ${id} epoch 1`, exact: true }).check();
  await page.getByLabel("Comparison title", { exact: true }).fill(title);
  await page.getByLabel("Comparison operator", { exact: true }).fill("Browser operator");
  await page.getByRole("checkbox", { name: /I declare that these later recordings/ }).check();
  const savedResponse = page.waitForResponse(r => r.url().endsWith(`/baselines/${baseline.baseline_id}/comparisons`) && r.request().method() === "POST");
  await page.getByRole("button", { name: "Compare and save drives", exact: true }).click();
  const saved = await savedResponse;
  expect(saved.status(), await saved.text()).toBe(201);
  const comparison = await saved.json() as HistoryComparison;
  const block9 = comparison.targets.map(t => t.blocks.find(b => b.block === 9)!);
  expect(block9[0].matched_delta_mv).toBeCloseTo(0); expect(block9[1].matched_delta_mv).toBeCloseTo(0);
  expect(block9[0].unmatched_delta_mv).toBeCloseTo(-8); expect(block9[1].unmatched_delta_mv).toBeCloseTo(8);
  expect(block9[2].matched_delta_mv).toBeCloseTo(8); expect(block9[3].matched_delta_mv).toBeNull();
  expect(comparison.baseline).toEqual(baseline);
  for (const target of comparison.targets) expect(target.window.report.source.sha256).toBe(sources.candidates.find(c => c.source.session_id === target.window.report.source.session_id)!.source.sha256);
  const panel = page.getByRole("region", { name: title, exact: true });
  const block = panel.getByRole("combobox", { name: "History block", exact: true });
  await block.selectOption("9"); await block.focus(); await block.press("ArrowDown"); await expect(block).toHaveValue("10"); await block.press("ArrowUp"); await expect(block).toHaveValue("9");
  await expect(panel.locator(".history-matched-point")).toHaveCount(3);
  await expect(panel.locator(".history-absent-point")).toHaveCount(1);
  await panel.getByRole("button", { name: /Recording 4/ }).click();
  await expect(panel).toContainText("Matched comparison unavailable");
  await expect(panel.locator(".history-target-summary")).toContainText("Not available");
  const third = panel.getByRole("button", { name: /Recording 3/ }); await third.focus(); await third.press("Enter");
  await expect(third).toHaveAttribute("aria-pressed", "true");
  await expect(panel.locator(".history-target-summary")).toContainText("+8.0 mV");
  const accessibility = await new AxeBuilder({ page }).include(".history-workspace").withTags(["wcag2a", "wcag2aa", "wcag21aa"]).analyze();
  expect(accessibility.violations.filter(v => ["serious", "critical"].includes(v.impact ?? ""))).toEqual([]);
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  await panel.screenshot({ path: `${shots}/history-desktop.png`, style: ".tabs-bar { position: static !important; } .toast { visibility: hidden !important; }" });
  await page.reload();
  await page.getByRole("combobox", { name: "Saved comparison", exact: true }).selectOption(comparison.comparison_id!);
  await expect(panel).toBeVisible();
  await panel.getByText("Comparison provenance and limitations", { exact: true }).click();
  await expect(panel).toContainText(comparison.comparison_id!);
  await expect(panel).toContainText(comparison.targets[0].window.report.source.sha256);
  expect(await (await api(page, `${prefix}/baselines/${baseline.baseline_id}`)).text()).toBe(baselineBefore);
  expect(await (await api(page, `${prefix}/comparisons/${comparison.comparison_id}`)).json()).toEqual(comparison);
});

test("tablet reopens observed history with accessible controls and an explicit unsupported target", async ({ page }) => {
  await page.setViewportSize({ width: 820, height: 1180 });
  await page.goto("/"); await stopCurrent(page);
  const comparison = await ensureComparison(page);
  const historyTab = page.getByRole("tab", { name: "Drive history", exact: true });
  await historyTab.click(); await historyTab.focus(); await historyTab.press("ArrowLeft");
  await expect(page.getByRole("tab", { name: "Drive review", exact: true })).toHaveAttribute("aria-selected", "true");
  await page.getByRole("tab", { name: "Drive review", exact: true }).press("ArrowRight");
  await expect(historyTab).toHaveAttribute("aria-selected", "true");
  await page.getByRole("combobox", { name: "Saved comparison", exact: true }).selectOption(comparison.comparison_id!);
  const panel = page.getByRole("region", { name: title, exact: true });
  const block = panel.getByRole("combobox", { name: "History block", exact: true });
  await expect(panel.locator(".history-profile-bars button")).toHaveCount(17);
  for (const button of await panel.locator(".history-profile-bars button").all()) {
    const bounds = (await button.boundingBox())!;
    expect(bounds.width).toBeGreaterThanOrEqual(44);
    expect(bounds.height).toBeGreaterThanOrEqual(44);
  }
  await block.focus(); await block.press("End"); await expect(block).toHaveValue("17");
  const lastBlock = panel.getByRole("button", { name: /^Inspect block 17:/ });
  await expect(lastBlock).toHaveAttribute("aria-pressed", "true");
  await lastBlock.focus(); await lastBlock.press("Enter"); await expect(lastBlock).toBeInViewport();
  await block.selectOption("9");
  await panel.getByRole("button", { name: /Recording 4/ }).click();
  await expect(panel).toContainText("Matched comparison unavailable");
  await expect(panel).toContainText("not a confidence interval or a healthy range");
  await panel.getByText("Exact block values and selected-recording support", { exact: true }).click();
  await expect(panel.getByRole("table")).toContainText("Not available");
  await expect(panel).toContainText("10.0 s of the full selected window");
  const accessibility = await new AxeBuilder({ page }).include(".history-workspace").withTags(["wcag2a", "wcag2aa", "wcag21aa"]).analyze();
  expect(accessibility.violations.filter(v => ["serious", "critical"].includes(v.impact ?? ""))).toEqual([]);
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  await panel.screenshot({ path: `${shots}/history-tablet.png`, style: ".tabs-bar { position: static !important; } .toast { visibility: hidden !important; }" });
  const reference = page.getByRole("region", { name: `Observed reference: ${comparison.baseline.title}`, exact: true });
  await reference.getByText("Fixed conditions, reference support and variability", { exact: true }).click();
  await expect(reference.getByRole("table").filter({ hasText: "Frozen condition cells" })).toContainText("50.0%");
  await expect(reference).toContainText("full requested scope as denominator");
});
