// "Read this set" on a project's Documents whenever the Plan Indexer did not run for the set (live test 2026-12-14: nothing in
// a project offered to run it). Run: node scripts/test_read_set.mjs
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { readSetStep } from "../frontend/src/lib/stacks.js";

const files = [{ name: "plans.pdf", indexed: false }];
const quote = { pages: 120, usd: "6.00", drawing_page_usd: "0.05", min_job_usd: "2.00", minimum: false };
const stopped = readSetStep({ state: "stopped", files, quote });
assert.equal(stopped.kind, "rebuild");
assert.equal(stopped.label, "Read this set: $6");
assert.match(stopped.note, /stopped before it read this set; nothing was charged\. 120 pages at 5¢ a drawing page\./);
const small = readSetStep({ state: "error", files, quote: { pages: 10, usd: "2.00", drawing_page_usd: "0.05", min_job_usd: "2.00", minimum: true } });
assert.equal(small.label, "Read this set: $2");
assert.match(small.note, /did not finish reading this set\. 10 pages, the \$2 minimum per upload\./);
assert.equal(readSetStep({ state: "stopped", files }).label, "Read this set", "no price known: no made-up price");
const ok = readSetStep({ state: "locked", files, locked: { code: "cost_ok_required", quote } });
assert.equal(ok.kind, "cost_ok");
assert.equal(readSetStep({ state: "locked", files, locked: { code: "card_required", quote } }).kind, "card");
assert.equal(readSetStep({ state: "locked", files, locked: { code: "paid_feature_locked" } }), null, "not on the account: the Add line covers it");
for (const state of ["ready", "indexing", "stale", "empty"]) assert.equal(readSetStep({ state, files }), null, state);
assert.equal(readSetStep({ state: "stopped", files: [] }), null);
assert.equal(readSetStep(null), null);

const action = readFileSync(new URL("../frontend/src/components/ReadSetAction.jsx", import.meta.url), "utf8");
assert.match(action, /api\.planIndexRebuild\(projectId\)/, "stopped or failed: read again through plan-index/rebuild");
assert.match(action, /<IndexCostOk /, "waiting on its price: the cost-ok ask");
assert.match(action, /<AddCardCard kind="indexer" quote=\{step\.quote\}/, "waiting on a card: the card, with this set's price");
const docs = readFileSync(new URL("../frontend/src/pages/project/DocsTab.jsx", import.meta.url), "utf8");
assert.match(docs, /<ReadSetAction projectId=\{id\} index=\{planIndex\}/, "the project's Documents offer it");
console.log("read set ok");
