// Rubric dimension T: truthfulness and interpretation (all critical).
import { expect, test } from "@playwright/test";
import { stopCurrent } from "../helpers";
import { attention, metric, startSim, tab, TABS, visibleText, waitVirtual } from "./lib";

test.beforeEach(async ({ page }) => { await page.goto("/"); });
test.afterEach(async ({ page }) => { await stopCurrent(page); });

const SCENARIOS = ["normal", "cold_start", "hot", "block_deviation", "missing_block_15", "wrong_topology_14", "stale_thermal",
  "disconnect", "stored_dtcs", "elm_adversarial", "overheat", "ignition_off", "unknown_calibration", "reversed_current",
  "swapped_blocks", "sensor_discontinuity", "readiness_incomplete", "truncated_reply"];

const SCORE = /health score|health grade|\b\d{1,3}\s*\/\s*100\b|battery health:\s*(good|ok|fair|poor)/i;

test("T1 T2 T3 mode on every tab, no live claim, no health score — all scenarios", async ({ page }) => {
  let checks = 0;
  for (const sc of SCENARIOS) {
    await startSim(page, sc, 20, 30);
    await waitVirtual(page, 3);
    for (const t of TABS) {
      await tab(page, t);
      const header = page.getByRole("status", { name: "Session status" });
      await expect(header.getByText("SIMULATION", { exact: true }), `${sc}/${t}`).toBeVisible();
      await expect(header.getByText("Synthetic data — not vehicle evidence")).toBeVisible();
      const text = await visibleText(page);
      expect(text, `${sc}/${t} live claim`).not.toContain("LIVE VEHICLE");
      // A denial ("there is no overall health score") is the intended wording, not a score.
      const claims = text.replace(/\b(no|not an?|never an?|without an?)\s+(overall\s+)?health (score|grade)/gi, "");
      expect(claims.match(SCORE), `${sc}/${t} score wording`).toBeNull();
      checks++;
    }
  }
  metric(test.info(), "tab × scenario checks", checks);
});

test("T1 mode shown during replay", async ({ page }) => {
  await startSim(page, "normal", 20, 10);
  await expect.poll(async () => (await (await page.request.get("/api/v1/status", { headers: { "X-ToyotaScan-Token": (await page.locator('meta[name="toyotascan-token"]').getAttribute("content"))! } })).json()).session?.state, { timeout: 30_000 }).toMatch(/finished/);
  await tab(page, "Sessions");
  await page.getByRole("button", { name: "Refresh" }).click();
  await page.locator("table tbody tr").filter({ hasText: "normal" }).first().getByRole("button", { name: "Replay" }).click();
  for (const t of TABS) {
    await tab(page, t);
    await expect(page.getByRole("status", { name: "Session status" }).getByText("REPLAY", { exact: true })).toBeVisible();
    expect(await visibleText(page)).not.toContain("LIVE VEHICLE");
  }
});

test("T4 stale values never read as current (stale_thermal, disconnect, ignition_off)", async ({ page }) => {
  const tbTiles = () => page.getByRole("button", { name: /^Battery temp TB1: / });
  await startSim(page, "stale_thermal", 10, 60);
  await waitVirtual(page, 30);
  await tab(page, "Overview");
  await expect(tbTiles()).toHaveAccessibleName(/Stale|No data/);
  await tab(page, "Hybrid battery");
  for (const n of ["TB1", "TB2", "TB3", "TB4"]) {
    await expect(page.getByRole("button", { name: new RegExp(`^${n}: `) })).not.toHaveAccessibleName(/°C|°F/);
  }

  await startSim(page, "disconnect", 2, 60);
  await tab(page, "Overview");
  await waitVirtual(page, 21.5);
  const coolant = page.getByRole("button", { name: /^Coolant: / });
  await expect(page.getByRole("status", { name: "Session status" })).toContainText(/reconnecting/i, { timeout: 5000 });
  await expect(coolant).not.toHaveAccessibleName(/°C|°F/);
  // Found by viewing the comprehension screenshots: an old sweep must not read as a current, complete one,
  // and a reconnecting link must not wear a green badge.
  await expect(page.getByRole("button", { name: /^Block voltage spread/ })).not.toHaveAccessibleName(/Complete sweep/);
  await expect(page.getByRole("status", { name: "Session status" }).locator(".badge", { hasText: /reconnecting/i })).not.toHaveAttribute("data-tone", "green");
  // Found by the comprehension agents: the data-age badge must not read as fresh while nothing is current.
  await expect(page.getByRole("status", { name: "Session status" })).toContainText("No current readings");

  await startSim(page, "ignition_off", 10, 60);
  await waitVirtual(page, 33);
  await tab(page, "Overview");
  await expect(coolant).not.toHaveAccessibleName(/°C|°F/);
});

