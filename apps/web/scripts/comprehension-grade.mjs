// Grade naive-user agent answers against the key. Usage: node comprehension-grade.mjs answers1.json [answers2.json …] > comprehension.json
import { readFileSync } from "node:fs";
const key = JSON.parse(readFileSync(new URL("../e2e/rubric/comprehension-key.json", import.meta.url)));
let total = 0, correct = 0, critical = 0;
const misses = [];
for (const f of process.argv.slice(2)) {
  const a = JSON.parse(readFileSync(f, "utf8")).answers;
  for (const [id, want] of Object.entries(key.answers)) {
    total++;
    const got = a[id]?.choice ?? a[id]?.answer;
    let ok;
    if (typeof want === "string") ok = got === want;
    else {
      // Free text: must match the pattern and must not match the forbidden reading.
      const text = String(got ?? "");
      ok = new RegExp(want.pattern, "i").test(text) && !(want.forbid && new RegExp(want.forbid, "i").test(text));
    }
    if (ok) correct++;
    else {
      misses.push({ agent: f.split("/").pop(), id, got: got ?? null, want: typeof want === "string" ? want : want.pattern, reason: a[id]?.reason ?? "", critical: key.critical[id] ?? null });
      if (key.critical[id]) critical++;
    }
  }
}
process.stdout.write(JSON.stringify({ total, correct, accuracy: total ? correct / total : 0, critical_errors: critical, misses }, null, 2) + "\n");
