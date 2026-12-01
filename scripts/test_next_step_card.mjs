// The canvas's plan-reading next-step card (frontend/src/lib/nextStepCard.js): it never draws over the open More tools
// tray (it covered the Approve tile, e2e ui-canvas-actions) and comes back when the tray closes.
import { test } from "node:test";
import assert from "node:assert/strict";
import { showNextStepCard, lockedCardClosed, closeLockedCard } from "../frontend/src/lib/nextStepCard.js";
import { readFileSync } from "node:fs";

const base = { view: "canvas", tool: "select", sheets: 2, indexStatus: { busy: false, ready: false }, booted: true, shapes: 0 };

test("a failed read shows the card; the open tray hides it; closing the tray brings it back", () => {
  assert.equal(showNextStepCard(base), true);
  assert.equal(showNextStepCard({ ...base, trayOpen: true }), false);
  assert.equal(showNextStepCard({ ...base, trayOpen: false }), true);
});

test("the other rules are unchanged", () => {
  assert.equal(showNextStepCard({ ...base, dismissed: true }), false, "dismissed");
  assert.equal(showNextStepCard({ ...base, booted: false }), false, "before the takeoff loads");
  assert.equal(showNextStepCard({ ...base, tool: "area" }), false, "while drawing");
  assert.equal(showNextStepCard({ ...base, isVisitor: true }), false, "demo visitor");
  assert.equal(showNextStepCard({ ...base, indexStatus: { busy: true, ready: false } }), true, "reading");
  assert.equal(showNextStepCard({ ...base, indexStatus: { busy: false, ready: true }, shapes: 3 }), false, "ready with a takeoff");
  assert.equal(showNextStepCard({ ...base, indexStatus: { busy: false, ready: true }, shapes: 0, readySeen: false }), true, "ready, nothing taken off yet");
  assert.equal(showNextStepCard({ ...base, indexStatus: { busy: false, ready: true }, shapes: 0, readySeen: true }), false, "ready, seen at open");
});

// decision f (flooring trade check 2026-11-21): the "Add Plan Indexer" card came back on every canvas open once closed,
// covered the tool bar's top edge (bottom 84px over a 40px bar 48px up) and the double-count "Why both stay" field
test("a closed locked card stays closed for the project and its files; a broken storage only forgets it", () => {
  const mem = new Map(), store = { getItem: (k) => mem.get(k) ?? null, setItem: (k, v) => mem.set(k, v) };
  assert.equal(lockedCardClosed("p1", "a.pdf:1", store), false);
  closeLockedCard("p1", "a.pdf:1", store);
  assert.equal(lockedCardClosed("p1", "a.pdf:1", store), true, "closed stays closed on the next open");
  assert.equal(lockedCardClosed("p1", "a.pdf:1|b.pdf:2", store), false, "new files: it says so once more");
  assert.equal(lockedCardClosed("p2", "a.pdf:1", store), false, "another project");
  const broken = { getItem: () => { throw new Error("blocked"); }, setItem: () => { throw new Error("blocked"); } };
  closeLockedCard("p1", "x", broken);
  assert.equal(lockedCardClosed("p1", "x", broken), false);
});

test("the locked card floats clear of the tool bar and never over a double-count warning", () => {
  const css = readFileSync(new URL("../frontend/src/components/paidFeatureLocked.css", import.meta.url), "utf8");
  const bottom = Number(/\.pf-locked-float\s*\{[^}]*bottom:\s*(\d+)px/.exec(css)?.[1]);
  assert.ok(bottom >= 48 + 40 + 8, `bottom ${bottom}px clears the 40px tool bar 48px up`);
  assert.match(css, /:has\(\.qq-card\)\s*\.pf-locked-float\s*\{\s*display:\s*none/);
});

test("an open double-count review hides it too (plumbing trade check 2026-11-21: the locked card covered 'Why both stay')", () => {
  assert.equal(showNextStepCard({ ...base, reviewOpen: true }), false);
  assert.equal(showNextStepCard({ ...base, reviewOpen: false }), true);
});

// test 2026-11-21: closed once by the person, the locked card stays closed on every project in this browser
{
  const { lockedCardClosed, closeLockedCard, dismissLockedCardEverywhere } = await import("../frontend/src/lib/nextStepCard.js");
  const mem = new Map(); const store = { getItem: (k) => mem.get(k) ?? null, setItem: (k, v) => mem.set(k, String(v)) };
  closeLockedCard("p1", "src-a", store);
  if (lockedCardClosed("p2", "src-b", store)) throw new Error("an auto-shown card on p1 must not close p2's");
  dismissLockedCardEverywhere(store);
  if (!lockedCardClosed("p2", "src-b", store)) throw new Error("a card the person closed stays closed on other projects");
  console.log("locked card closed everywhere: ok");
}
