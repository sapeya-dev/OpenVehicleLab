import { useEffect, useRef, type ReactNode } from "react";
import { useApp, useLive } from "../context";
import { age, display, EVIDENCE_TEXT, localizeText, QUALITY_TEXT, reasonsText } from "../format";
import type { AttentionItem, Tone } from "../store";

export function Badge({ tone = "muted", children, title }: { tone?: Tone | "green"; children: ReactNode; title?: string }) {
  return <span className="badge" data-tone={tone} title={title}><span className="dot" aria-hidden="true" />{children}</span>;
}

export function Panel({ title, sub, children, actions, className = "" }: {
  title: string; sub?: ReactNode; children: ReactNode; actions?: ReactNode; className?: string;
}) {
  return (
    <section className={`panel ${className}`} aria-label={title}>
      <header className="panel-head">
        <div>
          <h3>{title}</h3>
          {sub && <div className="panel-sub">{sub}</div>}
        </div>
        {actions && <div className="panel-actions">{actions}</div>}
      </header>
      {children}
    </section>
  );
}

export function Notice({ tone = "muted", title, children }: { tone?: Tone | "green"; title: string; children?: ReactNode }) {
  return (
    <div className="notice" data-tone={tone} role={tone === "red" ? "alert" : undefined}>
      <div className="notice-title">{title}</div>
      {children && <div className="notice-detail">{children}</div>}
    </div>
  );
}

export function Unavailable({ title, reason }: { title: string; reason: string }) {
  return (
    <div className="unavailable" aria-label={`${title}: unavailable`}>
      <strong>{title}</strong>
      <span>Not available — {reason}</span>
    </div>
  );
}

const QTONE: Record<string, Tone | "green"> = { valid: "green", stale: "muted", missing: "muted", invalid: "red", incomplete: "amber" };

/** A live value. Clicking it opens the signal detail drawer. */
export function SignalTile({ id, label, note, big = false }: { id: string; label?: string; note?: string; big?: boolean }) {
  const { catalog, settings, openSignal } = useApp();
  const st = useLive();
  const info = catalog.find((c) => c.id === id);
  const m = st.latest[id];
  const unit = m?.unit ?? info?.unit ?? "";
  const valid = m?.quality === "valid";
  const d = display(valid ? m?.value : null, unit, settings);
  const q = m?.quality ?? "missing";
  const replay = st.status?.session?.mode === "replay";
  const qText = valid && replay ? "Recorded value" : QUALITY_TEXT[q] ?? q;
  return (
    <button type="button" className={`kpi ${big ? "kpi-big" : ""}`} data-quality={q} onClick={() => openSignal(id)}
            aria-label={`${label ?? info?.name ?? id}: ${valid ? `${d.text} ${d.unit}` : "—"}, ${qText}${m?.evidence === "synthetic" ? ", synthetic" : ""}${note ? `. ${note}` : ""}. Open details`}>
      {/* Real spaces between the parts, so the visible label reads as words (WCAG 2.5.3 label in name). */}
      <span className="kpi-label">{label ?? info?.name ?? id}</span>{" "}
      <span className="kpi-number">
        <span className="kpi-value">{d.text}</span>{" "}
        {valid && <span className="kpi-unit">{d.unit}</span>}
      </span>{" "}
      <span className="kpi-state">
        <Badge tone={valid && replay ? "blue" : QTONE[q]}>{qText}</Badge>{" "}
        {m?.evidence === "synthetic" && <span className="tag">synthetic</span>}
      </span>{" "}
      {note && <span className="kpi-note">{note}</span>}
      {settings.engineering && m && <span className="kpi-eng">{info?.query_id} · {age(st.receivedAt[id])}{m.reasons?.length ? ` · ${reasonsText(m.reasons, true)}` : ""}</span>}
    </button>
  );
}

export function AttentionList({ items, empty }: { items: AttentionItem[]; empty: ReactNode }) {
  const { goTo, settings } = useApp();
  if (!items.length) return <div className="attention-empty">{empty}</div>;
  return (
    <ul className="attention" aria-label="Attention items">
      {items.map((it) => (
        <li key={it.id} className="notice" data-tone={it.tone}>
          <div className="notice-row">
            <div>
              <div className="notice-title">{it.title}{it.gate && <> <Badge tone="amber">Not confirmed</Badge></>}</div>
              <div className="notice-detail">{localizeText(it.detail, settings)}</div>
              {it.basis && (
                <div className="notice-basis">
                  Basis: <strong>{it.basis === "illustrative" ? "illustrative threshold (not a manufacturer limit)" : it.basis.replace("_", " ")}</strong>
                  {it.gate && <> · Assessment withheld: {it.gate}</>}
                </div>
              )}
            </div>
            {it.area !== "overview" && (
              <button type="button" className="text-button attention-link" onClick={() => goTo(it.area)}>View {it.area}</button>
            )}
          </div>
        </li>
      ))}
    </ul>
  );
}

export function Drawer({ open, title, onClose, children }: { open: boolean; title: string; onClose: () => void; children: ReactNode }) {
  const ref = useRef<HTMLDivElement>(null);
  const returnTo = useRef<Element | null>(null);
  useEffect(() => {
    if (!open) return;
    returnTo.current = document.activeElement;
    ref.current?.querySelector<HTMLElement>("button, [tabindex]")?.focus();
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
      if (e.key === "Tab" && ref.current) {
        const f = ref.current.querySelectorAll<HTMLElement>("button, a, input, select, [tabindex]:not([tabindex='-1'])");
        if (!f.length) return;
        const first = f[0], last = f[f.length - 1];
        if (e.shiftKey && document.activeElement === first) { last.focus(); e.preventDefault(); }
        else if (!e.shiftKey && document.activeElement === last) { first.focus(); e.preventDefault(); }
      }
    };
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("keydown", onKey);
      (returnTo.current as HTMLElement | null)?.focus?.();
    };
  }, [open, onClose]);
  if (!open) return null;
  return (
    <div className="drawer-backdrop" onClick={onClose}>
      <div className="drawer" role="dialog" aria-modal="true" aria-label={title} ref={ref} onClick={(e) => e.stopPropagation()}>
        <header className="drawer-head">
          <h2>{title}</h2>
          <button type="button" className="button" onClick={onClose} aria-label="Close details">Close</button>
        </header>
        {children}
      </div>
    </div>
  );
}

export function EvidenceLine({ evidence }: { evidence?: string }) {
  return <span className={`evidence evidence-${evidence}`}>{EVIDENCE_TEXT[evidence ?? ""] ?? evidence ?? "unknown evidence"}</span>;
}
