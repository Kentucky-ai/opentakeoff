// Ctrl+Z did not undo a scale change (tester W16): Calibrate, a standard scale or the Check tool's Recalibrate set the
// sheet's scale with no history step, so Ctrl+Z took back the last takeoff instead, and the re-measure that follows a
// scale change dropped the history. A scale change is now its own step (lib/scaleHistory.js): Ctrl+Z puts the sheet's
// previous scale (or none) back and the takeoffs re-measure; Ctrl+Shift+Z sets it again.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { scaleEntry, applyScaleEntry } from "../frontend/src/lib/scaleHistory.js";

const o1 = { via: "standard_select", confirmed: true }, o2 = { via: "calibrate", confirmed: true };
const e = scaleEntry("A1", { upp: 0.02, origin: o1 }, { upp: 0.03, origin: o2 });
assert.equal(e.family, "scale");
let r = applyScaleEntry({ A1: 0.03, B2: 0.5 }, { A1: o2, B2: o1 }, e, "undo");
assert.deepEqual(r, { scales: { A1: 0.02, B2: 0.5 }, origins: { A1: o1, B2: o1 } }, "undo: the earlier scale and how it was set");
r = applyScaleEntry(r.scales, r.origins, e, "redo");
assert.deepEqual(r, { scales: { A1: 0.03, B2: 0.5 }, origins: { A1: o2, B2: o1 } });
// a first scale undone: the sheet has none again
const first = scaleEntry("A1", { upp: undefined, origin: undefined }, { upp: 0.03, origin: o2 });
r = applyScaleEntry({ A1: 0.03 }, { A1: o2 }, first, "undo");
assert.deepEqual(r, { scales: {}, origins: {} });
assert.equal(scaleEntry("A1", { upp: 0.03, origin: o2 }, { upp: 0.03, origin: o2 }), null, "no change, no step");

const canvas = readFileSync(new URL("../frontend/src/pages/TakeoffCanvas.jsx", import.meta.url), "utf8");
assert.ok(canvas.includes('if (e.family === "scale")'), "undo and redo know the step");
assert.equal(canvas.split("recordScaleStep(").length - 1 >= 3, true, "Calibrate, Recalibrate and a picked scale record it");
assert.ok(/keepCarry = \(x\) => x\?\.family === "carry" \|\| x\?\.family === "scale"/.test(canvas), "the re-measure keeps the scale steps");
console.log("scale undo: ok");
