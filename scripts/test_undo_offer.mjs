// The canvas's "Deleted CT. Undo" toast takes back the delete it names, and only that (QA re-check 2026-12-15: Undo
// after a condition delete did not bring it back; the count stayed at 12, Redo lit up and the total stayed at the
// post-delete figure). The delete's send to the estimate cleared the toast within half a second and its receipt stacked
// below it, so the press on Undo landed on the plan: the armed Count tool placed a count, and Undo took back the count.
// Run: node scripts/test_undo_offer.mjs
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { recordCommand } from "../frontend/src/lib/shapeCommands.js";
import { keepOnClear, offerAfter, offerLive } from "../frontend/src/lib/historyOffer.js";
import { placeToast, toast, clearToast, dismissToast, subscribeToasts } from "../frontend/src/lib/toast.js";

// ── the offer is bound to its own entry, never to whatever is on top ───────────────────────────────────────────────
const drawn = { kind: "add", label: "add CT area" };
const del = { family: "condition", ids: ["c-ct"], label: "delete CT" };
let undo = [], redo = [];
({ undo, redo } = recordCommand(undo, drawn));
({ undo, redo } = recordCommand(undo, del));
let offer = { key: "canvas-delete", entry: del };
assert.equal(offerLive(undo, del), true, "right after the delete its Undo takes back the delete");
assert.equal(offerAfter(offer, undo), offer);
// the plain toolbar undo takes the top; with the delete on top that IS the delete
assert.equal(undo[undo.length - 1], del);
// a count placed after the delete (the press that missed the toast): the offer is withdrawn, it never undoes the count
const count = { kind: "add", label: "add D-0 count" };
const afterCount = recordCommand(undo, count).undo;
assert.equal(offerLive(afterCount, del), false, "the delete is no longer the last step");
assert.equal(offerAfter(offer, afterCount), null, "the offer is withdrawn when another step is on top");
// undone once already (toolbar Ctrl+Z): the offer is spent
assert.equal(offerLive(undo.slice(0, -1), del), false);
assert.equal(offerLive([], null), false);

// ── clearing the canvas message (the auto-send's start) leaves an undo offer standing ──────────────────────────────
assert.equal(keepOnClear("canvas-delete"), true);
assert.equal(keepOnClear("canvas-merge"), true);
assert.equal(keepOnClear("canvas"), false, "an ordinary canvas message is still cleared");

// ── a toast that arrives later never moves the Undo button (the stack grows upward from the status bar) ───────────
const undoToast = { id: "t1", key: "canvas-delete", message: "Deleted CT.", action: { label: "Undo" } };
const receipt = { id: "t2", key: "canvas", message: "Saved to estimate — no conditions" };
const hint = { id: "t3", key: "draw-hint", message: "Click on the plan to start measuring" };
let list = placeToast([], undoToast);
list = placeToast(list, receipt);
list = placeToast(list, hint);
assert.equal(list[list.length - 1], undoToast, "the Undo toast stays at the bottom, where the pointer is");
assert.deepEqual(list.map((t) => t.id), ["t2", "t3", "t1"]);
// a same-key toast still replaces its predecessor, wherever it sits
list = placeToast(list, { id: "t4", key: "canvas", message: "Saving…" });
assert.deepEqual(list.map((t) => t.id), ["t3", "t4", "t1"]);
// a newer toast that has an action of its own ("Drawings read, but some pages could not be read. Open the plans")
// goes in above it too: the Undo the pointer is on still does not move
list = placeToast(list, { id: "t5", key: "index-note", message: "Some pages could not be read.", action: { label: "Open the plans" } });
assert.deepEqual(list.map((t) => t.id), ["t3", "t4", "t5", "t1"]);
// no action anywhere: newest at the bottom, as before; at most five, oldest first out
let plain = [];
for (let i = 0; i < 7; i++) plain = placeToast(plain, { id: `p${i}`, key: null, message: `m${i}` });
assert.deepEqual(plain.map((t) => t.id), ["p2", "p3", "p4", "p5", "p6"]);

// the live module uses it
let seen = [];
const off = subscribeToasts((ts) => { seen = ts; });
const a = toast("Deleted CT.", { key: "canvas-delete", sticky: true, action: { label: "Undo", onClick: () => {} } });
const b = toast("Saved to estimate", { key: "canvas", sticky: true });
assert.deepEqual(seen.map((t) => t.id), [b, a], "the receipt goes in above the Undo toast");
clearToast("canvas"); dismissToast(a); off();
assert.equal(seen.length, 0);

// ── the canvas is wired to it ────────────────────────────────────────────────────────────────────────────────────
const canvas = readFileSync(new URL("../frontend/src/pages/TakeoffCanvas.jsx", import.meta.url), "utf8");
assert.match(canvas, /if \(!text\) \{ if \(prev\.text && !keepOnClear\(prev\.key\)\) clearToast\(prev\.key\);/,
  "an empty canvas message leaves the undo offer");
assert.match(canvas, /if \(offer && !offerAfter\(offer, undo\)\) \{ undoOfferRef\.current = null; clearToast\(offer\.key\); \}/,
  "every change of the stacks withdraws an offer whose step is no longer on top");
assert.match(canvas, /onClick: \(\) => \{ if \(offerLive\(undoStackRef\.current, entry\)\) historyRef\.current\.undoStep\(\); \}/,
  "the toast's Undo runs only while its own step is on top");
assert.match(canvas, /undoStep: \(\) => \{ if \(readOnlyRef\.current\) return; setRunChain\(null\); undoShapeCommand\(\); \}/,
  "and it takes back that step even with a shape half drawn (never a vertex instead)");
for (const key of ["canvas-delete", "canvas-merge"]) {
  assert.match(canvas, new RegExp(`key: "${key}", action: undoOffer\\("${key}"\\)`), `${key} toasts carry the bound offer`);
}
assert.doesNotMatch(canvas, /key: "canvas-(delete|merge)", action: \{ label: tx\("Undo"\), onClick: \(\) => historyRef\.current\.undo\(\) \}/,
  "no delete or merge toast undoes the top of the stack blindly");
console.log("undo offer: ok");
