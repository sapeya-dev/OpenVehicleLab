// Rubric dimension E: task efficiency. Interactions are counted explicitly.
import { expect, test } from "@playwright/test";
import { api, stopCurrent, waitFinished } from "../helpers";
import { attention, metric, startSim, tab, waitVirtual } from "./lib";

test.beforeEach(async ({ page }) => { await page.goto("/"); });
test.afterEach(async ({ page }) => { await stopCurrent(page); });

for (const vp of [{ w: 1280, h: 800 }, { w: 810, h: 1080 }, { w: 393, h: 852 }]) {
  test(`E1 mode and top attention item on the first screen (${vp.w}x${vp.h})`, async ({ page }) => {
    await page.setViewportSize({ width: vp.w, height: vp.h });
    // The finding clears around virtual 61 s. Measure inside its active window;
    // at 2x there is about 15 wall seconds before the designed clear condition.
    await startSim(page, "block_deviation", 2);
    await waitVirtual(page, 30);
    await tab(page, "Overview");
    // Backend virtual time can advance before its finding reaches this page.
    // Require the rendered fixture before measuring; visibility alone does not
    // satisfy the unchanged first-viewport position assertion below.
    await expect(attention(page).filter({ hasText: "Battery block voltage spread" })).toBeVisible();
    await page.evaluate(() => window.scrollTo(0, 0));
    const badge = await page.getByRole("status", { name: "Session status" }).getByText("SIMULATION", { exact: true }).boundingBox();
    const item = await attention(page).first().locator(".notice-title").boundingBox();
    metric(test.info(), "top attention item bottom (px)", Math.round((item?.y ?? 0) + (item?.height ?? 0)));
    expect(badge && badge.y + badge.height <= vp.h).toBeTruthy();
    expect(item && item.y + item.height <= vp.h, `attention item title ends at ${item && item.y + item.height}px, viewport ${vp.h}px`).toBeTruthy();
  });
}

test("E2 battery block problem located in at most 2 interactions", async ({ page }) => {
  await startSim(page, "missing_block_15", 20);
  await waitVirtual(page, 3);
  await tab(page, "Overview");
  let n = 0;
  await attention(page).filter({ hasText: "Battery sweep incomplete" }).getByRole("button", { name: /^View/ }).click(); n++;
  await expect(page.getByRole("button", { name: /^Block 15: no valid value/ })).toBeVisible();
  metric(test.info(), "interactions", n);
  expect(n).toBeLessThanOrEqual(2);
});

test("E3 amber explanation, basis and gate on the Overview with no interaction", async ({ page }) => {
  await startSim(page, "block_deviation", 2);
  await waitVirtual(page, 30);
  await tab(page, "Overview");
  const item = attention(page).filter({ hasText: "Battery block voltage spread" });
  await expect(item.locator(".notice-detail")).not.toBeEmpty();
  await expect(item).toContainText("Basis");
  await expect(item).toContainText("Assessment withheld");
});

test("E4 E5 bookmark, compare and export interaction counts", async ({ page }) => {
  for (const sc of ["normal", "block_deviation"]) {
    await startSim(page, sc, 20, 60);
    await waitFinished(page);
  }
  await tab(page, "Sessions");
  await page.getByRole("button", { name: "Refresh" }).click();
  const rows = page.locator("table tbody tr");
  const normalId = (await rows.filter({ hasText: "sim-normal" }).first().getByRole("button").first().textContent())!.trim();
  let n = 0;
  await rows.filter({ hasText: "sim-block_deviation" }).first().getByRole("button", { name: "Open" }).click(); n++;
  const detail = page.getByRole("region", { name: /^Session sim-block_deviation/ });
  await detail.getByLabel("At (s)").fill("30"); n++;
  await detail.getByLabel("Label").fill("under load"); n++;
  await detail.getByRole("button", { name: "Add bookmark" }).click(); n++;
  await detail.getByRole("combobox", { name: "Session", exact: true }).selectOption(normalId); n++;
  await detail.getByRole("button", { name: "Compare" }).click(); n++;
  await expect(detail.locator("table").filter({ hasText: "Δ" }).first()).toBeVisible();
  metric(test.info(), "bookmark + compare interactions", n);
  expect(n).toBeLessThanOrEqual(8);

  // Export from the list: open + one button.
  await page.reload();
  await tab(page, "Sessions");
  let e = 0;
  await page.locator("table tbody tr").filter({ hasText: "sim-normal" }).first().getByRole("button", { name: "Open" }).click(); e++;
  const [dl] = await Promise.all([page.waitForEvent("download"),
    page.getByRole("region", { name: /^Session sim-normal/ }).getByRole("button", { name: "Export CSV" }).click()]); e++;
  expect(dl.suggestedFilename()).toContain("redacted");
  metric(test.info(), "export interactions", e);
  expect(e).toBeLessThanOrEqual(2);
});

test("E6 every attention item links to where it can be investigated", async ({ page }) => {
  let items = 0;
  for (const [sc, at] of [["block_deviation", 30], ["missing_block_15", 3], ["stale_thermal", 30], ["ignition_off", 32],
                          ["unknown_calibration", 3], ["sensor_discontinuity", 22], ["cold_start", 5]] as const) {
    await startSim(page, sc, sc === "block_deviation" ? 2 : 20);
    await waitVirtual(page, at);
    await tab(page, "Overview");
    await expect(attention(page).first(), `${sc}: attention fixture must be present`).toBeVisible();
    const scenarioItems = await attention(page).all();
    expect(scenarioItems.length, `${sc}: at least one link must be checked`).toBeGreaterThan(0);
    for (const li of scenarioItems) {
      items++;
      await expect(li.getByRole("button", { name: /^View/ }), `${sc}: ${await li.locator(".notice-title").textContent()}`).toBeVisible();
    }
  }
  metric(test.info(), "items checked", items);
});

test("E6 attention links open the right area", async ({ page }) => {
  await startSim(page, "stale_thermal", 20);
  await waitVirtual(page, 30);
  await tab(page, "Overview");
  await attention(page).filter({ hasText: "not current" }).getByRole("button", { name: /^View/ }).click();
  await expect(page.getByRole("tab", { name: "Hybrid battery" })).toHaveAttribute("aria-selected", "true");
  void api;
});
