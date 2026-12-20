// Live test 81: 0 SF and 99,999,999,999 SF quantities went into the estimate without a word (a $473M bid), and a refused
// figure (a negative, letters, "1e9") showed only a red outline. lib/estimateGrid.js adds an absolute plausibility bound
// beside priceSanity / outlierLines (additive: those compare with the line's references and the rest of the bid).
// Run: node scripts/test_estimate_plausible.mjs
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { quantitySanity, rateSanity, priceSanity, PLAUSIBLE_LINE } from "../frontend/src/lib/estimateGrid.js";

// quantities
assert.deepEqual(quantitySanity({ value: 0, unit: "SF" }), { kind: "zero" }, "a 0 asks: the line comes to nothing");
assert.equal(quantitySanity({ value: 99_999_999_999, unit: "SF" }).kind, "huge", "the live test's figure asks");
assert.equal(quantitySanity({ value: 99_999_999_999, unit: "SF" }).limit, 10_000_000);
assert.equal(quantitySanity({ value: 250_000, unit: "SF" }), null, "a big floor plate is fine");
assert.equal(quantitySanity({ value: 1_500, unit: "sq" }), null);
assert.equal(quantitySanity({ value: 200_000, unit: "sq" }).kind, "huge", "squares are 100 sf: the bound scales");
assert.equal(quantitySanity({ value: 2_000_000, unit: "LF" }).kind, "huge");
assert.equal(quantitySanity({ value: 120, unit: "EA" }), null);
assert.equal(quantitySanity({ value: 5_000_000, unit: "EA" }).kind, "huge");
assert.equal(quantitySanity({ value: 5_000, unit: "ls" }), null, "a unit with no kind gets the wide bound");
assert.equal(quantitySanity({ value: null, unit: "SF" }), null, "blank goes back to the takeoff: not asked");
assert.equal(quantitySanity({ value: -4, unit: "SF" }), null, "a refused figure is refused, not asked");
assert.equal(quantitySanity({ value: NaN, unit: "SF" }), null);
// a line amount past the bound, with the line's price
const amt = quantitySanity({ value: 9_000_000, unit: "SF", price: 50 });
assert.equal(amt.kind, "amount"); assert.equal(amt.amount, 450_000_000); assert.equal(amt.limit, PLAUSIBLE_LINE);
assert.equal(quantitySanity({ value: 9_000, unit: "SF", price: 50 }), null);

// unit costs
assert.equal(rateSanity({ value: 99_999_999_999, unit: "SF" }).kind, "rate");
assert.equal(rateSanity({ value: 4.25, unit: "SF", qty: 3_000 }), null);
assert.equal(rateSanity({ value: 250_000, unit: "EA" }), null, "an elevator is a real price per each");
assert.equal(rateSanity({ value: 60, unit: "SF", qty: 2_000_000 }).kind, "amount", "a line past $100M asks");
assert.equal(rateSanity({ value: 0, unit: "SF" }), null);
// priceSanity is untouched by the absolute bound (the relative rule stays its own)
assert.equal(priceSanity({ value: 2.4, library: 1.85 }), null);

// the grid wires them, and a refused figure says why under its cell
const src = readFileSync(new URL("../frontend/src/components/EstimateWorkbench.jsx", import.meta.url), "utf8");
const cell = src.slice(src.indexOf("function Cell("), src.indexOf("const normWords"));
assert.match(cell, /className="eg-cell-error" id=\{errId\} role="alert">\{error\}/, "the reason shows under the cell");
assert.match(cell, /aria-describedby=\{error \? errId : undefined\}/);
const qty = src.slice(src.indexOf("async function commitQty("), src.indexOf("const canAddLabor"));
assert.ok(qty.indexOf("quantityLooksRight(row, value)") > 0 && qty.indexOf("quantityLooksRight(row, value)") < qty.indexOf("attempt("), "asked before it saves");
const price = src.slice(src.indexOf("async function priceLooksRight("), src.indexOf("async function quantityLooksRight("));
assert.ok(price.indexOf("rateSanity(") > 0 && price.indexOf("rateSanity(") < price.indexOf("priceSanity("), "the absolute bound is asked first");
assert.match(src, /quantityLooksRight\(row, v\)\)\) \{ if \(el\) el\.value = \(row\.waste_pct \|\| row\.stored \? qtyText : typedQty\)\(row\.qty\); return; \} attempt\(`\$\{row\.id\}:qty`, \(\) => commitAddon/, "an added line's quantity is asked too");

console.log("estimate plausibility: ok");
