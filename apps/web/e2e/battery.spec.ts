import { expect, test, type Page } from "@playwright/test";
import AxeBuilder from "@axe-core/playwright";
import { api, stopCurrent, waitFinished } from "./helpers";
import type { BatteryInvestigation } from "../src/generated/battery-investigation";
import type { BatteryCaseEvidence } from "../src/generated/battery-case-evidence";

const shots = process.env.TOYOTASCAN_QA_PREVIEWS ?? "../../output/previews";

async function record(page: Page, scenario: string, duration = 140) {
  await stopCurrent(page);
  const started = await api(page, "/api/v1/sessions", { method: "POST", body: { scenario, speed: 100, duration_s: duration, record: true } });
  expect(started.status()).toBe(201);
  const sid = (await started.json()).id;
  await expect.poll(async () => (await (await api(page, "/api/v1/status")).json()).session?.state).toBe("running");
  const plan = await api(page, `/api/v1/sessions/${sid}/capture-plan`, { method: "POST", body: { plan_id: "battery-thermal-investigation" } });
  expect(plan.ok()).toBe(true);
  await waitFinished(page);
  return sid as string;
}

test.afterEach(async ({ page }) => { await stopCurrent(page); });

test("desktop battery investigation follows a recorded event with synchronized honest units and epoch bounds", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.goto("/");
  await page.evaluate(() => localStorage.setItem("toyotascan-settings", JSON.stringify({ temp: "F" })));
  await page.reload();
  const sid = await record(page, "full_trip", 300);
  const events = await (await api(page, `/api/v1/sessions/${sid}/events`)).json();
  const event = events.events.find((e: { window: { trigger_kind: string } }) => e.window.trigger_kind === "automatic");
  expect(event).toBeTruthy();
  await page.getByRole("tab", { name: "Drive review", exact: true }).click();
  await page.getByRole("combobox", { name: "Recorded drive", exact: true }).selectOption(sid);
  await page.getByRole("button", { name: "Analyze drive", exact: true }).click();
  await page.getByRole("button", { name: `Use ${event.window.label} as symptom`, exact: true }).first().click();
  const panel = page.getByRole("region", { name: "Battery investigation", exact: true });
  await expect(panel.getByRole("combobox", { name: "Battery analysis scope" })).toHaveValue("selected");
  const responsePromise = page.waitForResponse(r => r.url().includes("/battery-investigation?") && r.request().method() === "GET");
  await panel.getByRole("button", { name: "Investigate battery", exact: true }).click();
  const response = await responsePromise;
  expect(response.ok()).toBe(true);
  const report = await response.json() as BatteryInvestigation;
  expect(report.source.sha256).toBe(event.raw_sha256);
  expect(report.scope.connection_epoch).toBe(event.window.connection_epoch);
  expect(report.scope.start_ns).toBeGreaterThanOrEqual(event.window.start_ns);
  expect(report.scope.end_ns).toBeLessThanOrEqual(event.window.end_ns);
  expect(report.intervals.length).toBeGreaterThan(0);
  await expect(panel.getByText("Synthetic battery investigation", { exact: true })).toBeVisible();
  await panel.getByRole("combobox", { name: "Inspect block", exact: true }).selectOption("9");
  await expect(panel.getByText("Block 09 raw voltage", { exact: true })).toBeVisible();
  const slider = panel.getByRole("slider");
  const before = await slider.inputValue();
  await slider.focus(); await slider.press("ArrowRight");
  expect(await slider.inputValue()).not.toBe(before);
  const surface = panel.locator(".battery-heat-surface");
  const box = (await surface.boundingBox())!;
  await surface.click({ position: { x: box.width * .6, y: 8 * 25 + 12 } });
  await expect(panel.locator(".battery-cursor-reading")).toContainText("mV");
  await expect(panel.locator(".battery-cursor-reading")).toContainText(" V");
  await expect(panel.locator(".battery-interval-plot").filter({ hasText: "Battery and intake temperatures" })).toContainText("°F");
  await expect(panel.locator(".battery-interval-plot").filter({ hasText: "Signed battery current" })).toContainText(" A");
  await expect(panel.locator(".battery-interval-plot").filter({ hasText: "State of charge" })).toContainText("%");
  await panel.getByText("Battery evidence provenance", { exact: true }).click();
  await expect(panel).toContainText(report.source.sha256);
  await expect(panel).toContainText("battery-investigation-1");
  await panel.getByText("Battery evidence provenance", { exact: true }).click();
  const accessibility = await new AxeBuilder({ page }).include(".battery-workspace").withTags(["wcag2a", "wcag2aa", "wcag21aa"]).analyze();
  expect(accessibility.violations.filter(v => ["serious", "critical"].includes(v.impact ?? ""))).toEqual([]);
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  await panel.screenshot({ path: `${shots}/battery-investigation-desktop.png`, style: ".tabs-bar { position: static !important; } .toast { visibility: hidden !important; }" });

  // The evidence controls cannot request a window across the connection gap.
  await page.getByRole("combobox", { name: "Connection epoch", exact: true }).selectOption("1");
  await page.getByLabel("Window start (s)").fill("140");
  await page.getByLabel("Window end (s)").fill("170");
  await expect(panel.getByRole("button", { name: "Investigate battery", exact: true })).toBeDisabled();
  await expect(panel.getByText("Synthetic battery investigation", { exact: true })).toHaveCount(0);
});

