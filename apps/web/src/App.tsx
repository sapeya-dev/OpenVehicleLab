import { useCallback, useEffect, useMemo, useRef, useState, type KeyboardEvent } from "react";
import { Api, readToken, type Capabilities, type SignalInfo } from "./api";
import { AppContext, type AppContextValue } from "./context";
import { DEFAULT_SETTINGS, type Settings as SettingsT } from "./format";
import { LiveStore } from "./store";
import { StreamClient } from "./stream";
import { Header } from "./components/Header";
import { SignalDrawer } from "./components/SignalDrawer";
import { Notice } from "./components/ui";
import { Overview } from "./views/Overview";
import { Monitor, MonitorHeader } from "./views/Monitor";
import { VehicleReadings, VehicleHeader } from "./views/VehicleReadings";
import { Engine } from "./views/Engine";
import { Battery } from "./views/Battery";
import { Diagnostics } from "./views/Diagnostics";
import { Sessions } from "./views/Sessions";
import { DriveReview } from "./views/DriveReview";
import { DriveHistory } from "./views/DriveHistory";
import { MaintenanceHistory } from "./views/MaintenanceHistory";
import { Investigations } from "./views/Investigations";
import { Workspace } from "./views/Workspace";
import { Settings } from "./views/Settings";
import { Glance } from "./views/Glance";

const TABS = [
  { id: "overview", label: "Overview" },
  { id: "vehicle", label: "Vehicle readings" },
  { id: "monitor", label: "Recording monitor" },
  { id: "engine", label: "Engine" },
  { id: "battery", label: "Hybrid battery" },
  { id: "diagnostics", label: "Diagnostics" },
  { id: "sessions", label: "Sessions" },
  { id: "drive", label: "Drive review" },
  { id: "history", label: "Drive history" },
  { id: "maintenance", label: "Maintenance" },
  { id: "investigations", label: "Investigations" },
  { id: "workspace", label: "Workspace" },
  { id: "connection", label: "Connection & settings" },
] as const;
type TabId = (typeof TABS)[number]["id"];

function loadSettings(): SettingsT {
  try { return { ...DEFAULT_SETTINGS, ...JSON.parse(localStorage.getItem("toyotascan-settings") ?? "{}") }; }
  catch { return DEFAULT_SETTINGS; }
}

function useSystemDark(): boolean {
  const [dark, setDark] = useState(() => matchMedia("(prefers-color-scheme: dark)").matches);
  useEffect(() => {
    const mq = matchMedia("(prefers-color-scheme: dark)");
    const fn = () => setDark(mq.matches);
    mq.addEventListener("change", fn);
    return () => mq.removeEventListener("change", fn);
  }, []);
  return dark;
}

