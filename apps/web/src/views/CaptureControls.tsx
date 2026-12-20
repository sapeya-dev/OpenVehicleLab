import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError, type SessionStatus } from "../api";
import { useApp } from "../context";
import { Badge, Notice, Panel } from "../components/ui";
import type { CapturePlan } from "../generated/capture-plan";
import { EventCard, timeText, type EventResponse } from "./EventEvidence";

type Plan = CapturePlan & { problems: string[] };
type CaptureState = { plan_id: string; version: string; state: "active" | "degraded" | "ended";
  shortfalls: string[]; planned_hz: Record<string, number> };

export function CaptureControls({ session }: { session?: SessionStatus | null }) {
  const { api, notify, goTo, catalog, settings } = useApp();
  const [plans, setPlans] = useState<Plan[]>([]);
  const [selected, setSelected] = useState(() => sessionStorage.getItem("toyotascan-capture-plan") ?? "");
  const [capture, setCapture] = useState<CaptureState | null>(null);
  const [events, setEvents] = useState<EventResponse | null>(null);
  const [label, setLabel] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [unavailable, setUnavailable] = useState(false);
  const request = useRef(0);
  const running = session?.mode === "simulation" && session.state === "running";
  const active = !!session && ["running", "starting", "stopping"].includes(session.state);
  const ready = running && !!session?.recording && session.connected !== false;
  const plan = plans.find(p => p.plan_id === selected);

  useEffect(() => {
    let cancelled = false;
    api.get<{ plans: Plan[] }>("/api/v1/capture-plans").then(r => {
      if (!cancelled) {
        setPlans(r.plans);
        setSelected(current => r.plans.some(p => p.plan_id === current && !p.problems.length)
          ? current : r.plans.find(p => !p.problems.length)?.plan_id ?? "");
      }
    }).catch(e => { if (!cancelled) setError(e.message); });
    return () => { cancelled = true; };
  }, [api]);

  const refresh = useCallback(async () => {
    const current = ++request.current;
    if (!session || (!session.recording && session.mode !== "replay")) { setEvents(null); setCapture(null); return; }
    try {
      const [eventState, captureState] = await Promise.all([
        api.get<EventResponse>(`/api/v1/sessions/${encodeURIComponent(session.id)}/events`),
        running ? api.get<{ capture: CaptureState | null }>(`/api/v1/sessions/${encodeURIComponent(session.id)}/capture-status`) : Promise.resolve(null),
      ]);
      if (current !== request.current) return;
      setEvents(eventState); setCapture(captureState?.capture ?? null); setUnavailable(false);
    } catch (e) {
      if (current !== request.current) return;
      setUnavailable(true); setCapture(null); setEvents(null);
      if (!(e instanceof ApiError && e.status === 409)) setError((e as Error).message);
    }
  }, [api, session?.id, session?.recording, session?.mode, session?.state, running]);

  useEffect(() => {
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout>;
    const poll = async () => {
      await refresh();
      if (!cancelled && active) timer = setTimeout(poll, 750);
    };
    void poll();
    return () => { cancelled = true; clearTimeout(timer); request.current++; };
  }, [refresh, active]);

  const act = async (action: () => Promise<unknown>, message: string) => {
    setBusy(true); setError(null);
    try { await action(); await refresh(); notify(message); }
    catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  };
  const explainShortfall = (text: string) => {
    let friendly = text;
    for (const signal of [...catalog].sort((a, b) => b.id.length - a.id.length)) friendly = friendly.replaceAll(signal.id, signal.name);
    return friendly.replaceAll("_", " ");
  };
  return <Panel title="Capture an event" className="capture-panel" sub="Keep available observations before and after a mark, then investigate them in Drive review">
    {error && <Notice tone="red" title="Capture request failed">{error}</Notice>}
    <p>Synthetic simulation evidence only. Automatic triggers use illustrative thresholds; health is not assessed.</p>
    {!ready && <p className="muted">{session?.mode === "replay" ? "Replay preserves recorded event marks. New event capture is unavailable during replay." : running && !session.recording ? "This simulation is not being recorded. Start a recorded simulation to preserve event evidence." : running && session.connected === false ? "Waiting for the connection to recover. Event windows stop at connection boundaries." : "Start a recorded simulation above to apply a capture plan and mark an event."}</p>}
    <form className="form-row capture-form" onSubmit={e => {
      e.preventDefault(); if (session) void act(() => api.post(`/api/v1/sessions/${encodeURIComponent(session.id)}/capture-plan`, { plan_id: selected }), "Capture plan applied");
    }}>
      <label>Capture plan<select value={selected} onChange={e => {
        setSelected(e.target.value); sessionStorage.setItem("toyotascan-capture-plan", e.target.value);
      }} disabled={busy || !plans.length}>
        {!plans.length && <option value="">Loading plans…</option>}
        {plans.map(p => <option key={p.plan_id} value={p.plan_id} disabled={!!p.problems.length}>{p.title}{p.problems.length ? " (unavailable)" : ""}</option>)}
      </select></label>
      <button className="button primary" disabled={!ready || busy || !plan || !!plan.problems.length}>Apply capture plan</button>
      <button type="button" className="button" disabled={!ready || busy || !capture} onClick={() => {
        if (session) void act(() => api.del(`/api/v1/sessions/${encodeURIComponent(session.id)}/capture-plan`), "Capture stopped; available event windows retained");
      }}>Stop capture</button>
    </form>
    {plan && <p className="event-meta">Requested window: {plan.event_window?.pre_s ?? 30} s before · {plan.event_window?.post_s ?? 30} s after the mark. {plan.battery_spread_trigger ? "Automatic synthetic battery-spread marks are enabled by this plan." : "This plan uses manual marks."}</p>}
    {unavailable ? <Notice tone="amber" title="Capture status unavailable">The session may be stopping or disconnected. Recorded events remain available after the recording closes.</Notice> : ready && <div className="capture-state" aria-live="polite">
      <Badge tone={capture?.state === "degraded" ? "amber" : "blue"}>{capture ? `Capture ${capture.state}` : "No capture plan applied"}</Badge>
      {capture && <span>{plans.find(p => p.plan_id === capture.plan_id)?.title ?? "Applied plan"} · version {capture.version}</span>}
    </div>}
    {capture?.shortfalls.length ? <Notice tone="amber" title="Required capture cadence is not being met"><ul>{capture.shortfalls.map((s, i) => <li key={i}>{explainShortfall(s)}</li>)}</ul></Notice> : null}
    {settings.engineering && capture && <details className="event-details"><summary>Planned group rates</summary><ul>{Object.entries(capture.planned_hz).map(([group, hz]) => <li key={group}>{group.replaceAll("_", " ")}: {hz.toFixed(2)} Hz</li>)}</ul></details>}
    <form className="form-row capture-form" onSubmit={e => {
      e.preventDefault(); if (session) void act(async () => {
        await api.post(`/api/v1/sessions/${encodeURIComponent(session.id)}/events`, { label: label.trim() }); setLabel("");
      }, "Event marked; collecting the requested post-event interval");
    }}>
      <label>Event label<input value={label} onChange={e => setLabel(e.target.value)} maxLength={120} placeholder="What did you notice?" required disabled={!ready || !capture || busy} /></label>
      <button className="button primary" disabled={!ready || !capture || busy || !label.trim()}>Mark event</button>
    </form>
    {!!events?.pending.length && <section className="pending-events" aria-label="Pending events" aria-live="polite">
      <h4>Collecting post-event observations</h4>
      {events.pending.map(p => <p key={p.event_id}><strong>{p.label}</strong> · Pending until {timeText(p.requested_end_ns)} s of session time · Epoch {p.connection_epoch}</p>)}
      <p className="muted">Stopping capture or losing the connection keeps the available interval and marks missing time explicitly.</p>
    </section>}
    {!!events?.events.length && <div className="event-list" aria-label="Captured events">{[...events.events].reverse().map(e => <EventCard key={e.window.event_id} evidence={e} />)}</div>}
    {events && !events.events.length && !events.pending.length && <p className="muted">No events captured in this session yet.</p>}
    {session?.recording && !active && <button type="button" className="button" onClick={() => {
      sessionStorage.setItem("toyotascan-review-session", session.id); goTo("drive");
    }}>Review recorded events</button>}
  </Panel>;
}
