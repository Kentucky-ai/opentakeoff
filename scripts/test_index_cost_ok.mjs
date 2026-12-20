// The Plan Indexer says its price when the per-set threshold is exceeded (live e2e: an upload started a billed read with no
// word of its price). backend plan_index._cost_ok_detail -> locked.code "cost_ok_required". Run: node scripts/test_index_cost_ok.mjs
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { costOkWords } from "../frontend/src/lib/stacks.js";
import { planIndexStatus } from "../frontend/src/lib/planIndexStatus.js";

const quote = { pages: 260, usd: "13.00", drawing_page_usd: "0.05", spec_page_usd: "0.03", min_job_usd: "2.00", minimum: false };
const w = costOkWords(quote);
assert.equal(w.title, "Index these 260 pages: $13");
assert.match(w.message, /billed per page/);
assert.match(w.message, /5¢ a drawing page, \$2 minimum per upload/);
assert.match(w.message, /Reads over \$10 wait for your OK; nothing is read or charged until you click\./);
assert.equal(w.button, "Read it: $13");
assert.equal(costOkWords({ ...quote, pages: 2, usd: "2.00", minimum: true }).title, "Index these 2 pages: $2 (the minimum)");
assert.equal(costOkWords(null).button, "Read it");

// the status line says the price, never "Add Plan Indexer"
const st = planIndexStatus({ state: "locked", sheets: [{}, {}], locked: { code: "cost_ok_required", feature: "plan_indexer", quote, project_id: "p1" } });
assert.equal(st.title, "Index these 260 pages: $13");
assert.match(st.message, /Reads over \$10 wait for your OK/);
assert.equal(st.locked.code, "cost_ok_required");

const src = (p) => readFileSync(new URL(`../frontend/src/${p}`, import.meta.url), "utf8");
assert.match(src("components/PaidFeatureLocked.jsx"), /detail\?\.code === "cost_ok_required"\) return <IndexCostOk/);
const prog = src("components/PlanIndexProgress.jsx");
assert.equal((prog.match(/status\.locked\?\.code === "cost_ok_required" \? <IndexCostOk/g) || []).length, 2, "the strip and the compact line ask too");
assert.match(src("components/IndexCostOk.jsx"), /api\.planIndexCostOk\(pid\)/);
assert.match(src("api.js"), /planIndexCostOk: \(id\) => sendRequest\(`\/projects\/\$\{id\}\/plan-index\/cost-ok`, \{ method: "POST" \}\)/);
console.log("index cost ok: ok");
