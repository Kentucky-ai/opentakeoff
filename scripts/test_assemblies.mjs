import assert from "node:assert/strict";
import { assemblyPatch, assemblyRollup, evalFormula } from "../frontend/src/lib/assemblies.js";

let sequence = 0;
const mint = () => `row-${++sequence}`;
const condition = { id: "c", finish_tag: "P-1", params: { height_ft: 12, old_parameter: 8 }, flooring_type: "carpet" };
const assembly = { id: "asm", name: "Fictional paint", trade: "paint", measure_kind: "linear", params: { height_ft: 8, coats: 2 },
  components: [{ key: "old", item: "Fictional paint", role: "finish", unit: "gal", basis: "formula",
    qty_formula: "perimeter_lf * height_ft * coats", cost_item_ref: "paint", productivity_ref: "", coverage: 100,
    waste_pct: .1, basis_qty: 999, basis_from: "Old", formula_inputs: [{ measure: { area_sf: 999 } }], unit_cost: 999 }] };
const before = structuredClone(condition);
const patch = assemblyPatch(condition, assembly, mint);
assert.deepEqual(condition, before);
assert.deepEqual(patch.params, { height_ft: 12, coats: 2 });
assert.equal(patch.flooring_type, "unknown");
assert.equal(patch.measure_kind, "linear");
assert.equal(patch.buildup[0].cost_item_ref, "paint");
assert.equal(patch.buildup[0].qty_formula, "perimeter_lf * height_ft * coats");
assert.equal(patch.buildup[0].key, "row-1");
assert.equal(patch.buildup[0].origin.reviewed, true);
assert.ok(!("basis_qty" in patch.buildup[0]) && !("formula_inputs" in patch.buildup[0]));
assert.equal(patch.buildup[0].unit_cost, 999, "a component's typed unit cost is kept (audit #37)");
assert.notEqual(assemblyPatch(condition, assembly, mint).buildup[0].key, patch.buildup[0].key);
assert.equal(assembly.components[0].key, "old");
assert.throws(() => assemblyPatch(condition, { components: [] }), /build-up rows/);
assert.throws(() => assemblyPatch({ params: { height_ft: NaN } }, assembly), /valid height_ft/);
// HVAC pass 2 (2026-11-21): a condition that never had a flooring choice gets none from a trade assembly or price-list pick
// (an AHU condition priced from the list carried flooring_type "unknown", labor_class "" and two null setups)
const hvac = assemblyPatch({ id: "a", finish_tag: "AHU", trade: "hvac", measure_kind: "count" }, { ...assembly, trade: "hvac", measure_kind: "count" }, mint);
for (const k of ["flooring_type", "labor_class", "roll_setup", "tile_setup"]) assert.ok(!(k in hvac), `no ${k} on a condition that had no flooring choice`);
const wasFloor = assemblyPatch({ ...condition, labor_class: "carpet-install", roll_setup: { w: 12 } }, assembly, mint);
assert.deepEqual([wasFloor.flooring_type, wasFloor.labor_class, wasFloor.roll_setup, wasFloor.tile_setup], ["unknown", "", null, null], "a flooring condition re-priced to another trade is still cleared");
const floor = assemblyPatch(condition, { ...assembly, trade: "", measure_kind: "area" }, mint);
assert.ok(!("flooring_type" in floor)); // existing flooring choices remain intact
// The dialog's own measure parameters survive an assembly that does not name them (trade check 2026-10-30: a CMU wall's
// height and a footing's depth were wiped by Apply); any other parameter of the condition is still replaced.
const metaFt = { dimension: "length", unit: "ft", origin: "user" };
const cmu = { trade: "masonry", measure_kind: "linear", height_ft: 12, params: { height_ft: 12, old_parameter: 3 }, parameter_metadata: { height_ft: metaFt } };
const wallSf = { id: "cmu", name: "Fictional CMU", trade: "masonry", measure_kind: "linear", components: [{ item: "Fictional CMU", role: "finish", unit: "sf", basis: "wall_sf" }] };
const cmuPatch = assemblyPatch(cmu, wallSf, mint);
assert.deepEqual(cmuPatch.params, { height_ft: 12 });
assert.deepEqual(cmuPatch.parameter_metadata.height_ft, metaFt);
const footing = assemblyPatch({ trade: "concrete", measure_kind: "volume", params: { depth_ft: 2.5 }, parameter_metadata: { depth_ft: metaFt } },
  { ...wallSf, trade: "concrete", measure_kind: "volume", components: [{ item: "Fictional concrete", role: "finish", unit: "cy", basis: "volume_cy" }] }, mint);
