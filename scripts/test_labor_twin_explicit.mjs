// A material's labor twin is its own, linked explicitly (same code, same name, "<name> labor", "<code>-L": the Library
// drop's pairing, backend library_drop.with_labor_twins), never "the only labor item in its unit" (time-to-value
// 2026-12-15, fictional: picking CPT-1 for CT in Price with brought LVT-1's install labor). Without a twin nothing is
// attached and the labor stays an offer (founder rule). backend condition_library.labor_twin says the same
// (backend/tests/test_labor_twin_explicit.py).
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { laborChoices, laborTwin, listAssembly } from "../frontend/src/lib/assemblies.js";
import { rowPrice } from "../frontend/src/suites/trades/tradeSuites.js";

const LVT1 = { id: "lvt1", code: "LVT-1", name: "Fictional luxury vinyl plank", unit: "sf", unit_cost: 4.25, category: "material" };
const CPT1 = { id: "cpt1", code: "CPT-1", name: "Fictional carpet tile", unit: "sf", unit_cost: 3.1, category: "material" };
const LVT1L = { id: "lvt1l", code: "LVT-1", name: "Fictional luxury vinyl plank install", unit: "sf", unit_cost: 1.1, category: "labor" };
const items = [LVT1, CPT1, LVT1L];
const roles = (a) => a.components.map((c) => `${c.role}:${c.cost_item_ref}`).join();

assert.equal(laborTwin(CPT1, items), null, "CPT-1 has no twin: the only SF labor item is LVT-1's");
assert.equal(roles(listAssembly(CPT1, items, { measure_kind: "area" })), "finish:cpt1", "picking CPT-1 brings no labor");
assert.deepEqual(laborChoices(CPT1, items).map((x) => x.id), ["lvt1l"], "it is only offered");
assert.equal(laborTwin(LVT1, items)?.id, "lvt1l", "LVT-1's own twin (same code)");
assert.equal(roles(listAssembly(LVT1, items, { measure_kind: "area" })), "finish:lvt1,labor:lvt1l", "picking LVT-1 brings its own twin");
// the twin by name, as the Library drop makes it (same name and code, cost type labor)
const named = { id: "n", name: "Fictional carpet tile", code: "CPT-1", unit: "sf", category: "labor", hours_per_unit: 0.02 };
assert.equal(laborTwin(CPT1, [...items, named])?.id, "n");
assert.equal(laborTwin(CPT1, [CPT1, { id: "nl", name: "Fictional carpet tile labor", unit: "sf", category: "labor" }])?.id, "nl", '"<name> labor"');
// a trade card's picked row: the same rule
assert.equal(rowPrice({ row: "x", unit: "sf" }, "cpt1", items).labor, null);
assert.equal(rowPrice({ row: "x", unit: "sf" }, "lvt1", items).labor.id, "lvt1l");
// the picker offers the one unit candidate in one click instead of attaching it
const picker = readFileSync(new URL("../frontend/src/components/ConditionAssemblyPicker.jsx", import.meta.url), "utf8");
assert.match(picker, /laborOptions\.length === 1 && !laborTwin\(listItem, items\)/);
console.log("labor twin explicit: ok");
