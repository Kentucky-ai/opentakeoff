// Node tests for lib/conditionLibrary.js — adding one of your conditions to a job in one click, priced the same way
// the condition panel's "Price with" prices it, and the price-list import's grouping. Run: node scripts/test_condition_library.mjs
import assert from "node:assert/strict";
import { entriesForTrade, groupSuggestions, importPicks, libraryAddition, libraryKey, libraryTrade, measureForUnit, packageTrade, pricingLabel, selectedTrades, tradeCounts } from "../frontend/src/lib/conditionLibrary.js";
import { listAssembly } from "../frontend/src/lib/assemblies.js";

let n = 0;
const key = () => `k${++n}`;
// fictional price list: material + its labor twin (same code), and a labor-only removal
const book = { items: [
  { id: "m1", code: "RF-1", name: "Fictional shingles", category: "material", unit: "sq", unit_cost: 98, suggested_waste: 10 },
  { id: "l1", code: "RF-1", name: "Fictional shingles", category: "labor", unit: "sq", unit_cost: 72 },
  { id: "m2", code: "EL-1", name: "Fictional receptacle", category: "material", unit: "ea", unit_cost: 6.5, suggested_waste: 2 },
  { id: "l2", code: "EL-1-L", name: "Fictional receptacle install", category: "labor", unit: "ea", unit_cost: 38 },
] };

// 1. identity and trades
assert.equal(libraryTrade({ trade: "" }), "flooring");
assert.equal(libraryTrade({ trade: " Roofing " }), "roofing");
assert.equal(libraryKey("Roofing", "rf 1"), libraryKey("roofing", "RF-1"));
assert.equal(packageTrade({ trade: "flooring" }), "flooring");
assert.equal(packageTrade({ trade: "general", suite_id: null }), "general");
assert.deepEqual(["SF", "sy", "SQ", "LF", "EA", "ls", "CY", "gal", "roll"].map(measureForUnit), ["area", "area", "area", "linear", "count", "count", "volume", null, null]);

// 2. a priced price-list entry: one finish row at the saved waste (a fraction) + its labor twin
const roof = { id: "e1", tag: "RF-1", name: "RF-1 Fictional shingles", trade: "roofing", measure_kind: "area", pitch_rise: 6,
  look: { color: "#2563eb", fill: "#2563eb", hatch: "diag" }, pricing: { kind: "list", item_id: "m1", labor_item_id: "l1", waste_pct: 0.1 } };
const added = libraryAddition(roof, { book, makeKey: key });
assert.equal(added.tag, "RF-1");
assert.deepEqual(added.generic, { trade: "roofing", measure_kind: "area", params: {}, parameter_metadata: {}, buildup: [] });
assert.equal(added.meta.via, "library");
assert.equal(added.meta.measure, "area");
assert.equal(added.meta.color, "#2563eb");
const { patch } = added.meta;
assert.equal(patch.library_id, "e1");
assert.equal(patch.pitch_rise, 6);
assert.equal(patch.hatch, "diag");
assert.equal(patch.assembly_id, "list:m1");
assert.deepEqual(patch.buildup.map((r) => [r.cost_item_ref, r.role, r.waste_pct, r.basis, r.unit]), [["m1", "finish", 0.1, "area_sf", "sq"], ["l1", "labor", 0, "area_sf", "sq"]]);
assert.ok(patch.buildup.every((r) => r.key && r.origin?.method === "company_assembly_v1"), "every row has its own key and says where it came from");
// it is exactly what "Price with" makes from the same item (apart from row keys)
// (an applied row also records that its stated waste is the condition's own, so the company default never overwrites it)
assert.ok(patch.buildup.every((r) => r.waste_src === "condition"));
const strip = (rows) => rows.map(({ key: _k, origin: _o, waste_src: _w, ...r }) => r);
assert.deepEqual(strip(patch.buildup), strip(listAssembly(book.items[0], book.items, { trade: "roofing", measure_kind: "area" }).components));
assert.equal(added.warning, "");

// 3. a labor item saved with the condition is used even when the name rule would not find it (code "<code>-L")
const plug = libraryAddition({ id: "e2", tag: "EL-1", trade: "electrical", measure_kind: "count", pricing: { kind: "list", item_id: "m2", labor_item_id: "l2", waste_pct: 0.02 } }, { book, makeKey: key });
assert.deepEqual(plug.meta.patch.buildup.map((r) => [r.cost_item_ref, r.basis, r.waste_pct]), [["m2", "count", 0.02], ["l2", "count", 0]]);
assert.ok(plug.meta.patch.hatch === "solid", "a count carries no hatch");

