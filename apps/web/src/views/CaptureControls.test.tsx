import { afterEach, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { AppContext, type AppContextValue } from "../context";
import { DEFAULT_SETTINGS } from "../format";
import { ApiError, type SessionStatus } from "../api";
import { CaptureControls } from "./CaptureControls";

afterEach(() => { cleanup(); sessionStorage.clear(); });

it("retains the operator's chosen plan when the newly started session replaces the previous panel", async () => {
  const plans = ["battery-thermal-investigation", "engine-warmup"].map(plan_id => ({
    plan_id, title: plan_id, version: "1", purpose: "Synthetic test", review: "Test fixture", problems: [],
    groups: [{ name: "thermal", signals: ["engine.coolant_temperature"], base_rate_hz: .5, min_rate_hz: .25 }],
    event_window: { pre_s: 20, post_s: 60 },
  }));
  const get = vi.fn(async (path: string) => path.endsWith("capture-plans") ? { plans }
    : path.endsWith("capture-status") ? { capture: null } : { mode: "simulation", pending: [], events: [] });
  const context = { api: { get }, notify: vi.fn(), goTo: vi.fn(), catalog: [], settings: DEFAULT_SETTINGS } as unknown as AppContextValue;
  const view = (session?: SessionStatus) => <AppContext.Provider value={context}>
    <CaptureControls key={session?.id ?? "idle"} session={session} />
  </AppContext.Provider>;
  const result = render(view());
  await screen.findByRole("option", { name: "engine-warmup" });
  fireEvent.change(screen.getByRole("combobox", { name: "Capture plan" }), { target: { value: "engine-warmup" } });
  result.rerender(view({ id: "new-session", state: "running", mode: "simulation", recording: "new-session.jsonl", connected: true,
    error: null, started_utc: "2026-01-01T00:00:00Z" }));
  await waitFor(() => expect((screen.getByRole("combobox", { name: "Capture plan" }) as HTMLSelectElement).value).toBe("engine-warmup"));
  expect(sessionStorage.getItem("toyotascan-capture-plan")).toBe("engine-warmup");
});

it("retries terminal evidence after a stopping session temporarily rejects reads", async () => {
  let phase = "running";
  const get = vi.fn(async (path: string) => {
    if (path.endsWith("capture-plans")) return { plans: [] };
    if (path.endsWith("capture-status")) return { capture: null };
    if (phase === "stopping") throw new ApiError(409, "acquisition changed or is stopping");
    return { mode: phase === "running" ? "simulation" : "recorded", pending: [], events: [] };
  });
  const context = { api: { get }, notify: vi.fn(), goTo: vi.fn(), catalog: [], settings: DEFAULT_SETTINGS } as unknown as AppContextValue;
  const session: SessionStatus = { id: "closing-session", state: "running", mode: "simulation", recording: "closing-session.jsonl",
    connected: true, error: null, started_utc: "2026-01-01T00:00:00Z" };
  const view = () => <AppContext.Provider value={context}><CaptureControls session={{ ...session, state: phase }} /></AppContext.Provider>;
  const result = render(view());
  await screen.findByText("No events captured in this session yet.");
  phase = "stopping"; result.rerender(view());
  await screen.findByText("Capture status unavailable");
  expect(screen.queryByRole("button", { name: "Review recorded events" })).toBeNull();
  phase = "finished"; result.rerender(view());
  await screen.findByText("No events captured in this session yet.");
  expect(screen.queryByText("Capture status unavailable")).toBeNull();
  expect(screen.getByRole("button", { name: "Review recorded events" })).toBeTruthy();
});
