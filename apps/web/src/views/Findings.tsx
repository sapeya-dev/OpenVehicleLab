import { useApp, useLive } from "../context";
import { localizeText, seconds } from "../format";
import { Badge, Panel } from "../components/ui";
import type { FindingRec } from "../api";

const TONE: Record<string, "red" | "amber" | "blue" | "muted"> = { critical: "red", advisory: "amber", warming: "blue" };

/** Findings for rule ids with the given prefixes, with full context. */
export function FindingsPanel({ prefixes, title = "Findings" }: { prefixes: string[]; title?: string }) {
  const { settings } = useApp();
  const st = useLive();
  const list = Object.values(st.findings).filter((f) => prefixes.some((p) => f.rule_id.startsWith(p)))
    .sort((a, b) => b.t_ns - a.t_ns);
  return (
    <Panel title={title} sub="Rule results with their basis. “Proposed” is what the rule computed; the assessment stays unknown unless the rule and inputs are validated.">
      {!list.length ? <p className="muted">No rule in this area has raised anything this session.</p> : (
        <ul className="findings">
          {list.map((f) => <FindingRow key={f.rule_id} f={f} engineering={settings.engineering} temp={settings.temp} />)}
        </ul>
      )}
    </Panel>
  );
}

function FindingRow({ f, engineering, temp }: { f: FindingRec; engineering: boolean; temp: "C" | "F" }) {
  const active = f.state === "raised" || f.state === "updated";
  return (
    <li className="finding" data-active={active}>
      <div className="finding-head">
        <strong>{f.title}</strong>
        <span className="finding-badges">
          {active ? <Badge tone={TONE[f.proposed] ?? "muted"}>Proposed: {f.proposed}</Badge>
            : <Badge tone="muted">{f.state === "cleared" ? "Cleared" : "No current conclusion"}</Badge>}
          <Badge tone="muted">Assessment: {f.assessment}</Badge>
        </span>
      </div>
      <p>{localizeText(f.explanation, { temp })}</p>
      <div className="finding-meta">
        Basis: <strong>{f.basis === "illustrative" ? "illustrative threshold — not a manufacturer limit" : f.basis.replace("_", " ")}</strong>
        {f.gate_reason && <> · Why unknown: {f.gate_reason}</>}
        {" · "}since {seconds(f.since_ns)}{engineering && <> · rule {f.rule_id} v{f.rule_version}</>}
      </div>
      {engineering && f.context && Object.keys(f.context).length > 0 && (
        <div className="finding-eng">Context: {Object.entries(f.context).map(([k, v]) => `${k}=${v ?? "—"}`).join(", ")}</div>
      )}
    </li>
  );
}
