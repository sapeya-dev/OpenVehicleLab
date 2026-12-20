// Layout checks and screenshots at supported widths in light and dark.
import { expect, test } from "@playwright/test";
import { startViaUi, stopCurrent } from "./helpers";

const WIDTHS = [390, 768, 1280, 1600];
const TABS = ["Overview", "Engine", "Hybrid battery", "Diagnostics", "Sessions"];

for (const scheme of ["light", "dark"] as const) {
  test(`no horizontal overflow or clipped values (${scheme})`, async ({ page }) => {
    await page.emulateMedia({ colorScheme: scheme });
    await page.goto("/");
    await stopCurrent(page);
    await startViaUi(page, "missing_block_15", 10, 120);
    await page.getByRole("tab", { name: "Overview" }).click();
    await expect(page.getByRole("button", { name: /^Coolant: [\d.]+/ }).first()).toBeVisible({ timeout: 20_000 });
    for (const w of WIDTHS) {
      await page.setViewportSize({ width: w, height: 900 });
      for (const tab of TABS) {
        await page.getByRole("tab", { name: tab }).click();
        await page.waitForTimeout(250);
        const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
        expect(overflow, `${tab} at ${w}px overflows by ${overflow}px`).toBeLessThanOrEqual(0);
        const clipped = await page.evaluate(() => Array.from(document.querySelectorAll<HTMLElement>(".kpi-value, .badge"))
          .filter((el) => el.offsetParent && el.scrollWidth > el.clientWidth + 1).map((el) => el.textContent));
        expect(clipped, `${tab} at ${w}px clipped`).toEqual([]);
        if (tab === "Overview" || tab === "Hybrid battery" || w === 1280) {
          await page.screenshot({ path: `${process.env.TOYOTASCAN_QA_PREVIEWS ?? "../../output/previews"}/${scheme}-${w}-${tab.replace(/\s+/g, "-").toLowerCase()}.png`, fullPage: true });
        }
      }
    }
    await stopCurrent(page);
  });
}
