// The canvas's Label picker never lists a model's internal review marks (retest 2026-12-16: "Equipment (check)" and
// "Fitting (check)" showed as phase/area labels after HVAC suggestions were kept). Run: node scripts/test_label_review_marks.mjs
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { isReviewMark, pickerLabels, pickerValue } from "../frontend/src/lib/shapeLabels.js";

assert.equal(isReviewMark("Equipment (check)"), true);
assert.equal(isReviewMark("Fitting (check)"), true);
assert.equal(isReviewMark("Needs size (check)"), true);
assert.equal(isReviewMark("Level 2"), false);
assert.equal(isReviewMark("204 Break"), false);
assert.equal(isReviewMark(null), false);
assert.deepEqual(pickerLabels(["Level 2", "Equipment (check)", "Phase A", "Fitting (check)"]), ["Level 2", "Phase A"]);
assert.deepEqual(pickerLabels(null), []);
assert.equal(pickerValue("Equipment (check)"), "", "a review mark reads as No label");
assert.equal(pickerValue("Level 2"), "Level 2");

const src = readFileSync(new URL("../frontend/src/pages/TakeoffCanvas.jsx", import.meta.url), "utf8");
assert.match(src, /if \(v && !isReviewMark\(v\)\) vocab\.add\(v\)/, "a kept suggestion's review mark never joins the label list");
assert.match(src, /\{pickerLabels\(shapeLabels\)\.map\(\(v\) => <option/, "the picker lists no review marks");
assert.match(src, /const cur = pickerValue\(/);
console.log("label review marks ok");
