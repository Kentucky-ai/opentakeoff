// The Estimate says where each line stands in every grouping, and shows "Price your first estimate" while nothing is
// priced (live test 2026-12-14 #77: grouped by condition, no Draft / Reviewed status and no first-estimate card).
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { groupReviewWord, lineNeedsQty, lineStateWord, showFirstPricing } from "../frontend/src/lib/estimateGrid.js";
import { lineState } from "../frontend/src/lib/projectWorkspace.js";

assert.deepEqual(lineStateWord({ state: "draft" }), { kind: "draft", text: "Draft" });
assert.deepEqual(lineStateWord({ state: "needs" }), { kind: "warn", text: "Needs review" });
assert.equal(lineStateWord({ state: "needs", changed: true }).text, "Changed");
assert.equal(lineStateWord({ state: "needs", flag: true, changed: true }).text, "Answer changed");
assert.deepEqual(lineStateWord({ state: "reviewed" }), { kind: "ok", text: "Reviewed" });
assert.equal(lineStateWord({ state: "reviewed", locked: true }).text, "Sent");
// tester 2026-12-15: a priced line at quantity 0 read "Needs review" beside its $0.00; it says what it needs, before any
// review word (only a sent bid says Sent over it), and a line with no quantity at all says the same
{
  const zero = { id: "z", qty: 0, unit_price: 3, extended: 0, matched_by: "library", line_key: "k" };
  const state = lineState(zero, { attention: true });
  assert.equal(state, "needs");
  assert.deepEqual(lineStateWord({ state, needsQty: lineNeedsQty(zero) }), { kind: "warn", text: "Needs a quantity" });
  assert.equal(lineStateWord({ state: lineState({ ...zero, review: { current: true } }), needsQty: true }).text, "Needs a quantity", "never Reviewed at 0");
  assert.equal(lineStateWord({ state, needsQty: true, flag: true, changed: true }).text, "Needs a quantity");
  assert.equal(lineStateWord({ state: "draft", needsQty: lineNeedsQty({ ...zero, qty: null }) }).text, "Needs a quantity");
  assert.equal(lineStateWord({ state, needsQty: true, locked: true }).text, "Sent");
  assert.equal(lineStateWord({ state: "needs", needsQty: lineNeedsQty({ ...zero, qty: 220, extended: 660 }) }).text, "Needs review", "a quantity: the review word");
  assert.equal(lineNeedsQty({ ...zero, by_others: true }), false, "a line supplied by others needs none");
}
assert.equal(groupReviewWord(2, 5), "2/5 reviewed");
assert.equal(groupReviewWord(0, 0), "", "nothing to review: nothing said");
assert.equal(groupReviewWord(2, 5, true), "");

const unpriced = [{ id: "a", unit_price: null, qty: 10 }, { id: "b", matched_by: "stub", unit_price: 1, qty: 3, extended: 3 }];
const priced = [{ id: "c", unit_price: 4.5, qty: 10, extended: 45, matched_by: "library" }, ...unpriced];
assert.equal(showFirstPricing({ rows: unpriced, book: { items: [] } }), true, "no company prices, lines need one");
assert.equal(showFirstPricing({ rows: unpriced, book: { items: [{ id: "starter", unit_cost: 2, sample: true }] } }), true, "a Library of starter items, but nothing priced");
assert.equal(showFirstPricing({ rows: unpriced, book: { items: [{ id: "s2", unit_cost: 2 }], item_tags: { s2: ["sample"] } } }), true, "a starter item by its tag");
// a Library holding the company's own prices is not told to import them (retest 2026-12-16: 26 items, "Import company prices")
assert.equal(showFirstPricing({ rows: unpriced, book: { items: Array.from({ length: 26 }, (_, i) => ({ id: `c${i}`, unit_cost: 3 + i })) } }), false);
assert.equal(showFirstPricing({ rows: priced, book: { items: [{ id: "x", unit_cost: 4.5 }] } }), false, "something is priced from the Library");
assert.equal(showFirstPricing({ rows: priced, book: { items: [] } }), true, "no company prices yet");
assert.equal(showFirstPricing({ rows: unpriced, book: { items: [] }, locked: true }), false);
assert.equal(showFirstPricing({ rows: unpriced, book: null }), false, "the Library still loading");
assert.equal(showFirstPricing({ rows: [], book: { items: [] } }), false);

const wb = readFileSync(new URL("../frontend/src/components/EstimateWorkbench.jsx", import.meta.url), "utf8");
const meta = wb.slice(wb.indexOf('<div className="es2-meta">'), wb.indexOf('<td data-num="" className="eg-qty"'));
assert.match(meta, /lineStateWord\(\{ state, locked, flag: !!flag, changed, needsQty: lineNeedsQty\(row\) \}\)/, "the line's status, whatever the grouping, a missing quantity first");
assert.ok(!/groupBy/.test(meta), "not hidden for any grouping");
assert.match(wb, /gmeasured \? \[gmeasured, groupReviewWord\(marks\.filter\(isReviewed\)\.length, marks\.length, locked\)\]/, "a condition group keeps its review count");
assert.match(wb, /const firstPricing = showFirstPricing\(\{ rows: view\.rows, book, locked, canEdit \}\)/);
console.log("estimate status in every layout: ok");
