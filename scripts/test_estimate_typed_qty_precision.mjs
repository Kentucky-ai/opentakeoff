// A quantity typed on the Estimate keeps the decimals typed (tester 2026-12-15, item 11c: "12.345 is stored as 12.35").
// The edit and the priced line keep 12.345 (backend/tests/test_typed_qty_precision.py); the cell that holds it printed
// the grid's two-decimal figure, so after the save it read 12.35 and an edit started from that. A typed quantity's cell
// (a line's own quantity, an add-on's) now holds every decimal typed; measured quantities print as before.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { parseAmountText } from "../frontend/src/lib/numericInput.js";
import { shownQty, typedQtyText } from "../frontend/src/lib/estimateGrid.js";

assert.equal(typedQtyText(12.345, "en-US"), "12.345");
assert.equal(typedQtyText(1234.5678, "en-US"), "1,234.5678");
assert.equal(typedQtyText(12.5, "en-US"), "12.5");
assert.equal(typedQtyText(null), "");
assert.equal(typedQtyText(12.345, "de-DE"), "12,345");
// what the cell holds reads back as the same figure (no drift on a second save)
for (const v of [12.345, 1234.5678, 0.125, 7]) assert.equal(parseAmountText(typedQtyText(v, "en-US"), { decimal: "." }), v);
assert.equal(parseAmountText(typedQtyText(12.345, "de-DE"), { decimal: "," }), 12.345);
// the grid still prints two decimals where it prints, not where it edits
assert.equal(shownQty(12.345), 12.35);

const wb = readFileSync(new URL("../frontend/src/components/EstimateWorkbench.jsx", import.meta.url), "utf8");
assert.match(wb, /<Cell value=\{row\.qty\} format=\{typedShown\(row\)\}/, "a typed line quantity's cell keeps its decimals");
// (owner E2: the labor typed on a typed material line, pricing qty_typed, prints its typed figure too)
assert.match(wb, /const typedShown = \(row\) => \(\(row\.qty_override \|\| row\.qty_typed\) && !row\.stored \? typedQty : qtyText\)/, "(a metric row's is a conversion: test_estimate_metric_typed_qty)");
assert.match(wb, /<Cell value=\{row\.qty\} format=\{row\.waste_pct \|\| row\.stored \? qtyText : typedQty\}/, "an add-on's typed quantity too");
assert.match(wb, /qtyText: typedQty\(value\)/, "the saved toast says the figure typed");
assert.doesNotMatch(wb, /onEdit\("line_override", \{ qty: [^}]*(?:toFixed|shownQty|Math\.round)/, "the edit sends the figure typed");
console.log("estimate typed quantity precision ok");