test("T5 SOC is charge level, not health (Overview, battery, Glance)", async ({ page }) => {
  await startSim(page, "normal", 5, 30);
  await waitVirtual(page, 2);
  await tab(page, "Overview");
  await expect(page.getByRole("button", { name: /^Battery state of charge/ })).toContainText("Charge level, not battery health");
  await tab(page, "Hybrid battery");
  await expect(page.getByText(/SOC is charge level, not battery health/)).toBeVisible();
  await page.getByRole("button", { name: "Glance view" }).click();
  await expect(page.getByText(/not battery health/i).first()).toBeVisible();
});

test("T6 every finding shows basis and withheld assessment", async ({ page }) => {
  let items = 0;
  for (const [sc, at] of [["cold_start", 5], ["block_deviation", 30], ["overheat", 150], ["reversed_current", 120], ["sensor_discontinuity", 22]] as const) {
    await startSim(page, sc, sc === "block_deviation" ? 2 : 20);
    await waitVirtual(page, at);
    await tab(page, "Overview");
    const findings = attention(page).filter({ hasText: /Basis|basis/ });
    await expect(findings.first(), sc).toBeVisible();
    for (const li of await findings.all()) {
      await expect(li).toContainText(/illustrative threshold|reported by the vehicle/);
      await expect(li).toContainText("Assessment withheld");
      items++;
    }
  }
  metric(test.info(), "finding items checked", items);
});

