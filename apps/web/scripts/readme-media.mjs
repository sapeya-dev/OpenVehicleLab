// Regenerate the README images from the built dashboard and synthetic demos.
//
//   ./dev bootstrap                              (once; provides .venv and Chromium)
//   node apps/web/scripts/readme-media.mjs       (from the repository root)
//   node apps/web/scripts/readme-media.mjs codes card   (only some images)
//
// Every image shows simulator output. Never point this at a real recording:
// screenshots can expose identifying details. The GIF needs Pillow for python3.
import { chromium } from "@playwright/test";
import { execFile, spawn } from "node:child_process";
import { mkdtempSync, mkdirSync, readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { promisify } from "node:util";

const run = promisify(execFile);
const root = resolve(import.meta.dirname, "../../..");
const out = process.env.README_MEDIA_OUT ?? join(root, "docs/assets");
const bin = name => join(root, ".venv/bin", name);
const work = mkdtempSync(join(tmpdir(), "readme-media-"));
const sleep = ms => new Promise(r => setTimeout(r, ms));
process.env.PLAYWRIGHT_BROWSERS_PATH ??= join(root, ".venv/playwright");

/** Serve one sessions folder, open the dashboard, and always stop the server. */
async function dashboard(browser, port, sessions, scheme, fn) {
  const server = spawn(bin("toyotascan"), ["serve", "--port", String(port), "--sessions", sessions], { stdio: "ignore" });
  const url = `http://127.0.0.1:${port}/`;
  const page = await browser.newPage({ viewport: { width: 1280, height: 900 }, deviceScaleFactor: 1.5, colorScheme: scheme });
  try {
    for (let i = 0; ; i++) {
      try { await fetch(url); break; } catch (e) { if (i > 60) throw e; await sleep(250); }
    }
    page.setDefaultTimeout(20_000);
    await page.goto(url);
    await page.addStyleTag({ content: ".tabs-bar{position:static!important}.toast{visibility:hidden!important}" });
    await fn(page);
  } finally { await page.close(); server.kill(); }
}
const tab = (page, name) => page.getByRole("tab", { name, exact: true }).click();
const panel = (page, title) => page.locator(".panel").filter({ has: page.getByRole("heading", { name: title, exact: true }) }).last();
const virtualTime = async page => page.evaluate(async () => {
  const token = document.querySelector('meta[name="toyotascan-token"]').content;
  const r = await fetch("/api/v1/status", { headers: { "X-ToyotaScan-Token": token } });
  return (await r.json()).session?.virtual_time_s ?? 0;
});
async function simulate(page, scenario, speed, seconds) {
  await tab(page, "Sessions");
  await page.getByLabel("Scenario").selectOption(scenario);
  await page.getByLabel("Speed").selectOption(String(speed));
  await page.getByLabel("Duration (s, optional)").fill(String(seconds));
  await page.getByRole("button", { name: "Start simulation" }).click();
}
/** Screenshot the area spanning several elements, with a small margin. */
async function span(page, locators, path) {
  await locators[0].scrollIntoViewIfNeeded();
  const boxes = await Promise.all(locators.map(l => l.evaluate(e => {
    const r = e.getBoundingClientRect();
    return { x: r.x + scrollX, y: r.y + scrollY, r: r.right + scrollX, b: r.bottom + scrollY };
  })));
  const x = Math.min(...boxes.map(b => b.x)) - 16, y = Math.min(...boxes.map(b => b.y)) - 16;
  await page.screenshot({ path, fullPage: true, clip: { x, y,
    width: Math.max(...boxes.map(b => b.r)) + 16 - x, height: Math.max(...boxes.map(b => b.b)) + 6 - y } });
}

async function drive(browser, port, scheme) {
  const demo = join(work, `drive-${scheme}`);
  await run(bin("python"), [join(root, "scripts/demo_drive_case.py"), demo], { cwd: root });
  await dashboard(browser, port, demo, scheme, async page => {
    await tab(page, "Drive review");
    const drives = page.getByRole("combobox", { name: "Recorded drive", exact: true });
    await drives.locator("option[value^=sim]").first().waitFor({ state: "attached" });
    await drives.selectOption(await drives.locator("option[value^=sim]").first().getAttribute("value"));
    await page.getByRole("button", { name: "Analyze drive", exact: true }).click();
    await page.getByRole("heading", { name: "Whole-drive context timeline" }).waitFor();
    if (scheme === "dark") await panel(page, "Whole-drive context timeline").screenshot({ path: join(out, "drive-timeline.png") });
    await page.getByRole("combobox", { name: "Connection epoch", exact: true }).selectOption("2");
    const battery = page.getByRole("region", { name: "Battery investigation", exact: true });
    await battery.getByRole("button", { name: "Investigate battery", exact: true }).click();
    await battery.getByRole("combobox", { name: "Inspect block", exact: true }).selectOption("9");
    const surface = battery.locator(".battery-heat-surface"), box = await surface.boundingBox();
    await surface.click({ position: { x: box.width * 0.8, y: 8 * 25 + 12 } });   // inside the invented deviation
    await sleep(400);
    await span(page, [battery.locator(".battery-inspector"), battery.locator(".battery-legend")], join(out, `block-heatmap-${scheme}.png`));
  });
}

async function live(browser, port) {
  mkdirSync(join(work, "live")); mkdirSync(join(work, "frames"));
  await dashboard(browser, port, join(work, "live"), "dark", async page => {
    await simulate(page, "block_deviation", 5, 120);
    await tab(page, "Hybrid battery");
    while (await virtualTime(page) < 15) await sleep(100);
    for (let i = 0; await virtualTime(page) < 40; i++) {
      await span(page, [panel(page, "Block voltages"), panel(page, "Battery findings")], join(work, "frames", `${String(i).padStart(3, "0")}.png`));
      await sleep(60);
    }
  });
  await run("python3", ["-c", `
import glob, sys
from PIL import Image
frames = [Image.open(p).convert("RGB") for p in sorted(glob.glob(sys.argv[1] + "/*.png"))]
h = max(f.height for f in frames); w = frames[0].width; size = (1100, round(h * 1100 / w))
canvas = []
for f in frames:
    c = Image.new("RGB", (w, h), f.getpixel((1, 1))); c.paste(f, (0, 0)); canvas.append(c.resize(size, Image.LANCZOS))
# Build the palette from every frame so the brief amber highlight survives.
sheet = Image.new("RGB", (size[0], size[1] * len(canvas)))
for i, c in enumerate(canvas): sheet.paste(c, (0, size[1] * i))
palette = sheet.quantize(128, method=Image.Quantize.FASTOCTREE)
canvas = [c.quantize(palette=palette, dither=Image.Dither.NONE) for c in canvas]
canvas[0].save(sys.argv[2], save_all=True, append_images=canvas[1:], duration=[160] * (len(canvas) - 1) + [1500], loop=0, optimize=True)
`, join(work, "frames"), join(out, "block-sag.gif")]);
}

async function codes(browser, port) {
  mkdirSync(join(work, "codes"));
  await dashboard(browser, port, join(work, "codes"), "dark", async page => {
    await simulate(page, "stored_dtcs", 5, 120);
    await tab(page, "Diagnostics");
    await page.getByRole("button", { name: "Read fault codes", exact: true }).click();
    await page.getByText("P0A80").first().waitFor();
    await sleep(1000);
    await panel(page, "Fault codes by ECU").screenshot({ path: join(out, "fault-codes.png") });
  });
}

/** 1280x640 card for the repository's social preview setting. */
async function card(browser) {
  const image = readFileSync(join(out, "block-heatmap-dark.png")).toString("base64");
  const page = await browser.newPage({ viewport: { width: 1280, height: 640 } });
  await page.setContent(`<style>
    body{margin:0;width:1280px;height:640px;overflow:hidden;background:#0a0f1a;color:#f2f6fb;font-family:system-ui,"Segoe UI",sans-serif}
    main{padding:56px 64px} h1{font-size:68px;line-height:1;margin:0 0 18px;letter-spacing:-.02em} p{font-size:29px;line-height:1.35;margin:0;color:#b4c3d6;max-width:1080px}
    div{position:absolute;left:64px;top:250px;width:1152px;height:390px;overflow:hidden;border-radius:12px 12px 0 0;border:1px solid #2a3b52}
    img{width:1152px;margin-top:-146px}
    </style><main><h1>OpenVehicleLab</h1><p>Open-source car diagnostics that shows its evidence. Explore a simulated hybrid on your laptop, no scanner needed.</p></main>
    <div><img src="data:image/png;base64,${image}"></div>`);
  await page.locator("img").evaluate(i => i.decode());
  await page.screenshot({ path: join(out, "social-preview.png") });
  await page.close();
}

mkdirSync(out, { recursive: true });
const browser = await chromium.launch();
try {
  const all = {
    "heatmap-dark": () => drive(browser, 8821, "dark"), "heatmap-light": () => drive(browser, 8822, "light"),
    sag: () => live(browser, 8823), codes: () => codes(browser, 8824), card: () => {},
  };
  const names = process.argv.slice(2);
  const unknown = names.filter(n => !(n in all));
  if (unknown.length) throw new Error(`Unknown image ${unknown.join(", ")}; choose from ${Object.keys(all).join(", ")}`);
  const failed = (await Promise.allSettled((names.length ? names : Object.keys(all)).map(n => all[n]()))).filter(r => r.status === "rejected");
  for (const f of failed) console.error(f.reason);
  if (failed.length) process.exitCode = 1; else await card(browser);
} finally { await browser.close(); rmSync(work, { recursive: true, force: true }); }
