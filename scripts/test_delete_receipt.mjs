// The receipt of a send that only took deleted conditions out of the estimate says what happened in plain words
// (frontend/src/lib/autosend.js deleteReceipt). Tester 2026-12-15: after deleting CT the toast read "Saved to estimate —
// no conditions · estimate now 646 SF · 8 EA · 7 merged into existing scope items", which said nothing of the delete.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { deleteReceipt } from "../frontend/src/lib/autosend.js";

assert.equal(deleteReceipt(["CT"], [{ finish_tag: "CT", lines: 3 }]), "Deleted CT. Its 3 estimate lines were removed.");
assert.equal(deleteReceipt(["CT"], [{ finish_tag: "CT", lines: 1 }]), "Deleted CT. Its estimate line was removed.");
assert.equal(deleteReceipt(["CT"], []), "Deleted CT. It had no lines in the estimate.");
assert.equal(deleteReceipt(["CT", "GWB"], [{ lines: 3 }, { lines: 2 }]), "Deleted CT, GWB. Their 5 estimate lines were removed.");
assert.equal(deleteReceipt(["A", "B", "C", "D", "E"], [{ lines: 5 }]), "Deleted A, B, C +2 more. Their 5 estimate lines were removed.");
assert.equal(deleteReceipt([], undefined), "Deleted the condition. It had no lines in the estimate.");
for (const s of [deleteReceipt(["CT"], [{ lines: 3 }])]) assert.ok(!/merged into existing scope|estimate now/.test(s));

// the canvas uses it for a send that carried only deletes, on the delete's own toast (its Undo kept while that delete is
// the step on top of the history: lib/historyOffer.js)
const canvas = readFileSync(new URL("../frontend/src/pages/TakeoffCanvas.jsx", import.meta.url), "utf8");
assert.match(canvas, /deleteReceipt\(goneIds\.map\(\(x\) => deletedTagsRef\.current\.get\(x\)\), r\.removed_lines\)/);
assert.match(canvas, /live \? \{ tone: "info", key: "canvas-delete", action: undoOffer\("canvas-delete"\) \}/);
console.log("delete receipt ok");
