// One rule for a company with no card, said the same everywhere (tester 2026-12-15: the canvas's free pill and the AI takeoff
// menu said 500 pages, 2 AI takeoff runs and 20 questions were free with no card, while the Marketplace's stack shelf, Settings
// › Account & AI and the Company setup's Services said a card was needed first). The rule is the platform's starter allowance
// (billing.starter; backend ka_account.free_left, plan_indexer_client._no_card): each kind's free part runs with no card and
// asks for a card only once it is used; with no starter allowance (an older platform, outside the starter countries) a card
// comes first, as before. Run: node scripts/test_free_allowance_rule.mjs
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { AI_KINDS, addStep, addedState, cardState, freeParts, freeRuleWords } from "../frontend/src/lib/stacks.js";

const starter = (pages, runs, qs) => ({ card_on_file: false, starter: {
  pages: { granted: 500, left: pages }, model_sheets: { granted: 2, left: runs }, questions: { granted: 20, left: qs, max_chars: 500 }, eligible: true } });

// a new company with no card: everything of the allowance is free, and the words name it
const fresh = starter(500, 2, 20);
assert.deepEqual(freeParts(fresh).map((p) => p.kind), ["pages", "model_sheets", "questions"]);
assert.equal(freeRuleWords(fresh), "Free to start, no card needed: 500 Plan Indexer pages, 2 AI takeoff runs, and 20 Assistant questions. When one runs out, that one asks for a card. The rest keep working.");
assert.equal(freeRuleWords(fresh, AI_KINDS), "Free to start, no card needed: 2 AI takeoff runs and 20 Assistant questions. When one runs out, that one asks for a card. The rest keep working.");
assert.equal(freeRuleWords(fresh, ["pages"]), "Free to start, no card needed: 500 Plan Indexer pages. Once they are used, it asks for a card.");
assert.equal(freeRuleWords(starter(1, 1, 1)), "Free to start, no card needed: 1 Plan Indexer page, 1 AI takeoff run, and 1 Assistant question. When one runs out, that one asks for a card. The rest keep working.");
// what is added runs now: no "needs a card" while its free part is left
assert.equal(cardState(fresh, AI_KINDS), "free");
assert.equal(cardState(fresh, ["pages"]), "free");
assert.equal(addedState(true, fresh), "on");
assert.equal(addStep({ stack: { key: "b" }, billing: fresh, canAdd: true }), "add", "added with no card while something is free");

// one kind used up: only that one asks for a card
const noRuns = starter(500, 0, 0);
assert.equal(cardState(noRuns, AI_KINDS), "needs_card");
assert.equal(cardState(noRuns, ["pages"]), "free");
assert.equal(freeRuleWords(noRuns, AI_KINDS), "");
assert.equal(freeRuleWords(noRuns), "Free to start, no card needed: 500 Plan Indexer pages. When one runs out, that one asks for a card. The rest keep working.");

// all used, no starter allowance, a card on file, or not known
const spent = starter(0, 0, 0);
assert.equal(cardState(spent), "needs_card");
assert.equal(addStep({ stack: { key: "b" }, billing: spent, canAdd: true }), "card");
assert.equal(cardState({ card_on_file: false }), "needs_card", "no starter allowance: a card first, as before");
assert.equal(freeRuleWords({ card_on_file: false }), "");
for (const b of [{ card_on_file: true, starter: fresh.starter }, { card_on_file: null }, null]) {
  assert.equal(cardState(b), "on");
  assert.equal(freeRuleWords(b), "", "nothing to say with a card on file or while not known");
}

// every surface that said "needs a card" asks the same rule
const src = (f) => readFileSync(new URL(`../frontend/src/${f}`, import.meta.url), "utf8");
const ai = src("components/AccountAiTab.jsx");
assert.match(ai, /cardState\(billing, AI_KINDS\) === "needs_card"/, "Account & AI says 'needs a card' only with nothing free left");
assert.match(ai, /freeRuleWords\(billing, AI_KINDS\)/);
assert.doesNotMatch(ai, /needsCard\(billing\)/);
const svc = src("pages/Setup/ServicesStatus.jsx");
assert.match(svc, /cardState\(billing, AI_KINDS\)/);
assert.match(svc, /cardState\(billing, \["pages"\]\)/);
assert.doesNotMatch(svc, /needsCard\(/);
const shelf = src("components/market/StackShelf.jsx");
assert.match(shelf, /const freeRule = freeRuleWords\(view\?\.billing\)/, "the Marketplace's shelf names the free allowance");
assert.match(shelf, /r\?\.card_required && !freeRuleWords\(r\.billing \|\| billing\)/, "no 'add a card before it is used' while it runs free");
console.log("free allowance rule ok");
