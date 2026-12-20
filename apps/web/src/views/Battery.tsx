import { useState } from "react";
import { useApp, useLive } from "../context";
import { display, fmt, QUALITY_TEXT, reasonsText, seconds } from "../format";
import { useSeries } from "../hooks";
import { sweepView } from "../store";
import { Chart } from "../components/Chart";
import { Badge, Notice, Panel, SignalTile } from "../components/ui";
import { FindingsPanel } from "./Findings";

const THERMAL = [
  { id: "hv_battery.temperature.TB1", label: "TB1" },
  { id: "hv_battery.temperature.TB2", label: "TB2" },
  { id: "hv_battery.temperature.TB3", label: "TB3" },
  { id: "hv_battery.temperature.TB4", label: "TB4" },
  { id: "hv_battery.intake_temperature", label: "Battery intake" },
];

export function Battery() {
  const { settings, theme, openSignal } = useApp();
  const st = useLive();
  const sv = sweepView(st);
  const [selected, setSelected] = useState<number | null>(null);
  const sweep = st.sweep;
  const topoMismatch = sweep && sweep.declared_blocks != null && sweep.declared_blocks !== sweep.expected_blocks;
  const values = sv.blocks.map((b) => b.value).filter((v): v is number => v !== null);
  const lo = values.length ? Math.min(...values) : 0;
  const hi = values.length ? Math.max(...values) : 1;
  const floor = Math.min(lo - 0.05, hi - 0.4);
  const span = Math.max(hi - floor, 0.1);
  const sel = selected != null ? sv.blocks[selected - 1] : null;
  const selSeries = useSeries(sel ? [{ id: sel.id, label: `Block ${sel.n}`, color: "--c1" }] : []);
  const thermal = useSeries(THERMAL.map((t, i) => ({ id: t.id, label: t.label, color: `--c${i + 1}`, dash: t.id === "hv_battery.intake_temperature" })));
  const current = useSeries([{ id: "hv_battery.current", label: "Current", color: "--c3" }]);
  const soc = useSeries([{ id: "hv_battery.soc", label: "SOC", color: "--c2" }]);
  const tUnit = display(0, "degC", settings).unit;

  return (
    <div className="view">
      {topoMismatch && (
        <Notice tone="amber" title="Topology mismatch — not shown as a pack">
          The ECU reported {sweep!.declared_blocks} blocks but this profile expects {sweep!.expected_blocks}. Values are not compared or ranked until the profile matches the vehicle.
        </Notice>
      )}
      {sv.stale && !topoMismatch && (
        <Notice tone="muted" title="Battery sweep not current">
          The last block values predate a disconnect or have not been refreshed in time. They are not shown, compared or ranked until a new sweep arrives.
        </Notice>
      )}
      {sweep && !sweep.complete && !topoMismatch && (
        <Notice tone="amber" title="Latest sweep incomplete">
          {sweep.missing_positions?.length ? `No valid value for block ${sweep.missing_positions.join(", ")}. ` : ""}
          Spread and ranking need a complete sweep, so they are withheld. {reasonsText(sweep.quality_reasons, settings.engineering)}
        </Notice>
      )}
      <div className="grid-2">
        <Panel title="Block voltages" sub={sweep ? `Sweep ${sweep.sweep_id.split(":").pop()} at ${seconds(sweep.timestamps.response_completed_monotonic_ns)} · ${sweep.received_blocks}/${sweep.expected_blocks} blocks · span ${sweep.span_ms.toFixed(0)} ms` : "Waiting for the first sweep"}
               actions={sv.complete && sv.spread != null ? <Badge tone="muted">Spread {fmt(sv.spread, "V")} V · lowest #{sv.min!.n} · highest #{sv.max!.n}</Badge> : undefined}>
          <div className="blocks" role="group" aria-label="17 battery blocks; select one for its history">
            {sv.blocks.map((b) => {
              const h = b.value != null ? Math.max(4, ((b.value - floor) / span) * 100) : 0;
              const isLow = sv.complete && sv.min?.n === b.n;
              return (
                <button key={b.n} type="button" className="block" aria-pressed={selected === b.n} data-quality={b.quality}
                        data-low={isLow || undefined}
                        aria-label={`Block ${b.n}: ${b.value != null ? `${fmt(b.value, "V")} volts` : "no valid value"}${isLow ? ", lowest" : ""}`}
                        onClick={() => setSelected(selected === b.n ? null : b.n)}>
                  <span className="block-track">
                    {b.value != null ? <span className="block-fill" style={{ height: `${h}%` }} /> : <span className="block-missing">no data</span>}
                  </span>
                  <span className="block-label">{b.n}</span>
                </button>
              );
            })}
          </div>
          <div className="block-scale muted">Bar height is relative to the lowest block (scale {fmt(floor, "V")}–{fmt(hi, "V")} V), not absolute charge.</div>
          {sel && (
            <div className="block-detail">
              <div className="row-between">
                <strong>Block {sel.n}: {sel.value != null ? `${fmt(sel.value, "V")} V` : "no valid value"}</strong>
                <button type="button" className="text-button" onClick={() => openSignal(sel.id)}>Signal details</button>
              </div>
              <Chart title={`Block ${sel.n}`} unit="V" series={selSeries} theme={theme} height={140} />
            </div>
          )}
        </Panel>
        <FindingsPanel prefixes={["battery"]} title="Battery findings" />
      </div>
      <div className="grid-2">
        <Panel title="Battery temperatures" sub="TB1–TB4 and intake air (dashed)">
          <div className="thermals">
            {THERMAL.map((t) => {
              const m = st.latest[t.id];
              const d = display(m?.quality === "valid" ? m.value : null, "degC", settings);
              return (
                <button type="button" key={t.id} className="thermal" data-quality={m?.quality ?? "missing"} onClick={() => openSignal(t.id)}
                        aria-label={`${t.label}: ${m?.quality === "valid" ? d.text + " " + d.unit : "—"}, ${QUALITY_TEXT[m?.quality ?? "missing"]}${m?.evidence === "synthetic" ? ", synthetic" : ""}`}>
                  <span>{t.label}</span>{" "}
                  <strong>{d.text}{m?.quality === "valid" && <small> {d.unit}</small>}</strong>{" "}
                  <Badge tone={m?.quality === "valid" ? "green" : "muted"}>{QUALITY_TEXT[m?.quality ?? "missing"]}</Badge>{" "}
                  {m?.evidence === "synthetic" && <span className="tag">synthetic</span>}
                </button>
              );
            })}
          </div>
          <Chart title="Battery temperatures" unit={tUnit} series={thermal} theme={theme} height={170} />
        </Panel>
        <Panel title="Current and state of charge" sub="Current: positive = discharge. SOC is charge level, not battery health.">
          <div className="kpis kpis-2">
            <SignalTile id="hv_battery.current" label="Current" />
            <SignalTile id="hv_battery.soc" label="State of charge" />
          </div>
          <Chart title="Current" unit="A" series={current} theme={theme} height={130} />
          <Chart title="State of charge" unit="%" series={soc} theme={theme} height={130} />
        </Panel>
      </div>
    </div>
  );
}
