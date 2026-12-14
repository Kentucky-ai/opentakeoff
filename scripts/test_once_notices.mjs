// Door schedules opens by itself once per project (frontend/src/lib/onceNotices.js); the locked Plan Indexer card is
// shown once, then closed for the next visit, in the one store lib/nextStepCard.js keeps (closeLockedCard).
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { autoOpenDoorSchedules } from "../frontend/src/lib/onceNotices.js";
import { closeLockedCard, lockedCardClosed, showNextStepCard } from "../frontend/src/lib/nextStepCard.js";

const mem = () => { const m = new Map(); return { getItem: (k) => m.get(k) ?? null, setItem: (k, v) => m.set(k, v) }; };
const store = mem();
assert.equal(autoOpenDoorSchedules("p1", { store }), true, "the first open of a doors project");
assert.equal(autoOpenDoorSchedules("p1", { store }), false, "never again: a close is remembered");
assert.equal(autoOpenDoorSchedules("p2", { store, phone: true }), false, "never at phone width");
assert.equal(autoOpenDoorSchedules("p2", { store }), true, "a phone visit does not use up the first open");
const broken = { getItem() { throw new Error("private"); }, setItem() { throw new Error("private"); } };
assert.equal(autoOpenDoorSchedules("p3", { store: broken }), true);

assert.equal(lockedCardClosed("p1", "a.pdf:1", store), false);
closeLockedCard("p1", "a.pdf:1", store);
assert.equal(lockedCardClosed("p1", "a.pdf:1", store), true);
// the card: not when seen on an earlier visit (dismissed), not while the double-count review is open
const base = { view: "canvas", tool: "select", sheets: 2, indexStatus: { locked: { feature: "plan_indexer" } }, booted: true };
assert.equal(showNextStepCard(base), true);
assert.equal(showNextStepCard({ ...base, dismissed: true }), false);
assert.equal(showNextStepCard({ ...base, reviewOpen: true }), false);
// the canvas closes a shown card for the next visit, and keeps it on this one
const canvas = readFileSync(new URL("../frontend/src/pages/TakeoffCanvas.jsx", import.meta.url), "utf8");
// revisions plan 0.12 (B27): the locked Plan Indexer card no longer floats over the drawing at all (this asserted the
// "shown once" bookkeeping of the floating card); the status bar's "Add Plan Indexer" chip stays
assert.doesNotMatch(canvas, /<PaidFeatureLocked feature="plan_indexer" detail=\{indexStatus\.locked\}/);
assert.match(canvas, /indexStatus\.locked\s*\n(?:\s*\/\/[^\n]*\n)*\s*\? null/);
assert.match(canvas, /!!indexStatus\?\.locked && lockedCardClosed\(id, indexSourceKey\)/);
console.log("once notices ok");