assert.deepEqual(footing.params, { depth_ft: 2.5 });
assert.deepEqual(footing.parameter_metadata.depth_ft, metaFt);
console.log("assembly application: parameter overrides, fresh rows, cost references and existing build-up path passed");
// the condition's own measurement inputs survive an assembly that does not set them (a 4/12 roof kept its slope)
const roofCondition = { trade: "roofing", params: { pitch_rise: 4, old_parameter: 1 }, parameter_metadata: { depth_ft: { dimension: "length", unit: "ft", origin: "user" } } };
const roofPatch = assemblyPatch(roofCondition, { id: "r", trade: "roofing", measure_kind: "area", components: [{ item: "Fictional shingles" }] }, mint);
assert.deepEqual(roofPatch.params, { pitch_rise: 4 });
const slab = assemblyPatch({ trade: "concrete", params: { depth_ft: 0.5 }, parameter_metadata: roofCondition.parameter_metadata },
  { id: "s", trade: "concrete", measure_kind: "volume", params: {}, components: [{ item: "Fictional concrete" }] }, mint);
assert.deepEqual([slab.params, slab.parameter_metadata.depth_ft.unit], [{ depth_ft: 0.5 }, "ft"]);
console.log("assembly application: the condition's pitch and depth are kept");

// What one measured unit costs, before Apply (audit #37).
assert.equal(evalFormula("perimeter_lf * height_ft * coats", { perimeter_lf: 1, height_ft: 8, coats: 2 }), 16);
assert.equal(evalFormula("(area_sf + 2) / 4", { area_sf: 2 }), 1);
assert.equal(evalFormula("area_sf * constructor", { area_sf: 1 }), null, "unknown names never resolve");
assert.equal(evalFormula("alert(1)", {}), null);
const book = { items: [{ id: "paint", name: "Fictional paint", unit: "gal", unit_cost: 30 }],
  crews: [{ id: "crew", hourly_rate: 60 }], productivity: [{ id: "p", name: "Fictional painting", crew_id: "crew", units_per_hour: 120 }] };
const roll = assemblyRollup({ measure_kind: "linear", params: { height_ft: 8, coats: 2 }, components: [
  { item: "Fictional paint", role: "finish", unit: "gal", basis: "formula", qty_formula: "perimeter_lf * height_ft * coats", coverage: 400, cost_item_ref: "paint" },
  { item: "Fictional painting labor", role: "labor", unit: "sf", basis: "formula", qty_formula: "perimeter_lf * height_ft", productivity_ref: "p" },
  { item: "Fictional sundries", role: "sundry", unit: "lf", basis: "perimeter_lf", unit_cost: 0.1, waste_pct: 0.1 },
  { item: "Fictional mobilization", role: "other", cost_category: "other", unit: "ls", basis: "manual" }] }, book);
assert.equal(roll.unit, "LF");
assert.equal(roll.rows[0].qty, 16 / 400);
assert.equal(roll.rows[0].perUnit.toFixed(2), "1.20");
assert.equal(roll.rows[1].perUnit.toFixed(2), "4.00", "8 SF of wall per LF at $60/hr ÷ 120 SF/hr");
assert.equal(roll.rows[2].perUnit.toFixed(3), "0.110");
assert.equal(roll.rows[3].perUnit, null);
assert.equal(roll.missing, 1);
assert.equal(roll.total.toFixed(2), "5.31");
assert.deepEqual([roll.material.toFixed(2), roll.labor.toFixed(2)], ["1.31", "4.00"]);
console.log("assembly rollup: per-unit cost from cost items, production rates and typed costs passed");
// a roofing square is 100 SF: shingles at $128 / SQ cost $1.28 per measured SF (plus waste), never $128 per SF
const roof = assemblyRollup({ measure_kind: "area", components: [
  { item: "Fictional shingles", role: "finish", unit: "SQ", basis: "area_sf", waste_pct: 0.1, cost_item_ref: "sh" },
  { item: "Fictional carpet", role: "finish", unit: "sy", basis: "area_sf", cost_item_ref: "cpt" }] },
  { items: [{ id: "sh", name: "Fictional shingles", unit: "sq", unit_cost: 128 }, { id: "cpt", name: "Fictional carpet", unit: "sy", unit_cost: 18 }] });
