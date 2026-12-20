import type { EventWindow } from "../generated/event-evidence";

type Segment = { connection_epoch: number; start_ns: number; end_ns: number };

/** Seed only observed bounds in the same epoch. Empty early-stop events cannot
 * become cases, and requested prehistory is never substituted for captured time. */
export function eventInterval(event: EventWindow, segments: Segment[]) {
  const segment = segments.find(s => s.connection_epoch === event.connection_epoch);
  if (!segment) return null;
  const start_ns = Math.max(event.start_ns, segment.start_ns);
  const end_ns = Math.min(event.end_ns, segment.end_ns);
  return end_ns > start_ns ? { connection_epoch: event.connection_epoch, start_ns, end_ns } : null;
}

export function secondsInput(ns: number) {
  return (ns / 1e9).toFixed(9).replace(/\.?0+$/, "") || "0";
}
