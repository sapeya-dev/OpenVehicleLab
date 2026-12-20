import { createContext, useContext, useSyncExternalStore } from "react";
import type { Api, Capabilities, SignalInfo } from "./api";
import type { Settings } from "./format";
import type { LiveState, LiveStore } from "./store";

export interface AppContextValue {
  api: Api;
  store: LiveStore;
  catalog: SignalInfo[];
  caps: Capabilities | null;
  settings: Settings;
  setSettings: (s: Settings) => void;
  openSignal: (id: string) => void;
  goTo: (tab: string) => void;
  theme: string;
  notify: (msg: string) => void;
}

export const AppContext = createContext<AppContextValue | null>(null);

export function useApp(): AppContextValue {
  const v = useContext(AppContext);
  if (!v) throw new Error("AppContext missing");
  return v;
}

export function useLive(): LiveState {
  const { store } = useApp();
  return useSyncExternalStore(store.subscribe, store.getState);
}