assert.equal(roof.rows[0].perUnit.toFixed(3), "1.408");
assert.equal(roof.rows[1].perUnit.toFixed(2), "2.00");
console.log("assembly rollup: squares and square yards convert from the measured SF");
// a linear wall run prices its wall surface at the condition's height; without one the cost is unknown, never $0
const wall = { measure_kind: "linear", components: [
  { item: "Fictional paint", role: "finish", unit: "sf", basis: "wall_sf", cost_item_ref: "pt" },
  { item: "Fictional wallcovering", role: "finish", unit: "SY", basis: "wall_sf", cost_item_ref: "wc" }] };
const wallBook = { items: [{ id: "pt", name: "Fictional paint", unit: "sf", unit_cost: 0.5 }, { id: "wc", name: "Fictional wallcovering", unit: "sy", unit_cost: 18 }] };
const unknown = assemblyRollup(wall, wallBook);
assert.equal(unknown.needsHeight, true);
assert.deepEqual([unknown.rows[0].perUnit, unknown.missing], [null, 2]);
const nine = assemblyRollup(wall, wallBook, { height_ft: 9 });
assert.equal(nine.needsHeight, false);
assert.deepEqual(nine.rows.map((r) => r.perUnit.toFixed(2)), ["4.50", "18.00"]);
console.log("assembly rollup: linear wall surface at the condition's height");

const { conditionFingerprint, dirtyConditionIds } = await import('../frontend/src/lib/dirty.js');
const shapes = [{ id: 's', condition_id: 'c', computed: { perimeter_lf: 20 }, measure_role: 'linear' }];
const original = { id: 'c', finish_tag: 'X', buildup: [{ key: 'b', item: 'Fictional material', basis: 'area_sf', unit: 'sf' }] };
const baseline = conditionFingerprint(original, shapes);
assert.equal(conditionFingerprint({ ...original, trade: '', params: {}, buildup: [{ ...original.buildup[0], qty_formula: '', cost_item_ref: '', cost_code: '', cost_category: '', productivity_ref: '', hours: null }] }, shapes), baseline);
const generic = { ...original, trade: 'paint', measure_kind: 'linear', params: { height_ft: 8 }, buildup: [{ ...original.buildup[0], basis: 'formula', qty_formula: 'perimeter_lf * height_ft', cost_item_ref: 'paint' }] };
const stamped = { ...generic, committed_fp: conditionFingerprint(generic, shapes) };
assert.deepEqual([...dirtyConditionIds([stamped], shapes)], []);
assert.deepEqual([...dirtyConditionIds([{ ...stamped, params: { height_ft: 10 } }], shapes)], ['c']);
assert.deepEqual([...dirtyConditionIds([{ ...stamped, buildup: [{ ...stamped.buildup[0], qty_formula: 'perimeter_lf * height_ft * 2' }] }], shapes)], ['c']);
assert.deepEqual([...dirtyConditionIds([{ ...stamped, buildup: [{ ...stamped.buildup[0], cost_item_ref: 'other' }] }], shapes)], ['c']);
console.log('generic dirty tracking: existing flooring stamps unchanged; parameter, formula and cost-reference edits require commit');
assert.equal(conditionFingerprint({ ...original, buildup: [{ ...original.buildup[0], cost_item_ref: 'existing-phase2', cost_code: 'Existing' }] }, shapes), baseline);
console.log('existing phase2 cost-reference rows keep their original committed fingerprint until assembly/generic opt-in');

const typed = { id: 'typed', name: 'Stated board layers', trade: 'drywall', measure_kind: 'area', params: {},
  parameter_definitions: { sides: { label: 'Sides', dimension: 'scalar', unit: '1', required: true }, layers: { label: 'Layers', dimension: 'scalar', unit: '1', required: true } },
  components: [{ item: 'Installed board area', role: 'finish', unit: 'sf', basis: 'formula', qty_formula: 'wall_sf * sides * layers', formula_dimension: 'area', formula_unit: 'ft2' }] };
