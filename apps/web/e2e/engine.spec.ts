import { expect, test } from "@playwright/test";
import { api, startViaUi, stopCurrent, waitFinished } from "./helpers";
import { WORKSPACE_STORAGE } from "../src/views/workspaceView";
import type { InvestigationCatalogue } from "../src/generated/investigation-catalogue";

test("engine evidence stays inside the selected epoch and pinned case span", async ({ page }) => {
  await page.goto("/");
  await stopCurrent(page);
  await startViaUi(page, "disconnect", 20, 40);
  await waitFinished(page);
  const sid = (await (await api(page, "/api/v1/status")).json()).session.id;
  await page.getByRole("tab", { name: "Drive review" }).click();
  await page.getByLabel("Recorded drive").selectOption(sid);
  await page.getByRole("button", { name: "Analyze drive" }).click();
  const engine = page.getByRole("region", { name: "Engine operation and warm-up" });
  const analyze = engine.getByRole("button", { name: "Analyze engine" });
  const summary = engine.getByText(/Operating time/);
  await analyze.click();
  await expect(summary).toBeVisible();
  await expect(engine).toContainText("Calculated load is unavailable");
  await expect(engine.locator("svg")).toHaveCount(2);
  await page.getByLabel("Window start (s)").fill("3");
  await expect(summary).toHaveCount(0);
  await expect(analyze).toHaveCount(0);
  await page.getByLabel("Window end (s)").fill("34");
  await expect(analyze).toHaveCount(0);
  await page.getByLabel("Window end (s)").fill("11");
  const pending = page.waitForRequest(r => r.url().includes("/engine-investigation?"));
  let resume!: () => void;
  const gate = new Promise<void>(resolve => { resume = resolve; });
  await page.route("**/engine-investigation?*", async route => { await gate; await route.continue(); }, { times: 1 });
  await analyze.click();
  const req = await pending;
  await page.getByRole("combobox", { name: "Connection epoch", exact: true }).selectOption("2");
  resume();
  await req.response();
  await expect(summary).toHaveCount(0);
  await page.setViewportSize({ width: 820, height: 1180 });
  await page.getByLabel("Window start (s)").fill("30");
  await page.getByLabel("Window end (s)").fill("38");
  await analyze.click();
  await expect(summary).toBeVisible();
  await expect(engine).toContainText("Epoch 2 · 30.00–38.00 s");
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);

  const windows = [{ role: "comparison", connection_epoch: 1, start_ns: 3e9, end_ns: 11e9 },
    { role: "symptom", connection_epoch: 2, start_ns: 30e9, end_ns: 38e9 }].map(w => ({ ...w, session_id: sid, label: w.role }));
  const saved = await api(page, "/api/v1/cases", { method: "POST", body: {
    sessions: [sid], title: "Engine example", complaint: "What was observed while rotating?", windows } });
  expect(saved.status(), await saved.text()).toBe(201);
  const id = (await saved.json()).case_id;
  const base = "/api/v1/investigations";
  const library = await (await api(page, base + "/catalogue")).json() as InvestigationCatalogue;
  const a = library.origins.find(o => o.artifact.ref_id === id)!.artifact;
  const maintenance = await (await api(page, "/api/v1/maintenance/vehicles/" + encodeURIComponent(a.vehicle_ref))).json();
  const created = await api(page, base, { method: "POST", body: {
    origin: { kind: a.kind, ref_id: id, expected_sha256: a.sha256 },
    expected_maintenance_head_id: maintenance.ledger.head.head_id, actor: "Synthetic operator", reason: "Review engine context",
    draft: { title: "Engine review", question: "How much rotation did we observe?" },
  } });
  expect(created.status(), await created.text()).toBe(201);
  const v = await created.json();
  await page.evaluate(([key, value]) => sessionStorage.setItem(key, value), [WORKSPACE_STORAGE,
    JSON.stringify({ investigationId: v.ledger.head.investigation_id, revisionId: v.selected_revision_id, evidenceId: "$origin" })]);
  await page.getByRole("tab", { name: "Workspace", exact: true }).click();
  await analyze.click();
  await expect(summary).toBeVisible();
  await expect(engine).toContainText("8.00 s selected");
  const select = page.getByLabel("Recorded span");
  await select.selectOption({ index: 1 });
  await expect(summary).toHaveCount(0);
  await analyze.click();
  await expect(summary).toBeVisible();
  expect((await (await api(page, "/api/v1/cases/" + id)).json())).toEqual(await saved.json());
});