export function App() {
  const api = useMemo(() => new Api(readToken()), []);
  const store = useMemo(() => new LiveStore(), []);
  const [catalog, setCatalog] = useState<SignalInfo[]>([]);
  const [caps, setCaps] = useState<Capabilities | null>(null);
  const [settings, setSettingsState] = useState<SettingsT>(loadSettings);
  const [tab, setTab] = useState<TabId>(() => (TABS.find((t) => `#${t.id}` === location.hash)?.id ?? "overview"));
  const [signal, setSignal] = useState<string | null>(null);
  const [glance, setGlance] = useState(false);
  const [toast, setToast] = useState<string | null>(null);
  const [fatal, setFatal] = useState<string | null>(null);
  const [investigationCase, setInvestigationCase] = useState<string | null>(null);
  const [workspaceSelection, setWorkspaceSelection] = useState<{ investigationId: string; revisionId: string; evidenceId?: string }>();
  const [investigationSelection, setInvestigationSelection] = useState<{ id: string; revision: string }>();
  const systemDark = useSystemDark();
  const theme = settings.theme === "system" ? (systemDark ? "dark" : "light") : settings.theme;
  const tabRefs = useRef<Record<string, HTMLButtonElement | null>>({});

  useEffect(() => {
    // The mounted workspace captures this one-shot handoff. Later remounts use
    // its most recently persisted exact tuple, including an evidence change.
    if (tab === "workspace" && workspaceSelection) setWorkspaceSelection(undefined);
  }, [tab, workspaceSelection]);

  const setSettings = useCallback((s: SettingsT) => {
    setSettingsState(s);
    localStorage.setItem("toyotascan-settings", JSON.stringify(s));
  }, []);

  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    document.documentElement.dataset.contrast = settings.contrast ? "high" : "normal";
  }, [theme, settings.contrast]);

  useEffect(() => {
    if (!api.token) { setFatal("No session token. Open the address printed by `toyotascan serve`."); return; }
    Promise.all([api.signals(), api.capabilities(), api.status()])
      .then(([sigs, c, s]) => {
        setCatalog(sigs);
        setCaps(c);
        store.setFreshness(Object.fromEntries(sigs.map((x) => [x.id, x.freshness_ms])));
        store.setStatus(s);
        return api.snapshot();
      })
      .then((snap) => store.applySnapshot(snap))
      .catch((e) => setFatal(`Cannot reach the local backend: ${e.message}`));
    const client = new StreamClient(api.streamUrl(), {
      onBatch: (msg, check) => store.applyBatch(msg, check),
      onStatus: (s) => store.setStatus(s),
      onState: (c) => store.setConn(c),
      onReconnect: () => { api.snapshot().then((snap) => store.applySnapshot(snap)).catch(() => {}); },
    });
    client.start();
    return () => client.stop();
  }, [api, store]);

  const goTo = useCallback((t: string) => {
    const target = (TABS.find((x) => x.id === t)?.id ?? "overview") as TabId;
    setTab(target);
    history.replaceState(null, "", `#${target}`);
  }, []);

  const notify = useCallback((msg: string) => {
    setToast(msg);
    setTimeout(() => setToast((cur) => (cur === msg ? null : cur)), 4000);
  }, []);

  const ctx: AppContextValue = { api, store, catalog, caps, settings, setSettings, openSignal: setSignal, goTo, theme, notify };

  const external = tab === "vehicle" || tab === "monitor";
  const tabs = TABS.filter(t => (t.id !== "vehicle" || caps?.recorded_vehicle || tab === "vehicle")
    && (t.id !== "monitor" || caps?.vehicle_monitor || tab === "monitor"));
  const onTabKey = (e: KeyboardEvent<HTMLDivElement>) => {
    const i = tabs.findIndex((t) => t.id === tab);
    let n = -1;
    if (e.key === "ArrowRight") n = (i + 1) % tabs.length;
    else if (e.key === "ArrowLeft") n = (i - 1 + tabs.length) % tabs.length;
    else if (e.key === "Home") n = 0;
    else if (e.key === "End") n = tabs.length - 1;
    if (n >= 0) {
      e.preventDefault();
      goTo(tabs[n].id);
      tabRefs.current[tabs[n].id]?.focus();
    }
  };

  return (
    <AppContext.Provider value={ctx}>
      <a className="skip" href="#main">Skip to content</a>
      {glance ? <Glance onExit={() => setGlance(false)} /> : (
        <div className="app">
          {tab === "vehicle" ? <VehicleHeader /> : tab === "monitor" ? <MonitorHeader /> : <Header />}
          <nav className="tabs-bar">
            <div className="tabs" role="tablist" aria-label="Sections" onKeyDown={onTabKey}>
              {tabs.map((t) => (
                <button key={t.id} ref={(el) => { tabRefs.current[t.id] = el; }} type="button" role="tab" id={`tab-${t.id}`}
                        aria-selected={tab === t.id} aria-controls="main" tabIndex={tab === t.id ? 0 : -1}
                        className="tab" onClick={() => goTo(t.id)}>{t.label}</button>
              ))}
            </div>
            {!external && <button type="button" className="button" onClick={() => setGlance(true)}>Glance view</button>}
          </nav>
          <main id="main" role="tabpanel" aria-labelledby={`tab-${tab}`} tabIndex={-1}>
            {fatal && <Notice tone="red" title="Backend unavailable">{fatal}</Notice>}
            {tab === "overview" && <Overview />}
            {tab === "vehicle" && <VehicleReadings />}
            {tab === "monitor" && <Monitor />}
            {tab === "engine" && <Engine />}
            {tab === "battery" && <Battery />}
            {tab === "diagnostics" && <Diagnostics />}
            {tab === "sessions" && <Sessions />}
            {tab === "drive" && <DriveReview onStartInvestigation={id => { setInvestigationCase(id); goTo("investigations"); }} />}
            {tab === "investigations" && <Investigations initialCaseId={investigationCase} initialSelection={investigationSelection}
              onConsumed={() => { setInvestigationCase(null); setInvestigationSelection(undefined); }}
              onWorkspace={(id, revision) => { setWorkspaceSelection({ investigationId: id, revisionId: revision }); goTo("workspace"); }} />}
            {tab === "workspace" && <Workspace initial={workspaceSelection} onReturn={(id, revision) => {
              setInvestigationSelection({ id, revision }); setWorkspaceSelection(undefined); goTo("investigations");
            }} />}
            {tab === "history" && <DriveHistory />}
            {tab === "maintenance" && <MaintenanceHistory />}
            {tab === "connection" && <Settings />}
          </main>
          <footer className="app-footer">
            Read-only diagnostics. Does not replace dashboard warning lamps or a qualified technician. Thresholds marked illustrative are not manufacturer limits.
          </footer>
        </div>
      )}
      {!external && <>
        <SignalDrawer id={signal} onClose={() => setSignal(null)} />
        <div className="toast" role="status" aria-live="polite">{toast}</div>
      </>}
    </AppContext.Provider>
  );
}
