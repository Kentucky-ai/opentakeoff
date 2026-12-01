// A "Dana deleted CNC-1" warning comes down when Dana's undo brings CNC-1 back (FIX6 run: it stayed up on Sam's screen).
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { conditionBackNotice } from "../frontend/src/lib/conditionDelete.js";

const lost = { id: "c1", text: "Dana Estimator deleted CNC-1. Pick another condition to keep drawing.", what: "CNC-1" };
// still gone: nothing to do yet
assert.equal(conditionBackNotice(lost, [{ id: "c2" }], lost.text, "Dana Estimator"), null);
// back while the warning still shows: it is replaced, naming who brought it back
assert.equal(conditionBackNotice(lost, [{ id: "c1" }], lost.text, "Dana Estimator"), "Dana Estimator brought CNC-1 back. Pick it again to keep drawing.");
assert.equal(conditionBackNotice(lost, [{ id: "c1" }], lost.text), "CNC-1 is back. Pick it again to keep drawing.");
// back after another notice took its place: that newer notice is left alone
assert.equal(conditionBackNotice(lost, [{ id: "c1" }], "Saved", "Dana Estimator"), "");
// nothing remembered
assert.equal(conditionBackNotice(null, [{ id: "c1" }], ""), null);
// the canvas wires it in: remembers the warning it raised and checks it on every condition change
const canvas = readFileSync(new URL("../frontend/src/pages/TakeoffCanvas.jsx", import.meta.url), "utf8");
assert.match(canvas, /lostNoticeRef\.current = \{ id: lost\.id, text: feedbackRef\.current\.text/);
assert.match(canvas, /conditionBackNotice\(lostNoticeRef\.current, conditions, feedbackRef\.current\.text/);
console.log("condition back notice: 7 checks passed");
