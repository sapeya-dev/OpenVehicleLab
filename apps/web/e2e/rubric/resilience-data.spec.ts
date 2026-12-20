// Rubric dimensions S (resilience) and D (data features).
import { readFileSync } from "node:fs";
import { expect, test, type WebSocketRoute } from "@playwright/test";
import { api, stopCurrent, token, waitFinished } from "../helpers";
import { attention, metric, startSim, status, tab, waitVirtual } from "./lib";

const VIN = "SYNTHVN0000000001";

test.afterEach(async ({ page }) => { await stopCurrent(page); });

test("S1 losing the backend stream is shown and recovers on its own", async ({ page }) => {
  const routes: WebSocketRoute[] = [];
  await page.routeWebSocket(/\/api\/v1\/stream/, (ws) => { ws.connectToServer(); routes.push(ws); });
  await page.goto("/");
  await startSim(page, "normal", 5, 300);
  await waitVirtual(page, 2);
  const header = page.getByRole("status", { name: "Session status" });
  await expect(header).toContainText("Simulator connected");
  const t0 = Date.now();
  await routes[routes.length - 1].close({ code: 1011, reason: "rubric: simulated loss" });
  await expect(header).toContainText(/Backend disconnected/i, { timeout: 5000 });
  const shown = Date.now() - t0;
  await expect(header).toContainText("Simulator connected", { timeout: 15_000 });
  await expect(header.getByText(/^(Last valid reading:|No current readings)/)).toHaveText(/just now|[12] s ago/, { timeout: 10_000 });
  metric(test.info(), "loss shown after (ms) / reconnections", `${shown} / ${routes.length - 1}`);
});

test("S2 reload mid-session restores mode, attention and history", async ({ page }) => {
  await page.goto("/");
  // Reload during the active interval, well before the designed clear at ~61 s.
  await startSim(page, "block_deviation", 2, 600);
  await waitVirtual(page, 30);
  await expect(attention(page).filter({ hasText: "Battery block voltage spread" })).toBeVisible();
  await tab(page, "Engine");
  const t0 = Date.now();
  await page.reload();
  await expect(page.getByRole("status", { name: "Session status" }).getByText("SIMULATION", { exact: true })).toBeVisible();
  await tab(page, "Overview");
  await expect(attention(page).filter({ hasText: "Battery block voltage spread" })).toBeVisible({ timeout: 3000 });
  await tab(page, "Engine");
  const drawn = await page.evaluate(() => Array.from(document.querySelectorAll("figure.chart canvas")).map((c) => {
    const cv = c as HTMLCanvasElement; const d = cv.getContext("2d")!.getImageData(0, 0, cv.width, cv.height).data;
    let n = 0; for (let i = 3; i < d.length; i += 4) if (d[i] > 0) n++; return n;
  }));
  metric(test.info(), "restored in (ms) / chart pixels", `${Date.now() - t0} / ${drawn.join(",")}`);
  expect(drawn.length).toBeGreaterThan(0);
  expect(Math.min(...drawn)).toBeGreaterThan(500);
  expect((await (await api(page, "/api/v1/status")).json()).session?.state).toBe("running");
});

test("S3 a missed stream batch is disclosed", async ({ page }) => {
  let n = 0;
  await page.routeWebSocket(/\/api\/v1\/stream/, (ws) => {
    const server = ws.connectToServer();
    server.onMessage((m) => {
      const s = typeof m === "string" ? m : m.toString();
      if (s.includes('"type":"batch"') && ++n === 15) return; // drop exactly one batch
      ws.send(m);
    });
  });
  await page.goto("/");
  await startSim(page, "normal", 5, 120);
  await tab(page, "Overview");
  await expect(attention(page).filter({ hasText: "Display missed stream updates" })).toBeVisible({ timeout: 20_000 });
});

test("D1 exports are redacted by default, even after reading the VIN", async ({ page }) => {
  await page.goto("/");
  await startSim(page, "normal", 5, 20);
  await tab(page, "Diagnostics");
  await page.getByRole("button", { name: "Read VIN" }).click();
  await expect.poll(async () => JSON.stringify((await (await api(page, "/api/v1/live")).json())), { timeout: 20_000 }).toContain("vin");
  await waitFinished(page);
  const id = (await status(page)).session.id;
  let found = 0;
  for (const fmt of ["csv", "json", "session"]) {
    const body = await (await api(page, `/api/v1/sessions/${id}/export?format=${fmt}`)).body();
    if (body.toString("latin1").includes(VIN) || body.toString("latin1").includes(Buffer.from(VIN).toString("hex").toUpperCase())) found++;
  }
  metric(test.info(), "exports containing the VIN", found);
  expect(found).toBe(0);
});

