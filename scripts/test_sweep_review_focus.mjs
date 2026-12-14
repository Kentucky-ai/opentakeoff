// Symbol sweep review (owner 2026-12-04, 1.0.23): the selected card is boxed on the plan and the view goes to it; the
// panel's keys work wherever focus is (not while typing); each open card has its own Keep / Dismiss; a marquee drawn
// while the sheet's linework is still loading waits for it instead of failing the first try.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { answerQuestion } from "../frontend/src/lib/sweepReview.js";

const panel = readFileSync(new URL("../frontend/src/components/SweepReviewPanel.jsx", import.meta.url), "utf8");
const canvas = readFileSync(new URL("../frontend/src/pages/TakeoffCanvas.jsx", import.meta.url), "utf8");

// a card's own buttons answer THAT question, whatever the keyboard cursor is on
assert.match(panel, /data-sweep-keep=\{i\}[\s\S]{0,200}answer\(i, "accepted"\)/);
assert.match(panel, /data-sweep-dismiss=\{i\}[\s\S]{0,200}answer\(i, "dismissed"\)/);
assert.match(panel, /answerQuestion\(\{ \.\.\.s, qIndex: i \}, verdict\)/);
const s = { withheld: [{ at: [1, 1] }, { at: [2, 2] }, { at: [3, 3] }], accepted: [], dismissed: [], qIndex: 0 };
const kept = answerQuestion({ ...s, qIndex: 2 }, "accepted");
assert.deepEqual(kept.accepted, [2]);
assert.deepEqual(answerQuestion({ ...kept, qIndex: 1 }, "dismissed").dismissed, [1]);
// no button nested in a button: the card is a div role=button
assert.match(panel, /<div key=\{i\} role="button" tabIndex=\{0\} data-sweep-question=\{i\}/);

// selecting a card / tile locates it with its rotation; the canvas boxes it and zooms in (never out)
assert.match(panel, /onLocate\?\.\(q\.at, \{ rotation:/);
assert.match(canvas, /setSweepFocus\(\{ key, at, rotation: opts\.rotation \|\| 0 \}\)/);
assert.match(canvas, /data-sweep-focus-box/);
assert.match(canvas, /clamp\(Math\.max\(tfRef\.current\.scale, /);

// keys: one listener per open review, on window AND document capture, reading the review through a ref
const keys = canvas.slice(canvas.indexOf("const sweepKeysRef = useRef(null);"), canvas.indexOf("const sweepFocusRef = useRef(null);"));
assert.ok(keys.length > 200);
assert.match(keys, /document\.addEventListener\("keydown", onKey, true\)/);
assert.match(keys, /\}, \[sweepKeysOn\]\);/);
assert.match(keys, /t\.tagName === "INPUT" \|\| t\.tagName === "TEXTAREA" \|\| t\.tagName === "SELECT" \|\| t\.isContentEditable/);

// cold start: runSweep waits for the sheet's linework instead of refusing the first marquee
const run = canvas.slice(canvas.indexOf("async function runSweep(a, b)"), canvas.indexOf("sweepOnWorker(tp, rect);", canvas.indexOf("async function runSweep(a, b)")));
assert.match(run, /while \(!vectorSegsRef\.current\.get\(tp\.key\) && performance\.now\(\) - t0 < 20000\)/);

console.log("sweep review focus: box + zoom on the selected card, keys regardless of focus, per-card Keep/Dismiss, cold start waits");
