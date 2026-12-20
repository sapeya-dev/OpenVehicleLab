// Shared helpers for the UX rubric (e2e/rubric/rubric.json, docs/24-ux-rubric.md).
import { expect, type Page, type TestInfo } from "@playwright/test";
import { api, stopCurrent } from "../helpers";

export const TABS = ["Overview", "Engine", "Hybrid battery", "Diagnostics", "Sessions", "Connection & settings"] as const;

/** Attach a measured value to the test so the scorecard can show it. */
export function metric(info: TestInfo, name: string, value: unknown) {
  info.annotations.push({ type: "metric", description: JSON.stringify({ name, value }) });
}

export async function status(page: Page) {
  return (await (await api(page, "/api/v1/status")).json());
}

/** Start a simulation through the API (fast; the UI path is covered by the task checks). */
export async function startSim(page: Page, scenario: string, speed = 20, duration?: number, framing?: "direct" | "elm") {
  await stopCurrent(page);
  await expect.poll(async () => (await status(page)).session?.state ?? "none").not.toMatch(/running|starting/);
  const r = await api(page, "/api/v1/sessions", {
    method: "POST", body: { mode: "simulation", scenario, speed, duration_s: duration ?? null, record: true, ...(framing ? { framing } : {}) },
  });
  expect(r.ok(), await r.text()).toBeTruthy();
  const { id } = await r.json();
  // Wait until this page shows the new session, not the previous one.
  await expect.poll(() => page.evaluate((id) => document.body.textContent!.includes(`Session ${id}`), id)).toBe(true);
  // (a short session may already have finished; the session id is enough)
}

export async function waitVirtual(page: Page, seconds: number, timeout = 90_000) {
  await expect.poll(async () => (await status(page)).session?.virtual_time_s ?? 0, { timeout, intervals: [100] })
    .toBeGreaterThanOrEqual(seconds);
}

export async function tab(page: Page, name: (typeof TABS)[number]) {
  await page.getByRole("tab", { name, exact: true }).click();
}

export async function visibleText(page: Page): Promise<string> {
  return page.evaluate(() => document.body.innerText);
}

export function attention(page: Page) {
  return page.getByRole("list", { name: "Attention items" }).getByRole("listitem");
}

export async function setSettings(page: Page, s: Record<string, unknown>) {
  await page.evaluate((s) => {
    const cur = JSON.parse(localStorage.getItem("toyotascan-settings") ?? "{}");
    localStorage.setItem("toyotascan-settings", JSON.stringify({ ...cur, ...s }));
  }, s);
  await page.reload();
}

export async function overflow(page: Page): Promise<number> {
  return page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
}
