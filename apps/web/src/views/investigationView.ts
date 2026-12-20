import type { InvestigationCatalogue, InvestigationOrigin } from "../generated/investigation-catalogue";
import type { EvidenceChoice, InvestigationDraft } from "../generated/investigation-create";
import type { ArtifactSnapshot, InvestigationContent, InvestigationHypothesis, InvestigationOutcome, InvestigationPlan, InvestigationRevision, InvestigationScope, InvestigationTest, InvestigationView, Occurrence } from "../generated/investigation-view";
import { instantNs } from "./maintenanceView";

export const INVESTIGATIONS_API = "/api/v1/investigations";
export const KINDS: Record<ArtifactSnapshot["kind"], string> = { recording: "Recording", case: "Saved case", battery_case: "Battery analysis", baseline: "Observed reference", comparison: "History comparison", maintenance_entry: "Maintenance report" };
export const STANCES = { supporting: "Supporting", contradicting: "Contradicting", neutral: "Neutral" } as const;
export type EditorTest = Omit<InvestigationTest, "plan"> & { plan: Omit<InvestigationPlan, "hypothesis_ids"> & { hypothesis_ids: string[] } };
export type EditorDraft = Omit<InvestigationDraft, "evidence" | "hypotheses" | "tests" | "outcome" | "unresolved_questions"> & {
  evidence: EvidenceChoice[]; hypotheses: InvestigationHypothesis[]; tests: EditorTest[];
  outcome: Required<InvestigationOutcome>; unresolved_questions: string[];
};
export const localId = (prefix: "e" | "h" | "t") => `${prefix}-${crypto.randomUUID()}`;
export const artifactKey = (a: Pick<ArtifactSnapshot, "kind" | "ref_id" | "sha256">) => `${a.kind}:${a.ref_id}:${a.sha256}`;
export const choiceKey = (a: EvidenceChoice) => artifactKey({ ...a, sha256: a.expected_sha256 });
export const choice = (artifact: ArtifactSnapshot, evidence_id = localId("e")): EvidenceChoice => ({ evidence_id, kind: artifact.kind, ref_id: artifact.ref_id, expected_sha256: artifact.sha256 });
export const readable = (s: string) => s.replaceAll("_", " ");

export function fromContent(content: InvestigationContent): EditorDraft {
  return structuredClone({ ...content, status: content.status ?? "open", evidence: (content.evidence ?? []).map(e => choice(e.artifact, e.evidence_id)), hypotheses: content.hypotheses ?? [], tests: content.tests ?? [], outcome: { disposition: content.outcome?.disposition ?? "unresolved", summary: content.outcome?.summary ?? "Unresolved; no diagnosis or repair success established.", evidence_ids: content.outcome?.evidence_ids ?? [] }, unresolved_questions: content.unresolved_questions ?? [] });
}

export function fromOrigin(origin: InvestigationOrigin): EditorDraft {
  const c = origin.legacy_case;
  return { title: c.title, question: c.complaint, status: "open", evidence: [choice(origin.artifact)],
    hypotheses: c.hypothesis ? [{ hypothesis_id: localId("h"), statement: c.hypothesis, disposition: "open", evidence: [] }] : [],
    tests: [], outcome: { disposition: "unresolved", summary: "Unresolved; no diagnosis or repair success established.", evidence_ids: [] }, unresolved_questions: [] };
}

export function sameConfiguration(a: InvestigationScope["configuration"], b: InvestigationScope["configuration"]) {
  return a.epoch_id === b.epoch_id && a.vehicle_ref === b.vehicle_ref && a.profile_id === b.profile_id && a.profile_hash === b.profile_hash && a.decoder_version === b.decoder_version && a.synthetic === b.synthetic && (a.source ?? "session_header") === (b.source ?? "session_header") && JSON.stringify(a.calibrations ?? []) === JSON.stringify(b.calibrations ?? []);
}

/** An initial scope filter; chronology and dependency eligibility remain server checked. */
export function eligibleArtifact(a: ArtifactSnapshot, scope: InvestigationScope) {
  return a.vehicle_ref === scope.configuration.vehicle_ref && (a.configuration == null || sameConfiguration(a.configuration, scope.configuration)) && (a.partition == null || a.partition.partition_id === scope.partition?.partition_id);
}

/** Saved selections survive an unavailable catalogue or changed current bytes. */
export function evidenceOptions(catalogue: InvestigationCatalogue | null, scope: InvestigationScope, revisions: InvestigationRevision[]) {
  const options = new Map<string, ArtifactSnapshot>();
  for (const revision of revisions) for (const e of revision.content.evidence ?? []) options.set(artifactKey(e.artifact), e.artifact);
  for (const a of catalogue?.evidence ?? []) if (eligibleArtifact(a, scope) && !options.has(artifactKey(a))) options.set(artifactKey(a), a);
  return [...options.values()];
}

export function restoredChoice(artifact: ArtifactSnapshot, revisions: InvestigationRevision[]) {
  for (const r of revisions) for (const e of r.content.evidence ?? []) if (artifactKey(e.artifact) === artifactKey(artifact)) return choice(e.artifact, e.evidence_id);
  return choice(artifact);
}

export function selectedRevision(view: InvestigationView, investigationId: string, revisionId?: string) {
  if (view.ledger.head.investigation_id !== investigationId || (revisionId && view.selected_revision_id !== revisionId)) throw new Error("The returned investigation or revision does not match this selection. Refresh the saved investigation.");
  const revision = view.ledger.revisions.find(r => r.revision_id === view.selected_revision_id);
  if (!revision || revision.investigation_id !== investigationId || (!revisionId && revision.revision_id !== view.ledger.head.tail_revision_id)) throw new Error("The requested revision is absent from this investigation's verified ledger.");
  return revision;
}

