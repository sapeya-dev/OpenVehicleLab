import { describe, expect, it } from "vitest";
import type { EventWindow } from "../generated/event-evidence";
import { eventInterval, secondsInput } from "./eventSelection";

const window = (changes = {}) => ({ connection_epoch: 2, start_ns: 10_000_000_001, end_ns: 20_000_000_002,
  requested_start_ns: -10_000_000_000, requested_end_ns: 40_000_000_000, ...changes }) as EventWindow;

describe("event selection", () => {
  it("seeds actual bounds in the matching epoch and preserves nanosecond boundaries", () => {
    const event = window();
    const selected = eventInterval(event, [{ connection_epoch: 1, start_ns: 0, end_ns: 100e9 },
      { connection_epoch: 2, start_ns: 0, end_ns: 25e9 }]);
    expect(selected).toEqual({ connection_epoch: 2, start_ns: event.start_ns, end_ns: event.end_ns });
    expect(Math.round(Number(secondsInput(selected!.start_ns)) * 1e9)).toBe(event.start_ns);
    expect(Math.round(Number(secondsInput(selected!.end_ns)) * 1e9)).toBe(event.end_ns);
    expect(secondsInput(0)).toBe("0");
    expect(secondsInput(100e9)).toBe("100");
  });
  it("never invents prehistory or a positive interval for an empty, foreign or disjoint event", () => {
    const segment = [{ connection_epoch: 2, start_ns: 15e9, end_ns: 18e9 }];
    expect(eventInterval(window(), segment)).toEqual({ connection_epoch: 2, start_ns: 15e9, end_ns: 18e9 });
    expect(eventInterval(window({ end_ns: 10_000_000_001 }), segment)).toBeNull();
    expect(eventInterval(window({ connection_epoch: 3 }), segment)).toBeNull();
    expect(eventInterval(window({ start_ns: 18e9 }), segment)).toBeNull();
  });
});
