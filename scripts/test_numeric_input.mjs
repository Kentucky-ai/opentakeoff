// lib/numericInput.js: clearing a numeric estimate field reverts it instead of committing 0.
import assert from "node:assert/strict";
import { blurNumber, parseAmountText, parseNumberField } from "../frontend/src/lib/numericInput.js";

assert.equal(parseNumberField("12.5"), 12.5);
assert.equal(parseNumberField(" 0 "), 0);   // a typed zero is a real zero
assert.equal(parseNumberField(""), null);
assert.equal(parseNumberField("   "), null);
assert.equal(parseNumberField(undefined), null);
assert.equal(parseNumberField("abc"), null);
assert.equal(parseNumberField("Infinity"), null);
assert.equal(parseNumberField("-1", { min: 0 }), null);
assert.equal(parseNumberField("101", { max: 100 }), null);
assert.equal(parseNumberField("100", { max: 100 }), 100);

const field = (value) => ({ target: { value } });
const cleared = field("");
assert.equal(blurNumber(cleared, 15), null);
assert.equal(cleared.target.value, "15");   // the profit box shows 15 again, nothing committed
const unset = field("x");
assert.equal(blurNumber(unset, undefined), null);
assert.equal(unset.target.value, "");
const typed = field("7.25");
assert.equal(blurNumber(typed, 15), 7.25);
assert.equal(typed.target.value, "7.25");
// a typed estimate or library figure: grouped thousands, a decimal point or a decimal comma. "12,5" is 12.5, never 125
// (sweep 09; QA 2026-11-30: a decimal comma is read, not refused); scripts/test_decimal_input.mjs has the full table
assert.equal(parseAmountText("1,250.50"), 1250.5);
assert.equal(parseAmountText("$45"), 45);
assert.equal(parseAmountText("$ 1,000"), 1000);
assert.equal(parseAmountText(" 637.58 "), 637.58);
assert.equal(parseAmountText(".5"), 0.5);
assert.equal(parseAmountText("0"), 0);
assert.equal(parseAmountText(""), null);
assert.equal(parseAmountText("  "), null);
assert.equal(parseAmountText(undefined), null);
assert.equal(parseAmountText("-5"), -5);   // a negative is the caller's message ("Enter a quantity of 0 or more.")
assert.equal(parseAmountText("12,5", { decimal: "." }), 12.5);
assert.equal(parseAmountText("1.234,56", { decimal: "." }), 1234.56);
assert.equal(parseAmountText("1,25", { decimal: "." }), 1.25);
for (const bad of ["1,2,3", "4O,500.25", "12 5", "abc", "1e400", "Infinity", "$", ".", "1..2", "--5"]) {
  assert(Number.isNaN(parseAmountText(bad)), `${JSON.stringify(bad)} is refused`);
}
console.log("numeric input: blank and non-finite entries revert; typed numbers (zero included) commit");
