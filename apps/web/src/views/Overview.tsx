import { useApp, useLive } from "../context";
import { attentionItems, sweepView } from "../store";
import { fmt } from "../format";
import { AttentionList, Badge, Notice, Panel, SignalTile } from "../components/ui";
import { modeText } from "../components/Header";

// Areas a person expects from a "vehicle health" app, and what this build
// can say about each. No overall health score: coverage is shown instead.
export const AREAS: { key: string; name: string; system?: string; tab?: string; reason?: string }[] = [
  { key: "engine", name: "Engine", system: "engine", tab: "engine" },
  { key: "battery", name: "Hybrid battery", system: "hv_battery", tab: "battery" },
  { key: "vehicle", name: "Vehicle motion", system: "vehicle", tab: "engine" },
  { key: "dtc", name: "Fault codes and readiness", tab: "diagnostics" },
  { key: "hybrid", name: "Hybrid system (inverter, MG1/MG2)", reason: "needs car-specific queries checked on this vehicle" },
  { key: "brakes", name: "Brakes and stability", reason: "needs service data and checks on this vehicle" },
  { key: "climate", name: "Climate, TPMS, body, EPS, SRS", reason: "not yet surveyed on this vehicle" },
];

export function Overview() {
  const { caps, catalog, goTo } = useApp();
  const st = useLive();
  const ses = st.status?.session;
  const items = attentionItems(st, catalog);
  const sv = sweepView(st);
  const mode = modeText(ses?.mode);
  const systems = caps?.systems ?? {};
  const latestSys = (sys: string) => Object.values(st.latest).filter((m) => m.signal_id.startsWith(sys + "."));
  const dtcRead = Object.values(st.reports).some((r) => r.record === "dtc_report");
  const word = ses?.mode === "replay" ? "recorded" : "current";  // a replay has no current readings

  return (
    <div className="view">
      {ses?.mode === "simulation" && (
        <Notice tone="amber" title="Simulation — synthetic data, not your vehicle">
          Scenario “{ses.scenario}”. Values come from the project simulator and are never evidence about a real car. Findings stay “assessment unknown”.
        </Notice>
      )}
      {ses?.mode === "replay" && (
        <Notice tone="blue" title={`Replay of recorded session ${ses.source_session}${caps?.profile_kind === "simulation" ? " (simulated data)" : ""}`}>
          Re-decoded from the file; nothing is sent to a vehicle. Values are what was recorded, not current readings.{caps?.profile_kind === "simulation" ? " The recording came from the simulator, so it is not evidence about a real car." : ""} File check: {ses.integrity === "verified" ? "unaltered since recording (this says nothing about accuracy)" : ses.integrity}.
        </Notice>
      )}
      {!ses && (
        <Notice tone="muted" title="No session running">
          Start a simulation or replay a recording in <button type="button" className="text-button" onClick={() => goTo("sessions")}>Sessions</button>.
          Live vehicle acquisition needs the WiCAN Pro adapter, which is not configured.
        </Notice>
      )}

      <div className="grid-2">
        <Panel title="Needs attention" sub={`${mode.label.toLowerCase()} · ${items.length} item${items.length === 1 ? "" : "s"}`}>
          <AttentionList items={items} empty={ses ? <>Nothing raised by the active rules. <strong>This is not a statement of mechanical health:</strong> coverage is limited (see Coverage).</> : "No data yet."} />
        </Panel>
        <Panel title="Coverage" sub="What this profile can read; there is no overall health score">
          <ul className="coverage">
            {AREAS.map((a) => {
              let state: { text: string; tone: "green" | "amber" | "muted" };
              if (a.reason) state = { text: "Not available", tone: "muted" };
              else if (a.key === "dtc") state = dtcRead ? { text: "Read this session", tone: "green" } : { text: "Not read yet", tone: "muted" };
              else if (!a.system || !systems[a.system]) state = { text: "Not in profile", tone: "muted" };
              else {
                const ms = latestSys(a.system);
                const valid = ms.filter((m) => m.quality === "valid").length;
                const idOff = a.system === "hv_battery" && st.events.some((e) => e.kind === "identity_mismatch" && /HV/i.test(e.detail ?? ""));
                state = !ms.length && idOff ? { text: "Switched off: identity mismatch", tone: "amber" }
                  : !ms.length ? { text: "Waiting for data", tone: "muted" }
                  : valid === ms.length ? { text: `${valid} signal${valid === 1 ? "" : "s"} ${word}`, tone: "green" }
                  : { text: `${valid}/${ms.length} ${word}`, tone: "amber" };
              }
              return (
                <li key={a.key}>
                  {a.tab ? <button type="button" className="coverage-link" onClick={() => goTo(a.tab!)}>{a.name}</button> : <span>{a.name}</span>}
                  <span className="coverage-state">
                    <Badge tone={state.tone}>{state.text}</Badge>
                    {a.reason && <span className="coverage-reason">{a.reason}</span>}
                  </span>
                </li>
              );
            })}
          </ul>
        </Panel>
      </div>

      <div className="kpis">
        <SignalTile id="engine.coolant_temperature" label="Coolant" />
        <SignalTile id="engine.speed_rpm" label="Engine speed" />
        <SignalTile id="hv_battery.soc" label="Battery state of charge" note="Charge level, not battery health" />
        <button type="button" className="kpi" onClick={() => goTo("battery")} data-quality={sv.complete ? "valid" : "missing"}
                aria-label={`Block voltage spread: ${sv.spread != null ? fmt(sv.spread, "V") + " V" : "—"}, ${sv.complete ? "Complete sweep" : sv.stale ? "Stale — sweep not current" : st.sweep ? "Incomplete sweep" : "No data"}${sv.min ? `, lowest #${sv.min.n}` : ""}. Open battery`}>
          <span className="kpi-label">Block voltage spread</span>{" "}
          <span className="kpi-number"><span className="kpi-value">{sv.spread != null ? fmt(sv.spread, "V") : "—"}</span>{sv.spread != null && <> <span className="kpi-unit">V</span></>}</span>{" "}
          <span className="kpi-state">
            {sv.complete ? <Badge tone="green">Complete sweep</Badge> : sv.stale ? <Badge tone="muted">Stale — sweep not current</Badge>
              : <Badge tone={st.sweep ? "amber" : "muted"}>{st.sweep ? "Incomplete sweep" : "No data"}</Badge>}{" "}
            {sv.min && <span className="tag">lowest #{sv.min.n}</span>}
          </span>
        </button>
      </div>

      <div className="kpis">
        <SignalTile id="vehicle.speed_kph" label="Vehicle speed" />
        <SignalTile id="hv_battery.current" label="Battery current" note="Positive = discharge" />
        <SignalTile id="hv_battery.temperature.TB1" label="Battery temp TB1" />
        <SignalTile id="engine.intake_air_temperature" label="Engine intake air" />
      </div>
    </div>
  );
}
