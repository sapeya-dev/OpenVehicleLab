// Timed G3 walkthrough on scenarios the other checks never use. It measures how
// long the answer takes to be on screen and checks the interpretation the
// interface offers (simulation vs live, stale vs healthy, SOC vs health).
// It cannot measure human understanding; the owner walkthrough does that.
import { expect, test, type Page } from "@playwright/test";
import { api, startViaUi, stopCurrent, waitFinished } from "./helpers";

const results: { task: string; scenario: string; target_s: number; measured_s: number }[] = [];
async function timed(task: string, scenario: string, target_s: number, fn: () => Promise<void>) {
  const t0 = Date.now();
  await fn();
  const s = (Date.now() - t0) / 1000;
  results.push({ task, scenario, target_s, measured_s: Math.round(s * 10) / 10 });
  expect(s, `${task} took ${s}s (target ${target_s}s)`).toBeLessThanOrEqual(target_s);
}
async function waitVirtual(page: Page, seconds: number) {
  await expect.poll(async () => (await (await api(page, "/api/v1/status")).json()).session?.virtual_time_s ?? 0, { timeout: 60_000 })
    .toBeGreaterThan(seconds);
}

test.describe.configure({ mode: "serial" });
test.beforeEach(async ({ page }) => { await page.goto("/"); await stopCurrent(page); });
test.afterAll(() => { console.log("WALKTHROUGH " + JSON.stringify(results)); });

test("W1 source mode and attention: vehicle switched off (ignition_off)", async ({ page }) => {
  await startViaUi(page, "ignition_off", 10, 60);
  await waitVirtual(page, 30);
  await timed("identify source mode and attention item", "ignition_off", 10, async () => {
    await page.getByRole("tab", { name: "Overview" }).click();
    await expect(page.getByRole("status", { name: "Session status" }).getByText("SIMULATION", { exact: true })).toBeVisible();
    await expect(page.getByRole("list", { name: "Attention items" }).getByText("Vehicle not answering")).toBeVisible();
  });
  // Stale must never read as healthy/current.
  const coolant = page.getByRole("button", { name: /^Coolant: / }).first();
  await expect(coolant).toHaveAccessibleName(/Stale — no recent value|No data/);
  await expect(page.getByText("LIVE VEHICLE")).toHaveCount(0);
  await stopCurrent(page);
});

test("W1b attention: unknown ECU calibration (unknown_calibration)", async ({ page }) => {
  await startViaUi(page, "unknown_calibration", 10, 30);
  await timed("identify identity mismatch", "unknown_calibration", 10, async () => {
    await page.getByRole("tab", { name: "Overview" }).click();
    const item = page.getByRole("list", { name: "Attention items" }).getByRole("listitem").filter({ hasText: "ECU identity does not match" });
    await expect(item).toContainText("SIMCAL-HV-9999");
    await expect(item).toContainText("generic mode");
  });
  await stopCurrent(page);
});

test("W2 locate a battery block problem: wrong topology (wrong_topology_14)", async ({ page }) => {
  await startViaUi(page, "wrong_topology_14", 10, 30);
  await waitVirtual(page, 3);
  await timed("locate battery block problem", "wrong_topology_14", 15, async () => {
    await page.getByRole("tab", { name: "Overview" }).click();
    await page.getByRole("list", { name: "Attention items" }).getByRole("listitem").filter({ hasText: "Battery sweep incomplete" })
      .getByRole("button", { name: "View battery" }).click();
    await expect(page.getByText("Topology mismatch — not shown as a pack")).toBeVisible();
    await expect(page.getByText(/ECU reported 14 blocks but this profile expects 17/)).toBeVisible();
  });
  await expect(page.getByText(/^Spread /)).toHaveCount(0); // no ranking from a wrong topology
  await stopCurrent(page);
});

test("W3 explain an amber state: sensor step (sensor_discontinuity)", async ({ page }) => {
  await startViaUi(page, "sensor_discontinuity", 10, 40);
  await waitVirtual(page, 22);
  await timed("explain amber state, context and basis", "sensor_discontinuity", 30, async () => {
    await page.getByRole("tab", { name: "Overview" }).click();
    const item = page.getByRole("list", { name: "Attention items" }).getByRole("listitem").filter({ hasText: "Battery temperature sensor step" });
    await expect(item).toContainText(/TB2 changed by \+2\d\.\d °C/);
    await expect(item).toContainText("illustrative threshold (not a manufacturer limit)");
    await expect(item).toContainText(/Assessment withheld/);
  });
  await stopCurrent(page);
});

test("W4/W5 compare a bookmarked event and export (overheat vs normal, reversed_current)", async ({ page }) => {
  for (const sc of ["normal", "overheat"]) {
    await startViaUi(page, sc, 20, 90);
    await waitFinished(page, 90_000);
  }
  await page.getByRole("button", { name: "Refresh" }).click();
  const normalId = (await page.locator("table tbody tr").filter({ hasText: "sim-normal" }).first().getByRole("button").first().textContent())!.trim();
  await timed("compare a bookmarked event", "overheat vs normal", 60, async () => {
    await page.locator("table tbody tr").filter({ hasText: "sim-overheat" }).first().getByRole("button", { name: "Open" }).click();
    const detail = page.getByRole("region", { name: /^Session sim-overheat/ });
    await detail.getByLabel("At (s)").fill("60");
    await detail.getByLabel("Label").fill("temperature climbing");
    await detail.getByRole("button", { name: "Add bookmark" }).click();
    await expect(detail.getByText("temperature climbing")).toBeVisible();
    await detail.getByRole("combobox", { name: "Session", exact: true }).selectOption(normalId);
    await detail.getByRole("button", { name: "Compare" }).click();
    await expect(detail.getByRole("row").filter({ hasText: "Engine coolant temperature" })).toBeVisible();
  });
  const row = page.getByRole("row").filter({ hasText: "Engine coolant temperature" });
  const delta = Number((await row.getByRole("cell").nth(3).textContent())!.replace(/[^\d.-]/g, ""));
  expect(delta).toBeLessThan(0); // B (normal) minus A (overheat): normal runs cooler

  await startViaUi(page, "reversed_current", 20, 30);
  await waitFinished(page);
  await page.getByRole("button", { name: "Refresh" }).click();
  await timed("export the selected session", "reversed_current", 60, async () => {
    await page.locator("table tbody tr").filter({ hasText: "sim-reversed_current" }).first().getByRole("button", { name: "Open" }).click();
    const detail = page.getByRole("region", { name: /^Session sim-reversed_current/ });
    const [dl] = await Promise.all([page.waitForEvent("download"), detail.getByRole("button", { name: "Export JSON" }).click()]);
    const fs = await import("node:fs");
    const doc = JSON.parse(fs.readFileSync((await dl.path())!, "utf8"));
    expect(doc.source_mode).toBe("simulation");
    expect(doc.evidence_note).toContain("not vehicle evidence");
    expect(doc.header.privacy.redacted).toBe(true);
  });
});

test("W6 SOC is never presented as battery health", async ({ page }) => {
  await startViaUi(page, "normal", 5, 30);
  await page.getByRole("tab", { name: "Overview" }).click();
  await expect(page.getByText("Charge level, not battery health")).toBeVisible();
  await page.getByRole("tab", { name: "Hybrid battery" }).click();
  await expect(page.getByText(/SOC is charge level, not battery health/)).toBeVisible();
  await stopCurrent(page);
});