// 4. saved rows win (what the estimator ended with on a job); a missing item says so instead of guessing
const saved = libraryAddition({ id: "e3", tag: "P-1", trade: "paint", measure_kind: "linear", params: { height_ft: 9 },
  pricing: { kind: "buildup", rows: [{ item: "Fictional paint", role: "finish", unit: "gal", basis: "wall_sf", cost_item_ref: "px", coverage: 350, waste_pct: 0.05 }] } }, { book, makeKey: key });
assert.deepEqual(saved.generic.params, { height_ft: 9 });
assert.deepEqual(saved.generic.parameter_metadata.height_ft, { dimension: "length", unit: "ft", origin: "user" });
assert.equal(saved.meta.patch.buildup[0].coverage, 350);
assert.equal(saved.meta.patch.buildup[0].waste_pct, 0.05);
const gone = libraryAddition({ id: "e4", tag: "RF-9", trade: "roofing", measure_kind: "area", pricing: { kind: "list", item_id: "nope" } }, { book, makeKey: key });
assert.ok(gone.warning.includes("no longer in your cost library") && !gone.meta.patch.buildup);
// an assembly entry prices with the company assembly; a deleted one warns
const asm = { id: "a1", name: "Fictional wall coating", trade: "paint", measure_kind: "linear", params: { height_ft: 8 },
  components: [{ item: "Fictional paint", role: "finish", unit: "gal", basis: "formula", qty_formula: "perimeter_lf * height_ft", cost_item_ref: "px", coverage: 100 }] };
const byAsm = libraryAddition({ id: "e5", tag: "WC-1", trade: "paint", measure_kind: "linear", params: { height_ft: 10 }, pricing: { kind: "assembly", assembly_id: "a1" } }, { book, assemblies: [asm], makeKey: key });
assert.equal(byAsm.meta.patch.assembly_id, "a1");
assert.equal(byAsm.meta.patch.params.height_ft, 10, "the condition's own height beats the assembly's default");
assert.ok(libraryAddition({ id: "e6", tag: "WC-2", trade: "paint", pricing: { kind: "assembly", assembly_id: "zz" } }, { book, assemblies: [asm] }).warning);

// 5. flooring adopts the flooring suite, keeps its type
const floor = libraryAddition({ id: "e7", tag: "CPT-2", trade: "flooring", measure_kind: "area", flooring_type: "carpet_tile", pricing: { kind: "none" } }, { book });
assert.deepEqual(floor.generic, { suite_id: "flooring" });
assert.equal(floor.meta.patch.flooring_type, "carpet_tile");

// 6. the dialog's lists
const entries = [roof, { id: "e8", tag: "RF-2", trade: "roofing" }, { id: "e9", tag: "EL-1", trade: "electrical" }];
const listed = entriesForTrade(entries, "Roofing", [{ finish_tag: "rf 1", trade: "roofing" }, { finish_tag: "RF-2", trade: "" }]);
assert.deepEqual(listed.map((e) => [e.tag, e.onJob, e.tagTakenBy]), [["RF-1", true, ""], ["RF-2", false, "flooring"]], "a tag a flooring condition already uses is not added again");
assert.deepEqual(tradeCounts(entries, ["electrical", "paint"]), [{ trade: "electrical", count: 1 }, { trade: "roofing", count: 2 }]);
// only the project's and the company's selected trades are offered; Flooring only when the project has it
assert.deepEqual(selectedTrades(["flooring", "general"], ["Flooring", "Roofing"], false), ["general", "roofing"]);
assert.deepEqual(selectedTrades(["flooring", "general"], [], true), ["flooring", "general"]);
assert.equal(pricingLabel(roof, book),"RF-1 Fictional shingles + labor · 10% waste");
assert.equal(pricingLabel({ pricing: { kind: "none" } }), "not priced yet");

// 7. import rows grouped by code prefix; each pick takes its row's, its group's, else the import's trade
const suggestions = [{ item_id: "m1", tag: "RF-1", trade: "", measure_kind: "area" }, { item_id: "m3", tag: "RF-2", trade: "", measure_kind: "linear" },
  { item_id: "m2", tag: "EL-1", trade: "", measure_kind: "count" }, { item_id: "x", tag: "Fictional dumpster", trade: "site", measure_kind: "count" }];
assert.deepEqual(groupSuggestions(suggestions).map((g) => [g.key, g.rows.length]), [["RF", 2], ["EL", 1], ["FICTIONAL", 1]]);
const picks = importPicks(suggestions, { checked: new Set(["m1", "m3", "m2", "x"]), groupTrade: { EL: "Electrical" }, rowMeasure: { m3: "count" }, trade: "roofing" });
assert.deepEqual(picks, [{ item_id: "m1", trade: "roofing", measure_kind: "area" }, { item_id: "m3", trade: "roofing", measure_kind: "count" },
  { item_id: "m2", trade: "electrical", measure_kind: "count" }, { item_id: "x", trade: "site", measure_kind: "count" }]);
