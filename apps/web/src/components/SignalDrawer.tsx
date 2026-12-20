import { useApp, useLive } from "../context";
import { age, display, QUALITY_TEXT, reasonsText } from "../format";
import { useSeries } from "../hooks";
import { Chart } from "./Chart";
import { Badge, Drawer, EvidenceLine } from "./ui";

const SYSTEM_NAME: Record<string, string> = { engine: "Engine", hv_battery: "Hybrid battery", vehicle: "Vehicle" };

export function SignalDrawer({ id, onClose }: { id: string | null; onClose: () => void }) {
  const { catalog, settings, theme } = useApp();
  const st = useLive();
  const info = id ? catalog.find((c) => c.id === id) : undefined;
  const m = id ? st.latest[id] : undefined;
  const unit = m?.unit ?? info?.unit ?? "";
  const d = display(m?.quality === "valid" ? m.value : null, unit, settings);
  const series = useSeries(id ? [{ id, label: info?.name ?? id, color: "--c1" }] : []);
  const q = m?.quality ?? "missing";
  return (
    <Drawer open={!!id} title={info?.name ?? id ?? ""} onClose={onClose}>
      <div className="drawer-value">
        <span className="kpi-number"><span className="kpi-value">{d.text}</span><span className="kpi-unit">{d.unit}</span></span>
        <Badge tone={q === "valid" ? "green" : q === "invalid" ? "red" : "muted"}>{QUALITY_TEXT[q] ?? q}</Badge>
      </div>
      {m?.reasons?.length ? <p className="muted">Reason: {reasonsText(m.reasons, settings.engineering)}</p> : null}
      <Chart title={info?.name ?? ""} unit={d.unit} series={series} theme={theme} height={200} />
      <dl className="facts">
        <dt>Evidence</dt><dd><EvidenceLine evidence={m?.evidence ?? info?.evidence} /></dd>
        <dt>Last update</dt><dd>{age(id ? st.receivedAt[id] : null)}</dd>
        <dt>System</dt><dd>{SYSTEM_NAME[info?.system ?? ""] ?? info?.system}</dd>
        <dt>ECU</dt><dd>{info?.ecu}</dd>
        {settings.engineering && <><dt>Query</dt><dd className="mono">{info?.query_id}</dd></>}
        <dt>Max rate</dt><dd>{info?.max_rate_hz ? `${info.max_rate_hz} Hz` : "on demand"}</dd>
        <dt>Stale after</dt><dd>{info?.freshness_ms ? `${info.freshness_ms / 1000} s without a valid value` : "—"}</dd>
        {settings.engineering && <><dt>Signal id</dt><dd className="mono">{id}</dd></>}
        {m && <><dt>Connection epoch</dt><dd>{m.epoch}</dd></>}
      </dl>
      <p className="muted small">Gaps in the chart are periods without a valid value. They are never filled in.</p>
    </Drawer>
  );
}
