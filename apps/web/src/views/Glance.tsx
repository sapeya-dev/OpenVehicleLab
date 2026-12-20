import { useApp, useLive } from "../context";
import { attentionItems } from "../store";
import { modeText } from "../components/Header";
import { SignalTile } from "../components/ui";

/** Minimal view for a mounted tablet: few large values, no exploration. */
export function Glance({ onExit }: { onExit: () => void }) {
  const { catalog } = useApp();
  const st = useLive();
  const items = attentionItems(st, catalog);
  const mode = modeText(st.status?.session?.mode);
  const top = items[0];
  return (
    <div className="glance">
      <div className="glance-top">
        <span className="badge" data-tone={mode.tone}><span className="dot" />{mode.label}</span>
        <button type="button" className="button" onClick={onExit}>Exit glance view</button>
      </div>
      <div className="glance-grid">
        <SignalTile id="engine.coolant_temperature" label="Coolant" big />
        <SignalTile id="hv_battery.soc" label="Battery charge" note="not battery health" big />
        <SignalTile id="vehicle.speed_kph" label="Speed" big />
        <SignalTile id="hv_battery.temperature.TB1" label="Battery temp" big />
      </div>
      <div className="notice glance-attention" data-tone={top?.tone ?? "muted"} aria-live="polite">
        <div className="notice-title">{top ? `${items.length} item${items.length > 1 ? "s" : ""} need attention: ${top.title}` : "Nothing raised"}</div>
        <div className="notice-detail">This view does not replace dashboard warning lamps.</div>
      </div>
    </div>
  );
}