export function evidenceUses(draft: EditorDraft, id: string) {
  return draft.hypotheses.some(h => h.evidence?.some(e => e.evidence_id === id)) || draft.tests.some(t => t.result?.evidence_ids?.includes(id)) || draft.outcome.evidence_ids.includes(id);
}

export function checkOccurrence(o: Occurrence) {
  if (o.precision === "unknown") return;
  if (o.precision === "instant") {
    if (!o.instant_utc || instantNs(o.instant_utc) == null) throw new Error("Enter a valid reported instant with a timezone, or keep its precision unknown.");
  } else if (!o.date || !/^\d{4}-\d{2}-\d{2}$/.test(o.date) || instantNs(`${o.date}T00:00:00Z`) == null) throw new Error("Enter a valid reported date, or keep its precision unknown.");
}

export function buildDraft(d: EditorDraft, revisions: InvestigationRevision[] = []): InvestigationDraft {
  const required = (text: string, label: string) => { if (!text.trim()) throw new Error(`${label} is required.`); };
  required(d.title, "Investigation title"); required(d.question, "Question or symptom"); required(d.outcome.summary, "Outcome summary");
  if (d.evidence.length > 24 || d.hypotheses.length > 12 || d.tests.length > 12 || d.unresolved_questions.length > 12) throw new Error("This revision exceeds the evidence, hypothesis, test or question limit.");
  const unique = (ids: string[]) => ids.length === new Set(ids).size;
  if (!unique(d.evidence.map(e => `${e.kind}:${e.ref_id}`))) throw new Error("Choose an artifact only once; duplicate links are not independent evidence.");
  if (!unique(d.evidence.map(e => e.evidence_id)) || !unique(d.hypotheses.map(h => h.hypothesis_id)) || !unique(d.tests.map(t => t.test_id))) throw new Error("Records must have distinct local identities.");
  const eids = new Set(d.evidence.map(e => e.evidence_id)), hids = new Set(d.hypotheses.map(h => h.hypothesis_id));
  const links = (ids: string[]) => { if (!unique(ids) || ids.some(id => !eids.has(id))) throw new Error("A reasoning record refers to missing or repeated evidence."); };
  for (const h of d.hypotheses) {
    required(h.statement, "Hypothesis statement"); links((h.evidence ?? []).map(e => e.evidence_id));
    for (const e of h.evidence ?? []) required(e.interpretation, "Evidence interpretation");
    if (h.disposition === "supported" && !h.evidence?.some(e => e.stance === "supporting")) throw new Error("A supported hypothesis needs a supporting evidence interpretation.");
    if (h.disposition === "contradicted" && !h.evidence?.some(e => e.stance === "contradicting")) throw new Error("A contradicted hypothesis needs a contradicting evidence interpretation.");
  }
  for (const t of d.tests) {
    required(t.plan.title, "Planned test title"); required(t.plan.description, "Test plan"); required(t.plan.expected_observations, "Expected observations");
    if (!t.plan.hypothesis_ids.length || !unique(t.plan.hypothesis_ids) || t.plan.hypothesis_ids.some(id => !hids.has(id))) throw new Error("Each test plan needs at least one current hypothesis, without repeated links.");
    if ((t.status ?? "planned") === "planned") { if (t.result) throw new Error("A planned test cannot contain a result."); }
    else {
      const r = t.result;
      const saved = revisions.some(rev => rev.content.tests?.some(old => old.test_id === t.test_id && old.plan.plan_id === t.plan.plan_id));
      if (!saved || !t.plan.plan_id || r?.plan_id !== t.plan.plan_id) throw new Error("Save the planned test before entering a result against its sealed plan.");
      required(r.summary, "Reported result"); required(r.reported_by, "Result reported by"); checkOccurrence(r.occurred); links(r.evidence_ids ?? []);
      if (r.result === "reported_observation" && !r.evidence_ids?.length) throw new Error("A reported observation needs linked evidence; otherwise record an inconclusive result.");
      if ((t.status === "cancelled") !== (r.result === "not_performed")) throw new Error("A cancelled test must explicitly say it was not performed.");
    }
  }
  links(d.outcome.evidence_ids);
  if (d.outcome.disposition === "reported_conclusion" && !d.outcome.evidence_ids.length) throw new Error("A reported conclusion needs linked evidence.");
  if (d.status === "closed" && d.outcome.disposition === "unresolved") throw new Error("Close with an explicit inconclusive outcome or reported conclusion.");
  d.unresolved_questions.forEach(q => required(q, "Unresolved question"));
  for (const rev of revisions) {
    for (const e of rev.content.evidence ?? []) { const now = d.evidence.find(x => x.evidence_id === e.evidence_id); if (now && choiceKey(now) !== artifactKey(e.artifact)) throw new Error("A used evidence identity cannot be rebound to another artifact."); }
    for (const h of rev.content.hypotheses ?? []) { const now = d.hypotheses.find(x => x.hypothesis_id === h.hypothesis_id); if (now && now.statement !== h.statement) throw new Error("Reformulate a saved hypothesis using a new identity."); }
    for (const t of rev.content.tests ?? []) { const now = d.tests.find(x => x.test_id === t.test_id); if (now && (now.plan.title !== t.plan.title || now.plan.description !== t.plan.description || now.plan.expected_observations !== t.plan.expected_observations || JSON.stringify(now.plan.hypothesis_ids) !== JSON.stringify(t.plan.hypothesis_ids) || now.plan.plan_id !== t.plan.plan_id)) throw new Error("Replace a saved test plan using a new identity."); }
  }
  return structuredClone(d) as InvestigationDraft;
}
