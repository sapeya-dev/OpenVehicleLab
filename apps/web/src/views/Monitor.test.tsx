import { afterEach, expect, it, vi } from "vitest";
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { AppContext, type AppContextValue } from "../context";
import { DEFAULT_SETTINGS } from "../format";
import { Monitor, plot } from "./Monitor";

afterEach(() => { cleanup(); vi.useRealTimers(); });
const data = {
  source: "external_recording", started_utc: "2020-01-01T00:00:00.000Z", epoch: 1, state: "provisional",
  elapsed_ms: 2000, end_ms: 1000,
  traces: [{ pid: "05", freshness_ms: 2000, samples: [{ at_ms: 1000, value: 25 }] }],
};
function mount(raw: () => Promise<unknown>) {
  const context = { api: { raw }, settings: DEFAULT_SETTINGS } as unknown as AppContextValue;
  return render(<AppContext.Provider value={context}><Monitor /></AppContext.Provider>);
}
it("expires while waiting, never overlaps requests and cancels on unmount", async () => {
  vi.useFakeTimers();
  const raw = vi.fn().mockResolvedValueOnce({ json: async () => data }).mockReturnValue(new Promise(() => {}));
  const view = mount(raw);
  await act(() => vi.advanceTimersByTimeAsync(0));
  expect(screen.getByText("25")).toBeDefined();
  fireEvent.click(screen.getByRole("button", { name: "°F" }));
  expect(screen.getByText("77")).toBeDefined();
  await act(() => vi.advanceTimersByTimeAsync(2100));
  expect(screen.getByText("No fresh samples")).toBeDefined();
  expect(screen.queryByText("77")).toBeNull();
  expect(raw).toHaveBeenCalledTimes(2);
  view.unmount();
  expect(raw.mock.calls[1][1].signal.aborted).toBe(true);
});
it("clears after a read error and recovers only as recorded history", async () => {
  vi.useFakeTimers();
  const raw = vi.fn().mockResolvedValueOnce({ json: async () => data }).mockRejectedValueOnce(Error())
    .mockResolvedValue({ json: async () => ({ ...data, state: "sealed" }) });
  mount(raw);
  await act(() => vi.advanceTimersByTimeAsync(1000));
  expect(screen.getByRole("alert")).toBeDefined();
  expect(screen.queryByText("25")).toBeNull();
  await act(() => vi.advanceTimersByTimeAsync(1000));
  expect(screen.getByText("Last recorded")).toBeDefined();
  expect(screen.getByText("25")).toBeDefined();
});
it("leaves gaps for invalid and expired readings", () => {
  const { points } = plot({ pid: "0C", freshness_ms: 2000,
    samples: [0, 500, 2500, 2600, 2800].map(at_ms => ({ at_ms, value: at_ms === 2600 ? null : 0 })) }, 2800);
  expect(points.map(p => p.move)).toEqual([true, false, true, true]);
});
