// Live test #47: a line with a price and no quantity (WALL-1 at $1.10/lf, nothing measured) read "1 line without a
// price" in the proposal pre-flight and "1 line still needs a price" on the Estimate totals bar while the pill said
// "100% priced". One classification (lib/estimateGrid.js lineAmountGap) now says which: no price, or no quantity.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { amountGapWords, amountGaps, lineAmountGap, lineNeedsQty, lineStatus, needWords, pricedShare } from "../frontend/src/lib/estimateGrid.js";
import { bidTotalState, estimateNeeds, lineState, readinessChecks } from "../frontend/src/lib/projectWorkspace.js";
import { estimateView } from "../frontend/src/lib/estimateView.js";
import { estimateRowIssue } from "../frontend/src/lib/estimatingWorkspace.js";

let pass = 0;
const t = (name, fn) => { fn(); pass++; console.log("ok  " + name); };
const src = (p) => readFileSync(new URL(`../frontend/src/${p}`, import.meta.url), "utf8");

const lvt = { id: "1", line_key: "k1", item: "LVT", finish_tag: "LVT", unit: "sf", qty: 820, unit_price: 4.25, extended: 3485 };
const wall = { id: "2", line_key: "k2", item: "Gypsum board", finish_tag: "WALL-1", unit: "lf", qty: null, needs_qty: true, unit_price: 1.1, extended: null };
const noRate = { id: "3", line_key: "k3", item: "Base", finish_tag: "B-1", unit: "lf", qty: 140, unit_price: null, extended: null };
const pricing = { lines: [lvt, wall], totals: { cost: 3485, bid_total: 4100 } };

t("a priced line with no quantity is 'no quantity', not 'no price'", () => {
  assert.equal(lineAmountGap(wall), "no_qty");
  assert.equal(lineAmountGap({ ...wall, needs_qty: false, qty: 0 }), "no_qty");
  assert.equal(lineAmountGap(noRate), "no_price");
  assert.equal(lineAmountGap(lvt), null);
  assert.equal(lineAmountGap({ ...noRate, by_owner: true }), null);
  assert.equal(lineAmountGap({ ...noRate, matched_by: "stub", unit_price: 1 }), null, "the $1 placeholder is counted on its own");
});

t("the pill, the pre-flight and the totals bar agree on WALL-1", () => {
  // R6: a price without a quantity carries no amount, so the pill no longer reads 100% beside "1 line has no quantity"
  assert.deepEqual(pricedShare(pricing.lines), { priced: 1, total: 2, pct: 50, unresolved: 0 }, "a price, but no quantity: not done");
  const total = bidTotalState(pricing);
  assert.equal(total.noQty, 1);
  assert.equal(total.noPrice, 0);
  assert.equal(total.state, "draft", "no amount still leaves the bid not priced");
  const check = readinessChecks({ project: {}, model: null, pricing }).find((c) => c.id === "priced");
  assert.equal(check.done, false);
  assert.equal(check.detail, "1 line has no quantity");
  assert.doesNotMatch(check.detail, /price/);
  const gaps = amountGaps(pricing.lines);
  assert.equal(needWords(0 + gaps.noPrice, gaps.noQty), "1 line has no quantity");
});

t("both kinds are said, each as itself", () => {
  const lines = [lvt, wall, noRate, { ...wall, id: "4" }];
  assert.deepEqual(amountGaps(lines), { noPrice: 1, noQty: 2, noOwner: 0 });
  assert.equal(amountGapWords(amountGaps(lines)), "1 line without a price · 2 lines have no quantity");
  assert.equal(needWords(1, 2), "1 line still needs a price · 2 lines have no quantity");
  assert.equal(needWords(2, 0), "2 lines still need a price");
  const check = readinessChecks({ project: {}, model: null, pricing: { ...pricing, lines } }).find((c) => c.id === "priced");
  assert.equal(check.count, 3);
});

t("the Estimate totals bar reads the shared classification", () => {
  const w = src("components/EstimateWorkbench.jsx");
  assert.match(w, /const gaps = amountGaps\(view\.rows\)/);
  assert.match(w, /needWords\(needPriceN - gaps\.noQty - gaps\.noOwner, gaps\.noQty, gaps\.noOwner\)/);
  assert.doesNotMatch(w, /tx\("1 line still needs a price"\)/);
});

// R6 (tester): a priced line at quantity 0 said "no quantity" but still read Priced, counted toward % priced and was
// left out of the needs count. One helper (lineNeedsQty) now answers for every place the line's done-ness is read.
t("a priced line at quantity 0 (or none) needs a quantity everywhere", () => {
  const zero = { id: "5", line_key: "k5", item: "Carpet", finish_tag: "CPT-1", unit: "sy", qty: 0, unit_price: 31, extended: 0, matched_by: "costbook", review: { current: true } };
  const none = { ...zero, id: "6", line_key: "k6", qty: null, extended: null, needs_qty: false };
  assert.equal(lineNeedsQty(zero), true);
  assert.equal(lineNeedsQty(none), true);
  assert.equal(lineNeedsQty({ ...zero, qty: "0" }), true);
  assert.equal(lineNeedsQty(lvt), false);
  assert.equal(lineNeedsQty({ ...zero, by_owner: true }), false, "someone else supplies it");
  assert.equal(lineNeedsQty({ ...zero, responsibility_pending: true }), false);
  for (const row of [zero, none]) {
    assert.equal(lineStatus(row).label, "Needs quantity", "status");
    assert.equal(lineStatus(row).attention, true);
    assert.equal(lineAmountGap(row), "no_qty", "totals bar / pre-flight");
    assert.equal(lineState(row, { attention: lineStatus(row).attention }), "needs", "never reviewed with nothing to price");
    assert.equal(estimateRowIssue(row), "Needs quantity");
  }
  assert.deepEqual(pricedShare([lvt, zero]), { priced: 1, total: 2, pct: 50, unresolved: 0 }, "% priced");
  assert.deepEqual(pricedShare([lvt, { ...zero, qty: 12, extended: 372 }]), { priced: 2, total: 2, pct: 100, unresolved: 0 }, "measured: done");
  assert.equal(pricedShare([lvt, { ...zero, unit_price: null, extended: null }]).total, 1, "an unpriced line at 0 still leaves % priced");
  assert.equal(estimateNeeds([lvt, zero]), 1, "the needs count");
  assert.deepEqual(amountGaps([lvt, zero, noRate]), { noPrice: 1, noQty: 1, noOwner: 0 });
  const total = bidTotalState({ lines: [lvt, zero], totals: { bid_total: 4100 } });
  assert.equal(total.state, "draft", "the bid total stays Not priced");
  assert.equal(total.noQty, 1);
  assert.equal(estimateView({ lines: [lvt, zero] }, { scope_items: [] }, {}).missingQuantity, 1);
});

console.log(`\n${pass} amount-gap tests passed`);