assert.deepEqual(importPicks(suggestions, { checked: new Set(["m1"]) }), [{ item_id: "m1", measure_kind: "area" }], "no trade anywhere: the server asks");

// rise / drop legs (library v2): an entry's legs become the job condition's run defaults; none means none
const conduit = libraryAddition({ id: "e3", tag: "E-HR", trade: "electrical", measure_kind: "linear", rise_ft: 2, drop_ft: 8, pricing: { kind: "none" } }, { book, makeKey: key });
assert.equal(conduit.meta.patch.rise_ft, 2);
assert.equal(conduit.meta.patch.drop_ft, 8);
assert.ok(!("rise_ft" in plug.meta.patch) && !("drop_ft" in plug.meta.patch));

console.log("test_condition_library: all passed");

// Sweep-03: picking a colour in the Library recolours the fill of every kind, except an outline-only condition.
{
  const { recoloredLook } = await import("../frontend/src/lib/conditionLibrary.js");
  assert.deepEqual(recoloredLook({ color: "#111111", fill: "#111111", hatch: "diag" }, "#2563eb"), { color: "#2563eb", fill: "#2563eb", hatch: "diag" });
  assert.deepEqual(recoloredLook({ color: "#111111", fill: "none", hatch: "solid" }, "#2563eb"), { color: "#2563eb", fill: "none", hatch: "solid" });
  assert.deepEqual(recoloredLook({ color: "#111111", fill: "#111111" }, ""), { color: "#111111", fill: "#111111" }, "no colour picked: nothing changes");
  assert.deepEqual(recoloredLook(undefined, "#059669"), { color: "#059669", fill: "#059669" });
  console.log("test_condition_library: recoloured look ok");
}

// Sweep-03 (from sweep-09): a flooring condition made from a price list is typed from its NAME before its tag.
{
  const { flooringTypeFromWords, libraryAddition: add } = await import("../frontend/src/lib/conditionLibrary.js");
  const e = (tag, name, extra = {}) => ({ id: "x", tag, name, trade: "flooring", measure_kind: "area", pricing: { kind: "none" }, ...extra });
  const rows = [["NG-CT-1836", "NG-CT-1836 Carpet plank 18x36, cut/loop", "carpet_tile"], ["NG-CT-2424", "NG-CT-2424 Carpet tile 24x24", "carpet_tile"], ["NG-BL-12", "NG-BL-12 Broadloom carpet 12 ft", "carpet"],
    ["NG-LVT-0748", "NG-LVT-0748 Luxury vinyl plank 7x48", "lvt"], ["NG-SHT-6", "NG-SHT-6 Sheet vinyl 6 ft", "sheet_vinyl"],
    ["NG-SHT-7", "NG-SHT-7 Vinyl sheet goods", "sheet_vinyl"], ["NG-RB-4", "NG-RB-4 Rubber base 4 in", "base"],
    ["NG-CT-1836", "NG-CT-1836 Ceramic floor tile 18x36", "ceramic"], ["NG-PT-1", "NG-PT-1 Porcelain tile 24x24", "porcelain"],
    ["NG-VCT-12", "NG-VCT-12 Vinyl composition tile", "vct"], ["NG-WD-1", "NG-WD-1 Hardwood plank 5 in", "hardwood"]];
  for (const [tag, name, want] of rows) assert.equal(flooringTypeFromWords(e(tag, name)), want, name);
  // the tag's own letters never type the finish
  assert.equal(flooringTypeFromWords(e("CT-1", "CT-1")), "", "a name that is only the code says nothing");
  // the priced item's name counts when the entry's own name is just a code
  assert.equal(flooringTypeFromWords(e("NG-CT-2424", "NG-CT-2424", { pricing: { kind: "list", item_id: "i1" } }), { items: [{ id: "i1", name: "Carpet tile 24x24" }] }), "carpet_tile");
  // adding it: the name wins over the tag and the disagreement is said
  const a = add(e("NG-CT-2424", "NG-CT-2424 Carpet tile 24x24"));
  assert.equal(a.meta.patch.flooring_type, "carpet_tile");
  assert.match(a.warning, /typed as carpet tile from its name — its tag reads ceramic/);
  assert.equal(add(e("NG-RB-4", "NG-RB-4 Rubber base 4 in")).meta.patch.flooring_type, "base");
  assert.equal(add(e("NG-RB-4", "NG-RB-4 Rubber base 4 in")).warning, "", "no disagreement, nothing said");
  assert.equal(add(e("NG-CT-2424", "NG-CT-2424 Carpet tile", { flooring_type: "ceramic" })).meta.patch.flooring_type, "ceramic", "a saved type stands");
  assert.equal("flooring_type" in add(e("LVT-1", "LVT-1")).meta.patch, false, "nothing to go on: the tag's own inference stands at mint");
  console.log("test_condition_library: flooring type from the name ok");
}

