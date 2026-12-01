// The shared length parser behind the condition's height, thickness, rise, drop and depth boxes (lib/lengthInput.js).
import assert from "node:assert/strict";
import { parseLength, formatLength, understood } from "../frontend/src/lib/lengthInput.js";
const ft = (t, o = {}) => parseLength(t, o).value;
// heights: every way an estimator writes nine and a half feet
for (const t of ["9.5", "9'-6\"", "9' 6\"", "9'6", "9-6", "9ft 6in", "9 ft 6 in", "114\"", "114 in", "9' 6 \"", "9'-6.0\""]) assert.equal(ft(t), 9.5, t);
assert.equal(ft("9' 1/2\""), +(9 + 0.5 / 12).toFixed(10), "9 ft and half an inch");
assert.equal(ft("9'"), 9); assert.equal(ft("10"), 10); assert.equal(ft("8'-0\""), 8);
assert.equal(ft("9' 6 1/2\""), +(9 + 6.5 / 12).toFixed(10), "fractional inches");
assert.equal(ft("3/4\""), 0.0625, "an inch value alone is inches, stored in feet");
// a 4" slab depth is a third of a foot, not 0.3333: 2,352 SF of slab is 29.04 CY (784 CF), never 29.03 (concrete trade
// check 2026-11-21: 4 places sold 0.003 CY less concrete per 2,352 SF)
assert.equal(Math.round(2352 * ft('4"') * 100) / 100, 784);
assert.ok(Math.abs(ft('4"') - 1 / 3) < 1e-9);
assert.deepEqual(parseLength(""), { value: null }); assert.deepEqual(parseLength("   "), { value: null });
for (const bad of ["abc", "-5", "9'-12\"", "9..5", "1e3", "9'-6\"x", "ft", "'"]) assert.ok(parseLength(bad).error, `${bad} is refused`);
assert.ok(parseLength("5000").error && /over 1000 ft/.test(parseLength("5000").error));
// thickness is stored in inches
assert.equal(ft("0.5", { field: "in" }), 0.5, "bare = inches"); assert.equal(ft("1/2\"", { field: "in" }), 0.5); assert.equal(ft("1/2", { field: "in" }), 0.5);
assert.equal(ft("3/4\"", { field: "in" }), 0.75); assert.equal(ft("1'", { field: "in" }), 12); assert.equal(ft("1' 2\"", { field: "in" }), 14);
// metric: metres (heights), millimetres (thickness)
const m = { units: "metric" };
assert.equal(ft("2.9", m), +(2.9 / 0.3048).toFixed(10)); assert.equal(ft("2.9m", m), ft("2.9", m)); assert.equal(ft("290cm", m), ft("2.9", m)); assert.equal(ft("2900 mm", m), ft("2.9", m));
assert.equal(ft("9'-6\"", m), 9.5, "plain feet-and-inches still reads in a metric job");
assert.equal(ft("12", { units: "metric", field: "in" }), +(12 / 25.4).toFixed(10), "12 mm"); assert.equal(ft("12mm", { units: "metric", field: "in" }), +(12 / 25.4).toFixed(10));
// what was understood is shown back
assert.equal(understood("9'-6\""), "= 9.5 ft"); assert.equal(understood("114\""), "= 9.5 ft"); assert.equal(understood("9.5"), "", "a plain number needs no echo");
assert.equal(understood("1/2\"", { field: "in" }), "= 0.5 in"); assert.equal(understood("2900mm", m), "= 2.9 m (9.514 ft)");
assert.equal(understood("abc"), "");
// the box shows the stored value in its own units
assert.equal(formatLength(9.5), "9.5"); assert.equal(formatLength(9.5, m), "2.896"); assert.equal(formatLength(0.5, { field: "in" }), "0.5");
assert.equal(formatLength(0.5, { units: "metric", field: "in" }), "12.7"); assert.equal(formatLength(null), ""); assert.equal(formatLength(""), "");
console.log("length input: ok");

// Every length box on a condition goes through the one parser (a number box refused 9'-6"): the canvas panel (height,
// thickness, rise, drop, a trade's height and depth), the Add-condition dialog and the Library editor.
import fs from "node:fs";
const read = (p) => fs.readFileSync(new URL(p, import.meta.url), "utf8");
const canvas = fs.readFileSync(new URL("../frontend/src/pages/TakeoffCanvas.jsx", import.meta.url), "latin1");
for (const label of ["Condition wall height in feet", "Condition thickness in inches", "Condition height in feet", "Condition depth in feet"])
  assert.match(canvas, new RegExp(`<LengthInput[^>]*aria-label=\\{tx\\("${label}"\\)\\}`), label);
assert.match(canvas, /<LengthInput name=\{`condition-\$\{field\.replace\("_ft", ""\)\}-ft`\}/, "rise and drop");
assert.equal((canvas.match(/aria-label=\{tx\("Condition (wall height|thickness|height|depth) in/g) || []).length, 4);
const dlg = read("../frontend/src/components/AddConditionDialog.jsx");
assert.equal((dlg.match(/<LengthInput/g) || []).length, 2, "dialog height and depth"); assert.doesNotMatch(dlg, /Height \(ft\) <span[^>]*>optional<\/span><input/);
const lib = read("../frontend/src/components/ConditionLibraryPanel.jsx");
assert.equal((lib.match(/<LengthInput/g) || []).length, 2, "library height and depth");
assert.match(lib, /measureUnit\(r\.measure_kind, units\)/, "the Library table follows the company's units");
assert.match(read("../frontend/src/pages/Library.jsx"), /units=\{data\.settings\?\.units_system === "metric"/, "the Library hands the company's units to the conditions");
console.log("length boxes wired: ok");
