// Each stack and each model reads its own price, and adding a stack asks first with that price (live test 2026-12-14: the three
// stacks all read "$4.33 about", small and large models both "about 0.5 cents a question", and Add was one click).
// Run: node scripts/test_stack_prices.mjs
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { addConfirm, questionWords, smallMoney } from "../frontend/src/lib/stacks.js";
import { QUESTION_TOKENS, questionUsd } from "../frontend/src/lib/modelPrice.js";

assert.equal(smallMoney("0.0062"), "0.6¢");
assert.equal(smallMoney("0.055"), "5.5¢");
assert.equal(smallMoney("0.4"), "40¢");
assert.equal(smallMoney("1.2"), "$1.20");
assert.equal(smallMoney(""), "");
assert.equal(smallMoney(null), "");

const ix = { id: "plan-indexer", kind: "extension", name: "Plan Indexer", drawing_page_usd: "0.05", spec_page_usd: "0.03", min_job_usd: "2.00" };
const small = { key: "balanced", name: "Balanced", job_usd: "4.36", items: [{ id: "s", kind: "model", name: "Small", question_usd: "0.0062" }, ix] };
const large = { key: "capable", name: "Most capable", job_usd: "5.58", items: [{ id: "l", kind: "model", name: "Large", question_usd: "0.055" }, ix] };
assert.equal(questionWords(small), "about 0.6¢ a question");
assert.equal(questionWords(large), "about 5.5¢ a question");
assert.equal(questionWords({ items: [{ kind: "model", name: "No rates" }] }), "", "no listed rates: no made-up price");

const first = addConfirm(small, null);
assert.equal(first.title, "Add Balanced?");
assert.match(first.message, /About \$4\.36 for a typical bid package/);
assert.match(first.message, /Small: about 0\.6¢ a question/);
assert.match(first.message, /Plan Indexer: 5¢ a drawing page, 3¢ a spec page, \$2 minimum per upload/);
assert.equal(first.more, "");
const up = addConfirm(large, { ...small, active: true });
assert.equal(up.title, "Switch to Most capable?");
assert.equal(up.more, "$1.22", "switching to a pricier stack says how much more");
assert.match(up.message, /about \$1\.22 more per bid package than Balanced/);
assert.equal(addConfirm(small, large).more, "", "a cheaper stack has no 'more'");

// the model rows price a question by each model's own rates, with the same question shape the backend prices stacks with
const m = (i, o) => ({ pricing: { input_per_mtok_usd: String(i), output_per_mtok_usd: String(o) } });
assert.ok(Math.abs(questionUsd(m(0.6, 2.4)) - 0.00624) < 1e-9);
assert.ok(questionUsd(m(5, 25)) > 8 * questionUsd(m(0.6, 2.4)), "a large model reads dearer than a small one");
assert.equal(questionUsd({ id: "unpriced" }), null);
const py = readFileSync(new URL("../backend/ka_stacks.py", import.meta.url), "utf8");
assert.match(py, new RegExp(`QUESTION_TOKENS = \\{"input": ${QUESTION_TOKENS.input}, "output": ${QUESTION_TOKENS.output}\\}`), "one question shape on both sides");

const shelf = readFileSync(new URL("../frontend/src/components/market/StackShelf.jsx", import.meta.url), "utf8");
assert.match(shelf, /const onAdd = \(stack\) => \{ setError\(""\); setAsking\(stack\.key\); \};/, "Add asks before it adds");
assert.match(shelf, /addConfirm\(ask, on\)/, "the ask compares with the stack in use");
const ai = readFileSync(new URL("../frontend/src/components/AccountAiTab.jsx", import.meta.url), "utf8");
assert.match(ai, /questionUsd\(m\)/, "each model row says its own price a question");
console.log("stack prices ok");
