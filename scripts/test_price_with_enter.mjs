// "Price with" + Enter (QA 2026-12-15, fictional): TS-01 typed on CT, CPT-1 on CPT and DR-WD-3068 on DR-A read in the field
// and saved nothing, with no word. Enter now applies what was typed, as Apply does, and says when nothing is named.
// lib/assemblies.js typedPriceWith names the choice exactly; the picker wires Enter to it.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { listAssembly, listChoices, priceWithGroups, rankForCondition, scopeToTrade, typedPriceWith, LIST_PREFIX } from "../frontend/src/lib/assemblies.js";

const items = [
  { id: "ts01", code: "TS-01", name: "Fictional wall tile setter set", unit: "ea", unit_cost: 42, category: "material" },
  { id: "cpt10", code: "CPT-10", name: "Fictional carpet tile ten", unit: "sf", unit_cost: 5.5, category: "material" },
  { id: "cpt1", code: "CPT-1", name: "Fictional broadloom carpet", unit: "sf", unit_cost: 3.1, category: "material" },
  { id: "drwd", code: "DR-WD-3068", name: "Fictional wood door 3068", unit: "ea", unit_cost: 385, category: "material" },
  { id: "drwd2", code: "DR-WD-3070", name: "Fictional wood door 3070", unit: "ea", unit_cost: 395, category: "material" },
  { id: "lvt1", code: "LVT-1", name: "Fictional luxury vinyl tile", unit: "sf", unit_cost: 4.25, category: "material" },
];
const label = (x) => `${x.code} · ${x.name} · $${x.unit_cost} / ${x.unit}`;
const offered = (condition) => {
  const { matches, rest } = priceWithGroups(rankForCondition(scopeToTrade(listChoices(items), condition, () => ""), condition, () => ""), condition.finish_tag);
  return [...matches, ...rest].map((x) => ({ value: `${LIST_PREFIX}${x.id}`, code: x.code, name: x.name, label: label(x) }));
};
const CT = { id: "ct", finish_tag: "CT", measure_kind: "count" };
const CPT = { id: "cpt", finish_tag: "CPT", measure_kind: "area", flooring_type: "carpet" };
const DRA = { id: "dra", finish_tag: "DR-A", measure_kind: "count", trade: "doors" };
// each failing shape: the item typed is the one applied, and it prices the condition's own measure
for (const [cond, typed, id, basis] of [[CT, "TS-01", "ts01", "count"], [CPT, "CPT-1", "cpt1", "area_sf"], [DRA, "DR-WD-3068", "drwd", "count"],
  [CT, "ts-01", "ts01", "count"], [CPT, " cpt-1 ", "cpt1", "area_sf"], [DRA, "dr-wd-3068", "drwd", "count"]]) {
  const hit = typedPriceWith(typed, offered(cond));
  assert.equal(hit?.value, `${LIST_PREFIX}${id}`, `${cond.finish_tag}: "${typed}" names ${id}`);
  const chosen = listAssembly(items.find((x) => x.id === id), items, cond, {});
  assert.equal(chosen.measure_kind, cond.measure_kind, `${cond.finish_tag}: keeps its measure`);
  assert.equal(chosen.components[0].basis, basis, `${cond.finish_tag}: priced per ${basis}`);
}
// exact first: CPT-1 is not CPT-10 even when CPT-10 is listed first (the select's own type-ahead would take CPT-10)
const list = offered(CPT);
assert.ok(list.findIndex((c) => c.code === "CPT-10") < list.findIndex((c) => c.code === "CPT-1"), "fixture: CPT-10 listed first");
assert.equal(typedPriceWith("CPT-1", list).code, "CPT-1");
// the name typed, or code and name, names it too; the start of an option's text when no code or name is typed whole
assert.equal(typedPriceWith("fictional broadloom carpet", list).code, "CPT-1");
assert.equal(typedPriceWith("CPT-1 Fictional broadloom carpet", list).code, "CPT-1");
assert.equal(typedPriceWith("DR-WD-307", offered(DRA)).code, "DR-WD-3070");
// nothing named: null (the picker says so), and nothing typed is no choice
assert.equal(typedPriceWith("ZZ-99", list), null);
assert.equal(typedPriceWith("", list), null);
assert.equal(typedPriceWith("   ", list), null);

// the picker: Enter on the select applies the named choice (as Apply) and says why when it cannot
const picker = readFileSync(new URL("../frontend/src/components/ConditionAssemblyPicker.jsx", import.meta.url), "utf8");
assert.match(picker, /aria-label=\{tx\("Company assembly"\)\}[^>]*onKeyDown=\{onPriceWithKey\}/, "Enter is heard on the Price with select");
const key = picker.slice(picker.indexOf("function onPriceWithKey("), picker.indexOf("// the Library assembly this condition was priced with"));
assert.match(key, /typedPriceWith\(typed, choices\)/, "the typed text is resolved");
assert.match(key, /if \(target\) apply\(target\)/, "the named choice is applied");
assert.match(key, /if \(chosen\) \{ apply\(chosen\)/, "Enter with a choice and nothing typed applies it");
assert.match(key, /No Library item or assembly/, "a name not offered is said");
assert.ok((key.match(/setErr\(/g) || []).length >= 3, "every refusal says why");
console.log("price with enter: ok");
