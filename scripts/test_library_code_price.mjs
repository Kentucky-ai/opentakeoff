// Schedule conditions priced from the Library by code, and "Price with" filtered as it is typed (time-to-value
// 2026-12-15, fictional). The finish schedule made LVT, CPT, CT and GWB conditions with no price although the Library had
// LVT-1 and CPT-1; the estimator priced each by hand (~55 s, once "Carpet adhesive" under "Carpet tile"), and the Price
// with select showed one option at a time once typing began. lib/libraryCodePrice.js: the item of the very code, else the
// one item of its tag family (sameFinish: LVT and LVP one family, LVT-1 and LVP-2 not), material only; several or another
// unit are an offer. backend schedule_assemblies.code_item says the same (backend/tests/test_schedule_code_prices.py).
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { assemblyPatch, filterPriceWith, priceWithGroups, LIST_PREFIX } from "../frontend/src/lib/assemblies.js";
import { codeOf, priceMeasure, libraryCodeMatch, libraryPriceOffer, pickAssembly, pickPriceText, priceFields, undoPrice, waitsForPrice }
  from "../frontend/src/lib/libraryCodePrice.js";

const LVT1 = { id: "lvt1", code: "LVT-1", name: "Fictional luxury vinyl plank", unit: "sf", unit_cost: 4.25, category: "material" };
const LVT1L = { id: "lvt1l", code: "LVT-1", name: "Fictional luxury vinyl plank install", unit: "sf", unit_cost: 1.1, category: "labor" };
const CPT1 = { id: "cpt1", code: "CPT-1", name: "Fictional carpet tile", unit: "sf", unit_cost: 3.1, category: "material" };
const ADH = { id: "adh", code: "ADH-2", name: "Fictional carpet adhesive", unit: "gal", unit_cost: 21, category: "material" };
const WORD = { id: "w", name: "Carpet", unit: "sf", unit_cost: 2, category: "material" };
const book = [LVT1, LVT1L, CPT1, ADH, WORD];

// ── the matching rules ──
// exact code
let m = libraryCodeMatch("LVT-1", "area", book);
assert.equal(m.pick.x.id, "lvt1"); assert.equal(m.pick.how, "code");
assert.equal(libraryCodeMatch("lvt 1", "area", book).pick.x.id, "lvt1", "case, dashes and spaces do not count");
// the single item of the tag family
m = libraryCodeMatch("LVT", "area", book);
assert.equal(m.pick.x.id, "lvt1"); assert.equal(m.pick.how, "family");
assert.equal(libraryCodeMatch("CPT", "area", book).pick.x.id, "cpt1", "CPT is priced by CPT-1, never by the carpet adhesive");
assert.equal(libraryCodeMatch("LVP", "area", book).pick.x.id, "lvt1", "LVT and LVP are one family");
assert.equal(libraryCodeMatch("LVP-2", "area", book), null, "LVT-1 and LVP-2 are not");
assert.equal(libraryCodeMatch("CT", "area", book), null, "CT is not CPT");
assert.equal(libraryCodeMatch("GWB", "area", book), null, "nothing in the Library for GWB");
assert.equal(codeOf(WORD), "", "a word is no code");
assert.equal(codeOf({ name: "LVT-1" }), "LVT-1", "a name printed as a code is one");
// ambiguous: an offer, never a guess
const CPT10 = { id: "cpt10", code: "CPT-10", name: "Fictional broadloom", unit: "sf", unit_cost: 5, category: "material" };
m = libraryCodeMatch("CPT", "area", [...book, CPT10]);
assert.equal(m.pick, undefined); assert.equal(m.why, "several");
assert.deepEqual(m.offer.map((c) => c.x.id).sort(), ["cpt1", "cpt10"]);
assert.equal(libraryCodeMatch("CPT-1", "area", [...book, CPT10]).pick.x.id, "cpt1", "the code itself still names one");
// a unit mismatch: an offer
m = libraryCodeMatch("CPT", "linear", book);
assert.equal(m.pick, undefined); assert.equal(m.why, "unit"); assert.equal(m.offer[0].x.id, "cpt1");
assert.equal(libraryCodeMatch("CPT", "area", [{ ...CPT1, unit: "ea" }]).why, "unit", "an EA item does not price an area");
assert.equal(libraryCodeMatch("CPT", "area", [{ ...CPT1, unit: "" }]).why, "unit", "no unit is no guess");
assert.equal(libraryCodeMatch("CPT", "area", [{ ...CPT1, unit: "sy" }]).pick.x.id, "cpt1", "SY is an area");
// labor is never the price of a code
assert.equal(libraryCodeMatch("LVT-1", "area", [LVT1L]), null);
// an assembly of the code is a candidate too
const ASM = { id: "as1", name: "LVT-1", measure_kind: "area", components: [{ item: "x", role: "finish", basis: "area_sf" }] };
assert.equal(libraryCodeMatch("LVT-1", "area", [], [ASM]).pick.kind, "assembly");
assert.equal(libraryCodeMatch("LVT-1", "area", book, [ASM]).why, "several");