assert.throws(() => assemblyPatch({ params: { sides: 2 } }, typed, mint), /Enter Layers/);
const typedPatch = assemblyPatch({ params: { sides: 2, layers: 2 } }, typed, mint);
assert.deepEqual(typedPatch.params, { sides: 2, layers: 2 });
assert.equal(typedPatch.parameter_metadata.layers.origin, 'user');
assert.equal(typedPatch.buildup[0].formula_unit, 'ft2');
console.log('Versioned typed recipes require stated parameters and retain output-unit metadata.');
const citedCondition = { trade: 'drywall', height_ft: 8, params: { layers: 2 }, parameter_metadata: {
  height_ft: { dimension: 'length', unit: 'ft', origin: 'user', source_refs: [{ sheet_id: 'spec.pdf' }] },
  layers: { dimension: 'scalar', unit: '1', origin: 'source', state: 'stale', source_refs: [{ sheet_id: 'spec.pdf' }] },
} };
const citedAssembly = { id: 'wall', trade: 'drywall', components: [{ item: 'Board' }], parameter_definitions: {
  layers: { dimension: 'scalar', unit: '1', required: true },
} };
const kept = assemblyPatch(citedCondition, citedAssembly, mint);
assert.deepEqual(kept.parameter_metadata.layers, citedCondition.parameter_metadata.layers);
assert.deepEqual(kept.parameter_metadata.height_ft, citedCondition.parameter_metadata.height_ft);
const changedInput = assemblyPatch(citedCondition, citedAssembly, mint, { layers: 3 });
assert.equal(changedInput.params.layers, 3);
assert.equal(changedInput.parameter_metadata.layers.source_refs, undefined);
assert.equal(changedInput.parameter_metadata.layers.origin, 'user');
assert.equal(changedInput.parameter_metadata.layers.state, 'resolved');

// drywall trade check 2026-11-21: an assembly row stated at 0 % waste kept 0 %, not the company default
{
  const { applyWasteDefault } = await import("../frontend/src/lib/waste.js");
  const zero = { id: "z", name: "Fictional framing", trade: "drywall", measure_kind: "linear", params: {},
    components: [{ item: "Fictional stud", role: "finish", unit: "lf", basis: "formula", qty_formula: "perimeter_lf * 7.5", waste_pct: 0 },
                 { item: "Fictional track", role: "finish", unit: "lf", basis: "formula", qty_formula: "perimeter_lf * 2", waste_pct: 0 }] };
  const applied = { id: "c", trade: "drywall", params: {}, waste_default: { pct: 0.1, source: "company", by: "" },
    ...assemblyPatch({ id: "c", trade: "drywall", params: {} }, zero, mint) };
  const after = applyWasteDefault(applied);
  assert.deepEqual(after.buildup.map((r) => r.waste_pct), [0, 0], "a stated 0 % survives the company default");
  console.log("assembly waste of 0 % is kept");
}

// one assembly matched FCU-1..4 (four sizes): labor carries to each, material is left for that size's own price
{
  const { perSizeAssembly } = await import("../frontend/src/lib/assemblies.js");
  const fcu = { id: "f", name: "Fictional fan coil", components: [
    { item: "Fictional fan coil", role: "material", cost_item_ref: "m1", unit_cost: 2400 },
    { item: "Fictional install", role: "labor", cost_item_ref: "l1" }] };
  const sized = perSizeAssembly(fcu, "MODEL-05 · 5.8 MBH");
  assert.equal(sized.components[0].item, "Fictional fan coil – MODEL-05 · 5.8 MBH");
  assert.equal(sized.components[0].cost_item_ref, "");
  assert.equal(sized.components[0].unit_cost, null);
  assert.deepEqual(sized.components[1], fcu.components[1], "labor keeps its price");
  assert.equal(fcu.components[0].cost_item_ref, "m1", "the library assembly is untouched");
  assert.equal(perSizeAssembly(fcu, ""), fcu);
  console.log("per-size assembly keeps labor and leaves material to price");
}

// a size priced on an earlier job (its typed price saved to the Library under the line's name) links to that item
{
  const { perSizeAssembly } = await import("../frontend/src/lib/assemblies.js");
  const fcu = { id: "f", name: "Fictional fan coil", components: [
    { item: "Fictional fan coil", role: "material", cost_item_ref: "m1" }, { item: "Fictional install", role: "labor", cost_item_ref: "l1" }] };
  const book = [{ id: "s5", name: "Fictional fan coil – MODEL-05 · 5.8 MBH", category: "material", unit: "ea", unit_cost: 2100 },
                { id: "x", name: "Fictional fan coil – MODEL-05 · 5.8 MBH", category: "labor" }];
  assert.equal(perSizeAssembly(fcu, "MODEL-05 · 5.8 MBH", book).components[0].cost_item_ref, "s5");
  assert.equal(perSizeAssembly(fcu, "MODEL-09 · 9.5 MBH", book).components[0].cost_item_ref, "");
  console.log("a size priced once prices itself on the next job");
}
{
  const { rankForCondition } = await import("../frontend/src/lib/assemblies.js");
  const list = [{ id: "fcu", name: "Fan coil unit", trade: "mechanical" }, { id: "cpt", name: "Carpet tile", trade: "flooring" },
    { id: "stud", name: "3-5/8 metal stud", trade: "drywall" }, { id: "r1", code: "EL-R1", name: "2x4 edge-lit LED troffer" },
    { id: "wire", name: "THHN wire", trade: "electrical" }];
  const troffer = { finish_tag: "R1", trade: "electrical", schedule_row: { text: "2x4 edge lit LED troffer" } };
  assert.deepEqual(rankForCondition(list, troffer).map((x) => x.id).slice(0, 2), ["r1", "wire"]);
  assert.equal(rankForCondition(list, { finish_tag: "LVT-1", flooring_type: "lvt" })[0].id, "cpt");
  assert.equal(rankForCondition(list, troffer).length, list.length);
  console.log("Price with lists the condition's own trade and its words first, dropping nothing");
}

