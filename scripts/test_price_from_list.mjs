// A condition priced straight from the price list (trade check 2026-10-30): no assembly per item — a material item
// becomes a one-row build-up plus its labor item, and it previews, applies and rolls up like a company assembly.
import assert from "node:assert/strict";
import { appliedAssembly, assemblyPatch, assemblyRollup, laborTwin, listAssembly, listBasis, listChoices, listUnitWarning, listPriceNote, LIST_PREFIX, replacedRows } from "../frontend/src/lib/assemblies.js";

const items = [
  { id: "m1", code: "E-100", name: "Fictional duplex receptacle", category: "material", unit: "ea", unit_cost: 4.1, suggested_waste: 0 },
  { id: "l1", code: "E-100", name: "Fictional duplex receptacle", category: "labor", unit: "ea", unit_cost: 31.5, hours_per_unit: 0.45 },
  { id: "m2", code: "PT-1", name: "Fictional wall paint", category: "material", unit: "sf", unit_cost: 0.42, suggested_waste: 10 },
  { id: "l2", name: "Fictional wall paint labor", category: "labor", unit: "sf", unit_cost: 0.9 },
  { id: "l3", code: "DM-1", name: "Fictional remove door", category: "labor", unit: "ea", unit_cost: 65 },
];

// labor twins by code, then by name; a labor item carried by a material item is not offered on its own
assert.equal(laborTwin(items[0], items).id, "l1");
assert.equal(laborTwin(items[2], items).id, "l2");
assert.deepEqual(listChoices(items).map((x) => x.id), ["m1", "m2", "l3"]);

// a count condition: material at 1 EA per count, plus its labor
const outlet = listAssembly(items[0], items, { trade: "electrical", measure_kind: "count", finish_tag: "E-100" });
assert.equal(outlet.id, `${LIST_PREFIX}m1`);
assert.deepEqual(outlet.components.map((c) => [c.cost_item_ref, c.role, c.basis, c.waste_pct]), [["m1", "finish", "count", 0], ["l1", "labor", "count", 0]]);
const roll = assemblyRollup(outlet, { items });
assert.equal(roll.total, 35.6);

// an area-priced paint item on a linear run with a height takes off the wall surface; material keeps its waste
assert.equal(listBasis({ measure_kind: "linear", params: { height_ft: 9 } }, items[2]), "wall_sf");
assert.equal(listBasis({ measure_kind: "linear" }, items[2]), "perimeter_lf");
const paint = listAssembly(items[2], items, { trade: "paint", measure_kind: "linear", params: { height_ft: 9 } });
assert.deepEqual(paint.components.map((c) => [c.cost_item_ref, c.basis, c.waste_pct]), [["m2", "wall_sf", 0.1], ["l2", "wall_sf", 0]]);

// Direct list prices respect legacy schedule areas and calculated wall surfaces.
const base = { id: "b", name: "Fictional base", unit: "lf", category: "material" };
assert.match(listUnitWarning(listAssembly(base, [base], { flooring_type: "carpet_tile", schedule_row: {} })), /LF.*SF/);
assert.match(listUnitWarning(listAssembly(items[2], items, { flooring_type: "base" })), /SF.*LF/);
assert.equal(listUnitWarning(paint), "");
assert.equal(listUnitWarning(listAssembly(base, [base], { flooring_type: "base" })), "");

// a labor-only item prices as labor alone
assert.deepEqual(listAssembly(items[4], items, { measure_kind: "count" }).components.map((c) => [c.cost_item_ref, c.role]), [["l3", "labor"]]);

// it applies like an assembly: the build-up references the cost items, the height stays the condition's
let n = 0;
const patch = assemblyPatch({ id: "c", trade: "paint", measure_kind: "linear", params: { height_ft: 9 } }, paint, () => `k${++n}`);
assert.equal(patch.assembly_id, `${LIST_PREFIX}m2`);
assert.equal(patch.params.height_ft, 9);
assert.deepEqual(patch.buildup.map((r) => r.cost_item_ref), ["m2", "l2"]);
console.log("price from list: ok");

