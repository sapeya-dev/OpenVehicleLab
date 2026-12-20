import { useEffect, useState } from "react";
import { useApp, useLive } from "../context";
import { age } from "../format";
import { Badge } from "./ui";

export function modeText(mode: string | undefined): { label: string; tone: "amber" | "blue" | "muted" | "green" } {
  switch (mode) {
    case "simulation": return { label: "SIMULATION", tone: "amber" };
    case "replay": return { label: "REPLAY", tone: "blue" };
    case "host_polling": return { label: "LIVE VEHICLE", tone: "green" };
    default: return { label: "NO SESSION", tone: "muted" };
  }
}

export function Header() {
  const { caps } = useApp();
  const st = useLive();
  const [now, setNow] = useState(Date.now());
  useEffect(() => {
    const t = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(t);
  }, []);
  const ses = st.status?.session;
  const active = ses && (ses.state === "running" || ses.state === "starting");
  const mode = modeText(active || ses ? ses?.mode : undefined);
  const conn = st.conn === "open" ? (active ? (ses?.mode === "simulation" ? (ses.connected ? "Simulator connected" : "Simulator reconnecting") : "Replaying file") : "Idle")
    : st.conn === "unauthorized" ? "Not authorized" : "Backend disconnected";
  // Age of the last *valid* reading: batches that only carry stale events must not look fresh.
  const lastData = st.lastValidAt;
  const dataAge = active ? age(lastData, now) : ses ? `${ses.state}` : "—";
  // Recency alone can mislead: right after a disconnect the last value is seconds old but already stale.
  const anyCurrent = Object.values(st.latest).some((m) => m.quality === "valid");
  const linkDown = ses?.mode === "simulation" && ses.connected === false;
  const noneCurrent = active && (!anyCurrent || linkDown);
  const someStale = active && Object.values(st.latest).some((m) => m.quality === "stale" || m.quality === "missing");
  const dataOld = active && ses?.mode !== "replay" && (noneCurrent || someStale || lastData == null || now - lastData > 5000);
  const evidence = caps?.profile_kind === "simulation" ? "Synthetic data — not vehicle evidence" : caps?.vehicle_evidence ?? "";
  return (
    <header className="app-header">
      <div className="brand-block">
        <div className="brand">ToyotaScan · 2010 Camry Hybrid</div>
        <h1>Vehicle health</h1>
        <div className="meta">
          {ses ? <>Session {ses.id}{ses.scenario ? ` · scenario ${ses.scenario}` : ""}{ses.source_session ? ` · from ${ses.source_session}` : ""}</> : "No session — start a simulation or replay in Sessions"}
        </div>
      </div>
      <div className="status-badges" role="status" aria-label="Session status">
        <Badge tone={mode.tone} title="Data source mode">{mode.label}</Badge>
        <Badge tone={st.conn !== "open" ? "red" : !active ? "muted" : ses?.mode === "simulation" && !ses.connected ? "amber" : "green"}>{conn}</Badge>
        <Badge tone={ses?.recording && active && !noneCurrent ? "green" : "muted"}>{ses?.recording ? (active ? (noneCurrent ? "Recording (no new readings)" : "Recording") : "Recorded") : "Not recording"}</Badge>
        <Badge tone={dataOld ? "amber" : "muted"} title="Time since the last valid reading reached this page">{ses?.mode === "replay" && active ? "Recorded data" : noneCurrent ? "No current readings" : someStale ? "Some readings not current" : `Last valid reading: ${dataAge}`}</Badge>
        {evidence && <span className="evidence-note">{evidence}</span>}
      </div>
    </header>
  );
}