{
  // HVAC live test 2026-12-14: the duct condition's Price with offered LVT and FL-1. Another trade's items are left out;
  // items of no known trade, General ones and the one already applied stay; a condition of no known trade sees all.
  const { scopeToTrade, conditionTrade } = await import("../frontend/src/lib/assemblies.js");
  const trades = { lvt: "flooring", fl1: "flooring", duct: "mechanical", diff: "mechanical", gen: "general" };
  const items = [{ id: "lvt", name: "LVT" }, { id: "fl1", code: "FL-1", name: "Luxury vinyl tile" }, { id: "duct", name: "Galvanized ductwork" },
    { id: "diff", name: "Supply diffuser" }, { id: "misc", name: "Fictional widget" }, { id: "gen", name: "Mobilization" }];
  const of = (x) => trades[x.id] || "";
  const duct = { id: "d", finish_tag: 'Supply duct 8"Ø', trade: "mechanical", measure_kind: "linear" };
  assert.deepEqual(scopeToTrade(items, duct, of).map((x) => x.id), ["duct", "diff", "misc", "gen"]);
  assert.deepEqual(scopeToTrade(items, { ...duct, assembly_id: "list:lvt" }, of, (x) => `list:${x.id}` === "list:lvt").map((x) => x.id),
    ["lvt", "duct", "diff", "misc", "gen"], "the applied price stays listed");
  assert.deepEqual(scopeToTrade(items, { finish_tag: "LVT-1", flooring_type: "lvt" }, of).map((x) => x.id), ["lvt", "fl1", "misc", "gen"]);
  assert.equal(scopeToTrade(items, { finish_tag: "X" }, of).length, items.length);
  assert.equal(conditionTrade({ trade: "Mechanical" }), "mechanical");
  console.log("Price with offers only the condition's own trade");
}

// retest 15: a Drywall condition read "No assemblies or price list yet" with 32 (flooring) items in the Library
{
  const { pickerState, scopeToTrade, listChoices } = await import("../frontend/src/lib/assemblies.js");
  const { readFileSync } = await import("node:fs");
  const items = Array.from({ length: 32 }, (_, i) => ({ id: `f${i}`, name: `Fictional tile ${i}`, unit: "sf", unit_cost: 3 + i, category: "material" }));
  const tradeOf = () => "flooring";
  const gwb = { id: "c1", finish_tag: "GWB-1", trade: "drywall" };
  const tradeItems = scopeToTrade(listChoices(items), gwb, tradeOf, () => false);
  assert.equal(tradeItems.length, 0, "no drywall item among the flooring ones");
  assert.equal(pickerState({ assemblies: [], tradeAssemblies: [], items, tradeItems }), "none_for_trade", "the Library is not empty");
  assert.equal(pickerState({}), "empty", "only an empty Library says so");
  assert.equal(pickerState({ items, tradeItems: items.slice(0, 2) }), "choices");
  assert.equal(pickerState({ assemblies: [{ id: "a" }], tradeAssemblies: [{ id: "a" }] }), "choices");
  const ui = readFileSync(new URL("../frontend/src/components/ConditionAssemblyPicker.jsx", import.meta.url), "utf8");
  assert.match(ui, /: noneForTrade \? <p className="ot-help" data-none-for-trade="">\{offerWhy \? offerWhyText\(offerWhy\) : tx\("No Library item for \{\{what\}\}"/);
  assert.match(ui, /: state === "empty" && !loadErr \? <p className="ot-help"><Tx k=\{"No assemblies or price list yet\./, "the empty Library words only when it is empty");
  console.log("Price with says the Library has nothing for this trade, not that it is empty");
}
