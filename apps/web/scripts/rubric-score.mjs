// Score a Playwright JSON report against e2e/rubric/rubric.json.
// Usage: node scripts/rubric-score.mjs <report.json> [comprehension.json] [--output FILE]
// --automated-only reports U1 as separate evidence; it never consumes private history.
// --run executes the complete evidence-producing QA runner, preserving its exit code.
// A test counts toward every criterion id its title starts with ("T1 T2 T3 …").
import { readFileSync, writeFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { spawnSync } from "node:child_process";

const args = process.argv.slice(2);
if (args[0] === "--run") {
  const root = new URL("../../../", import.meta.url);
  const python = fileURLToPath(new URL(".venv/bin/python", root));
  const runner = fileURLToPath(new URL("tools/dev/qa.py", root));
  const result = spawnSync(python, [runner, ...args.slice(1)], { stdio: "inherit" });
  if (result.error) console.error(result.error.message);
  process.exit(result.status ?? 1);
}
let automatedOnly = false;
let outputPath;
const positional = [];
while (args.length) {
  const arg = args.shift();
  if (arg === "--automated-only") automatedOnly = true;
  else if (arg === "--output" && args.length) outputPath = args.shift();
  else if (arg.startsWith("--")) throw new Error(`Unknown or incomplete argument: ${arg}`);
  else positional.push(arg);
}
if (positional.length < 1 || positional.length > 2 || (automatedOnly && positional.length === 2)) {
  throw new Error("Usage: rubric-score.mjs REPORT [COMPREHENSION | --automated-only] [--output FILE]");
}

const rubric = JSON.parse(readFileSync(new URL("../e2e/rubric/rubric.json", import.meta.url)));
const report = JSON.parse(readFileSync(positional[0], "utf8"));
if (!Array.isArray(report.suites)) throw new Error("Invalid Playwright report: suites missing");
const comp = positional[1] ? JSON.parse(readFileSync(positional[1], "utf8")) : null;
if (comp && (!Number.isFinite(comp.accuracy) || comp.accuracy < 0 || comp.accuracy > 1 ||
  !Number.isInteger(comp.critical_errors) || comp.critical_errors < 0 ||
  !Number.isInteger(comp.correct) || !Number.isInteger(comp.total) || comp.total <= 0 ||
  comp.correct < 0 || comp.correct > comp.total || Math.abs(comp.accuracy - comp.correct / comp.total) > 0.001)) {
  throw new Error("Invalid comprehension evidence");
}

// Checks that live outside e2e/rubric but answer a criterion.
const EXTRA = [
  { re: /touch targets are at least 44px/, ids: ["R2"] },
  { re: /no horizontal overflow or clipped values/, ids: ["R1"] },
];

const results = new Map(rubric.criteria.map((c) => [c.id, { tests: [], metrics: [] }]));
let testCount = 0;
let unsuccessfulTests = 0;
function walk(suite) {
  for (const s of suite.suites ?? []) walk(s);
  for (const spec of suite.specs ?? []) {
    for (const t of spec.tests ?? []) {
      const last = t.results?.[t.results.length - 1];
      // A skipped/expected-failure/flaky test is not evidence of a successful check.
      const ok = t.status === "expected" && last?.status === "passed" &&
        t.results.every((r) => r.status === "passed");
      testCount++;
      if (!ok) unsuccessfulTests++;
      const ids = new Set();
      for (const tok of spec.title.split(/\s+/)) { if (/^[A-Z]\d$/.test(tok)) ids.add(tok); else break; }
      for (const e of EXTRA) if (e.re.test(spec.title)) e.ids.forEach((i) => ids.add(i));
      const anns = [...(t.annotations ?? []), ...(last?.annotations ?? [])].filter((a) => a.type === "metric");
      const err = last?.errors?.[0]?.message ?? last?.error?.message ?? "";
      for (const id of ids) {
        const r = results.get(id);
        if (!r) continue;
        r.tests.push({ title: spec.title, ok, err: err.replace(/\u001b\[[0-9;]*m/g, "").split("\n").slice(0, 3).join(" ").slice(0, 220) });
        for (const a of anns) { const m = JSON.parse(a.description); r.metrics.push(`${m.name}: ${m.value}`); }
      }
    }
  }
}
walk(report);

if (comp) {
  const r = results.get("U1");
  r.tests.push({ title: "naive-user agents (screenshots only)", ok: comp.accuracy >= 0.9 && comp.critical_errors === 0,
                 err: `accuracy ${(comp.accuracy * 100).toFixed(0)}%, critical misreadings ${comp.critical_errors}` });
  r.metrics.push(`accuracy: ${(comp.accuracy * 100).toFixed(0)}% (${comp.correct}/${comp.total})`, `critical misreadings: ${comp.critical_errors}`);
}

const rows = [];
const dim = new Map(rubric.dimensions.map((d) => [d.key, { ...d, pass: 0, total: 0 }]));
let criticalFail = [];
for (const c of rubric.criteria) {
  const r = results.get(c.id);
  const status = automatedOnly && c.id === "U1" ? "separate review" : r.tests.length === 0 ? "not run" : r.tests.every((t) => t.ok) ? "pass" : "fail";
  const d = dim.get(c.id[0]);
  if (d && !["not run", "separate review"].includes(status)) { d.total++; if (status === "pass") d.pass++; }
  if (c.critical && status !== "pass" && status !== "separate review") criticalFail.push(c.id);
  rows.push({ c, status, r });
}
let wsum = 0, score = 0;
for (const d of dim.values()) if (d.weight && d.total) { wsum += d.weight; score += d.weight * d.pass / d.total; }
const pct = wsum ? (100 * score / wsum) : 0;
const missing = rows.filter((r) => r.status === "not run").map((r) => r.c.id);
const reportErrors = report.errors?.length ?? 0;
const passed = testCount > 0 && unsuccessfulTests === 0 && reportErrors === 0 && missing.length === 0 && criticalFail.length === 0 && pct >= 90;

const out = [];
out.push(`# UX rubric scorecard`, ``, `Rubric ${rubric.rubric_id} v${rubric.version}. ${rubric.pass_rule}`, ``);
out.push(`**${automatedOnly ? "Automated result" : "Result"}: ${passed ? "PASS" : "FAIL"}**: weighted score ${pct.toFixed(1)}%. Critical criteria not passing: ${criticalFail.length ? criticalFail.join(", ") : "none"}.`, ``);
out.push(`Tests: ${testCount}; unsuccessful/skipped/flaky: ${unsuccessfulTests}; report errors: ${reportErrors}; missing criteria: ${missing.join(", ") || "none"}.`, ``);
if (automatedOnly) out.push("U1 comprehension: separate reviewed evidence required for full UX acceptance. No previous comprehension result was loaded.", "");
out.push(`| Dimension | Weight | Criteria passed |`, `| --- | --- | --- |`);
for (const d of dim.values()) out.push(`| ${d.key} ${d.name} | ${d.weight || "gate"} | ${d.pass}/${d.total} |`);
out.push(``, `| Id | Criterion | Critical | Result | Measured | Failure |`, `| --- | --- | --- | --- | --- | --- |`);
for (const { c, status, r } of rows) {
  const fails = r.tests.filter((t) => !t.ok).map((t) => t.err || t.title).join("; ").replace(/\|/g, "\\|");
  out.push(`| ${c.id} | ${c.title} | ${c.critical ? "yes" : ""} | ${status} | ${[...new Set(r.metrics)].join("; ").replace(/\|/g, "\\|")} | ${fails} |`);
}
const scorecard = out.join("\n") + "\n";
if (outputPath) writeFileSync(outputPath, scorecard);
process.stdout.write(scorecard);
process.exitCode = passed ? 0 : 1;
