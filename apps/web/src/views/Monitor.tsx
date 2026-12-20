import { useEffect, useState } from "react";
import { useApp } from "../context";
import { Badge } from "../components/ui";
import { convertThreshold, display, type TempUnit } from "../format";
import type { VehicleMonitor, MonitorTrace, Pid, State } from "../generated/vehicle-monitor";
import "../monitor.css";

const channels: Record<Pid, [string, string]> = {
  "0D": ["Vehicle speed", "km/h"], "0C": ["Engine speed", "rpm"],
  "05": ["Coolant temperature", "degC"], "0F": ["Intake air temperature", "degC"],
};
const labels: Record<State, string> = {
  waiting: "Waiting for a recording", provisional: "Receiving provisional samples", stale: "No fresh samples",
  disconnected: "Recorder link closed", sealed: "Saved recording · Integrity verified", interrupted: "Incomplete recording",
};

export function MonitorHeader() {
  return <header className="app-header">
    <div className="brand-block"><div className="brand">ToyotaScan · Camry Hybrid 2010 profile</div>
      <h1>Recording monitor</h1><div className="meta">External recorder · Vehicle or emulator</div></div>
    <div className="status-badges"><Badge tone="blue">VIEWER ONLY</Badge><Badge tone="muted">Local file</Badge></div>
  </header>;
}

export function plot(trace: MonitorTrace, end: number) {
  const values = trace.samples.flatMap(s => s.value === null ? [] : [s.value]);
  const lo = Math.min(...values), hi = Math.max(...values);
  const span = Math.max(hi - lo, 1);
  let previous: number | undefined;
  const points = trace.samples.flatMap(({ at_ms: at, value }) => {
    if (value === null) { previous = undefined; return []; }
    const move = previous == null || at - previous >= trace.freshness_ms;
    previous = at;
    return [{ move, x: 5 + 490 * (1 - (end - at) / 60000), y: 45 - (value - (lo + hi) / 2) * 76 / span }];
  });
  return { points, lo, hi };
}

function Channel({ trace, data, elapsed, temp }: {
  trace: MonitorTrace; data: VehicleMonitor; elapsed: number; temp: TempUnit;
}) {
  const [name, unit] = channels[trace.pid];
  const latest = trace.samples.at(-1);
  const age = elapsed - (latest?.at_ms ?? 0);
  const saved = data.state === "sealed";
  const fresh = data.state === "provisional" && age >= 0 && age < trace.freshness_ms;
  const valid = latest?.value != null;
  const number = (n: number) => convertThreshold(n, unit, { temp }).toLocaleString("en-US", { maximumFractionDigits: 2 });
  const { points, lo, hi } = plot(trace, data.end_ms ?? 0);
  const label = !latest ? "No sample" : !valid ? "Invalid reply" : saved ? "Last recorded"
    : fresh ? (age / 1000).toFixed(1) + " s ago" : "Historical only";
  return <article className="mon-card">
    <div className="mon-line"><h3>{name}</h3><span>PID {trace.pid}</span></div>
    <div className="mon-line">
      <div className="mon-number">{latest?.value != null && (fresh || saved) ? number(latest.value) : "—"} <small>{display(null, unit, { temp }).unit}</small></div>
      <span>{label}</span>
    </div>
    <svg role="img" aria-label={name + " history, last minute of recording"} viewBox="0 0 500 90" preserveAspectRatio="none">
      <path d="M5 7H495M5 45H495M5 83H495M127.5 7V83M250 7V83M372.5 7V83" stroke="var(--line)" fill="none" />
      <path d={points.map(p => (p.move ? "M" : "L") + p.x + " " + p.y).join(" ")}
        fill="none" stroke="currentColor" strokeWidth="2.5" vectorEffect="non-scaling-stroke" />
      {points.map((p, i) => (p.move || !points[i + 1] || points[i + 1].move)
        && <circle key={i} cx={p.x} cy={p.y} r="3.5" fill="currentColor" />)}
    </svg>
    <div className="mon-line"><span>−60 s</span><span>{points.length ? "Min " + number(lo) + " · Max " + number(hi) : "No history"}</span>
      <span>File end</span></div>
  </article>;
}

export function Monitor() {
  const { api, settings } = useApp();
  const [temp, setTemp] = useState(settings.temp);
  const [snapshot, setSnapshot] = useState<{ data: VehicleMonitor; started: number } | null>();
  const [now, setNow] = useState(Date.now);
  useEffect(() => {
    let disposed = false, timer: number;
    const abort = new AbortController();
    async function poll() {
      const started = Date.now();
      const timeout = window.setTimeout(() => request.abort(), 3500);
      const request = new AbortController();
      const cancel = () => request.abort();
      abort.signal.addEventListener("abort", cancel);
      try {
        const res = await api.raw("/api/v1/vehicle-monitor", { signal: request.signal });
        const data: VehicleMonitor = await res.json();
        if (data.source !== "external_recording" || !Object.hasOwn(labels, data.state)) throw Error();
        if (!disposed) { setSnapshot({ data, started }); setNow(Date.now()); }
      } catch {
        if (!disposed) setSnapshot(null);
      } finally {
        window.clearTimeout(timeout);
        abort.signal.removeEventListener("abort", cancel);
        if (!disposed) timer = window.setTimeout(poll, 1000);
      }
    }
    void poll();
    const tick = window.setInterval(() => setNow(Date.now()), 250);
    return () => { disposed = true; abort.abort(); window.clearTimeout(timer); window.clearInterval(tick); };
  }, [api]);
  if (snapshot === null) return <div className="mon-info" role="alert">Recording unavailable or incompatible. Retrying automatically.</div>;
  if (!snapshot) return <div role="status">Checking the recording folder…</div>;
  const { data, started } = snapshot;
  const elapsed = (data.elapsed_ms ?? 0) + (now < started ? Infinity : now - started);
  const state = data.state === "provisional" && !data.traces?.some(t => {
    const last = t.samples.at(-1);
    return last?.value != null && elapsed - last.at_ms < t.freshness_ms;
  }) ? "stale" : data.state;
  const traces: MonitorTrace[] = data.traces?.length ? data.traces :
    (Object.keys(channels) as Pid[]).map(pid => ({ pid, freshness_ms: 0, samples: [] }));
  return <div className="stack mon">
    <div className="mon-info mon-line">
      <div><h2 role="status">{labels[state]}</h2>
        {data.started_utc ? <span>Started {data.started_utc.slice(0, 19).replace("T", " ")} UTC · Epoch {data.epoch} · File time +{((data.end_ms ?? 0) / 1000).toFixed(1)} s</span>
          : <span>This view updates automatically when the separate recorder writes samples.</span>}</div>
      <div className="vr-units" role="group" aria-label="Temperature display">
        {(["C", "F"] as const).map(t => <button key={t} aria-pressed={temp === t} onClick={() => setTemp(t)}>°{t}</button>)}
      </div>
    </div>
    <section aria-label="Recorded engine channels" className="mon-grid">
      {traces.map(t => <Channel key={t.pid} trace={t} data={data} temp={temp} elapsed={elapsed} />)}
    </section>
    <div className="mon-note">Mode 01 · Responder 7E8 · Each chart uses its own scale. Gaps mark missing or invalid samples.
      Recorder buffering can delay updates. This viewer cannot confirm a vehicle connection or assess battery health or combustion.</div>
  </div>;
}
