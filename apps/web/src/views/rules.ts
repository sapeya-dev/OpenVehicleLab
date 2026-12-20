import { useEffect, useState } from "react";
import { useApp } from "../context";

export interface RuleInfo {
  id: string; version: string; title: string; kind: string; basis: string; source: string; signals: string[];
  unit: string | null; severity: string; raise_above: number | null; raise_below: number | null;
  clear_above: number | null; clear_below: number | null; persistence_s: number;
}
export interface RuleSetInfo { rule_set_id: string; version: string; hash: string; description: string; rules: RuleInfo[] }

let cache: Promise<RuleSetInfo> | null = null;

export function useRuleSet(): RuleSetInfo | null {
  const { api } = useApp();
  const [rs, setRs] = useState<RuleSetInfo | null>(null);
  useEffect(() => {
    cache ??= api.get<RuleSetInfo>("/api/v1/rules");
    cache.then(setRs).catch(() => { cache = null; });
  }, [api]);
  return rs;
}

export function useRules(): RuleInfo[] {
  return useRuleSet()?.rules ?? [];
}
