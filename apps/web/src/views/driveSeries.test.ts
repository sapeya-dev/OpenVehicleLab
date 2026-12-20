import { describe, expect, it } from "vitest";
import { comparisonOverlay } from "./driveSeries";

describe("case overlay", () => {
  it("aligns asynchronous observations without inventing data across a gap or beyond a window", () => {
    const [a, b] = comparisonOverlay([
      { label: "a", color: "--c1", xs: [0, 1, 2, 3, 4], ys: [0, 2, null, 6, 8] },
      { label: "b", color: "--c2", xs: [.5, 1.5, 2.5, 3.5, 4.5], ys: [1, 1, 1, 1, 1] },
    ]);
    expect(a.xs).toEqual(b.xs);
    const at = (time: number) => a.ys[a.xs.indexOf(time)];
    expect(at(.5)).toBe(1);
    expect(at(1.5)).toBeNull();
    expect(at(2.5)).toBeNull();
    expect(at(3.5)).toBe(7);
    expect(at(4.5)).toBeNull();
    expect(b.ys[0]).toBeNull();
  });
});
