// A typed price's toast (with its Undo) names the unit the price is per. On a line with no unit it read "$24.50 /" (live
// test 2026-12-15); a blank unit is a lump sum (pricing.py, isLumpSum), so it reads "$24.50 / ls".
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { isLumpSum, lineUnit, perUnitText } from "../frontend/src/lib/estimateGrid.js";

assert.equal(lineUnit("ea"), "ea");
assert.equal(lineUnit(" SF "), "SF");
for (const blank of ["", "  ", null, undefined]) {
  assert.equal(lineUnit(blank), "ls", `blank unit ${JSON.stringify(blank)}`);
  if (blank !== "  ") assert.equal(isLumpSum(blank), true, "the same lump sum the pricing reads");
}
assert.equal(perUnitText("$24.50", ""), "$24.50 / ls");
assert.equal(perUnitText("$24.50", "ea"), "$24.50 / ea");
assert.doesNotMatch(perUnitText("$24.50", undefined), /\/\s*$/, "never a dangling slash");

// every place the estimate grid writes a price per the line's unit goes through lineUnit
const src = readFileSync(new URL("../frontend/src/components/EstimateWorkbench.jsx", import.meta.url), "utf8");
assert.match(src, /formatMoney\(value, currency\)\} \/ \$\{lineUnit\(row\.unit\)\}/, "the price toast");
assert.match(src, /tx\("\{\{item\}\}: labor \{\{money\}\} \/ \{\{unit\}\}", \{ item: row\.item, money: formatMoney\(value, currency\), unit: lineUnit\(row\.unit\) \}\)/, "the labor toast");
assert.match(src, /const per = \(v\) => `\$\{formatMoney\(v, currency\)\}\/\$\{lineUnit\(row\.unit\)\}`;/, "the check-the-price dialog");
assert.match(src, /It returns to \$\{perUnitText\(formatMoney\(row\.library_price, currency\), row\.unit\)\}/);
assert.doesNotMatch(src, /\} \/ \$\{row\.unit\}/, "no price / row.unit left that a blank unit leaves dangling");
assert.doesNotMatch(src, /\}\/\$\{row\.unit\}/);
console.log("price toasts name the unit, ls for a line with none");