test("tablet saves and reopens immutable condition-matched battery case evidence", async ({ page }) => {
  await page.setViewportSize({ width: 820, height: 1180 });
  await page.goto("/");
  // One drive avoids overlapping virtual wall clocks from separate accelerated
  // simulations. These windows share current/SOC/thermal support across epochs.
  const sid = await record(page, "full_trip", 300);
  const created = await api(page, "/api/v1/cases", { method: "POST", body: {
    sessions: [sid], title: "Battery response comparison", complaint: "Investigate synthetic relative block response under shared recorded conditions.",
    windows: [{ session_id: sid, connection_epoch: 1, start_ns: 55e9, end_ns: 105e9, role: "comparison", label: "Recorded comparison" },
      { session_id: sid, connection_epoch: 2, start_ns: 215e9, end_ns: 265e9, role: "symptom", label: "Recorded symptom" }],
  } });
  expect(created.status(), await created.text()).toBe(201);
  const diagnostic = await created.json();
  const caseBefore = await (await api(page, `/api/v1/cases/${diagnostic.case_id}`)).text();
  await page.getByRole("tab", { name: "Drive review", exact: true }).click();
  await page.getByRole("button", { name: "Battery response comparison", exact: true }).click();
  const panel = page.getByRole("region", { name: "Case battery investigation", exact: true });
  await expect(panel).toContainText("No battery comparison has been saved");
  const savedResponse = page.waitForResponse(r => r.url().endsWith(`/cases/${diagnostic.case_id}/battery-investigation`) && r.request().method() === "POST");
  await panel.getByRole("button", { name: "Analyze and save battery comparison", exact: true }).click();
  const response = await savedResponse;
  expect(response.status()).toBe(201);
  const evidence = await response.json() as BatteryCaseEvidence;
  expect(evidence.assessment.status).toBe("comparable");
  expect(Math.abs(evidence.assessment.differences.find(d => d.block === 9)!.difference_mv)).toBeGreaterThan(1);
  await expect(panel.getByRole("heading", { name: "Comparison on shared conditions", exact: true })).toBeVisible();
  await expect(panel.getByRole("combobox", { name: "Saved battery analysis", exact: true })).toBeVisible();
  await panel.getByRole("combobox", { name: "Inspect block", exact: true }).selectOption("9");
  await panel.getByRole("button", { name: "Comparison window", exact: true }).click();
  await expect(panel.getByRole("combobox", { name: "Inspect block", exact: true })).toHaveValue("9");
  await panel.getByRole("button", { name: "Symptom window", exact: true }).click();
  await panel.getByText("Battery evidence provenance", { exact: true }).click();
  await expect(panel).toContainText(evidence.symptom.source.sha256);
  await panel.getByText("Battery evidence provenance", { exact: true }).click();
  const accessibility = await new AxeBuilder({ page }).include(".battery-case").withTags(["wcag2a", "wcag2aa", "wcag21aa"]).analyze();
  expect(accessibility.violations.filter(v => ["serious", "critical"].includes(v.impact ?? ""))).toEqual([]);
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  await panel.screenshot({ path: `${shots}/battery-case-tablet.png`, style: ".tabs-bar { position: static !important; } .toast { visibility: hidden !important; }" });

  await page.reload();
  await page.getByRole("button", { name: "Battery response comparison", exact: true }).click();
  await expect(panel.getByRole("heading", { name: "Comparison on shared conditions", exact: true })).toBeVisible();
  await panel.getByText("Saved comparison identity", { exact: true }).click();
  await expect(panel).toContainText(evidence.case_sha256);
  const reopened = await (await api(page, `/api/v1/cases/${diagnostic.case_id}/battery-investigation`)).json();
  expect(reopened.analyses).toEqual([evidence]);
  expect(await (await api(page, `/api/v1/cases/${diagnostic.case_id}`)).text()).toBe(caseBefore);
});
