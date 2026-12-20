import { expect, it } from "vitest";
import type { EngineInvestigation } from "../generated/engine-investigation";
import { matchesEngine } from "./EngineInvestigation";

const scope = { session_id: "drive", connection_epoch: 2, start_ns: 1000, end_ns: 2000 };
const source = { scope, sha: "a".repeat(64), configuration: "one" };
const data = { scope, method: "engine-operation-1", configuration: { epoch_id: "one", synthetic: true },
  health_claim_allowed: false, raw_sha256: source.sha } as EngineInvestigation;

it("rejects a different raw source, configuration or scope", () => {
  expect(matchesEngine(data, source)).toBe(true);
  expect(matchesEngine(data, { ...source, sha: "b".repeat(64) })).toBe(false);
  expect(matchesEngine(data, { ...source, configuration: "two" })).toBe(false);
  for (const change of [{ session_id: "other" }, { connection_epoch: 1 }, { start_ns: 999 }, { end_ns: 2001 }]) {
    expect(matchesEngine(data, { ...source, scope: { ...scope, ...change } })).toBe(false);
  }
});
