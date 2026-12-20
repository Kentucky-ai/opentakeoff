// An add-on's typed quantity follows E2 as a typed takeoff line's does (owner, after f322f16ae): priced on the figure typed,
// half up to 4 decimals, and printed with its typed decimals (backend/tests/test_typed_addon_qty_exact.py for the engine and
// the exports). 558.354 SF typed on an added line at $2.37 read 558.354 in its cell beside $1,323.29 (558.35 × $2.37): the
// grid's amount is the engine's $1,323.30 now. A library line's waste-bought quantity is computed (2 decimals); its typed
// net prints as typed beside the waste.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { reconcileEstimate, shownLine } from "../frontend/src/lib/estimateGrid.js";

const addon = { id: "ADD-a1", item: "Fictional walk-off mat", role: "sundry", unit: "sf", qty: 558.354, unit_price: 2.37, extended: 1323.3,
  cost_category: "material", addon: true, addon_id: "a1", addon_part: "item", qty_typed: true };
const waste = { id: "ADD-a2", item: "Fictional underlayment", role: "sundry", unit: "sf", qty: 110.14, unit_price: 1.25, extended: 137.68,
  cost_category: "material", addon: true, addon_id: "a2", addon_part: "item", waste_pct: 0.1, base_qty: 100.125, base_qty_typed: true };
const labor = { id: "ADD-a2-labor", item: "Fictional underlayment", role: "labor", unit: "sf", qty: 100.125, unit_price: 1.15, extended: 115.14,
  cost_category: "labor", addon: true, addon_id: "a2", addon_part: "labor", qty_typed: true };
assert.deepEqual(shownLine(addon), { qty: 558.354, rate: 2.37, amount: 1323.3 });
assert.deepEqual(shownLine(waste), { qty: 110.14, rate: 1.25, amount: 137.68 }, "the waste-bought quantity: 2 decimals");
assert.deepEqual(shownLine(labor), { qty: 100.125, rate: 1.15, amount: 115.14 }, "100.125 × 1.15, not 100.13 × 1.15 = 115.15");

const total = 1323.3 + 137.68 + 115.14;
const pricing = { lines: [addon, waste, labor], totals: { labor_cost: 115.14, material_cost: 1460.98, labor_bid: 115.14, hard_material_bid: 1460.98,
  material_bid: 1460.98, labor_margin_pct: 0, material_margin_pct: 0, tax_rate_pct: 0, tax: 0, freight_rate_pct: 0, freight: 0, overhead: 0,
  contingency: 0, bond: 0, round_to: 0, rounding_adj: 0, cost: total, bid_total: Math.round(total * 100) / 100, travel_cost: 0,
  by_category: { labor: 115.14, material: 1460.98, equipment: 0, subcontract: 0, other: 0, travel: 0 }, pricing_engine: "legacy", rounding: "per_line" } };
const r = reconcileEstimate(pricing, {});
assert.equal(r.total, 1576.12);
assert.ok(!r.rows.some((row) => row.id === "cents"), "no line rounding between the lines and the bid");

const wb = readFileSync(new URL("../frontend/src/components/EstimateWorkbench.jsx", import.meta.url), "utf8");
assert.match(wb, /const baseQtyText = \(row\) => \(row\.base_qty_typed && !row\.stored \? typedQty\(row\.base_qty\) : fmtQty\(row\.base_qty\)\)/);
assert.match(wb, /` on \$\{baseQtyText\(selected\)\} \$\{selected\.unit\}`/, "the drawer's waste line");
assert.match(wb, /\{ qty: baseQtyText\(row\), unit: row\.unit, v1:/, "the cell's waste title");
console.log("estimate typed add-on quantity exact ok");
