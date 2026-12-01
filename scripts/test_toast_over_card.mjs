// The "Add Plan Indexer" note (pf-locked-float, fixed, bottom: 100px) must never cover the suggestion card's text
// (.rv-card, bottom: 72px, about 120px tall with a Check first line): while a card is open the note stacks above it.
// Static check of the stylesheets; e2e/existing-wall-card.mjs measures the two boxes in the browser.
import assert from "node:assert/strict";
import fs from "node:fs";
const read = (f) => fs.readFileSync(new URL(f, import.meta.url), "utf8");
const note = read("../frontend/src/components/paidFeatureLocked.css");
const canvas = read("../frontend/src/styles/canvas.css");
const lift = note.match(/body:has\(\.cv-root \.rv-card\) \.pf-locked-float \{ bottom: (\d+)px; \}/);
assert.ok(lift, "a rule lifts the Add Plan Indexer note above an open suggestion card");
const cardBottom = Number(canvas.match(/\.cv-root \.rv-card \{ bottom: (\d+)px !important; \}/)[1]);
assert.ok(Number(lift[1]) >= cardBottom + 120 + 8, `the lift (${lift[1]}px) clears a card ${cardBottom}px up and about 120px tall`);
console.log("the Add Plan Indexer note stacks above the suggestion card");
