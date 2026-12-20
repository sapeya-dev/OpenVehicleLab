// Touch layout acceptance (G3): emulated tablet and phone with touch input and a
// coarse pointer. Every control must offer a target of at least 44 x 44 CSS px
// (inline text links inside sentences are exempt, as in WCAG 2.5.8).
import { expect, test } from "@playwright/test";
import { startViaUi, stopCurrent } from "./helpers";

const DEVICES = [
  { name: "tablet-portrait", width: 810, height: 1080 },
  { name: "tablet-landscape", width: 1080, height: 810 },
  { name: "phone", width: 393, height: 852 },
];
const TABS = ["Overview", "Engine", "Hybrid battery", "Diagnostics", "Sessions", "Connection & settings"];
const MIN = 44;

for (const d of DEVICES) {
  test.describe(d.name, () => {
    test.use({ viewport: { width: d.width, height: d.height }, hasTouch: true, isMobile: true, deviceScaleFactor: 2 });

    test(`touch targets are at least ${MIN}px and tapping works (${d.name})`, async ({ page }) => {
      await page.goto("/");
      expect(await page.evaluate(() => matchMedia("(pointer: coarse)").matches)).toBe(true);
      await stopCurrent(page);
      await startViaUi(page, "missing_block_15", 10, 120);
      const failures: string[] = [];
      for (const tab of TABS) {
        await page.getByRole("tab", { name: tab }).tap();
        await expect(page.getByRole("tab", { name: tab })).toHaveAttribute("aria-selected", "true");
        await page.waitForTimeout(300);
        const small = await page.evaluate((min) => {
          const out: string[] = [];
          for (const el of Array.from(document.querySelectorAll<HTMLElement>("button, a[href], input, select, summary, [role=tab]"))) {
            const r = el.getBoundingClientRect();
            if (!r.width || !r.height || getComputedStyle(el).visibility === "hidden") continue;
            if (el.closest(".sr-only") || el.classList.contains("skip")) continue;
            // Inline links/buttons inside running text are exempt.
            const inline = el.parentElement && ["P", "SPAN", "LI"].includes(el.parentElement.tagName) && el.classList.contains("text-button")
              && (el.parentElement.textContent ?? "").trim().length > (el.textContent ?? "").trim().length + 10;
            if (inline) continue;
            // Checkboxes/radios count through their whole label.
            const target = (el instanceof HTMLInputElement && (el.type === "checkbox" || el.type === "radio")) ? el.closest("label") ?? el : el;
            const t = target.getBoundingClientRect();
            if (t.height < min - 0.5 || t.width < min - 0.5) {
              out.push(`${el.tagName.toLowerCase()} "${(el.getAttribute("aria-label") ?? el.textContent ?? "").trim().slice(0, 40)}" ${Math.round(t.width)}x${Math.round(t.height)}`);
            }
          }
          return out;
        }, MIN);
        failures.push(...small.map((s) => `${tab}: ${s}`));
        await page.screenshot({ path: `${process.env.TOYOTASCAN_QA_PREVIEWS ?? "../../output/previews"}/touch-${d.name}-${tab.split(" ")[0].toLowerCase()}.png`, fullPage: true });
      }
      expect(failures, failures.join("\n")).toEqual([]);

      // Tap interactions: open a block, the signal drawer and close it.
      await page.getByRole("tab", { name: "Hybrid battery" }).tap();
      await page.getByRole("button", { name: /^Block 3: / }).tap();
      await expect(page.getByRole("button", { name: /^Block 3: / })).toHaveAttribute("aria-pressed", "true");
      await page.getByRole("tab", { name: "Overview" }).tap();
      await page.getByRole("button", { name: /^Coolant: / }).first().tap();
      await expect(page.getByRole("dialog")).toBeVisible();
      await page.getByRole("button", { name: "Close details" }).tap();
      await expect(page.getByRole("dialog")).toHaveCount(0);
      const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
      expect(overflow).toBeLessThanOrEqual(0);
      await stopCurrent(page);
    });
  });
}