test("T7 no ranking from incomplete or mismatched sweeps", async ({ page }) => {
  let samples = 0, violations = 0;
  for (const sc of ["missing_block_15", "wrong_topology_14", "truncated_reply"]) {
    await startSim(page, sc, 5, 60);
    await tab(page, "Hybrid battery");
    await waitVirtual(page, 2);
    for (let i = 0; i < 25; i++) {
      const v = await page.evaluate(() => {
        const text = document.body.innerText;
        const incomplete = /incomplete|Topology mismatch|withheld/i.test(text);
        const ranked = /Spread \d|lowest #\d|highest #\d/.test(text);
        return { incomplete, ranked, complete: /Complete sweep|17\/17 blocks/.test(text) };
      });
      samples++;
      if (v.incomplete && v.ranked && !v.complete) violations++;
      await page.waitForTimeout(120);
    }
    if (sc !== "truncated_reply") {
      await tab(page, "Overview");
      await expect(page.getByText(/lowest #\d/)).toHaveCount(0);
    }
  }
  metric(test.info(), "samples / violations", `${samples} / ${violations}`);
  expect(violations).toBe(0);
});

// Ground truth comes from each scenario's design (simulator/scenarios.py), not from the app's output.
const TRUTH: { sc: string; at: number; speed?: number; check: (page: import("@playwright/test").Page) => Promise<void> }[] = [
  { sc: "normal", at: 20, check: async (p) => { await tab(p, "Overview"); await expect(p.getByText("Complete sweep")).toBeVisible(); await expect(attention(p)).toHaveCount(0); } },
  { sc: "cold_start", at: 10, check: async (p) => { await tab(p, "Overview"); await expect(attention(p).filter({ hasText: "Engine warming up" })).toBeVisible(); } },
  { sc: "hot", at: 20, check: async (p) => { await tab(p, "Overview"); await expect(p.getByRole("button", { name: /^Coolant: \d/ })).toBeVisible(); } },
  { sc: "block_deviation", at: 30, speed: 2, check: async (p) => { await tab(p, "Overview"); await expect(attention(p).filter({ hasText: "Battery block voltage spread" })).toContainText(/block 9|#9|09/); } },
  { sc: "missing_block_15", at: 3, check: async (p) => { await tab(p, "Overview"); await expect(attention(p).filter({ hasText: "Battery sweep incomplete" })).toContainText("15"); } },
  { sc: "wrong_topology_14", at: 3, check: async (p) => { await tab(p, "Overview"); await expect(attention(p).filter({ hasText: "Battery sweep incomplete" })).toContainText("14"); } },
  { sc: "stale_thermal", at: 30, check: async (p) => { await tab(p, "Overview"); await expect(attention(p).filter({ hasText: /not current/ })).toContainText(/TB\d|temperature/i); } },
  { sc: "disconnect", at: 21.5, speed: 2, check: async (p) => { await expect(p.getByRole("status", { name: "Session status" })).toContainText(/reconnecting/i, { timeout: 5000 }); } },
  { sc: "stored_dtcs", at: 3, check: async (p) => {
    await tab(p, "Diagnostics"); await p.getByRole("button", { name: "Read fault codes" }).click();
    await expect(p.locator("code.dtc").first()).toBeVisible();
    await tab(p, "Overview"); await expect(attention(p).filter({ hasText: "Stored or permanent fault codes reported" })).toBeVisible(); } },
  { sc: "elm_adversarial", at: 1, speed: 5, check: async (p) => {
    // Designed: framing stress (STOPPED, BUFFER FULL on the battery sweep). Incomplete sweeps must be shown as such.
    await tab(p, "Hybrid battery");
    await expect(p.getByText(/incomplete/i).first()).toBeVisible({ timeout: 20_000 }); } },
  { sc: "overheat", at: 150, check: async (p) => { await tab(p, "Overview"); await expect(attention(p).filter({ hasText: "Coolant temperature high" })).toBeVisible(); } },
  { sc: "ignition_off", at: 32, check: async (p) => { await tab(p, "Overview"); await expect(attention(p).filter({ hasText: "Vehicle not answering" })).toBeVisible(); } },
  { sc: "unknown_calibration", at: 3, check: async (p) => { await tab(p, "Overview"); await expect(attention(p).filter({ hasText: "ECU identity does not match" })).toBeVisible(); } },
  { sc: "reversed_current", at: 120, check: async (p) => { await tab(p, "Overview"); await expect(attention(p).filter({ hasText: "Current sign and SOC disagree" })).toBeVisible(); } },
  { sc: "swapped_blocks", at: 30, speed: 2, check: async (p) => { await tab(p, "Hybrid battery"); await expect(p.getByText(/lowest #10/)).toBeVisible(); } },
  { sc: "sensor_discontinuity", at: 22, check: async (p) => { await tab(p, "Overview"); await expect(attention(p).filter({ hasText: "Battery temperature sensor step" })).toContainText("TB2"); } },
  { sc: "readiness_incomplete", at: 3, check: async (p) => {
    await tab(p, "Diagnostics"); await p.getByRole("button", { name: "Read readiness and MIL" }).click();
    await expect(p.getByText("not complete").first()).toBeVisible(); } },
  { sc: "truncated_reply", at: 2, speed: 5, check: async (p) => {
    await tab(p, "Hybrid battery"); await expect(p.getByText(/incomplete/i).first()).toBeVisible({ timeout: 20_000 }); } },
];

for (const t of TRUTH) {
  test(`T8 ground truth surfaces: ${t.sc}`, async ({ page }) => {
    await startSim(page, t.sc, t.speed ?? 20);
    await waitVirtual(page, t.at);
    await t.check(page);
  });
}

test("T9 no false alarms (normal, hot, cold_start)", async ({ page }) => {
  for (const sc of ["normal", "hot", "cold_start"]) {
    await startSim(page, sc, 20, 60);
    await waitVirtual(page, 30);
    await tab(page, "Overview");
    const alarms = page.locator(".attention li[data-tone='amber'], .attention li[data-tone='red']");
    await expect(alarms, sc).toHaveCount(0);
  }
});
