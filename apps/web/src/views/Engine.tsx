import { useApp } from "../context";
import { convertThreshold, display } from "../format";
import { useSeries } from "../hooks";
import { Chart } from "../components/Chart";
import { Panel, SignalTile } from "../components/ui";
import { FindingsPanel } from "./Findings";
import { useRules } from "./rules";

export function Engine() {
  const { settings, theme } = useApp();
  const rules = useRules();
  const coolantHigh = rules.find((r) => r.id === "coolant.high");
  const warm = rules.find((r) => r.id === "coolant.warming");
  const coolant = useSeries([{ id: "engine.coolant_temperature", label: "Coolant", color: "--c1" }]);
  const intake = useSeries([{ id: "engine.intake_air_temperature", label: "Engine intake air", color: "--c2" }]);
  const rpm = useSeries([{ id: "engine.speed_rpm", label: "Engine speed", color: "--c3" }]);
  const speed = useSeries([{ id: "vehicle.speed_kph", label: "Vehicle speed", color: "--c4" }]);
  const tUnit = display(0, "degC", settings).unit;
  const refs = [
    ...(coolantHigh?.raise_above != null ? [{ value: convertThreshold(coolantHigh.raise_above, "degC", settings), label: `illustrative high ${Math.round(convertThreshold(coolantHigh.raise_above, "degC", settings))}${tUnit}` }] : []),
    ...(warm?.raise_below != null ? [{ value: convertThreshold(warm.raise_below, "degC", settings), label: `warm-up reference ${Math.round(convertThreshold(warm.raise_below, "degC", settings))}${tUnit}` }] : []),
  ];
  return (
    <div className="view">
      <div className="kpis">
        <SignalTile id="engine.coolant_temperature" label="Coolant" />
        <SignalTile id="engine.speed_rpm" label="Engine speed" note="0 rpm is normal: the hybrid engine stops often" />
        <SignalTile id="vehicle.speed_kph" label="Vehicle speed" />
        <SignalTile id="engine.intake_air_temperature" label="Engine intake air" />
      </div>
      <div className="grid-2">
        <div className="stack">
          <Panel title="Temperatures" sub="Dashed lines are illustrative references, not manufacturer limits. Gaps mean no valid sample.">
            <Chart title="Coolant" unit={tUnit} series={[...coolant, ...intake]} refs={refs} theme={theme} />
          </Panel>
          <Panel title="Engine and vehicle speed" sub="Cursor is linked across charts">
            <Chart title="Engine speed" unit="rpm" series={rpm} theme={theme} height={140} />
            <Chart title="Vehicle speed" unit="km/h" series={speed} theme={theme} height={140} />
          </Panel>
        </div>
        <FindingsPanel prefixes={["coolant", "engine"]} title="Engine findings" />
      </div>
    </div>
  );
}
