// A condition just made arms its own tool — count, area or linear — on every path that makes one (live test 66):
// Add condition, Duplicate (a twin armed nothing: only the activation effect could arm, and it never arms from Select),
// with a selected takeoff let go so selection-follows-condition cannot hand the pen back to that shape's condition.
// Run: node scripts/test_new_condition_tool.mjs
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { drawToolFor } from "../frontend/src/lib/firstMeasure.js";

assert.equal(drawToolFor({ trade: "doors_windows", measure_kind: "count" }, "count"), "count");
assert.equal(drawToolFor({ trade: "doors_windows", measure_kind: "count" }, "area"), "count", "a dialog's area pick never arms Area on a count");
assert.equal(drawToolFor({ flooring_type: "unknown", measure_kind: "count" }, "count"), "count", "a flooring count");
assert.equal(drawToolFor({ trade: "painting", measure_kind: "linear" }, "linear"), "linear");

const canvas = readFileSync(new URL("../frontend/src/pages/TakeoffCanvas.jsx", import.meta.url), "utf8");
const helper = canvas.slice(canvas.indexOf("function armNewCondition("), canvas.indexOf("// What the picker hands back"));
assert.match(helper, /const seed = \[picked, own\]\.find\(\(t\) => t && toolAllowed\(c, t\)\);/, "the tool memory takes a tool the condition allows");
assert.match(helper, /setSelectedIds\(\[\]\); setSelectedMarkupId\(null\);\n\s+setActiveCond\(c\.id\);/, "a selected takeoff is let go first");
const twin = canvas.slice(canvas.indexOf("function twinConditionFromDialog("), canvas.indexOf("async function splitCondition("));
assert.match(twin, /armNewCondition\(merged\);/, "Duplicate arms the twin's tool");
assert.doesNotMatch(twin, /setActiveCond\(base\.id\);/);
const add = canvas.slice(canvas.indexOf("function addConditionFromPicker("), canvas.indexOf("function autoCondition("));
assert.match(add, /const want = armNewCondition\(c, measure\);/);
console.log("new condition tool: Add condition and Duplicate arm the condition's own tool passed");
