// W17 Markups (tester round on 90d2dcfa9). Fictional figures.
// - the Bid total card lists the steps in the order the engine figures them (margins before tax, profit before bond)
// - a tax carried in the marked-up price ("Before markup") says its own rate, not "Sales tax 0 % $174.95"
// - a margin over the 95 % cap says 95, not "must be under 100 %"
// - switching labor/material between margin and markup and saving keeps the margin typed: 30 % margin shows as a
//   42.86 % markup, and saving that must not store 30.0014 % (the bid moved by $0.30)
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { bidCardSteps, reconcileEstimate } from "../frontend/src/lib/estimateGrid.js";
import { markupErrors, markupPatch, markupBasisSwitch, savedMarkupExact } from "../frontend/src/lib/setupModel.js";

// ── card order: the engine's order (backend markup.default_stack) ────────────────────────────────────────────────
const lines = [{ id: "m1", role: "finish", qty: 100, unit_price: 10, extended: 1000 }, { id: "l1", role: "labor", qty: 100, unit_price: 5, extended: 500 }];
const step = (id, kind, name, rate_pct, amount, extra = {}) => ({ id, kind, name, rate_pct, amount, categories: ["material"], ...extra });
const steps = [
  step("freight", "cost", "Materials handling", 0, 0),
  step("labor_margin", "margin", "Labor margin", 20, 125),
  step("material_margin", "margin", "Material margin", 30, 428.57),
  step("tax", "tax", "Sales tax", 6, 85.71, { basis: "sell" }),
  step("overhead", "sell", "Overhead", 10, 150, { basis: "cost" }),
  step("profit", "sell", "Profit", 5, 109.46, { basis: "total" }),
  step("bond", "sell", "Bond", 1, 23.99, { basis: "total" }),
  step("round", "round", "Round up", 0, 0, { round_to: 0 }),
];
const total = 1500 + 125 + 428.57 + 85.71 + 150 + 109.46 + 23.99;
const totals = { cost: 1500, material_cost: 1000, labor_cost: 500, tax_rate_pct: 6, tax: 85.71, overhead_pct: 10, overhead: 150,
  profit_pct: 5, profit: 109.46, bond_pct: 1, bond: 23.99, markup_steps: steps, bid_total: Math.round(total * 100) / 100 };
const card = bidCardSteps(totals, reconcileEstimate({ lines, totals }, { profit_pct: 5 }).rows);
assert.deepEqual(card.steps.map((s) => s.key), ["labor_margin", "material_margin", "tax", "overhead", "profit", "bond"],
  "the card lists the steps in calculation order");

// ── tax carried in the marked-up price: its own rate beside its amount ─────────────────────────────────────────────
const inCost = [step("tax", "tax", "Sales tax", 8.25, 174.95, { basis: "cost_marked_up" }),
  step("material_margin", "margin", "Material margin", 30, 1000)];
// markup.rollup leaves a carried tax out of tax_rate_pct (it is no tax line on the proposal)
const t2 = { cost: 3295.95, material_cost: 2120.6, labor_cost: 1000, tax_rate_pct: 0, tax: 0, tax_in_cost: 174.95, markup_steps: inCost, bid_total: 4295.95 };
const tax = bidCardSteps(t2, reconcileEstimate({ lines: [], totals: t2 }, {}).rows).steps.find((s) => s.key === "tax");
assert.equal(tax.amount, 174.95);
assert.equal(tax.rate, 8.25, "Sales tax 8.25 % $174.95, not 0 %");

// ── margin cap message ─────────────────────────────────────────────────────────────────────────────────────────────
for (const v of ["96", "97", "99"]) {
  const e = markupErrors({ default_labor_margin_pct: v }).default_labor_margin_pct;
  assert.ok(e && /95/.test(e) && !/100/.test(e), `a ${v} % margin is refused with the real cap: ${e}`);
}
assert.deepEqual(markupErrors({ default_labor_margin_pct: "95" }), {}, "95 itself is allowed");

// ── margin ↔ markup switch keeps the margin ───────────────────────────────────────────────────────────────────────
const sell = (cost, m) => Math.round(cost / (1 - m / 100) * 100) / 100;
{
  const typed = { default_labor_margin_pct: "30", default_material_margin_pct: "", default_profit_pct: "5" };
  const sw = markupBasisSwitch(typed, "margin", "markup");
  assert.equal(sw.values.default_labor_margin_pct, "42.86", "shown as the 42.86 % markup");
  const saved = markupPatch(sw.values, "markup", sw.exact).default_labor_margin_pct;
  assert.equal(saved, 30, "saved as the 30 % margin it is, not 30.0014");
  assert.equal(sell(12345.67, saved), sell(12345.67, 30));
  // and back: 42.86 → 30 margin again
  const back = markupBasisSwitch(sw.values, "markup", "margin", sw.exact);
  assert.equal(back.values.default_labor_margin_pct, "30");
  assert.equal(markupPatch(back.values, "margin", back.exact).default_labor_margin_pct, 30);
  // a typed 15 % markup shown as a 13.04 % margin is still saved as the 15 % markup's exact margin
  const k = markupBasisSwitch({ default_material_margin_pct: "15" }, "markup", "margin");
  assert.equal(k.values.default_material_margin_pct, "13.04");
  assert.equal(sell(6000, markupPatch(k.values, "margin", k.exact).default_material_margin_pct), 6900);
  // a value typed after the switch is what is saved
  const edited = { ...sw.values, default_labor_margin_pct: "50" };
  assert.equal(markupPatch(edited, "markup", sw.exact).default_labor_margin_pct, 100 * 50 / 150);
}
// a saved 30 % margin reopened as markups (42.86) and saved again stays 30
{
  const s = { default_labor_margin_pct: 30, markup_basis: "markup" };
  const exact = savedMarkupExact(s, "markup");
  assert.equal(markupPatch({ default_labor_margin_pct: "42.86" }, "markup", exact).default_labor_margin_pct, 30);
}
const sheet = readFileSync(new URL("../frontend/src/pages/Setup/MarkupsSheet.jsx", import.meta.url), "utf8");
assert.match(sheet, /markupBasisSwitch\(/, "the sheet's switch keeps the exact margins");
assert.doesNotMatch(sheet, /patchOf = \(values, basis\) => \(\{ \.\.\.markupPatch\(values, basis\),/, "and saves them");
console.log("markups W17 ok");
