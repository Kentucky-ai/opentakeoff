// The calibration guard ("Your calibration differs from the plan's printed scale") said "lengths ×0.00, areas ×0.00" for a
// 40 ft entry (live check on 7cb01c5b9): it printed the ratio with two decimals, so any calibration more than 200 times
// smaller than the printed scale read as zero, and the person could not tell how far off it was. Under 0.01 the ratio
// keeps two significant figures; from 0.01 up it prints as before.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { scaleRatioText } from "../frontend/src/lib/scaleCheck.js";

assert.equal(scaleRatioText(0.0042), "0.0042");
assert.equal(scaleRatioText(0.0042 ** 2), "0.000018");
assert.equal(scaleRatioText(0.004999), "0.005");
assert.notEqual(scaleRatioText(0.003), "0.00");
assert.equal(scaleRatioText(0.25), "0.25");
assert.equal(scaleRatioText(1), "1.00");
assert.equal(scaleRatioText(12.345), "12.35");
assert.equal(scaleRatioText(0), "—");
assert.equal(scaleRatioText(NaN), "—");
const canvas = readFileSync(new URL("../frontend/src/pages/TakeoffCanvas.jsx", import.meta.url), "utf8");
assert.match(canvas, /c=\{\[scaleRatioText\(k\), scaleRatioText\(k \* k\)\]\}/, "the guard prints the ratio through scaleRatioText");
console.log("scale ratio text: ok");
