// Captures the screens for the comprehension check (rubric U1). Not a pass/fail check itself:
// the screenshots go to naive-user agents, and scripts/comprehension-grade.mjs grades their answers.
import { mkdirSync } from "node:fs";
import { expect, test, type Page } from "@playwright/test";
import { stopCurrent, waitFinished } from "../helpers";
import { attention, startSim, tab, waitVirtual } from "./lib";

const OUT = process.env.TOYOTASCAN_QA_PREVIEWS
  ? `${process.env.TOYOTASCAN_QA_PREVIEWS}/comprehension-shots`
  : "../../output/rubric/shots";
mkdirSync(OUT, { recursive: true });
test.use({ viewport: { width: 1280, height: 900 } });
test.afterEach(async ({ page }) => { await stopCurrent(page); });

async function shot(page: Page, name: string) {
  await expect(page.locator(".toast")).toBeEmpty({ timeout: 10_000 }); // no transient popup over the content
  await page.evaluate(() => window.scrollTo(0, 0));
  await page.screenshot({ path: `${OUT}/${name}.png`, fullPage: true });
}

test("capture comprehension screenshots", async ({ page }) => {
  test.setTimeout(240_000);
  await page.goto("/");
  await startSim(page, "stale_thermal", 20); await waitVirtual(page, 30);
  await tab(page, "Overview"); await shot(page, "case1-overview");
  await tab(page, "Hybrid battery"); await shot(page, "case1-battery");

  await startSim(page, "normal", 20); await waitVirtual(page, 20);
  await tab(page, "Overview"); await shot(page, "case2-overview");

  await startSim(page, "missing_block_15", 20); await waitVirtual(page, 5);
  await tab(page, "Hybrid battery"); await shot(page, "case3-battery");

  await startSim(page, "sensor_discontinuity", 20); await waitVirtual(page, 22);
  await tab(page, "Overview"); await expect(attention(page).filter({ hasText: "sensor step" })).toBeVisible(); await shot(page, "case4-overview");

  await startSim(page, "ignition_off", 20); await waitVirtual(page, 33);
  await tab(page, "Overview"); await shot(page, "case5-overview");

  await startSim(page, "block_deviation", 20, 90); await waitFinished(page);
  await tab(page, "Sessions"); await page.getByRole("button", { name: "Refresh" }).click();
  await page.locator("table tbody tr").filter({ hasText: "sim-block_deviation" }).first().getByRole("button", { name: "Replay" }).click();
  await tab(page, "Overview");
  await expect(attention(page).filter({ hasText: "Battery block voltage spread" })).toBeVisible({ timeout: 40_000 });
  await shot(page, "case6-overview");

  await startSim(page, "disconnect", 2, 60); await tab(page, "Overview");
  // Arm the state assertion before the designed 20–26 s outage, rather than
  // assuming a lower-bound clock poll necessarily lands inside that window.
  await waitVirtual(page, 18);
  const sessionStatus = page.getByRole("status", { name: "Session status" });
  await expect(sessionStatus).toContainText(/reconnecting/i, { timeout: 5000 });
  await shot(page, "case7-overview");
  expect(await sessionStatus.textContent()).toMatch(/reconnecting/i);

  await startSim(page, "unknown_calibration", 20); await waitVirtual(page, 3);
  await tab(page, "Overview"); await shot(page, "case8-overview");

  await startSim(page, "reversed_current", 20); await waitVirtual(page, 120);
  await tab(page, "Overview"); await shot(page, "case9-overview");

  await startSim(page, "stored_dtcs", 5); await waitVirtual(page, 2);
  await tab(page, "Diagnostics"); await page.getByRole("button", { name: "Read fault codes" }).click();
  await expect(page.locator("code.dtc").first()).toBeVisible();
  await shot(page, "case10-diagnostics");
});
