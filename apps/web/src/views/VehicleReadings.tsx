import { useEffect, useState } from "react";
import { useApp, useLive } from "../context";
import { Badge, Notice, Panel } from "../components/ui";
import { display, type TempUnit } from "../format";
import type { RecordedVehicleSnapshot, VehicleReading, Pid } from "../generated/recorded-vehicle";
import "../vehicle.css";

const names: Record<Pid, string> = {
  "0D": "Vehicle speed", "0C": "Engine speed", "05": "Coolant temperature", "0F": "Intake air temperature",
};
// SAE J1979 Mode 01 names. A bitmap bit does not establish a decoded value.
const parameters: Record<string, string> = {
  ...names, "01": "Emissions monitor status", "03": "Fuel system status", "04": "Calculated engine load",
  "06": "Short-term fuel trim · bank 1", "07": "Long-term fuel trim · bank 1", "0E": "Ignition timing advance",
  "10": "Mass air flow", "11": "Throttle position", "13": "Oxygen sensors present",
  "15": "Oxygen sensor · bank 1, sensor 2", "1C": "OBD standard", "1F": "Engine run time",
  "20": "Next support range · 21–40 hex",
};
const icons: Record<Pid, string> = {
  "0D": "M3 18a10 10 0 1 1 18 0H3ZM12 14l5-6M6 12l1 1M12 6v2M18 12l-1 1",
  "0C": "M3 14a9 9 0 1 1 18 0M12 14l-4-5M4 18h16M8 21h8",
  "05": "M9 14V5a3 3 0 0 1 6 0v9a5 5 0 1 1-6 0ZM12 9v8M18 5h3M18 9h2",
  "0F": "M3 7h11a2.5 2.5 0 1 0-2.5-2.5M2 12h17a2.5 2.5 0 1 0-2.5-2.5M4 17h9a2 2 0 1 1-2 2",
};
const when = (time: string) => time.slice(11, 23);
const ids = ["7E8", "7EA"] as const;

export function VehicleHeader() {
  const session = useLive().status?.session;
  const running = session?.state === "running" || session?.state === "starting";
  return <header className="app-header">
    <div className="brand-block">
      <div className="brand">ToyotaScan · 2010 Camry Hybrid</div>
      <h1>Recorded vehicle readings</h1>
      <div className="meta">Stationary OBD-II check · Saved locally</div>
    </div>
    <div className="status-badges" role="status" aria-label="Recording source">
      <Badge tone="blue">VEHICLE CAPTURE</Badge><Badge tone="muted">Offline review</Badge>
      {running && <span>A separate {session.mode === "replay" ? "replay" : "simulation"} is running in Sessions.</span>}
    </div>
  </header>;
}

function value(row: VehicleReading, id: string, temp: TempUnit) {
  const n = row.by_responder[id];
  const unit = display(n, row.unit, { temp }).unit;
  const converted = row.unit === "degC" && temp === "F" ? n * 9 / 5 + 32 : n;
  return { number: converted.toLocaleString("en-US", { maximumFractionDigits: 2 }), unit };
}

function Summary({ row, temp }: { row: VehicleReading; temp: TempUnit }) {
  const same = row.by_responder["7E8"] === row.by_responder["7EA"];
  const left = value(row, "7E8", temp);
  return <div className="vr-card">
    <div className="vr-label">
      <svg aria-hidden="true" viewBox="0 0 24 24" width="24" height="24" fill="none" stroke="currentColor"
        strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round"><path d={icons[row.pid]} /></svg>
      {names[row.pid]}
    </div>
    {same ? <div className="vr-reading">{left.number} <span>{left.unit}</span></div>
      : <div className="vr-difference">Readings differ</div>}
    <div className="vr-meta"><span>PID {row.pid}</span><time dateTime={row.received_at}>{when(row.received_at)}</time></div>
  </div>;
}

function Parameters({ data }: { data: RecordedVehicleSnapshot }) {
  const all = Array.from(new Set(Object.values(data.supported_pids).flat())).sort();
  return <details className="vr-source">
    <summary>Parameter guide · {all.length} advertised IDs</summary>
    <div className="vr-scroll">
      <table>
        <caption className="sr-only">Mode 01 support by responder</caption>
        <thead><tr><th scope="col">PID and parameter</th>{ids.map(id => <th key={id} scope="col">{id}</th>)}</tr></thead>
        <tbody>{all.map(pid => <tr key={pid}>
          <th scope="row"><code>{pid}</code> {parameters[pid] ?? "Name unavailable"}</th>
          {ids.map(id => <td key={id}>{!data.supported_pids[id].includes(pid) ? "—"
            : Object.hasOwn(names, pid) ? "Read" : "Advertised"}</td>)}
        </tr>)}</tbody>
      </table>
    </div>
    <p className="vr-note">A dash means this responder did not advertise the ID. Only entries marked Read have measurements in this capture.</p>
  </details>;
}

