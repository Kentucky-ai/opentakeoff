// The Stack Shelf's pure decisions (frontend/src/lib/stacks.js): prices as words, which mode the shelf is in, what Add does.
import assert from "node:assert/strict";
import { activeStack, addStep, indexerPrices, money, shelfMode, unlocksOf, usdToCents } from "../frontend/src/lib/stacks.js";

assert.equal(usdToCents("0.05"), 5);
assert.equal(usdToCents("2.00"), 200);
assert.equal(usdToCents("4.36"), 436);
assert.equal(usdToCents(""), null);
assert.equal(usdToCents("abc"), null);
assert.equal(usdToCents(null), null);
assert.equal(money(5), "5¢");
assert.equal(money(200), "$2");
assert.equal(money(436), "$4.36");
assert.equal(money(null), "");

const ix = { id: "plan-indexer", kind: "extension", drawing_page_usd: "0.05", spec_page_usd: "0.03", min_job_usd: "2.00" };
const bal = { key: "balanced", featured: true, active: false, items: [{ id: "m", kind: "model" }, ix], unlocks: ["assistant", "schedules", "bogus"] };
const us = { key: "us-hosted", featured: false, active: false, items: [{ id: "n", kind: "model" }, ix] };
assert.deepEqual(indexerPrices([bal, us]), { drawing: "5¢", spec: "3¢", min: "$2" });
assert.equal(indexerPrices([{ items: [{ id: "m" }] }]), null);
assert.equal(indexerPrices(null), null);
assert.deepEqual(unlocksOf(bal), ["assistant", "schedules"]);   // only what the app can word

// modes: signed out and empty are silent; nothing on -> offer; one on -> a slim line, dismissible; switching -> both
assert.equal(shelfMode({ signedIn: false, stacks: [bal] }), "hidden");
assert.equal(shelfMode({ signedIn: true, stacks: [] }), "hidden");
assert.equal(shelfMode({ signedIn: true, stacks: null }), "hidden");
assert.equal(shelfMode({ signedIn: true, stacks: [bal, us] }), "offer");
const on = { ...bal, active: true };
assert.equal(shelfMode({ signedIn: true, stacks: [on, us] }), "using");
assert.equal(shelfMode({ signedIn: true, stacks: [on, us], dismissedKey: "balanced" }), "hidden");
assert.equal(shelfMode({ signedIn: true, stacks: [on, us], dismissedKey: "other" }), "using");
assert.equal(shelfMode({ signedIn: true, stacks: [on, us], dismissedKey: "balanced", expanded: true }), "both");
assert.equal(activeStack([us, { ...us, key: "x", active: true }, on]).key, "balanced");   // the recommended one is named

// Add: nothing for a stack that is on or a person who may not add; the card first when the platform says there is none
assert.equal(addStep({ stack: on, billing: null, canAdd: true }), "none");
assert.equal(addStep({ stack: bal, billing: null, canAdd: false }), "none");
assert.equal(addStep({ stack: bal, billing: { card_on_file: false }, canAdd: true }), "card");
assert.equal(addStep({ stack: bal, billing: { card_on_file: true }, canAdd: true }), "add");
assert.equal(addStep({ stack: bal, billing: null, canAdd: true }), "add");   // unknown: try it; a 402 sends the person to the card step
assert.equal(addStep({ stack: null }), "none");

console.log("stack shelf: all passed");
