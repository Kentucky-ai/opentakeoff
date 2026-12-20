// W18 Labor (tester round on 90d2dcfa9). Fictional figures.
// - a labor twin priced from hours after a worker's rate is given to it (its labor class) prices in "Price with": the
//   picker read "+ labor no price" and its build-up "no cost linked", labor $0, though the estimate prices it
// - a labor class says what uses it (crews, Library items) when it is edited or deleted
// - the overtime multiplier, part of the loaded rate, has a column (Library and Setup › Labor)
// - founder rule: nothing here applies a rate by itself (the pickers only read the item's derived rate)
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { assemblyRollup, itemUnitCost, listAssembly } from "../frontend/src/lib/assemblies.js";
import { laborClassUses, laborClassUseWords } from "../frontend/src/lib/setupModel.js";
import { inspectorDraft, laborFromHours, productRows } from "../frontend/src/lib/libraryItems.js";

const src = (p) => readFileSync(new URL(`../frontend/src/${p}`, import.meta.url), "utf8");

// the Library as the server summarises it (costbook.summary): the twin's derived rate is hour_rate, its unit_cost null
const book = {
  labor_classes: [{ id: "app", name: "Apprentice", base_wage: 30, burden_pct: 10, fringe: 0, overtime_multiplier: 1, loaded_rate: 33 },
    { id: "fore", name: "Foreman", base_wage: 60, burden_pct: 10, fringe: 0, overtime_multiplier: 1, loaded_rate: 66 }],
  crews: [{ id: "c1", name: "Floor crew", members: [{ labor_class_id: "fore", count: 1 }, { labor_class_id: "app", count: 2 }], equipment: [] }],
  items: [{ id: "cpt", name: "Carpet tile", code: "CPT-1", category: "material", unit: "sf", unit_cost: 3.1 },
    { id: "cptl", name: "Carpet tile labor", code: "CPT-1", category: "labor", unit: "sf", unit_cost: null, hours_per_unit: 0.04, labor_class_id: "fore", hour_rate: 2.64 },
    { id: "base", name: "Rubber base labor", category: "labor", unit: "lf", unit_cost: 1.25, labor_class_id: "fore" }],
};

// ── Price with: the twin's rate from hours is its price ────────────────────────────────────────────────────────────
assert.equal(itemUnitCost(book.items[1]), 2.64, "hours × the class's loaded rate");
assert.equal(itemUnitCost(book.items[0]), 3.1);
assert.equal(itemUnitCost({ unit_cost: null }), null);
assert.equal(itemUnitCost({ unit_cost: 0 }), 0, "a stated $0 is a price");
const roll = assemblyRollup(listAssembly(book.items[0], book.items, { measure_kind: "area" }, {}), book, {});
assert.equal(roll.missing, 0, "no line without a cost");
assert.equal(Math.round(roll.labor * 100) / 100, 2.64, "labor $2.64 / SF, not $0");
assert.equal(Math.round(roll.total * 100) / 100, 5.74);
const picker = src("components/ConditionAssemblyPicker.jsx");
assert.doesNotMatch(picker, /cost\(labor\.unit_cost\)|cost\(x\.unit_cost\)|x\.unit_cost == null \? tx\("no price"\)/, "the picker's prices read itemUnitCost");
const libPanel = src("components/ConditionLibraryPanel.jsx");
assert.doesNotMatch(libPanel, /x\.unit_cost == null \? tx\("no price"\) : unitMoney\(x\.unit_cost\)/, "the Library condition's labor list reads itemUnitCost");
// the item panel says it too ("$2.64 from hours", never "no labor")
const row = productRows(book.items).find((r) => r.key === "cpt");
assert.equal(inspectorDraft(row).labor, "");
assert.equal(laborFromHours(row), 2.64);

// ── what uses a labor class ────────────────────────────────────────────────────────────────────────────────────────
const uses = laborClassUses(book, "fore");
assert.deepEqual(uses.crews, ["Floor crew"]);
assert.deepEqual(uses.items, ["Carpet tile labor", "Rubber base labor"]);
assert.deepEqual(laborClassUses(book, "nobody"), { crews: [], items: [] });
const words = laborClassUseWords(uses);
assert.match(words, /Floor crew/); assert.match(words, /Carpet tile labor/);
assert.equal(laborClassUseWords({ crews: [], items: [] }), "");
const panel = src("components/CostbookPanel.jsx");
assert.match(panel, /laborClassUses\(/, "the Library's labor class drawer reads what uses it");
assert.match(panel, /laborClassUseWords\(/);
const sheet = src("pages/Setup/LaborSheet.jsx");
assert.match(sheet, /laborClassUses\(/, "Setup › Labor says what uses the rate being edited");

// ── overtime has a column ──────────────────────────────────────────────────────────────────────────────────────────
assert.match(panel, /case "labor_classes": return \[[^;]*overtime_multiplier/, "Library labor classes list overtime");
assert.match(sheet, /<th data-num="">\{tx\("Overtime ×"\)\}<\/th>/, "Setup › Labor has an overtime column");
assert.match(sheet, /overtime_multiplier: otOf\(r\) \}\);/, "and saves it");
assert.match(sheet, /otOf\(was\) === w\.overtime_multiplier/, "a changed overtime is saved, not skipped as unchanged");
console.log("labor W18 ok");
