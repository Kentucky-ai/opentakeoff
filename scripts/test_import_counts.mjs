// A price-list import counted by item (frontend/src/lib/importCounts.js): a row with a material and a labor price is
// ONE item (e2e: "20 new entries" for 10 items), and the items imported without a price are named.
import assert from "node:assert/strict";
import { dryRunPrice, entryPrice, itemCounts, itemsAndPrices } from "../frontend/src/lib/importCounts.js";

const e = (row, state, code, name, unit_cost, before = null) => ({ row, state, before, after: { id: `${code}-${unit_cost}-${row}-${state}`, code, name, unit_cost } });
const diff = [
  e(2, "added", "R-100", "Fictional membrane", 1.85), e(2, "added", "R-100", "Fictional membrane", 1.1),
  e(3, "added", "R-130", "Fictional drain", null), e(3, "added", "R-130", "Fictional drain", null),
  e(4, "changed", "E-100", "Fictional receptacle", 4.5, { unit_cost: 4.1 }), e(4, "unchanged", "E-100", "Fictional receptacle", 31.5, { unit_cost: 31.5 }),
  e(5, "unchanged", "E-110", "Fictional GFCI", 18.75, { unit_cost: 18.75 }),
];
const c = itemCounts(diff);
assert.equal(c.added, 2);
assert.equal(c.changed, 1);              // one entry changed, the other unchanged: the item is updated
assert.equal(c.unchanged, 1);
assert.equal(c.entries, 7);
assert.deepEqual(c.needs.map((x) => x.code), ["R-130"]);
assert.deepEqual(itemCounts([]), { added: 0, changed: 0, unchanged: 0, entries: 0, needs: [] });
assert.equal(entryPrice({ base_wage: 30 }), 30);
assert.equal(entryPrice({ unit_cost: 0 }), 0);
assert.equal(entryPrice(null), null);
assert.equal(itemsAndPrices(10, 20), "10 items (20 prices)");
assert.equal(itemsAndPrices(1, 1), "1 item");
assert.equal(itemsAndPrices(3, 0), "3 items");
// the dry run shows a labor class's LOADED rate (what it bids at), not its base wage (e2e costbook-grid-import)
{
  const labor = { row: 2, state: "added", before: null, after: { id: "l1", name: "Fictional installer", base_wage: 20, burden_pct: 25, fringe: 2 },
    after_rate: { value: 27, label: "Loaded / hour" } };
  assert.deepEqual(dryRunPrice(labor), { value: 27, label: "Loaded / hour" });
  assert.equal(entryPrice(labor.after), 20, "the row's own field is still the base wage");
  const item = { row: 3, state: "added", before: null, after: { id: "i1", unit_cost: 4.5 }, after_rate: null };
  assert.deepEqual(dryRunPrice(item), { value: 4.5, label: null }, "a plain item keeps its own price");
  assert.deepEqual(dryRunPrice({ ...labor, before: labor.after, before_rate: { value: 25, label: "Loaded / hour" } }, "before"), { value: 25, label: "Loaded / hour" });
}
console.log("import counts ok");

// a labor $/unit sheet opened in the Labor section's import is pointed to Items (trade check, electrical, 2026-11-21)
{
  const { laborUnitSheet } = await import("../frontend/src/lib/importCounts.js");
  assert.equal(laborUnitSheet("labor_classes", ["Task", "Labor $/Unit", "Per"]), true);
  assert.equal(laborUnitSheet("labor_classes", ["Craft", "Rate / hr", "Burden", "Fringe / hr"]), false, "a wage sheet is a labor-rate sheet");
  // owner decision 2026-11-21: the Labor import reads a $/unit sheet itself, as the price list does
  const { importKindFor } = await import("../frontend/src/lib/importCounts.js");
  assert.equal(importKindFor("labor_classes", ["Task", "Labor $/Unit", "Per"]), "items");
  assert.equal(importKindFor("labor_classes", ["Craft", "Rate / hr"]), "labor_classes");
  assert.equal(importKindFor("crews", ["Task", "Labor $/Unit"]), "crews");
  assert.equal(laborUnitSheet("items", ["Task", "Labor $/Unit", "Per"]), false, "Items already reads it");
  console.log("labor unit sheet hint ok");
}
