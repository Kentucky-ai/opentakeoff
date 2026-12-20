// Estimate quantities (tester report W4 on 90d2dcfa9): the quantity cell of a measured line and the Add-a-line row follow
// one rule. "-5", "abc" or "1e9" in the cell left the junk text showing; the add row took a 0 or a huge figure without
// the questions the cell asks. Now both refuse a negative or unreadable figure with the same words (the cell puts the
// saved figure back) and both ask before a 0, a figure past any one line, or a line amount past the bound.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { typedQtyRefusal, qtyRefusalText, quantityQuestion } from "../frontend/src/lib/estimateGrid.js";

// the one rule: blank and any finite figure of 0 or more pass; a negative or an unreadable figure is refused
assert.equal(typedQtyRefusal(null), null);
assert.equal(typedQtyRefusal(0), null);
assert.equal(typedQtyRefusal(12.5), null);
assert.equal(typedQtyRefusal(1e12), null, "a huge figure is asked about, not refused");
assert.equal(typedQtyRefusal(-5), "negative");
assert.equal(typedQtyRefusal(NaN), "format");
assert.equal(typedQtyRefusal(Infinity), "format");
assert.equal(qtyRefusalText("negative"), "Enter a quantity of 0 or more.");
assert.equal(qtyRefusalText("format"), "Type the quantity with a decimal point (12.5) and commas only for thousands (1,250.5).");

// the questions: the same for the cell and the add row (the add row has no takeoff quantity to go back to)
const fmt = { qty: (v) => String(v), money: (v) => `$${v.toFixed(2)}`, perUnit: (p, u) => `$${p}/${u}` };
assert.equal(quantityQuestion({ value: 12, unit: "sf", price: 3, ...fmt }), null);
assert.equal(quantityQuestion({ value: null, unit: "sf", ...fmt }), null);
const zeroCell = quantityQuestion({ value: 0, unit: "SF", price: 3, ...fmt });
assert.equal(zeroCell.title, "Use 0 SF?");
assert.match(zeroCell.body, /^A quantity of 0 makes this line \$0\.00\. To go back to the takeoff quantity/);
const zeroAdd = quantityQuestion({ value: 0, unit: "ea", price: 3, takeoff: false, ...fmt });
assert.equal(zeroAdd.body, "A quantity of 0 makes this line $0.00.");
assert.equal(zeroAdd.confirmLabel, "Use 0 ea");
const huge = quantityQuestion({ value: 1e12, unit: "sf", price: null, takeoff: false, ...fmt });
assert.match(huge.body, /^That is more than 10000000 sf/);
const amount = quantityQuestion({ value: 1_000_000, unit: "ea", price: 500, ...fmt });
assert.match(amount.body, /^At \$500\/ea this line alone comes to/);

// the wiring: the cell refuses by the rule and puts the saved figure back; the add row refuses by the same rule and asks
// the same questions before anything is added
const wb = readFileSync(new URL("../frontend/src/components/EstimateWorkbench.jsx", import.meta.url), "utf8");
const commit = wb.slice(wb.indexOf("async function commitQty"), wb.indexOf("const canAddLabor"));
assert.ok(commit.includes("typedQtyRefusal(value)"), "the cell refuses by the shared rule");
const refusal = commit.slice(commit.indexOf("typedQtyRefusal(value)"), commit.indexOf("return;"));
assert.match(refusal, /input\.value = /, "a refused figure puts the saved quantity back in the cell");
assert.match(wb, /quantityQuestion\(/, "the cell asks the shared questions");
const ed = readFileSync(new URL("../frontend/src/components/EstimateAddLine.jsx", import.meta.url), "utf8");
const add = ed.slice(ed.indexOf("async function add()"), ed.indexOf("const onKey"));
assert.ok(add.includes("typedQtyRefusal(qty)"), "the add row refuses by the shared rule");
assert.ok(add.includes("quantityQuestion(") && add.indexOf("quantityQuestion(") < add.indexOf("await onAdd("),
  "the add row asks before the line is added");
assert.ok(!add.includes('"The quantity is a number."'), "the add row says what the cell says");
console.log("quantity entry rule: ok");