test("D2 D3 D4 report, bookmarks and compare", async ({ page }) => {
  await page.goto("/");
  for (const sc of ["normal", "block_deviation"]) { await startSim(page, sc, 20, 60); await waitFinished(page); }
  await tab(page, "Sessions");
  await page.getByRole("button", { name: "Refresh" }).click();
  const rows = page.locator("table tbody tr");
  const id = (await rows.filter({ hasText: "sim-block_deviation" }).first().getByRole("button").first().textContent())!.trim();
  const normalId = (await rows.filter({ hasText: "sim-normal" }).first().getByRole("button").first().textContent())!.trim();
  await rows.filter({ hasText: id }).getByRole("button", { name: "Open" }).click();
  const detail = page.getByRole("region", { name: new RegExp(`^Session ${id}`) });
  await detail.getByLabel("At (s)").fill("40");
  await detail.getByLabel("Label").fill("rubric mark");
  await detail.getByRole("button", { name: "Add bookmark" }).click();
  await expect(detail.getByText("rubric mark")).toBeVisible();
  // D3: persists across reload, then deletes.
  await page.reload();
  await tab(page, "Sessions");
  await page.locator("table tbody tr").filter({ hasText: id }).getByRole("button", { name: "Open" }).click();
  await expect(detail.getByText("rubric mark")).toBeVisible();
  // D2: report.
  const t = await token(page);
  const rep = await page.request.get(`/api/v1/sessions/${id}/report`, { headers: { "X-ToyotaScan-Token": t } });
  const html = await rep.text();
  const csp = rep.headers()["content-security-policy"] ?? (html.match(/Content-Security-Policy" content="([^"]+)"/)?.[1] ?? "");
  expect(csp).toContain("default-src 'none'");
  expect(html).toMatch(/not vehicle evidence|synthetic/i);
  expect(html).toContain("Battery block voltage spread");
  expect(html).toContain("rubric mark");
  // D4: compare reads correctly and in plain words.
  await detail.getByRole("combobox", { name: "Session", exact: true }).selectOption(normalId);
  await detail.getByRole("button", { name: "Compare" }).click();
  const table = detail.locator("table").filter({ hasText: "Δ" }).first();
  await expect(table).toBeVisible();
  const text = await table.innerText();
  metric(test.info(), "compare table sample", text.split("\n").slice(0, 3).join(" | "));
  expect(text, "compare should use readable signal names").not.toMatch(/\b(engine|hv_battery|vehicle)\.[a-z_.0-9]+/);
  await detail.getByRole("button", { name: "Delete bookmark rubric mark" }).click();
  await expect(detail.getByText("rubric mark")).toHaveCount(0);
});

test("D5 replay reproduces the recorded finding", async ({ page }) => {
  await page.goto("/");
  await startSim(page, "block_deviation", 20, 90);
  await waitFinished(page);
  await tab(page, "Sessions");
  await page.getByRole("button", { name: "Refresh" }).click();
  await page.locator("table tbody tr").filter({ hasText: "sim-block_deviation" }).first().getByRole("button", { name: "Replay" }).click();
  await tab(page, "Overview");
  await expect(attention(page).filter({ hasText: "Battery block voltage spread" })).toBeVisible({ timeout: 40_000 });
});

test("D6 diagnostics read flow tells the truth", async ({ page }) => {
  await page.goto("/");
  await startSim(page, "normal", 5, 60);
  await tab(page, "Diagnostics");
  await expect(page.getByText(/^Not read this session/).first()).toBeVisible();
  await page.getByRole("button", { name: "Read fault codes" }).click();
  await expect(page.getByText("Answered: no codes").first()).toBeVisible();
  await startSim(page, "stored_dtcs", 5, 60);
  await tab(page, "Diagnostics");
  await page.getByRole("button", { name: "Read fault codes" }).click();
  await expect(page.locator("code.dtc").first()).toBeVisible();
  await tab(page, "Overview");
  await expect(attention(page).filter({ hasText: "Stored or permanent fault codes reported" })).toBeVisible();
  await startSim(page, "readiness_incomplete", 5, 60);
  await tab(page, "Diagnostics");
  await page.getByRole("button", { name: "Read readiness and MIL" }).click();
  await expect(page.getByText("not complete").first()).toBeVisible();
  void readFileSync;
});