// lump-sum items start unticked in "Make conditions" (concrete trade check 2026-11-21)
{
  const { isLumpSum } = await import("../frontend/src/lib/conditionLibrary.js");
  for (const u of ["ls", "LS", "ls.", "Lump Sum", "lot"]) if (!isLumpSum(u)) throw new Error(`${u} is a lump sum`);
  for (const u of ["ea", "sf", "cy", ""]) if (isLumpSum(u)) throw new Error(`${u} is not a lump sum`);
  const { measureWords } = await import("../frontend/src/lib/conditionLibrary.js");
  const pump = measureWords({ unit: "LS" }, "count", "Count", "EA");
  if (pump !== "Lump sum (priced once, not measured)") throw new Error(`an LS item reads as a lump sum, not "${pump}"`);
  if (measureWords({ unit: "ea" }, "count", "Count", "EA") !== "Count (EA)") throw new Error("an EA item is a Count");
  console.log("lump-sum units start unticked");
}

// labor rates from a labor-rates file are in the condition's labor picker (it offered only "No labor"): a picked class is
// the material's hour-priced labor item, which the twin rules then find by its name
{
  const { CLASS_PREFIX, laborItemFor, laborItemOf, laborRateChoices } = await import("../frontend/src/lib/conditionLibrary.js");
  const { laborTwin: twin } = await import("../frontend/src/lib/assemblies.js");
  const door = { id: "d1", code: "DR-HM-3070", name: "Fictional hollow metal door", category: "material", unit: "ea", unit_cost: 412, hours_per_unit: 1.5, trade: "doors" };
  const rates = { items: [door], labor_classes: [{ id: "c1", name: "Fictional carpenter", base_wage: 40, loaded_rate: 52 }] };
  const [choice] = laborRateChoices(door, rates);
  assert.deepEqual(choice, { id: `${CLASS_PREFIX}c1`, class_id: "c1", name: "Fictional carpenter", rate: 52, hours: 1.5, unit: "ea", unit_cost: 78 });
  assert.equal(laborRateChoices({ ...door, hours_per_unit: null }, rates)[0].hours, null);           // offered, but needs hours
  assert.deepEqual(laborRateChoices(door, { items: [door] }), []);
  assert.deepEqual(laborRateChoices({ ...door, category: "labor" }, rates), []);
  const made = laborItemFor(door, rates.labor_classes[0]);
  assert.deepEqual(made, { name: "Fictional hollow metal door labor", category: "labor", unit: "ea", unit_cost: null, hours_per_unit: 1.5,
    labor_class_id: "c1", code: "DR-HM-3070-L", trade: "doors" });
  const items = [door, { ...made, id: "l9", hour_rate: 78 }];
  assert.equal(laborItemOf(items, door, rates.labor_classes[0]).id, "l9");                          // picked twice, made once
  assert.equal(twin(door, items).id, "l9");
  console.log("labor rates are offered in the labor picker");
}

// bug 38: a price book's hours live on the material's labor twin now (library_drop.with_labor_twins): the labor picker
// still offers each rate priced from those hours, and a picked rate prices that twin, never a second labor item
{
  const { CLASS_PREFIX, laborRateChoices, laborItemFor, materialHours, twinWithClass } = await import("../frontend/src/lib/conditionLibrary.js");
  const door = { id: "d1", code: "DR-HM-3070", name: "Fictional hollow metal door", category: "material", unit: "ea", unit_cost: 412 };
  const twin = { id: "t1", code: "DR-HM-3070", name: "Fictional hollow metal door", category: "labor", unit: "ea", unit_cost: null, hours_per_unit: 1.5 };
  const cls = { id: "c1", name: "Fictional carpenter", base_wage: 40, loaded_rate: 52 };
  const book = { items: [door, twin], labor_classes: [cls] };
  assert.equal(materialHours(door, book.items), 1.5);
  assert.deepEqual(laborRateChoices(door, book)[0], { id: `${CLASS_PREFIX}c1`, class_id: "c1", name: "Fictional carpenter", rate: 52, hours: 1.5, unit: "ea", unit_cost: 78 });
  assert.equal(laborItemFor(door, cls, book.items).hours_per_unit, 1.5);
  assert.deepEqual(twinWithClass(door, cls, [door, { ...twin, hour_rate: 1 }]), { ...twin, labor_class_id: "c1" }, "the twin takes the class");
  assert.equal(twinWithClass(door, cls, [door, { ...twin, unit_cost: 96 }]), null, "a twin with its own price keeps it");
  assert.equal(twinWithClass(door, cls, [door]), null);
  console.log("a picked labor rate prices the imported labor twin");
}
