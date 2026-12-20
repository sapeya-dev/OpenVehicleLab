// G3 offline task checks (docs/03-requirements-and-ux.md). These are
// automated proxies; the timed owner walkthrough is still a manual step.
import { expect, test } from "@playwright/test";
import { api, startViaUi, stopCurrent, waitFinished } from "./helpers";

test.beforeEach(async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "Vehicle health" })).toBeVisible();
  await stopCurrent(page);
});

test("task 1: source mode and attention item are identifiable on the overview", async ({ page }) => {
  await startViaUi(page, "block_deviation", 20, 60);
  await page.getByRole("tab", { name: "Overview" }).click();
  const status = page.getByRole("status", { name: "Session status" });
  await expect(status.getByText("SIMULATION", { exact: true })).toBeVisible();
  await expect(page.getByText("Simulation — synthetic data, not your vehicle")).toBeVisible();
  const attention = page.getByRole("list", { name: "Attention items" });
  await expect(attention.getByText("Battery block voltage spread")).toBeVisible({ timeout: 30_000 });
  // No health score anywhere.
  await expect(page.getByText(/health score\s*\d/i)).toHaveCount(0);
  await stopCurrent(page);
});

test("task 2: a missing battery block can be located", async ({ page }) => {
  await startViaUi(page, "missing_block_15", 20, 30);
  await page.getByRole("tab", { name: "Hybrid battery" }).click();
  await expect(page.getByText("Latest sweep incomplete")).toBeVisible();
  await expect(page.getByText(/No valid value for block 15/)).toBeVisible();
  await expect(page.getByRole("button", { name: "Block 15: no valid value" })).toBeVisible();
  await expect(page.getByRole("button", { name: /^Block 14: [\d.]+ volts/ })).toBeVisible();
  await stopCurrent(page);
});

test("task 3: an amber state explains its context and illustrative basis", async ({ page }) => {
  await startViaUi(page, "block_deviation", 20, 60);
  await page.getByRole("tab", { name: "Overview" }).click();
  const item = page.getByRole("list", { name: "Attention items" }).getByRole("listitem").filter({ hasText: "Battery block voltage spread" });
  await expect(item).toBeVisible({ timeout: 30_000 });
  await expect(item).toContainText(/lowest block 09/);
  await expect(item).toContainText("illustrative threshold (not a manufacturer limit)");
  await expect(item).toContainText(/Assessment withheld: .*synthetic simulator data/);
  await item.getByRole("button", { name: "View battery" }).click();
  await expect(page.getByRole("region", { name: "Battery findings" }).getByText("Assessment: unknown").first()).toBeVisible();
  await stopCurrent(page);
});

test("task 4 and 5: compare a bookmarked event, then export the session", async ({ page }) => {
  await startViaUi(page, "normal", 20, 40);
  await waitFinished(page);
  await page.getByRole("button", { name: "Refresh" }).click();
  await startViaUi(page, "block_deviation", 20, 40);
  await waitFinished(page);
  await page.getByRole("button", { name: "Refresh" }).click();
  // Newest first; earlier tests may have left other recordings.
  const deviation = page.locator("table tbody tr").filter({ hasText: "sim-block_deviation" }).first();
  const normalId = (await page.locator("table tbody tr").filter({ hasText: "sim-normal" }).first()
    .getByRole("button").first().textContent())!.trim();
  await deviation.getByRole("button", { name: "Open" }).click();
  const detail = page.getByRole("region", { name: /^Session sim-block_deviation/ });
  await detail.getByLabel("At (s)").fill("25");
  await detail.getByLabel("Label").fill("hill climb");
  await detail.getByRole("button", { name: "Add bookmark" }).click();
  await expect(detail.getByText("hill climb")).toBeVisible();
  await detail.getByRole("combobox", { name: "Session", exact: true }).selectOption(normalId);
  await detail.getByRole("button", { name: "Compare" }).click();
  await expect(detail.getByRole("cell", { name: /Battery block voltage 09/ })).toBeVisible();

  const [download] = await Promise.all([
    page.waitForEvent("download"),
    detail.getByRole("button", { name: "Export CSV" }).click(),
  ]);
  expect(download.suggestedFilename()).toMatch(/-redacted\.csv$/);
  const path = await download.path();
  const fs = await import("node:fs");
  const text = fs.readFileSync(path!, "utf8");
  expect(text.startsWith("t_s,wall_utc,record")).toBeTruthy();
  expect(text).toContain("battery.block_spread");
});

test("diagnostics: fault codes distinguish codes from no answer; readiness shows MIL", async ({ page }) => {
  await startViaUi(page, "stored_dtcs", 5, 60);
  await page.getByRole("tab", { name: "Diagnostics" }).click();
  await page.getByRole("button", { name: "Read fault codes" }).click();
  await page.getByRole("button", { name: "Read readiness and MIL" }).click();
  await expect(page.locator("code.dtc", { hasText: "P0128" })).toBeVisible();
  await expect(page.getByText("MIL commanded ON")).toBeVisible();
  await expect(page.getByText("Answered: no codes").first()).toBeVisible();
  await stopCurrent(page);
});

test("replay is labelled and cannot send requests", async ({ page }) => {
  await startViaUi(page, "normal", 20, 15);
  await waitFinished(page);
  await page.getByRole("button", { name: "Refresh" }).click();
  await page.locator("table tbody tr").first().getByRole("button", { name: "Replay" }).click();
  await expect(page.getByRole("status", { name: "Session status" }).getByText("REPLAY", { exact: true })).toBeVisible();
  await page.getByRole("tab", { name: "Diagnostics" }).click();
  await expect(page.getByRole("button", { name: "Read fault codes" })).toBeDisabled();
  await expect(page.getByText("A replay re-decodes a file and never sends requests.")).toBeVisible();
  await stopCurrent(page);
});

test("keyboard: tabs use arrow keys and the signal drawer closes with Escape", async ({ page }) => {
  await startViaUi(page, "normal", 5, 60);
  await page.getByRole("tab", { name: "Sessions" }).focus();
  await page.keyboard.press("Home");
  await expect(page.getByRole("tab", { name: "Overview" })).toBeFocused();
  await page.keyboard.press("ArrowRight");
  await expect(page.getByRole("tab", { name: "Engine" })).toHaveAttribute("aria-selected", "true");
  await page.getByRole("button", { name: /^Coolant: / }).first().focus();
  await page.keyboard.press("Enter");
  const dialog = page.getByRole("dialog");
  await expect(dialog).toBeVisible();
  await expect(dialog.getByText("Synthetic — simulator, not vehicle evidence")).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(dialog).toHaveCount(0);
  await stopCurrent(page);
});

test("security: API needs the token and refuses foreign origins", async ({ page }) => {
  const anon = await page.request.get("/api/v1/status");
  expect(anon.status()).toBe(401);
  const foreign = await page.request.get("/api/v1/status", { headers: { Origin: "http://evil.example" } });
  expect(foreign.status()).toBe(403);
  const csp = (await page.request.get("/")).headers()["content-security-policy"];
  expect(csp).toContain("script-src 'self'");
  expect((await api(page, "/api/v1/capabilities")).ok()).toBeTruthy();
});
