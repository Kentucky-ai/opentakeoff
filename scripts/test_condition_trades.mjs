// lib/conditionTrades.js — the Conditions rail grouped by trade, with a per-viewer hide / show of a whole trade.
import assert from "node:assert/strict";
import { groupByTrade, loadHiddenTrades, saveHiddenTrades, tradeConditionIds, tradeCount, tradeKeyOf, withHiddenTrades } from "../frontend/src/lib/conditionTrades.js";

let pass = 0;
const t = (name, fn) => { fn(); pass++; console.log(`  ok  ${name}`); };
const C = [
  { id: "d1", trade: "doors", finish_tag: "DR-B" },
  { id: "f1", trade: "flooring", finish_tag: "T-M1" },
  { id: "f2", trade: null, finish_tag: "T-M2", flooring_type: "ceramic" },
  { id: "b1", trade: null, finish_tag: "B-M1", flooring_type: "base" },
  { id: "w1", trade: "framing", finish_tag: "INTERIOR WALL" },
  { id: "e1", trade: "electrical", finish_tag: "JBOX" },
  { id: "p1", trade: "plumbing", finish_tag: "FD-1" },
  { id: "g1", trade: null, finish_tag: "UNASSIGNED", flooring_type: "unknown" },
  { id: "s1", trade: "fire_protection", finish_tag: "SPK" },
];

t("a condition's trade: the trade it names, else Flooring when it says floor, else General", () => {
  assert.equal(tradeKeyOf(C[0]), "doors");
  assert.equal(tradeKeyOf(C[2]), "flooring");
  assert.equal(tradeKeyOf(C[3]), "flooring");
  assert.equal(tradeKeyOf(C[7]), "general");
  assert.equal(tradeKeyOf({ trade: "General", finish_tag: "CPT-1", name: "Carpet tile" }), "flooring");
  assert.equal(tradeKeyOf(C[8]), "fire protection");
});
t("groups come in a steady trade order, General last, each in the conditions' own order", () => {
  const g = groupByTrade(C);
  assert.deepEqual(g.map((x) => x.key), ["flooring", "framing", "doors", "electrical", "plumbing", "fire protection", "general"]);
  assert.deepEqual(g[0].items.map((c) => c.id), ["f1", "f2", "b1"]);
  assert.equal(g.at(-2).label, "Fire Protection");
  assert.equal(tradeCount(C), 7);
  assert.equal(tradeCount(C.slice(1, 4)), 1);       // one trade: the rail shows no headers
});
t("a hidden trade hides every one of its conditions, and only adds", () => {
  const hidden = new Set(["e1"]);
  const out = withHiddenTrades(hidden, C, new Set(["plumbing", "flooring"]));
  assert.deepEqual([...out].sort(), ["b1", "e1", "f1", "f2", "p1"]);
  assert.equal(withHiddenTrades(hidden, C, new Set()), hidden);               // nothing hidden: same Set back
  assert.equal(withHiddenTrades(out, C, new Set(["plumbing"])), out);         // already hidden: same Set back
  assert.deepEqual(tradeConditionIds(C, "flooring"), ["f1", "f2", "b1"]);
});
t("hidden trades persist per viewer and project; broken or blocked storage never throws", () => {
  const mem = new Map();
  const store = { getItem: (k) => mem.get(k) ?? null, setItem: (k, v) => mem.set(k, v), removeItem: (k) => mem.delete(k) };
  saveHiddenTrades("p1", new Set(["plumbing", "doors"]), store);
  assert.deepEqual([...loadHiddenTrades("p1", store)], ["doors", "plumbing"]);
  assert.equal(loadHiddenTrades("p2", store).size, 0);
  saveHiddenTrades("p1", new Set(), store);
  assert.equal(mem.size, 0);
  mem.set("otp.hiddenTrades.p1", "{not json");
  assert.equal(loadHiddenTrades("p1", store).size, 0);
  const blocked = { getItem: () => { throw new Error("blocked"); }, setItem: () => { throw new Error("blocked"); }, removeItem: () => { throw new Error("blocked"); } };
  assert.equal(loadHiddenTrades("p1", blocked).size, 0);
  saveHiddenTrades("p1", new Set(["x"]), blocked);
});
console.log(`${pass} passed`);
