// The assembly editor's footer and Test it (W3): a component whose priced item was deleted from the Library has no cost,
// so the footer never says "Complete." over it; and Test it starts over when another assembly is opened, never keeping
// the last one's test values.
import assert from "node:assert/strict";
import { heldTestValues, testDraftKey, unpricedParts } from "../frontend/src/lib/assemblyCalc.js";

const book = { items: [{ id: "strip", name: "Fictional strip", unit: "ea", unit_cost: 25 }], equipment: [],
  crews: [{ id: "crew", hourly_rate: 60 }], productivity: [{ id: "p", crew_id: "crew", units_per_hour: 100 }] };
const parts = [
  { item: "Strip", basis: "manual", manual_qty: 1, cost_item_ref: "strip" },
  { item: "Labor", basis: "area_sf", productivity_ref: "p", cost_category: "labor" },
  { item: "Typed", basis: "area_sf", unit_cost: 2 },
];
assert.equal(unpricedParts(parts, book), 0, "all three are priced");
// the strip's item is deleted from the Library: its link now prices nothing
const gone = { ...book, items: [] };
assert.equal(unpricedParts(parts, gone), 1, "a link to a deleted item is a part without a cost");
assert.equal(unpricedParts(parts, { ...book, productivity: [] }), 1, "a link to a deleted production rate too");
assert.equal(unpricedParts([...parts, { item: "New", basis: "area_sf" }], book), 1, "nothing linked");
// while the Library is still loading, only what is linked is read (nothing is called unpriced before it is known)
assert.equal(unpricedParts(parts, null), 0);
assert.equal(unpricedParts([{ item: "New", basis: "area_sf" }], null), 1);

// Test it's values belong to the assembly they were typed on
const a = { id: "asm-a", measure_kind: "area", components: [{ _k: "k1" }] };
const b = { id: "asm-b", measure_kind: "linear", components: [{ _k: "k2" }] };
const typed = { key: testDraftKey(a), values: { area_sf: "250", height_ft: "9" } };
assert.deepEqual(heldTestValues(typed, a), { area_sf: "250", height_ft: "9" }, "the same assembly keeps what was typed");
assert.deepEqual(heldTestValues(typed, { ...a, name: "renamed" }), { area_sf: "250", height_ft: "9" }, "an edit is the same assembly");
assert.deepEqual(heldTestValues(typed, b), { perimeter_lf: "100" }, "another assembly starts from its own measure");
// two unsaved drafts (no id) are two assemblies too
const d1 = { measure_kind: "area", _draft: true, components: [{ _k: "n1" }] }, d2 = { measure_kind: "area", _draft: true, components: [{ _k: "n2" }] };
assert.deepEqual(heldTestValues({ key: testDraftKey(d1), values: { area_sf: "7" } }, d2), { area_sf: "100" });
assert.deepEqual(heldTestValues(null, a), { area_sf: "100" });
console.log("assembly editor: deleted links are unpriced, Test it starts over on another assembly");
