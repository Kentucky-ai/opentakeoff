// The Estimate's "Keep all · N suggestions" says why nothing was kept when the canvas held the Keep back for a scale an
// agent set and nobody confirmed, and takes what it kept off the count at once (retest 2026-12-16: the click did nothing
// visible while the canvas said "Confirm this sheet's scale first", and the chip was slow to follow a Keep).
import assert from "node:assert/strict";
import fs from "node:fs";

// the keep path, with a stand-in canvas and toast
const shown = [];
globalThis.window = { _h: [], addEventListener() {}, removeEventListener() {}, dispatchEvent(e) {
  if (e.type === "otp:proposals") { e.detail.handled = true; e.detail.result = globalThis.__canvas(e.detail); } return true; } };
globalThis.CustomEvent = class { constructor(type, init) { this.type = type; this.detail = init?.detail; } };
const toastMod = await import("../frontend/src/lib/toast.js");
for (const k of ["info", "warn", "success"]) toastMod.toast[k] = (m) => shown.push([k, m]);
const { keepSuggestions } = await import("../frontend/src/components/assistant/keepSuggestions.js");
const { keepHeldForScale } = await import("../frontend/src/lib/keepGate.js");

const items = [{ id: "s1" }, { id: "s2" }];
globalThis.__canvas = (d) => (d.op === "list" ? items : { done: 0, refused: keepHeldForScale(1) });
assert.equal(await keepSuggestions("p1", (list) => ({ ids: list.map((x) => x.id) }), "Keep all (Estimate)"), 0);
assert.deepEqual(shown.at(-1), ["warn", keepHeldForScale(1)], "held for the scale: said as a warning where Keep all was clicked");
assert.match(keepHeldForScale(1), /Nothing kept yet/);
assert.match(keepHeldForScale(3), /3 sheets/);
globalThis.__canvas = (d) => (d.op === "list" ? items : { done: 0 });
await keepSuggestions("p1", (list) => ({ ids: list.map((x) => x.id) }));
assert.equal(shown.at(-1)[0], "info", "kept none for no reason given: never \"Kept 0\"");
assert.ok(!/Kept 0/.test(shown.at(-1)[1]));
globalThis.__canvas = (d) => (d.op === "list" ? items : { done: 2 });
assert.equal(await keepSuggestions("p1", (list) => ({ ids: list.map((x) => x.id) })), 2);

const canvas = fs.readFileSync(new URL("../frontend/src/pages/TakeoffCanvas.jsx", import.meta.url), "utf8");
assert.ok(/const held = unconfirmedSheets\(list\.filter\(isSuggestion\), scales, scaleOrigins\);/.test(canvas)
  && /refused: keepHeldForScale\(held\.length\)/.test(canvas), "the canvas tells the asker why it held the Keep back");
const wb = fs.readFileSync(new URL("../frontend/src/components/EstimateWorkbench.jsx", import.meta.url), "utf8");
assert.ok(/if \(n > 0\) setKeptNow\(\{ n, from: pending \}\);/.test(wb), "what Keep all kept is remembered against the count it came from");
assert.ok(/const keepN = Math\.max\(0, waitingN - flaggedN - justKept\);/.test(wb), "and taken off the chip at once");
assert.ok(/data-testid="estimate-kept-now"/.test(wb), "with a note that the estimate is being updated");
console.log("estimate keep all feedback: ok");
