// Rubric dimensions C (content clarity) and X (nothing leaves this computer).
import { expect, test, type Page } from "@playwright/test";
import { stopCurrent } from "../helpers";
import { attention, metric, setSettings, startSim, tab, TABS, visibleText, waitVirtual } from "./lib";

test.beforeEach(async ({ page }) => { await page.goto("/"); });
test.afterEach(async ({ page }) => { await stopCurrent(page); await page.evaluate(() => localStorage.clear()); });

const SCENARIO_NAMES = /\b(normal|cold_start|hot|block_deviation|missing_block_15|wrong_topology_14|stale_thermal|disconnect|stored_dtcs|elm_adversarial|overheat|ignition_off|unknown_calibration|reversed_current|swapped_blocks|sensor_discontinuity|readiness_incomplete|truncated_reply|full_trip)\b/g;
const SESSION_IDS = /\bsim-[\w-]+|\breplay-[\w-]+/g;

/** Visible text with the names a person chooses (scenario, session id) removed. */
async function prose(page: Page) {
  return (await visibleText(page)).replace(SESSION_IDS, "").replace(SCENARIO_NAMES, "");
}

async function tour(page: Page, cb: (where: string) => Promise<void>) {
  for (const [sc, at] of [["missing_block_15", 5], ["sensor_discontinuity", 22], ["stale_thermal", 30], ["block_deviation", 60], ["truncated_reply", 20]] as const) {
    await startSim(page, sc, 20);
    await waitVirtual(page, at);
    for (const t of TABS) { await tab(page, t); await cb(`${sc}/${t}`); }
    await tab(page, "Overview");
    await page.getByRole("button", { name: /^Battery temp TB1: / }).click();
    await cb(`${sc}/drawer`);
    await page.keyboard.press("Escape");
  }
}

test("C1 no internal identifiers outside the engineering view", async ({ page }) => {
  const hits = new Set<string>();
  await tour(page, async (w) => {
    for (const m of (await prose(page)).match(/\b(engine|hv_battery|vehicle|obd|ident|dtc|mil|coolant|battery)\.[a-z0-9_.]+\b/g) ?? []) hits.add(`${w}: ${m}`);
  });
  metric(test.info(), "identifier sightings", hits.size);
  expect([...hits], [...hits].slice(0, 15).join("\n")).toEqual([]);
});

test("C4 no raw machine reason codes outside the engineering view", async ({ page }) => {
  const hits = new Set<string>();
  await tour(page, async (w) => {
    for (const m of (await prose(page)).match(/\b[a-z]+(?:_[a-z0-9]+)+\b/g) ?? []) hits.add(`${w}: ${m}`);
  });
  metric(test.info(), "reason-code sightings", hits.size);
  expect([...hits], [...hits].slice(0, 15).join("\n")).toEqual([]);
});

test("C2 every reading has a unit", async ({ page }) => {
  await startSim(page, "normal", 20);
  await waitVirtual(page, 10);
  const missing: string[] = [];
  for (const t of TABS) {
    await tab(page, t);
    missing.push(...await page.evaluate((t) => Array.from(document.querySelectorAll(".kpi")).filter((k) => {
      const v = k.querySelector(".kpi-value")?.textContent?.trim() ?? "";
      return /\d/.test(v) && !(k.querySelector(".kpi-unit")?.textContent?.trim());
    }).map((k) => `${t}: ${k.querySelector(".kpi-label")?.textContent}`), t));
  }
  expect(missing, missing.join("\n")).toEqual([]);
});

test("C3 the °F setting applies everywhere", async ({ page }) => {
  await setSettings(page, { temp: "F" });
  const hits = new Set<string>();
  for (const [sc, at] of [["sensor_discontinuity", 22], ["overheat", 150], ["cold_start", 5]] as const) {
    await startSim(page, sc, 20);
    await waitVirtual(page, at);
    for (const t of TABS) {
      await tab(page, t);
      // The "°C" choice in the temperature-unit setting is an option, not a reading.
      const text = (await visibleText(page)).split("\n").filter((l) => l.trim() !== "°C").join("\n");
      for (const m of text.match(/[^\n]{0,30}(°C|degC)[^\n]{0,10}/g) ?? []) hits.add(`${sc}/${t}: ${m.trim()}`);
    }
  }
  expect([...hits], [...hits].slice(0, 12).join("\n")).toEqual([]);
});

test("C5 empty states explain themselves", async ({ page }) => {
  await stopCurrent(page);
  await page.reload();
  const blank: string[] = [];
  for (const t of TABS) {
    await tab(page, t);
    blank.push(...await page.evaluate((t) => Array.from(document.querySelectorAll<HTMLElement>("section.panel")).filter((p) => {
      const title = p.querySelector("h3")?.textContent ?? "";
      const sub = p.querySelector(".panel-sub")?.textContent ?? "";
      return p.innerText.replace(title, "").replace(sub, "").trim().length < 12;
    }).map((p) => `${t}: ${p.getAttribute("aria-label")}`), t));
  }
  expect(blank, blank.join("\n")).toEqual([]);
});

test("X1 nothing leaves this computer", async ({ page, baseURL }) => {
  const foreign: string[] = [];
  page.on("request", (r) => { const u = r.url(); if (!u.startsWith(baseURL!) && !u.startsWith("data:") && !u.startsWith("blob:") && !u.startsWith("ws://127.0.0.1")) foreign.push(u); });
  const res = await page.goto("/");
  expect(res!.headers()["content-security-policy"]).toMatch(/default-src 'none'|default-src 'self'/);
  await startSim(page, "block_deviation", 20);
  await waitVirtual(page, 30);
  for (const t of TABS) await tab(page, t);
  await page.getByRole("button", { name: "Glance view" }).click();
  await page.waitForTimeout(500);
  expect(foreign).toEqual([]);
  void attention;
});
