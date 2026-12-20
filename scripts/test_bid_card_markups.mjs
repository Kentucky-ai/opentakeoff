// The Bid total card lists every markup with its rate, and the lines plus the listed steps make the Bid total to the cent
// (live test 2026-12-14: the default 2% materials handling and 30% margins printed as bare amounts — "Material margin
// $484.61" — beside "Overhead 0%" and "Profit 0%"; the card read `rate_pct`, the reconciled rows carry `rate`).
import assert from "node:assert/strict";
import { reconcileEstimate, stepName, stepRate } from "../frontend/src/lib/estimateGrid.js";

// a legacy-engine estimate: one material line $1,000.00, one labor line $500.00; 2% handling, 30% / 30% margins, no tax
const material = 1000, labor = 500, handling = 20;
const hardBid = Math.round(((material + handling) / 0.7) * 100) / 100;   // 1457.14
const laborBid = Math.round((labor / 0.7) * 100) / 100;                  // 714.29
const pricing = {
  lines: [
    { id: "m1", role: "finish", qty: 100, unit_price: 10, extended: 1000 },
    { id: "l1", role: "labor", qty: 100, unit_price: 5, extended: 500 },
  ],
  totals: {
    material_cost: material, labor_cost: labor, hard_material_cost: material + handling, freight_rate_pct: 2, freight: handling,
    labor_margin_pct: 30, material_margin_pct: 30, labor_bid: laborBid, hard_material_bid: hardBid, tax_rate_pct: 0, tax: 0,
    overhead_pct: 0, overhead: 0, contingency_pct: 0, contingency: 0, bond_pct: 0, bond: 0, round_to: 0, rounding_adj: 0,
    cost: material + labor + handling, bid_total: Math.round((hardBid + laborBid) * 100) / 100,
  },
};
const r = reconcileEstimate(pricing, { profit_pct: 0 });
// the card's extra rows: every step that adds money, with its name and rate
const shown = r.rows.filter((x) => Math.abs(x.amount) >= 0.005).map((x) => ({ name: stepName(x), rate: stepRate(x), amount: x.amount }));
const byName = Object.fromEntries(shown.map((x) => [x.name, x]));
assert.equal(byName["Materials handling"]?.rate, 2, "handling says 2%");
assert.equal(byName["Labor margin"]?.rate, 30, "labor margin says 30%");
assert.equal(byName["Material margin"]?.rate, 30, "material margin says 30%");
for (const x of shown) assert.ok(x.name, "no bare amount: every step is named");
// lines + listed steps = Bid total, to the cent
const cents = (v) => Math.round(v * 100);
assert.equal(cents(r.material) + cents(r.labor) + cents(r.other) + shown.reduce((n, x) => n + cents(x.amount), 0), cents(r.total));
assert.equal(r.total, pricing.totals.bid_total);

// a rate of nothing still says 0%; a round-up and the line-rounding row print no percentage
assert.equal(stepRate({ kind: "sell", rate: 0 }), 0);
assert.equal(stepRate({ kind: "round", rate: 50 }), null);
assert.equal(stepRate({ kind: "round", settle: true, rate: null }), null);
assert.equal(stepRate({ kind: "margin", rate_pct: 12.345 }), 12.35, "an older row's rate_pct still reads");
assert.equal(stepName({ kind: "margin" }), "Margin");
console.log("bid card markups ok");
