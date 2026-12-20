// Rubric dimensions R (responsive; R2 touch lives in e2e/touch.spec.ts) and P (performance).
import { gzipSync } from "node:zlib";
import { expect, test } from "@playwright/test";
import { stopCurrent } from "../helpers";
import { metric, overflow, startSim, status, tab, TABS, waitVirtual } from "./lib";

test.beforeEach(async ({ page }) => { await page.goto("/"); });
test.afterEach(async ({ page }) => { await stopCurrent(page); });

test("R1 no horizontal overflow from 320 to 1920 px", async ({ page }) => {
  await startSim(page, "block_deviation", 20);
  await waitVirtual(page, 30);
  const bad: string[] = [];
  for (const w of [320, 390, 768, 1024, 1280, 1920]) {
    await page.setViewportSize({ width: w, height: 900 });
    for (const t of TABS) {
      await tab(page, t);
      const o = await overflow(page);
      if (o > 1) bad.push(`${w}px ${t}: ${o}px`);
    }
  }
  expect(bad, bad.join("\n")).toEqual([]);
});

test("R3 phone landscape keeps the content visible", async ({ page }) => {
  await page.setViewportSize({ width: 852, height: 393 });
  await startSim(page, "normal", 20);
  await waitVirtual(page, 5);
  await page.evaluate(() => window.scrollTo(0, 0));
  const share = await page.evaluate(() => {
    const tabs = document.querySelector(".tabs")!.getBoundingClientRect();
    return tabs.bottom / window.innerHeight;
  });
  metric(test.info(), "header + tabs share of height", Math.round(share * 100) + "%");
  expect(share).toBeLessThanOrEqual(0.45);
});

test("P1 fast first render with data", async ({ page }) => {
  await startSim(page, "normal", 5);
  await waitVirtual(page, 3);
  await tab(page, "Overview");
  const t0 = Date.now();
  await page.reload();
  await expect(page.getByRole("button", { name: /^Coolant: \d/ })).toBeVisible();
  const ms = Date.now() - t0;
  metric(test.info(), "reload to first value (ms)", ms);
  expect(ms).toBeLessThan(1000);
});

test("P2 small bundle", async ({ page, request }) => {
  const html = await (await request.get("/")).text();
  const assets = [...html.matchAll(/(?:src|href)="\.?(\/assets\/[^"]+)"/g)].map((m) => m[1]);
  let gz = 0;
  for (const a of assets) gz += gzipSync(await (await request.get(a)).body()).length;
  metric(test.info(), "gzipped JS+CSS (KB)", Math.round(gz / 1024));
  expect(assets.length).toBeGreaterThan(0);
  expect(gz).toBeLessThan(200 * 1024);
  void page;
});

test("P3 smooth live updates (long tasks)", async ({ page }) => {
  await page.addInitScript(() => {
    (window as unknown as { __lt: number[] }).__lt = [];
    new PerformanceObserver((l) => l.getEntries().forEach((e) => (window as unknown as { __lt: number[] }).__lt.push(e.duration)))
      .observe({ type: "longtask", buffered: true });
  });
  await page.reload();
  await startSim(page, "block_deviation", 20, 1200);
  const t0 = Date.now();
  for (const t of ["Overview", "Hybrid battery", "Engine", "Overview"] as const) { await tab(page, t); await page.waitForTimeout(5000); }
  const lt = await page.evaluate(() => (window as unknown as { __lt: number[] }).__lt);
  const span = Date.now() - t0;
  const blocking = lt.reduce((a, d) => a + Math.max(0, d - 50), 0);
  metric(test.info(), "long tasks / max ms / blocking %", `${lt.length} / ${Math.round(Math.max(0, ...lt))} / ${(100 * blocking / span).toFixed(1)}%`);
  expect(Math.max(0, ...lt)).toBeLessThan(200);
  expect(blocking / span).toBeLessThan(0.1);
});

test("P4 bounded memory over 20 virtual minutes", async ({ page }) => {
  test.setTimeout(150_000);
  const cdp = await page.context().newCDPSession(page);
  const heap = async () => { await cdp.send("HeapProfiler.collectGarbage"); return (await cdp.send("Runtime.getHeapUsage")).usedSize; };
  await startSim(page, "block_deviation", 20, 1200);
  await tab(page, "Hybrid battery");
  await waitVirtual(page, 60);
  const before = await heap();
  await waitVirtual(page, 1150, 120_000);
  const after = await heap();
  const mb = (after - before) / 1024 / 1024;
  metric(test.info(), "heap growth (MB)", mb.toFixed(1));
  expect(mb).toBeLessThan(25);
});

test("P5 data age stays fresh while running", async ({ page }) => {
  await startSim(page, "normal", 5, 300);
  await waitVirtual(page, 3);
  const ages: string[] = [];
  for (let i = 0; i < 20; i++) {
    ages.push((await page.getByRole("status", { name: "Session status" }).getByText(/^(Last valid reading:|No current readings)/).textContent())!.replace("Last valid reading: ", ""));
    await page.waitForTimeout(500);
  }
  const worst = Math.max(...ages.map((a) => a === "just now" ? 0 : parseFloat(a)));
  metric(test.info(), "worst data age (s)", worst);
  expect(worst).toBeLessThanOrEqual(2);
  expect((await status(page)).session?.state).toBe("running");
});
