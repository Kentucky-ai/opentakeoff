// A quantity typed over an Estimate line is priced and printed as typed, to at most 4 decimals (owner decision E2;
// backend/tests/test_typed_qty_exact.py for the engine and the exports). 558.354 SF typed at $2.37/SF read 558.354 in its
// cell beside an amount priced on 558.35 ($1,323.29): the grid's amount now is 558.354 × $2.37 = $1,323.30, the engine's,
// and every place the grid prints the line's quantity prints 558.354. A measured quantity keeps its two decimals.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { parseAmountText } from "../frontend/src/lib/numericInput.js";
import { TYPED_QTY_PLACES, lineQty, reconcileEstimate, shownLine, typedPlaces, typedQty, typedQtyText } from "../frontend/src/lib/estimateGrid.js";

// the one rule (backend markup.typed_qty / typed_places)
assert.equal(TYPED_QTY_PLACES, 4);
assert.deepEqual([13, 558.3, 558.35, 558.354, 558.3541, 558.35449].map(typedPlaces), [0, 1, 2, 3, 4, 4]);
assert.equal(typedQty(558.35449), 558.3545);
assert.equal(typedQty(558.354449), 558.3544);
assert.equal(typedQty(null), null);
// its cell: the decimals typed, up to four, read back as the figure priced
assert.equal(typedQtyText(558.354, "en-US"), "558.354");
assert.equal(typedQtyText(558.354449, "en-US"), "558.3544");
assert.equal(typedQtyText(1234.5678, "en-US"), "1,234.5678");
assert.equal(parseAmountText(typedQtyText(558.35449, "en-US"), { decimal: "." }), typedQty(558.35449));

// the line's amount: the typed quantity × the unit price, as the engine prices it
const typed = { id: "L1", item: "Fictional carpet tile", role: "finish", unit: "sf", qty: 558.354, unit_price: 2.37, extended: 1323.3,
  cost_category: "material", qty_override: true, qty_typed: true };
const measured = { id: "L2", item: "Fictional rubber base", role: "base", unit: "lf", qty: 120.456, unit_price: 1.25, extended: 150.58,
  cost_category: "material" };
assert.deepEqual(shownLine(typed), { qty: 558.354, rate: 2.37, amount: 1323.3 });
assert.equal(lineQty(typed), 558.354);
assert.deepEqual(shownLine(measured), { qty: 120.46, rate: 1.25, amount: 150.58 }, "a measured line on its 2 decimals");
assert.equal(shownLine({ ...typed, qty: 558.35449, extended: 1323.3 }).qty, 558.3545, "more than 4 decimals: 4, priced and printed");
// the labor typed on a typed material line carries its quantity (pricing qty_typed without qty_override)
assert.equal(shownLine({ ...typed, id: "L3", role: "labor", unit_price: 1.15, extended: 642.11, qty_override: undefined }).amount, 642.11);

// the grid ties to the engine's total to the cent, with no "Line rounding" row
const pricing = { lines: [typed, measured], totals: { labor_cost: 0, material_cost: 1473.88, labor_bid: 0, hard_material_bid: 1473.88,
  material_bid: 1473.88, labor_margin_pct: 0, material_margin_pct: 0, tax_rate_pct: 0, tax: 0, freight_rate_pct: 0, freight: 0,
  overhead: 0, contingency: 0, bond: 0, round_to: 0, rounding_adj: 0, cost: 1473.88, bid_total: 1473.88, travel_cost: 0,
  by_category: { labor: 0, material: 1473.88, equipment: 0, subcontract: 0, other: 0, travel: 0 }, pricing_engine: "legacy", rounding: "per_line" } };
const r = reconcileEstimate(pricing, {});
assert.equal(r.lines.get("L1").amount, 1323.3);
assert.equal(r.material, 1473.88);
assert.equal(r.total, 1473.88);
assert.ok(!r.rows.some((row) => row.id === "cents"), "no line rounding between the lines and the bid");

// every place the grid prints a typed line's quantity prints it as typed; a metric row's is a conversion (2 decimals)
const wb = readFileSync(new URL("../frontend/src/components/EstimateWorkbench.jsx", import.meta.url), "utf8");
assert.match(wb, /const typedShown = \(row\) => \(\(row\.qty_override \|\| row\.qty_typed\) && !row\.stored \? typedQty : qtyText\)/);
assert.match(wb, /\{row\.qty == null \? tx\("needs qty"\) : lineQtyText\(row\)\}/, "a locked row");
assert.match(wb, /<dd data-num="">\{lineQtyText\(selected\)\} \{selected\.unit\}/, "the line drawer");
assert.match(wb, /c=\{\[lineQtyText\(selected\), selected\.unit\]\}/, "the drawer's override note");
console.log("estimate typed quantity exact ok");