// applying a price keeps what the trade card measured, and the waste typed on the condition for the same item
// (trade check, electrical, 2026-11-21: EMT lost its wire / coupling / strap rows and its 5 % waste)
{
  const emt = { id: "m3", code: "E-EMT", name: "Fictional EMT", category: "material", unit: "lf", unit_cost: 0.92, suggested_waste: 0 };
  const lib = [...items, emt];
  const cond = { trade: "electrical", measure_kind: "linear", finish_tag: "E-EMT", buildup: [
    { item: "Fictional EMT", role: "finish", basis: "perimeter_lf", cost_item_ref: "m3", waste_pct: 0.05, waste_src: "condition" },
    { item: "Wire (3 conductors x 1 set(s))", role: "material", basis: "manual", manual_qty: 247.5, source: { suite: "electrical", tool: "electrical_rollup", row: "wire" } },
    { item: "Old typed row", role: "material", basis: "manual", manual_qty: 3 },
  ] };
  let n = 0;
  const patch = assemblyPatch(cond, listAssembly(emt, lib, cond), () => `k${++n}`);
  assert.deepEqual(patch.buildup.map((r) => r.item), ["Fictional EMT", "Wire (3 conductors x 1 set(s))"], "the card's row stays; a typed row is replaced as before");
  assert.equal(patch.buildup[0].waste_pct, 0.05);
  assert.equal(patch.buildup[0].waste_src, "condition");
  // another item: the price list's own waste, not the old one
  const other = assemblyPatch({ ...cond, buildup: [{ ...cond.buildup[0], cost_item_ref: "zzz" }] }, listAssembly(emt, lib, cond), () => "k");
  assert.equal(other.buildup[0].waste_pct, 0);
  // the picker confirms with the rows it replaces: the typed row and the old finish, never the card's row
  assert.deepEqual(replacedRows(cond, listAssembly(emt, lib, cond)), ["Fictional EMT", "Old typed row"]);
}
console.log("price from list: card rows and typed waste kept");
// flooring trade check 2026-11-21: a flooring condition (no trade on a job) priced from the list stays flooring and
// keeps its finish type; it used to become a "general" condition with an "unknown" finish
{
  const carpet = { id: "cpt", name: "Carpet plank (fictional)", code: "CPT-A", unit: "sf", unit_cost: 3.1, category: "material" };
  const floor = { id: "f", finish_tag: "CPT1", measure_kind: "area", flooring_type: "carpet_tile", work_package_id: "flooring" };
  const fp = assemblyPatch(floor, listAssembly(carpet, [carpet], floor), () => "k");
  assert.equal(fp.trade, "", "the list item keeps the condition's (empty) trade");
  assert.equal(fp.flooring_type, undefined, "the finish type is left as it was");
}


// decision g (flooring trade check 2026-11-21): once a condition is priced with a list item, "Price with" shows what the
// condition prices at NOW — CT-1 still read the list item's "$5.85 / SF … labor $0.00" after a 15.5 SF carton setup and
// a labor row
{
  const tile = { id: "pt", name: "Porcelain 12x24 (fictional)", unit: "carton", unit_cost: 46.5, category: "material" };
  const setLab = { id: "lb", name: "Set porcelain floor tile", unit: "sf", unit_cost: 4.25, category: "labor" };
  const book = { items: [tile, setLab] };
  const ct = { id: "ct", finish_tag: "CT-1", measure_kind: "area", flooring_type: "porcelain" };
  const chosen = listAssembly(tile, book.items, ct);
  const applied = { ...ct, ...assemblyPatch(ct, chosen, () => "k") };
  // the estimator then sets the carton up (15.5 SF a carton) and adds the labor row from the list
  applied.buildup = [{ ...applied.buildup[0], coverage: 15.5 },
    { key: "l", item: setLab.name, role: "labor", unit: "sf", basis: "area_sf", cost_item_ref: "lb", cost_category: "labor" }];
  const before = assemblyRollup(chosen, book);
  const now = assemblyRollup(appliedAssembly(chosen, applied), book);
  assert.equal(before.labor, 0, "the list item alone carries no labor");
  assert.ok(Math.abs(now.labor - 4.25) < 1e-9, `the labor row is in the preview (got ${now.labor})`);
  assert.ok(Math.abs(now.material - 46.5 / 15.5) < 1e-9, `material per SF follows the carton setup: $3.00 (got ${now.material})`);
  assert.equal(appliedAssembly(chosen, ct), chosen, "not applied yet: the item as chosen");
  console.log("price with: the applied condition's own build-up: ok");
}
// the picker's note: shingles sold by the SQ on an SF area are converted, never "one sq per measured SF" (2026-11-21)
{
  const shingles = listAssembly({ id: "rf", code: "RF-100", name: "Fictional shingles", category: "material", unit: "sq", unit_cost: 118.5 }, [], { measure_kind: "area" });
  assert.equal(listPriceNote(shingles, "SF"), "Prices straight from your list — each measured SF priced in sq, your list's unit. No assembly needed.");
  assert.match(listPriceNote(listAssembly(items[0], items, { measure_kind: "count" }), "EA"), /one ea per measured EA, with its labor item/);
}
console.log("price from list note ok");
// re-picking the same item (to bring in labor added since) keeps the waste typed for this condition; another item, or a
// waste that only came from the company default, takes the item's own
{
  const glass = { id: "g1", code: "GL-2", name: "Fictional insulated glass", category: "material", unit: "sf", unit_cost: 24.35, suggested_waste: 0 };
  const glassLabor = { id: "g1l", code: "GL-2", name: "Fictional insulated glass", category: "labor", unit: "sf", unit_cost: 9.11 };
  const cond = { trade: "glazing", measure_kind: "area", finish_tag: "GL-2",
    buildup: [{ item: glass.name, role: "finish", cost_item_ref: "g1", cost_category: "material", waste_pct: 0.05, waste_src: "condition", waste_by: "" }] };
  const again = assemblyPatch(cond, listAssembly(glass, [glass, glassLabor], cond));
  // (the labor row's own stated 0 % is the condition's too: drywall's rule, every applied row)
  assert.deepEqual(again.buildup.map((r) => [r.cost_item_ref, r.waste_pct, r.waste_src]), [["g1", 0.05, "condition"], ["g1l", 0, "condition"]]);
  const company = { ...cond, buildup: [{ ...cond.buildup[0], waste_src: "company" }] };
  assert.equal(assemblyPatch(company, listAssembly(glass, [glass, glassLabor], company)).buildup[0].waste_pct, 0);
}
console.log("re-applied item keeps the condition's waste ok");