// ── material only: labor stays an offer ──
const cond = { id: "c1", finish_tag: "LVT", measure_kind: "area", params: {}, buildup: [] };
const pick = libraryCodeMatch("LVT", "area", book).pick;
const chosen = pickAssembly(pick, book, cond);
assert.deepEqual(chosen.components.map((c) => c.cost_item_ref), ["lvt1"], "the labor twin is not applied with it");
assert.equal(chosen.id, `${LIST_PREFIX}lvt1`);
assert.equal(pickPriceText(pick), "LVT-1 $4.25/SF");

// ── Undo: the price taken back, the condition kept ──
const before = priceFields(cond);
const priced = { ...cond, ...assemblyPatch(cond, chosen) };
assert.equal(waitsForPrice(priced), false);
const back = undoPrice(priced, before, priced.assembly_id);
assert.equal(back.id, "c1"); assert.equal(back.assembly_id, undefined); assert.deepEqual(back.buildup, []);
assert.equal(waitsForPrice(back), true);
const repriced = { ...priced, assembly_id: "list:other" };
assert.equal(undoPrice(repriced, before, priced.assembly_id), repriced, "priced with something else since: Undo leaves it");

// ── a price file dropped after the conditions exist ──
const conds = [
  { id: "a", finish_tag: "LVT", measure_kind: "area", buildup: [] },
  { id: "b", finish_tag: "CPT", flooring_type: "carpet", buildup: [{ item: "CPT", role: "finish" }] },   // a row with no price
  { id: "c", finish_tag: "CT", measure_kind: "area", buildup: [] },                                       // nothing in the Library
  { id: "d", finish_tag: "LVT-1", measure_kind: "area", assembly_id: "list:lvt1", buildup: [{ cost_item_ref: "lvt1" }] },   // priced
  { id: "e", finish_tag: "VB", flooring_type: "base", buildup: [] },
];
assert.equal(priceMeasure(conds[4]), "linear"); assert.equal(priceMeasure(conds[1]), "area");
assert.deepEqual(libraryPriceOffer(conds, [], []), [], "an empty Library offers nothing");
const offer = libraryPriceOffer(conds, book, []);
assert.deepEqual(offer.map((o) => [o.condition.id, o.pick.x.id]), [["a", "lvt1"], ["b", "cpt1"]], "the two it prices plainly, nothing else");
assert.deepEqual(libraryPriceOffer(conds, [...book, CPT10], []).map((o) => o.condition.id), ["a"], "CPT with two candidates stays an offer");

// ── Price with: filtered and ranked as typed ──
const opt = (x) => ({ value: `${LIST_PREFIX}${x.id}`, code: x.code, name: x.name, label: `${x.code ? `${x.code} · ` : ""}${x.name} · $${x.unit_cost} / ${x.unit}` });
const choices = [CPT10, ADH, WORD, CPT1, LVT1].map(opt);
const ids = (t) => filterPriceWith(t, choices).map((c) => c.value.slice(LIST_PREFIX.length));
assert.deepEqual(ids(""), ["cpt10", "adh", "w", "cpt1", "lvt1"], "nothing typed: every choice, in order");
assert.deepEqual(ids("CPT-1"), ["cpt1", "cpt10"], "the code whole first, then codes it starts");
assert.deepEqual(ids("cpt1"), ["cpt1", "cpt10"], "dashes do not count in a code");
assert.equal(ids("carpet")[0], "w", "a name it starts comes before a word inside another's name");
assert.deepEqual(ids("carpet").sort(), ["adh", "cpt1", "w"]);
assert.deepEqual(ids("carpet adhesive"), ["adh"], "every typed word must be in it");
assert.deepEqual(ids("plank"), ["lvt1"]);
assert.deepEqual(ids("zz-99"), [], "nothing named: an empty list (the picker says so)");
// the condition's family is offered first in the list (CPT-1 for CPT): an offer, not an attachment
const g = priceWithGroups([ADH, CPT1, WORD], "CPT");
assert.deepEqual(g.matches.map((x) => x.id), ["cpt1"]);
assert.deepEqual(priceWithGroups([ADH, CPT1, LVT1], "LVP").matches.map((x) => x.id), ["lvt1"]);
assert.deepEqual(priceWithGroups([LVT1], "LVP-2").matches, []);

