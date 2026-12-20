import { useState } from "react";
import { useApp, useLive } from "../context";
import { reasonsText, seconds } from "../format";
import { dtcRows, identityReports, monitorReports, pidReports } from "../store";
import { Badge, Notice, Panel } from "../components/ui";

const SERVICES = [
  { key: "stored", label: "Stored (confirmed)" },
  { key: "pending", label: "Pending" },
  { key: "permanent", label: "Permanent" },
] as const;

export function Diagnostics() {
  const { api, caps, notify } = useApp();
  const st = useLive();
  const ses = st.status?.session;
  const canScan = !!ses && ses.mode === "simulation" && (ses.state === "running" || ses.state === "starting");
  const why = !ses ? "Start a session first." : ses.mode === "replay" ? "A replay re-decodes a file and never sends requests." : !canScan ? `Session is ${ses.state}.` : "";
  const [busy, setBusy] = useState<string | null>(null);
  const scans = caps?.scans ?? [];
  const has = (q: string) => scans.some((s) => s.query_id === q);

  const run = async (label: string, body: { preset?: "dtc" | "supported_pids"; queries?: string[] }) => {
    setBusy(label);
    try {
      const r = await api.scan(body);
      notify(`${label}: ${r.jobs.length} request(s) queued`);
    } catch (e) {
      notify(`${label} failed: ${(e as Error).message}`);
    } finally {
      setBusy(null);
    }
  };

  const dtcs = dtcRows(st);
  const ecus = Array.from(new Set(dtcs.map((d) => d.ecu_id))).sort();
  const mons = monitorReports(st);
  const pids = pidReports(st).sort((a, b) => a.base - b.base);
  const ids = identityReports(st);
  const idEvents = st.events.filter((e) => e.kind === "identity_checked" || e.kind === "identity_mismatch");

  return (
    <div className="view">
      <Panel title="Read from the vehicle" sub="Read-only requests from the reviewed profile. Clearing codes is not offered in this release.">
        <div className="button-row">
          <button type="button" className="button primary" disabled={!canScan || !!busy} onClick={() => run("Fault codes", { preset: "dtc" })}>Read fault codes</button>
          {has("obd.monitor_status") && <button type="button" className="button" disabled={!canScan || !!busy} onClick={() => run("Readiness", { queries: ["obd.monitor_status"] })}>Read readiness and MIL</button>}
          <button type="button" className="button" disabled={!canScan || !!busy} onClick={() => run("Supported PIDs", { preset: "supported_pids" })}>Discover supported PIDs</button>
          {has("ident.vin") && <button type="button" className="button" disabled={!canScan || !!busy} onClick={() => run("VIN", { queries: ["ident.vin"] })}
                                       title="The VIN is personal data; exports redact it by default">Read VIN</button>}
        </div>
        {why && <p className="muted">{why}</p>}
        {busy && <p className="muted" role="status">Requesting {busy}…</p>}
      </Panel>

      <div className="grid-2">
        <Panel title="Fault codes by ECU" sub="“No answer” is not the same as “no codes”.">
          {!dtcs.length ? <p className="muted">Not read this session, so the state is unknown.</p> : (
            <table className="table">
              <thead><tr><th>ECU</th><th>Type</th><th>Result</th><th>At</th></tr></thead>
              <tbody>
                {ecus.flatMap((ecu) => SERVICES.map((s) => {
                  const d = dtcs.find((x) => x.ecu_id === ecu && x.service === s.key);
                  let res;
                  if (!d) res = <span className="muted">not read</span>;
                  else if (d.quality !== "valid") res = <Badge tone="amber">No valid answer{d.quality_reasons?.length ? ` (${reasonsText(d.quality_reasons, false)})` : ""}</Badge>;
                  else if (!d.codes?.length) res = <span>Answered: no codes</span>;
                  else res = <span className="codes">{d.codes.map((c) => <code key={c} className="dtc">{c}</code>)}</span>;
                  return (
                    <tr key={`${ecu}-${s.key}`}>
                      <td>{ecu}</td><td>{s.label}</td><td>{res}</td>
                      <td className="num">{d ? seconds(d.timestamps.response_completed_monotonic_ns) : ""}</td>
                    </tr>
                  );
                }))}
              </tbody>
            </table>
          )}
          <p className="muted small">Codes are shown exactly as the ECU reported them. Meanings come from service information, not from this app.</p>
        </Panel>

        <Panel title="Readiness and MIL" sub="Mode 01 PID 01">
          {!mons.length ? <p className="muted">Not read this session, so the state is unknown.</p> : mons.map((m) => (
            <div key={m.ecu_id}>
              {m.quality !== "valid" ? <Notice tone="amber" title={`${m.ecu_id}: no valid answer`} /> : (
                <>
                  <div className="row-between">
                    <strong>{m.ecu_id}</strong>
                    <span>{m.mil_on ? <Badge tone="red">MIL commanded ON</Badge> : <Badge tone="green">MIL off</Badge>} <Badge tone="muted">{m.dtc_count ?? 0} stored</Badge></span>
                  </div>
                  <ul className="monitors">
                    {(m.monitors ?? []).map((x) => (
                      <li key={x.name}>
                        <span>{x.name.replace(/_/g, " ")}</span>
                        {!x.supported ? <span className="muted">not supported</span> : x.complete ? <Badge tone="green">complete</Badge> : <Badge tone="amber">not complete</Badge>}
                      </li>
                    ))}
                  </ul>
                  <p className="muted small">Incomplete monitors are normal after a battery disconnect or code clear; they complete during specific drive cycles.</p>
                </>
              )}
            </div>
          ))}
        </Panel>
      </div>

      <div className="grid-2">
        <Panel title="ECU identity" sub="Calibration IDs are checked against the profile at each connection">
          {!idEvents.length && !ids.length ? <p className="muted">No identity check yet.</p> : (
            <ul className="plain-list">
              {idEvents.slice(-6).map((e, i) => (
                <li key={i}>{e.kind === "identity_mismatch" ? <Badge tone="amber">Mismatch</Badge> : <Badge tone="green">Matches</Badge>} {e.detail}</li>
              ))}
              {ids.filter((r) => r.kind === "vin").map((r) => (
                <li key={`vin-${r.ecu_id}`}><Badge tone="muted">VIN</Badge> {r.values?.join(", ")} <span className="muted">(personal data — redacted in exports)</span></li>
              ))}
            </ul>
          )}
        </Panel>
        <Panel title="Supported PIDs" sub="Mode 01 discovery">
          {!pids.length ? <p className="muted">Not discovered this session.</p> : (
            <ul className="plain-list">
              {pids.map((p) => (
                <li key={`${p.ecu_id}-${p.base}`}>
                  <strong>{p.ecu_id}</strong> 0x{p.base.toString(16).padStart(2, "0").toUpperCase()}–0x{(p.base + 0x20).toString(16).toUpperCase()}:{" "}
                  {p.quality !== "valid" ? <Badge tone="amber">no valid answer</Badge> : (p.pids ?? []).map((x) => x.toString(16).padStart(2, "0").toUpperCase()).join(" ") || "none"}
                </li>
              ))}
            </ul>
          )}
        </Panel>
      </div>
    </div>
  );
}
