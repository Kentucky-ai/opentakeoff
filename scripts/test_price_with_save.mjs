// "Price with" (R11, fictional): choosing a price-list item showed its price and read empty after a reload. The patch the
// picker saves names the item ("list:<id>") with its rows; after a reload the condition re-selects that item and prices
// what it priced; the price writes an assembly's typed costs make are awaited before the picker says "applied".
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { appliedAssembly, assemblyPatch, assemblyPriceWrites, assemblyRollup, listAssembly, listChoices, priceWithGroups, rankForCondition, scopeToTrade, LIST_PREFIX } from "../frontend/src/lib/assemblies.js";

const items = [{ id: "cpt", name: "Fictional carpet tile", category: "material", unit: "sf", unit_cost: 3, code: "C-10", suggested_waste: 5 },
  { id: "cptl", name: "Fictional carpet tile labor", category: "labor", unit: "sf", unit_cost: 1, code: "C-10" }];
const book = { items, item_trades: { cpt: "flooring", cptl: "flooring" } };
let n = 0;
for (const before of [{ id: "c1", finish_tag: "CPT-1", flooring_type: "carpet_tile", measure_kind: "area", params: {}, buildup: [{ key: "a", item: "CPT-1", role: "finish", unit: "sf" }] },
  { id: "c2", finish_tag: "D-1", trade: "doors", measure_kind: "count", params: {}, buildup: [] }]) {
  const chosen = listAssembly(items[0], items, before, {});
  const preview = assemblyRollup(chosen, book, {});
  const patch = assemblyPatch(before, chosen, () => `k${n++}`);
  assert.equal(patch.assembly_id, "list:cpt");
  assert.deepEqual(assemblyPriceWrites(before, chosen), [], "a price-list item prices from the Library item: no price writes");
  // the saved condition, as a reload reads it back (JSON round trip)
  const saved = JSON.parse(JSON.stringify({ ...before, ...patch }));
  const tradeOf = (x) => book.item_trades[x.id] || "";
  const applied = (x) => `${LIST_PREFIX}${x.id}` === saved.assembly_id;
  const { matches, rest } = priceWithGroups(rankForCondition(scopeToTrade(listChoices(items), saved, tradeOf, applied), saved, tradeOf), saved.finish_tag);
  assert.ok([...matches, ...rest].some((x) => `${LIST_PREFIX}${x.id}` === saved.assembly_id), `${saved.finish_tag}: "Price with" offers the saved item after a reload`);
  const again = appliedAssembly(listAssembly(items.find((x) => `${LIST_PREFIX}${x.id}` === saved.assembly_id), items, saved, {}), saved);
  assert.equal(assemblyRollup(again, book, {}).total, preview.total, "and prices what the preview priced");
}
// an assembly's own typed cost is the condition's price, scoped to its finish
assert.deepEqual(assemblyPriceWrites({ finish_tag: "P-1" }, { components: [
  { item: "Fictional coating", role: "finish", unit_cost: "2.5" }, { item: "Fictional coating labor", role: "labor", unit_cost: 1 },
  { item: "Fictional primer", role: "primer", unit_cost: 9, cost_item_ref: "pr" }] }), [
  { target: "finish_price", fields: { label: "Fictional coating", price: 2.5, finish_tags: ["P-1"] } },
  { target: "labor_override", fields: { label: "Fictional coating labor", rate: 1, finish_tags: ["P-1"] } }]);
assert.deepEqual(assemblyPriceWrites({ finish_tag: "" }, { components: [{ item: "X", unit_cost: 1 }] }), []);
const picker = readFileSync(new URL("../frontend/src/components/ConditionAssemblyPicker.jsx", import.meta.url), "utf8");
const apply = picker.slice(picker.indexOf("async function apply("), picker.indexOf("toast.success(", picker.indexOf("async function apply(")));
assert.match(apply, /await Promise\.all\(writes\.map/, "the price writes are awaited before \"applied\" is said");
console.log("price with save: ok");