// ── wiring ──
const picker = readFileSync(new URL("../frontend/src/components/ConditionAssemblyPicker.jsx", import.meta.url), "utf8");
assert.match(picker, /role="combobox"/); assert.match(picker, /role="listbox"/); assert.match(picker, /role="option"/);
assert.match(picker, /aria-activedescendant=/, "the highlighted row is announced");
assert.match(picker, /filterPriceWith\(query, choices\)/, "the list follows what is typed");
for (const k of ["ArrowDown", "ArrowUp", "Escape", "Enter"]) assert.ok(picker.includes(`"${k}"`), `${k} is handled`);
assert.match(picker, /\{c\.code && <b>\{c\.code\}<\/b>\}/, "each row shows its code");
assert.match(picker, /\{c\.price && <small>\{c\.price\}<\/small>\}/, "and its price");
const canvas = readFileSync(new URL("../frontend/src/pages/TakeoffCanvas.jsx", import.meta.url), "utf8");
const add = canvas.slice(canvas.indexOf("async function addScheduleRows("), canvas.indexOf("function scheduleAddReport("));
assert.match(add, /libraryCodeMatch\(tag, priceMeasure\(cond\), book, asm\)/, "Yes prices a room finish code from the Library");
assert.match(add, /table\.kind !== "room_finish"/);
assert.match(add, /fromLib\.push\(/);
assert.match(canvas, /offerLibraryPriceUndo\(acc\.fromLib\)/, "Yes says what it priced, with Undo");
assert.match(canvas, /libraryPriceOffer\(/, "a price file dropped later is offered");
const offerUi = readFileSync(new URL("../frontend/src/components/LibraryPriceOffer.jsx", import.meta.url), "utf8");
assert.match(offerUi, /tx\("Price \{\{n\}\} lines from your Library"/);
assert.match(canvas, /\{railOpen && !readOnly && <LibraryPriceOffer offer=\{libOffer\} onPrice=\{priceFromLibrary\} \/>\}/, "under the Conditions header");
// the docked Schedules panel takes the Conditions column's place: the same offer at its top (it was out of reach)
assert.match(canvas, /canvasOffer=\{!readOnly && schedulesDocked \? <LibraryPriceOffer offer=\{libOffer\} onPrice=\{priceFromLibrary\} where="schedules" \/> : null\}/);
const ps = readFileSync(new URL("../frontend/src/components/PlanSchedules.jsx", import.meta.url), "utf8");
assert.match(ps, /planCounts = null, canvasOffer = null \}\)/); assert.match(ps, /\n\s*\{canvasOffer\}\n/, "the Schedules panel shows it");
assert.match(canvas, /window\.addEventListener\("focus", read\)/, "the Library is read again when the window comes back");
assert.match(canvas, /\}, \[readOnly, priceDropOpen\]\);/, "and when the price-list drop over the canvas closes");
console.log("library code price: ok");

// HVAC conditions are offered their Library price by what they are (retest 2026-12-16: only flex was offered; round duct,
// grilles and dampers got none). The model's conditions carry the system and the printed size (backend hvac_model
// condition_name): a duct by its size reads round or rectangular, a damper is a kind, a grille is named by its system.
{
  const { lineKind: K, libraryLineMatch: M } = await import("../frontend/src/lib/libraryCodePrice.js");
  assert.deepEqual(K('Supply duct 8"Ø'), { kind: "round_duct", size: "8in", types: {} });
  assert.deepEqual(K("Outside air duct 30x10"), { kind: "rect_duct", size: "10x30", types: {} });
  assert.equal(K("Exhaust duct — Needs size").kind, "", "no size: not read as either");
  assert.deepEqual(K('Dampers, valves & risers 8"Ø'), { kind: "damper", size: "8in", types: {} });
  assert.equal(K("Supply diffusers & registers 24x24").kind, "diffuser");
  assert.equal(K("Return grilles 24x24").kind, "grille");
  const lib = [
    { id: "rd8", name: "Round spiral duct 8in", unit: "LF", unit_cost: 6.5 },
    { id: "vd8", name: "Volume damper 8in", unit: "EA", unit_cost: 42 },
    { id: "rg24", name: "Return grille 24x24", unit: "EA", unit_cost: 55 },
    { id: "sd24", name: "Supply diffuser 24x24", unit: "EA", unit_cost: 60 },
  ];
  assert.equal(M({ finish_tag: 'Supply duct 8"Ø', measure_kind: "linear" }, lib).pick.x.id, "rd8");
  assert.equal(M({ finish_tag: 'Dampers, valves & risers 8"Ø', measure_kind: "count" }, lib).pick.x.id, "vd8");
  assert.equal(M({ finish_tag: "Return grilles 24x24", measure_kind: "count" }, lib).pick.x.id, "rg24");
  assert.equal(M({ finish_tag: "Supply diffusers & registers 24x24", measure_kind: "count" }, lib).pick.x.id, "sd24");
  assert.deepEqual(M({ finish_tag: "Return grilles", measure_kind: "count" }, lib), { none: true, kind: "grille", size: "" }, "no size: says so");
  console.log("hvac conditions offered their library price ok");
}
