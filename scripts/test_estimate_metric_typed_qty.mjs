// A quantity typed in a metric Estimate is saved as the Estimate prints and prices it (live check on 7cb01c5b9): 50 m typed
// on a linear line was saved as 164.0419947… ft, so after switching back to imperial the line read "164.041995 lf". Amounts
// are priced on the printed 2-decimal quantity (backend markup.line_amount), so the stored quantity is that quantity: a
// typed metric figure is saved to 2 decimals in the stored unit, its Undo puts back the stored figure as it was (never a
// round trip through metres), and a metric row shows its typed quantity to 2 decimals like every converted figure.
// Switching units writes nothing.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { metricLine, toStoredQty } from "../frontend/src/lib/units.js";

const lf = { id: "1", qty: 100, unit: "lf", unit_price: 3, qty_override: true };
const m = metricLine(lf, "metric");
assert.equal(toStoredQty(m, 50), 164.04, "50 m is saved as 164.04 lf, never 164.0419947…");
assert.equal(toStoredQty(m, 30.48), 100);
assert.equal(toStoredQty(m, null), null);
assert.ok(Number.isNaN(toStoredQty(m, NaN)), "a refused figure stays refused");
assert.equal(toStoredQty(lf, 12.3456), 12.3456, "an imperial line's typed figure goes as typed");
assert.equal(toStoredQty({ id: "2", qty: 4, unit: "EA" }, 5), 5);

const wb = readFileSync(new URL("../frontend/src/components/EstimateWorkbench.jsx", import.meta.url), "utf8");
const commitQty = wb.slice(wb.indexOf("async function commitQty"), wb.indexOf("const canAddLabor"));
assert.ok(!commitQty.includes("toStoredQty(row, row.qty)"), "Undo puts back the stored quantity, not one converted to metres and back");
assert.match(commitQty, /storedLine\(row\)\.qty/);
// a converted (metric) row prints its typed quantity as the grid prints every quantity, never the 6 decimals of a typed one
assert.ok(!/format=\{row\.qty_override \? typedQty : qtyText\}/.test(wb), "a metric row's typed quantity prints to 2 decimals");
assert.match(wb, /const typedShown = \(row\) => \(\(row\.qty_override \|\| row\.qty_typed\) && !row\.stored \? typedQty : qtyText\)/);
console.log("estimate metric typed qty: ok");
