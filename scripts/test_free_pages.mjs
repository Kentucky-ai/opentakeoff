// The free Plan Indexer pages come from the platform's billing.starter (what it sends), never a built-in 50 or 500, and every
// surface (the add-a-card card, Foreman's guide) reads the same count. Live test 2026-12-14: the card read
// billing.first_set_free, which the platform never sends, so "N free pages left" never showed.
// Run: node scripts/test_free_pages.mjs
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { freePagesLeft, freePagesWords } from "../frontend/src/lib/stacks.js";

const starter = { card_on_file: false, starter: { pages: { granted: 500, left: 480 }, model_sheets: { granted: 2, left: 2 } } };
assert.equal(freePagesLeft(starter), 480);
assert.equal(freePagesWords(starter), "480 free Plan Indexer pages left, no card needed.");
assert.match(freePagesWords(starter, { pages: 900 }), /^480 of these 900 pages are free/);
assert.equal(freePagesLeft({ card_on_file: false, starter: { pages: { granted: 500, left: 0 } } }), 0, "used up is 0, not unknown");
assert.equal(freePagesWords({ card_on_file: false, starter: { pages: { granted: 500, left: 0 } } }), "");
assert.equal(freePagesLeft({ card_on_file: false }), null, "nothing sent: nothing shown");
assert.equal(freePagesWords({ card_on_file: false }), "");
assert.equal(freePagesLeft({ first_set_free: { usd: "2.50" } }), null, "an older answer without a count: no made-up 50");
assert.equal(freePagesLeft({ first_set_free: { pages: 40 } }), 40);
assert.match(freePagesWords({ card_on_file: true, first_set_free: { pages: 40 } }), /^Your first 40 Plan Indexer pages are free once a card/);

const src = (p) => readFileSync(new URL(`../frontend/src/${p}`, import.meta.url), "utf8");
const card = src("components/AddCardCard.jsx"), guide = src("guide/GuideHost.jsx");
assert.doesNotMatch(card, /\|\|\s*50\b/, "the card has no built-in page count");
assert.ok(!/billing\?\.first_set_free/.test(card), "the card reads the count through freePagesLeft");
assert.match(card, /freePagesWords\(billing, quote\)/);
assert.doesNotMatch(guide, /free_pages \?\? 50/, "the guide has no built-in page count");
assert.match(guide, /freePagesLeft\(billing\)/, "the guide reads the same count as the card");
console.log("free pages ok");
