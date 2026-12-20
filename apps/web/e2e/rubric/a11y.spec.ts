// Rubric dimension A: accessibility.
import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import { stopCurrent } from "../helpers";
import { metric, overflow, setSettings, startSim, tab, TABS, waitVirtual } from "./lib";

test.beforeEach(async ({ page }) => { await page.goto("/"); });
test.afterEach(async ({ page }) => { await stopCurrent(page); await page.evaluate(() => localStorage.clear()); });

async function axe(page: Page, where: string, out: string[]) {
  const r = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"]).analyze();
  for (const v of r.violations.filter((v) => v.impact === "serious" || v.impact === "critical")) {
    out.push(`${where}: ${v.id} (${v.impact}) ×${v.nodes.length} — ${v.nodes.slice(0, 2).map((n) => n.target.join(" ")).join(" | ")}`);
  }
}

for (const theme of [{ theme: "light", contrast: false }, { theme: "dark", contrast: false }, { theme: "light", contrast: true }]) {
  const label = `${theme.theme}${theme.contrast ? "+contrast" : ""}`;
  test(`A1 no serious or critical axe violations (${label})`, async ({ page }) => {
    await setSettings(page, theme);
    await startSim(page, "block_deviation", 20);
    await waitVirtual(page, 60);
    const out: string[] = [];
    for (const t of TABS) { await tab(page, t); await page.waitForTimeout(150); await axe(page, t, out); }
    await tab(page, "Overview");
    await page.getByRole("button", { name: /^Coolant: / }).click();
    await expect(page.getByRole("dialog")).toBeVisible();
    await axe(page, "signal drawer", out);
    await page.keyboard.press("Escape");
    await page.getByRole("button", { name: "Glance view" }).click();
    await axe(page, "glance", out);
    metric(test.info(), "violations", out.length);
    expect(out, out.join("\n")).toEqual([]);
  });
}

test("A1 no serious or critical axe violations with no session", async ({ page }) => {
  await stopCurrent(page);
  const out: string[] = [];
  for (const t of TABS) { await tab(page, t); await axe(page, `${t} (empty)`, out); }
  expect(out, out.join("\n")).toEqual([]);
});

test("A2 keyboard reach, visible focus, Escape closes the drawer", async ({ page }) => {
  await startSim(page, "block_deviation", 20);
  await waitVirtual(page, 30);
  const missing: string[] = [];
  let focused = 0;
  for (const t of TABS) {
    await tab(page, t);
    await page.locator("main").focus();
    for (let i = 0; i < 25; i++) {
      await page.keyboard.press("Tab");
      const info = await page.evaluate(() => {
        const el = document.activeElement as HTMLElement | null;
        if (!el || el === document.body) return null;
        const cs = getComputedStyle(el);
        const ring = (cs.outlineStyle !== "none" && parseFloat(cs.outlineWidth) > 0) || (cs.boxShadow && cs.boxShadow !== "none");
        return { ring, name: `${el.tagName.toLowerCase()} "${(el.getAttribute("aria-label") ?? el.textContent ?? "").trim().slice(0, 40)}"` };
      });
      if (!info) break;
      focused++;
      if (!info.ring) missing.push(`${t}: ${info.name}`);
    }
  }
  metric(test.info(), "focus stops checked", focused);
  expect([...new Set(missing)], [...new Set(missing)].join("\n")).toEqual([]);
  // Tabs by arrow keys, drawer by keyboard.
  await tab(page, "Overview");
  await page.getByRole("tab", { name: "Overview" }).focus();
  await page.keyboard.press("ArrowRight");
  await expect(page.getByRole("tab", { name: "Engine" })).toHaveAttribute("aria-selected", "true");
  await tab(page, "Overview");
  await page.getByRole("button", { name: /^Coolant: / }).focus();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("dialog")).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await expect(page.getByRole("button", { name: /^Coolant: / })).toBeFocused();
});

test("A3 reduced motion is respected", async ({ page }) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
  await startSim(page, "normal", 20);
  await waitVirtual(page, 5);
  const offenders: string[] = [];
  for (const t of TABS) {
    await tab(page, t);
    offenders.push(...await page.evaluate((t) => {
      const sec = (v: string) => Math.max(...v.split(",").map((x) => x.trim().endsWith("ms") ? parseFloat(x) / 1000 : parseFloat(x) || 0));
      const out: string[] = [];
      for (const el of Array.from(document.querySelectorAll<HTMLElement>("body *"))) {
        const cs = getComputedStyle(el);
        if (sec(cs.transitionDuration) > 0.01 || (cs.animationName !== "none" && sec(cs.animationDuration) > 0.01)) out.push(`${t}: ${el.className || el.tagName}`);
      }
      return out;
    }, t));
  }
  expect([...new Set(offenders)], [...new Set(offenders)].slice(0, 10).join("\n")).toEqual([]);
});

test("A4 text at 200% stays usable", async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 900 });
  await startSim(page, "block_deviation", 20);
  await waitVirtual(page, 30);
  const issues: string[] = [];
  for (const t of TABS) {
    await tab(page, t);
    await page.evaluate(() => { document.documentElement.style.fontSize = "200%"; });
    await page.waitForTimeout(100);
    const o = await overflow(page);
    if (o > 1) issues.push(`${t}: horizontal overflow ${o}px`);
    const clipped = await page.evaluate(() => Array.from(document.querySelectorAll<HTMLElement>(".kpi-value, .badge, .tab, .button"))
      .filter((e) => e.offsetParent && e.scrollWidth > e.clientWidth + 1).map((e) => e.textContent?.trim().slice(0, 30)));
    for (const c of clipped) issues.push(`${t}: clipped "${c}"`);
  }
  expect(issues, issues.join("\n")).toEqual([]);
});

test("A5 charts and colour-coded states carry text", async ({ page }) => {
  await startSim(page, "missing_block_15", 20);
  await waitVirtual(page, 10);
  const problems: string[] = [];
  for (const t of TABS) {
    await tab(page, t);
    problems.push(...await page.evaluate((t) => {
      const out: string[] = [];
      document.querySelectorAll("figure.chart").forEach((f) => { if (!f.getAttribute("aria-label")) out.push(`${t}: chart without name`); });
      document.querySelectorAll(".badge").forEach((b) => { if (!b.textContent?.trim()) out.push(`${t}: empty badge`); });
      document.querySelectorAll(".block").forEach((b) => { if (!b.getAttribute("aria-label")) out.push(`${t}: block without label`); });
      return out;
    }, t));
  }
  expect(problems, problems.join("\n")).toEqual([]);
});
