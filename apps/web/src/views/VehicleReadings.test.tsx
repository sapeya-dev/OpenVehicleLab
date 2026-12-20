import { afterEach, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { AppContext, type AppContextValue } from "../context";
import { DEFAULT_SETTINGS } from "../format";
import { VehicleReadings } from "./VehicleReadings";

afterEach(cleanup);
const time = "2020-01-01T01:02:03.123-10:00";
function fixture() {
  return {
    source: "recorded_vehicle", live: false, captured_at: time, raw_sha256: "a".repeat(64),
    voltage_v: 13, elm: "ELM327 v2.1", protocol: "ISO 15765-4 CAN 11-bit 500 kbit/s",
    supported_pids: { "7E8": ["04", "05", "0C", "0D", "0F"], "7EA": ["05", "0C", "0D", "0F"] },
    readings: ["0D", "0C", "05", "0F"].map((pid, i) => ({
      pid, received_at: time, unit: ["km/h", "rpm", "degC", "degC"][i],
      by_responder: { "7E8": [0, 800, 25, 10][i], "7EA": [0, 800, 26, 10][i] },
    })),
  };
}
function mount(get: () => Promise<unknown>) {
  const context = { api: { get }, settings: DEFAULT_SETTINGS } as unknown as AppContextValue;
  return render(<AppContext.Provider value={context}><VehicleReadings /></AppContext.Provider>);
}
it("shows recorded differences and temperatures without starting a session or averaging", async () => {
  const get = vi.fn(async () => fixture());
  mount(get);
  await screen.findByText("Readings differ");
  expect(screen.getByText("3 of 4 agree")).toBeDefined();
  const table = within(screen.getByRole("table", { name: "Recorded values by CAN response ID" }));
  expect(table.getByText("25 °C")).toBeDefined();
  expect(table.getByText("26 °C")).toBeDefined();
  fireEvent.click(screen.getByRole("button", { name: "°F" }));
  expect(table.getByText("78.8 °F")).toBeDefined();
  expect(table.getByText("77 °F")).toBeDefined();
  fireEvent.click(screen.getByText(/Parameter guide/));
  expect(screen.getByText(/Calculated engine load/)).toBeDefined();
  expect(screen.getByText("Advertised")).toBeDefined();
  expect(get).toHaveBeenCalledExactlyOnceWith("/api/v1/vehicle-readings");
});
it.each(["synthetic", "live", "error"])("fails closed on %s", async (fault) => {
  mount(async () => {
    if (fault === "error") throw Error("failure");
    return { ...fixture(), ...(fault === "live" ? { live: true } : { source: "simulation" }) };
  });
  await screen.findByRole("alert");
  expect(screen.queryByRole("table")).toBeNull();
});
