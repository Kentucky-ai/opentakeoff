// The Estimate's Bid total card names overhead and profit only when they add something (tester 2026-12-15, item 7:
// "Overhead 0% $0" and "Profit 0% $0" on a bid whose markup is in its labor and material margins read as no profit),
// and a bid with no markup at all says so once, quietly, linking to Markups. Fictional figures.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { bidCardSteps, reconcileEstimate } from "../frontend/src/lib/estimateGrid.js";

const line = [{ id: "m1", role: "finish", qty: 100, unit_price: 10, extended: 1000 }, { id: "l1", role: "labor", qty: 100, unit_price: 5, extended: 500 }];
const base = { material_cost: 1000, labor_cost: 500, hard_material_cost: 1000, freight_rate_pct: 0, freight: 0, tax_rate_pct: 0, tax: 0,
  overhead_pct: 0, overhead: 0, contingency_pct: 0, contingency: 0, bond_pct: 0, bond: 0, round_to: 0, rounding_adj: 0, cost: 1500 };
const card = (totals, model = { profit_pct: 0 }) => {
  const pricing = { lines: line, totals };
  return bidCardSteps(totals, reconcileEstimate(pricing, model).rows);
};
const keys = (c) => c.steps.map((s) => s.key);

// markup in the margins only: no Overhead or Profit row, the margins named, and it is not "no markup"
const margins = card({ ...base, labor_margin_pct: 30, material_margin_pct: 30, labor_bid: 714.29, hard_material_bid: 1428.57, bid_total: 2142.86 });
assert.ok(!keys(margins).includes("overhead") && !keys(margins).includes("profit"), "no 0% overhead or profit row");
assert.ok(keys(margins).includes("tax"), "sales tax still says its rate");
assert.ok(margins.steps.some((s) => /margin/i.test(s.label) && s.rate === 30));
assert.equal(margins.noMarkup, false);

// overhead and profit set: both show, with their rates
const op = card({ ...base, overhead_pct: 10, overhead: 150, profit_pct: 5, profit: 82.5, labor_margin_pct: 0, material_margin_pct: 0,
  labor_bid: 500, hard_material_bid: 1000, bid_total: 1732.5 }, { profit_pct: 5 });
const by = Object.fromEntries(op.steps.map((s) => [s.key, s]));
assert.equal(by.overhead?.rate, 10);
assert.ok(by.profit && by.profit.rate === 5, "profit shows its rate");
assert.equal(op.noMarkup, false);

// nothing added at all: tax only, and one "No markup on this bid" line
const none = card({ ...base, labor_margin_pct: 0, material_margin_pct: 0, labor_bid: 500, hard_material_bid: 1000, bid_total: 1500 });
assert.deepEqual(keys(none), ["tax"]);
assert.equal(none.noMarkup, true);
// a tax alone is no markup either
const taxed = card({ ...base, tax_rate_pct: 6, tax: 60, labor_margin_pct: 0, material_margin_pct: 0, labor_bid: 500, hard_material_bid: 1000, bid_total: 1560 });
assert.equal(taxed.noMarkup, true);

// the card reads them, and links the quiet line to Markups; the Markups panel and the proposal are untouched
const wb = readFileSync(new URL("../frontend/src/components/EstimateWorkbench.jsx", import.meta.url), "utf8");
assert.match(wb, /const \{ steps: sideSteps, noMarkup \} = bidCardSteps\(pricing\?\.totals, recon\.rows\);/);
assert.match(wb, /priced && noMarkup && <div data-quiet=""><dt><button type="button" className="eg-tot-btn es2-nomarkup" onClick=\{\(\) => \{ setInspecting\(false\); onOpenMarkups\?\.\(\); \}\}/);
assert.match(wb, /\{tx\("No markup on this bid"\)\}/);
const de = JSON.parse(readFileSync(new URL("../frontend/src/locales/de.json", import.meta.url), "utf8"));
assert.ok(de["No markup on this bid"], "translated");
console.log("bid card: no zero overhead or profit ok");
