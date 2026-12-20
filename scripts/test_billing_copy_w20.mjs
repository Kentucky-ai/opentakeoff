// W20 Billing copy (tester round on 90d2dcfa9). Fictional figures.
// - the Stack Shelf's "Start here" stays only while nothing of any stack is on the company's account: once the Plan Indexer
//   (or a model) is added on its own it reads "Stacks"
// - New project's Plans and specifications lead says the Plan Indexer is on when it is (it said "Add the Plan Indexer"), and
//   names the free pages the platform says are left
// No price is written here: every figure is the billing answer's.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { anyAdded, freePagesWords } from "../frontend/src/lib/stacks.js";

const src = (p) => readFileSync(new URL(`../frontend/src/${p}`, import.meta.url), "utf8");
const item = (id, added = false) => ({ id, kind: id === "plan-indexer" ? "extension" : "model", name: id, added });
const stacks = (ix, model = false) => [{ key: "a", active: false, items: [item("a-model", model), item("plan-indexer", ix)] },
  { key: "b", active: false, items: [item("b-model"), item("plan-indexer", ix)] }];

// ── "Start here" only before anything is on ────────────────────────────────────────────────────────────────────────
assert.equal(anyAdded(stacks(false)), false, "nothing on: Start here");
assert.equal(anyAdded(stacks(true)), true, "the Plan Indexer is on: no longer Start here");
assert.equal(anyAdded(stacks(false, true)), true, "a model is on");
assert.equal(anyAdded([{ key: "a", active: true, items: [] }]), true);
assert.equal(anyAdded(null), false);
const shelf = src("components/market/StackShelf.jsx");
assert.match(shelf, /mode === "offer" && !anyAdded\(stacks\) \? tx\("Start here"\) : tx\("Stacks"\)/);

// ── New project: the Plan Indexer on, and the free pages ───────────────────────────────────────────────────────────
const np = src("pages/NewProject.jsx");
assert.match(np, /const indexerOn = !!\(paid\.loaded && paid\.plan_indexer\);/, "reads whether the Plan Indexer is on");
assert.match(np, /indexerOn \? \(indexerRate \? tx\("The Plan Indexer is on \(\{\{rate\}\}\)/, "says it is on, not Add the Plan Indexer");
assert.match(np, /freePagesWords\(billing\)/, "names the free pages the platform says are left");
// the free-pages words are the billing answer's count, never a number written here
assert.equal(freePagesWords({ card_on_file: false, starter: { pages: { granted: 500, left: 430 } } }), "430 free Plan Indexer pages left, no card needed.");
assert.equal(freePagesWords({ card_on_file: true }), "");
assert.doesNotMatch(np, /\b500\b|\$0\.05|5¢/, "no price or count written into the form");
console.log("billing copy W20 ok");
