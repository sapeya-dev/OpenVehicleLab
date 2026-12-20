import { expect, type Page } from "@playwright/test";

export async function token(page: Page): Promise<string> {
  return (await page.locator('meta[name="toyotascan-token"]').getAttribute("content"))!;
}

export async function api(page: Page, path: string, init: { method?: string; body?: unknown } = {}) {
  const t = await token(page);
  const r = await page.request.fetch(path, {
    method: init.method ?? "GET",
    headers: { "X-ToyotaScan-Token": t, "Content-Type": "application/json" },
    data: init.body === undefined ? undefined : JSON.stringify(init.body),
  });
  return r;
}

/** Stop whatever is running so each test starts clean. */
export async function stopCurrent(page: Page) {
  const st = await (await api(page, "/api/v1/status")).json();
  const s = st.session;
  if (s && (s.state === "running" || s.state === "starting")) {
    await api(page, `/api/v1/sessions/${s.id}/stop`, { method: "POST", body: {} });
  }
}

export async function waitFinished(page: Page, timeout = 60_000) {
  await expect.poll(async () => (await (await api(page, "/api/v1/status")).json()).session?.state, { timeout })
    .toMatch(/finished|stopped/);
}

/** Start a simulation through the Sessions form, as a person would. */
export async function startViaUi(page: Page, scenario: string, speed = 20, duration?: number) {
  await page.getByRole("tab", { name: "Sessions" }).click();
  await page.getByLabel("Scenario").selectOption(scenario);
  await page.getByLabel("Speed").selectOption(String(speed));
  if (duration) await page.getByLabel("Duration (s, optional)").fill(String(duration));
  await page.getByRole("button", { name: "Start simulation" }).click();
  await expect(page.getByText(`Started ${scenario}`)).toBeVisible();
}
