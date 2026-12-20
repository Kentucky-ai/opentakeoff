// Undo of a priced condition's delete (live test 79): the restore is sent back to the estimate, and the top bar never
// says "In estimate ✓" while that send (or a delete's) is still owed, or when the server did not commit the restored
// condition. backend/tests/test_condition_delete_undo_estimate.py pins the server side (delete -> undo -> same total).
// Run: node scripts/test_condition_delete_undo_send.mjs
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { autoSendKey } from "../frontend/src/lib/autosend.js";
import { sendStatus } from "../frontend/src/lib/suggestions.js";

const conds = [{ id: "c1", finish_tag: "P-1", committed_fp: "fp" }];
assert.equal(autoSendKey(new Set(), conds, [], [], ["c1"]), "c1:restored", "an undone delete is sent again");
assert.equal(autoSendKey(new Set(), [], [], ["c1"], []), "c1:removed");
assert.equal(sendStatus({ owed: 1 }).short, "Not in estimate yet");

const canvas = readFileSync(new URL("../frontend/src/pages/TakeoffCanvas.jsx", import.meta.url), "utf8");
assert.match(canvas, /owed: readOnly \? 0 : ownedOwed \+ pendingRemovals,/, "a pending removal or restore is owed");
assert.match(canvas, /\+ restoredUnsent\.filter\(\(x\) => conditions\.some\(\(c\) => c\.id === x\) && !dirtyConds\.has\(x\)\)\.length;/);
assert.match(canvas, /const notLanded = restoredUnsent\.filter\(\(x\) => !sentIds\.has\(x\) && conditions\.some\(\(c\) => c\.id === x\)\);/,
  "a restore is cleared only when the server committed it");
assert.doesNotMatch(canvas, /setRestoredUnsent\(\(ids\) => ids\.filter\(\(x\) => !restoredUnsent\.includes\(x\)\)\);/);
assert.match(canvas, /if \(notLanded\.length && !restoreRetriedRef\.current\) \{ restoreRetriedRef\.current = true; autoSendRef\.current\.lastKey = ""; \}/,
  "and is sent once more on its own");
console.log("condition delete undo: the restore is owed until the server commits it passed");