function Report({ data }: { data: RecordedVehicleSnapshot }) {
  const { settings } = useApp();
  const [temp, setTemp] = useState(settings.temp);
  const matches = data.readings.filter(r => r.by_responder["7E8"] === r.by_responder["7EA"]).length;
  const time = data.captured_at;
  return <>
    <div className="vr-heading">
      <div><div className="vr-kicker">WiCAN Pro · Mode 01</div>
        <h2>{time.slice(0, 10)} · {time.slice(11, 19)} <small>UTC{time.slice(23)}</small></h2>
      </div>
      <div className="vr-units" role="group" aria-label="Temperature display">
        {(["C", "F"] as const).map(t => <button key={t} aria-pressed={temp === t} onClick={() => setTemp(t)}>°{t}</button>)}
      </div>
    </div>
    <section className="vr-cards" aria-label="Recorded measurements">
      {data.readings.map(row => <Summary row={row} temp={temp} key={row.pid} />)}
    </section>
    <div className="vr-grid">
      <Panel title="Responder comparison" sub="Each row represents one request. Times use the recorded UTC offset."
        actions={<Badge tone={matches === 4 ? "blue" : "amber"}>{matches} of 4 agree</Badge>}>
        <div className="vr-scroll">
          <table><caption className="sr-only">Recorded values by CAN response ID</caption>
            <thead><tr><th scope="col">Measurement</th>{ids.map(id => <th scope="col" key={id}>{id}</th>)}</tr></thead>
            <tbody>{data.readings.map(row => <tr key={row.pid}>
              <th scope="row">{names[row.pid]}<small>{when(row.received_at)}</small></th>
              {ids.map(id => {
                const v = value(row, id, temp);
                return <td key={id}>{v.number} {v.unit}</td>;
              })}
            </tr>)}</tbody>
          </table>
        </div>
        <p className="vr-note">The IDs identify replies on the bus. Agreement alone cannot establish accuracy or vehicle health.</p>
      </Panel>
      <Panel title="Capture details">
        <dl className="vr-info">
          <div><dt>Interface</dt><dd>{data.elm}</dd></div>
          <div><dt>Adapter voltage</dt><dd>{data.voltage_v} V</dd></div>
          <div><dt>Protocol</dt><dd>{data.protocol}</dd></div>
        </dl>
        <h4>Advertised PIDs · 01–20 hex</h4>
        {ids.map(id => <div className="vr-pids" key={id}><strong>{id}</strong>
          <span>{data.supported_pids[id].map(pid => <code data-read={Object.hasOwn(names, pid)} key={pid}>{pid}</code>)}</span>
        </div>)}
        <p className="vr-note">The four highlighted PIDs were read. Support for other ranges was not checked.</p>
      </Panel>
    </div>
    <Notice tone="blue" title="What this snapshot covers">
      These readings were captured seconds apart. They cannot determine hybrid READY, battery condition or combustion quality.
    </Notice>
    <Parameters data={data} />
    <details className="vr-source"><summary>Verified recording · SHA-256</summary><code>{data.raw_sha256}</code>
      <p>The file matched the pinned hash when opened. The dashboard reads the saved file without contacting the adapter.</p>
    </details>
  </>;
}

export function VehicleReadings() {
  const { api } = useApp();
  const [data, setData] = useState<RecordedVehicleSnapshot | null>(null);
  const [error, setError] = useState(false);
  useEffect(() => {
    let current = true;
    api.get<RecordedVehicleSnapshot>("/api/v1/vehicle-readings").then(result => {
      if (result.source !== "recorded_vehicle" || result.live !== false) throw new Error("Unexpected source");
      if (current) setData(result);
    }).catch(() => { if (current) setError(true); });
    return () => { current = false; };
  }, [api]);
  return <div className="view vr">
    {error ? <Notice tone="red" title="Vehicle recording unavailable">Check the local capture and its pinned hash, then reopen this tab.</Notice>
      : data ? <Report data={data} /> : <p role="status">Verifying the recorded responses…</p>}
  </div>;
}
