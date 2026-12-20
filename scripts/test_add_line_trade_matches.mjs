// Add a line on a trade offers that trade's Library items first and another trade's only when nothing else matches
// (retest 2026-12-16: the Doors trade's Add a line suggested HVAC items).
import assert from "node:assert/strict";
import fs from "node:fs";
import { libraryItems, libraryMatches, libraryItemTrade, packageTradeKey } from "../frontend/src/lib/estimateGrid.js";

const book = {
  items: [
    { id: "h1", name: "Hollow metal frame damper", unit: "ea", category: "material", unit_cost: 90 },
    { id: "h2", name: "Fire damper 12x12", unit: "ea", category: "material", unit_cost: 120 },
    { id: "d1", name: "Hollow metal door 3070", unit: "ea", category: "material", unit_cost: 450 },
    { id: "d1l", name: "Hollow metal door 3070", unit: "ea", category: "labor", unit_cost: 85 },
    { id: "u1", name: "Hollow metal anchor", unit: "ea", category: "material", unit_cost: 4 },
  ],
  item_trades: { h1: "hvac", h2: "hvac", d1: "doors_windows" },
};
const items = libraryItems(book.items);
const tradeOf = (g) => libraryItemTrade(g, book.item_trades);
const names = (xs) => xs.map((x) => x.name);

assert.deepEqual(names(libraryMatches(items, "hollow")), ["Hollow metal anchor", "Hollow metal door 3070", "Hollow metal frame damper"],
  "no trade: the words alone, as before");
assert.deepEqual(names(libraryMatches(items, "hollow", 8, { trade: "doors", tradeOf })), ["Hollow metal door 3070", "Hollow metal anchor"],
  "on Doors: the door first, then the item of no known trade, and no HVAC damper");
assert.deepEqual(names(libraryMatches(items, "damper", 8, { trade: "doors", tradeOf })), ["Fire damper 12x12", "Hollow metal frame damper"],
  "typed for another trade's item on purpose: still found when nothing else matches");
assert.equal(libraryItemTrade(items.find((g) => g.name.startsWith("Hollow metal door")), book.item_trades), "doors_windows", "by any part");
assert.equal(packageTradeKey("trade:doors"), "doors");
assert.equal(packageTradeKey("wp-7", [{ id: "wp-7", trade: "hvac" }]), "hvac");
assert.equal(packageTradeKey(""), "");

const ed = fs.readFileSync(new URL("../frontend/src/components/EstimateAddLine.jsx", import.meta.url), "utf8");
assert.ok(/libraryMatches\(items, f\.name, 8,\s*\{ trade: lineTrade, tradeOf: \(g\) => libraryItemTrade\(g, book\?\.item_trades\) \}\)/.test(ed), "the add-line row ranks by its trade");
const wb = fs.readFileSync(new URL("../frontend/src/components/EstimateWorkbench.jsx", import.meta.url), "utf8");
assert.ok(/<AddLineEditor[^>]*projectPackages=\{project\.work_packages \|\| \[\]\}/.test(wb), "the workbench tells the row the project's trades");
console.log("add line trade matches: ok");
