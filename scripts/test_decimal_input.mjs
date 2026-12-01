// lib/numericInput.js parseDecimalInput: a decimal comma is read, never dropped ("6,5" saved 65 % in Settings > Markups
// & tax, QA 2026-11-30). Every money and percent box reads through it.
import assert from "node:assert/strict";
import { decimalMark, normalizeAmountText, parseAmountText, parseDecimalInput, parseNumberField } from "../frontend/src/lib/numericInput.js";

const v = (raw, o) => parseDecimalInput(raw, o).value;
const err = (raw, o) => parseDecimalInput(raw, o).error;
const EN = { decimal: "." }, FR = { decimal: "," };
const PCT = { grouping: false };

// both notations, in both locales
for (const o of [EN, FR, { ...EN, ...PCT }, { ...FR, ...PCT }]) {
  assert.equal(v("6,5", o), 6.5, "6,5 is 6.5, never 65");
  assert.equal(v("6.5", o), 6.5);
  assert.equal(v(" 12 ", o), 12);
  assert.equal(v("0,125", o), 0.125);
  assert.equal(v(",5", o), 0.5);
  assert.equal(v("12 %", o), 12);
  assert.equal(v("", o), null); assert.equal(err("", o), "");
  assert.equal(v("0", o), 0); assert.equal(err("0", o), "");
}
// grouped money
assert.equal(v("1,250.50", EN), 1250.5);
assert.equal(v("1.250,50", EN), 1250.5);
assert.equal(v("1.250,50", FR), 1250.5);
assert.equal(v("1,250,000", EN), 1250000);
assert.equal(v("1 250,50", FR), 1250.5);
assert.equal(v("$ 1,000", EN), 1000);
assert.equal(v("$45", EN), 45);
// the one ambiguous shape follows the locale for money...
assert.equal(v("1,250", EN), 1250);
assert.equal(v("1,250", FR), 1.25);
assert.equal(v("1.250", EN), 1.25);
assert.equal(v("1.250", FR), 1250);
// ...and is refused, with a message, in a percent where it would be a thousands group
assert.equal(v("1,250", { ...EN, ...PCT }), null);
assert.match(err("1,250", { ...EN, ...PCT }), /thousands separator/);
assert.equal(v("1,250", { ...FR, ...PCT }), 1.25);
// invalid: a message, never a value
for (const bad of ["4O,500.25", "abc", "1,2,3", "12 5", "1..2", "--5", "$", ".", "1e400", "Infinity", "1,25.5", "1.2.3,4", "6,5.2", "1,2345.6"]) {
  for (const o of [EN, FR]) {
    assert.equal(v(bad, o), null, `${bad} is refused`);
    assert.ok(err(bad, o), `${bad} says why`);
  }
}
assert.equal(v("1,250.50", { ...EN, ...PCT }), null, "a percent has no thousands");
// bounds and sign
assert.equal(v("-5", EN), null); assert.match(err("-5", EN), /0 or more/);
assert.equal(v("-5", { ...EN, allowNegative: true }), -5);
assert.equal(v("101", { ...EN, max: 100 }), null); assert.match(err("101", { ...EN, max: 100 }), /too large/);
assert.equal(v("100", { ...EN, max: 100 }), 100);
// the older helpers read the same way
assert.equal(parseAmountText("12,5", EN), 12.5);
assert.ok(Number.isNaN(parseAmountText("4O,500.25", EN)));
assert.equal(parseAmountText("-5", EN), -5);
assert.equal(parseNumberField("6,5", { decimal: "." }), 6.5);
assert.equal(normalizeAmountText("1.250,50", EN), "1250.5");
assert.equal(normalizeAmountText("4O", EN), "4O");
// the locale's mark
assert.equal(decimalMark("en-US"), ".");
assert.equal(decimalMark("fr"), ",");
assert.equal(decimalMark("es"), ",");
console.log("decimal input: 6,5 and 6.5 both read 6.5; grouped money in either notation; ambiguous and invalid text refused with a message");
