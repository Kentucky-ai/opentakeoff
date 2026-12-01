import assert from "node:assert/strict";
import { buildupRowQty, orderReport, purchaseCeil } from "../frontend/src/lib/totals.js";

assert.equal(buildupRowQty({ unit: "bag", coverage: 55, waste_pct: .1 }, { sf: 100 }).qty, 2);
assert.equal(purchaseCeil(2.0000000000000004), 2);
assert.equal(purchaseCeil(1e-10), 1);
assert.equal(purchaseCeil(1.00000001), 2);

const conditions = [
  { id: "a", finish_tag: "A", buildup: [{ item: "Fictional coating", role: "adhesive", unit: "gal", coverage: 100 }] },
  { id: "b", finish_tag: "B", buildup: [{ item: "Fictional coating", role: "adhesive", unit: "pail", coverage: 100 }] },
];
const shapes = conditions.map(c => ({ id: c.id, condition_id: c.id, measure_role: "floor_area", computed: { area_sf: 100 } }));
const orders = orderReport(conditions, shapes, { supporting_waste: "own" }).materialTotal;
assert.equal(orders.length, 2, "same name in gallons and pails must remain separate buys");
assert.deepEqual(orders.map(row => [row.unit, row.qty]), [["gal", 1], ["pail", 1]]);
conditions[1].buildup[0].unit = "gallons";
assert.equal(orderReport(conditions, shapes, { supporting_waste: "own" }).materialTotal.length, 1);

conditions.forEach(c => { c.buildup[0].unit = "bag"; c.buildup[0].coverage = 1000000; });
shapes.forEach(s => { s.computed.area_sf = 500000.2; });
assert.equal(orderReport(conditions, shapes, { supporting_waste: "own" }).materialTotal[0].qty, 2,
  "whole-pack ceiling must use unrounded summed demand");
console.log("Purchase accuracy: float boundaries, tiny demand and unit-separated orders passed");
