// A fixed-quantity part (basis manual: "1 transition strip per condition") is priced as the estimate prices it: its
// stated quantity × its unit cost, once per condition, never per measured unit (W3: Test it folded the strip into a
// per-SF rate, the condition panel called it "1 line with no cost yet", the estimate priced it $25). Test it and the
// condition panel read one computation (lib/assemblies.js componentCost).
import assert from "node:assert/strict";
import { assemblyRollup } from "../frontend/src/lib/assemblies.js";
import { testAssembly } from "../frontend/src/lib/assemblyCalc.js";

const book = { items: [
  { id: "cpt", name: "Fictional carpet tile", unit: "sf", unit_cost: 5.48, category: "material" },
  { id: "strip", name: "Fictional transition strip", unit: "ea", unit_cost: 25, category: "material" },
], equipment: [], crews: [], productivity: [] };
const asm = { measure_kind: "area", components: [
  { item: "Carpet tile", unit: "sf", basis: "area_sf", cost_item_ref: "cpt", cost_category: "material" },
  { item: "Transition strip", unit: "ea", basis: "manual", manual_qty: 1, cost_item_ref: "strip", cost_category: "material" },
] };

// the condition panel: $5.48 / SF plus $25 per condition, and nothing reads as unpriced
const roll = assemblyRollup(asm, book);
assert.equal(roll.missing, 0, "a priced fixed part is not a line with no cost");
assert.ok(Math.abs(roll.total - 5.48) < 1e-9, `per SF is the per-unit lines only, got ${roll.total}`);
assert.equal(roll.fixed, 25, "the strip is $25 per condition");
const stripRow = roll.rows.find((r) => r.item === "Transition strip");
assert.equal(stripRow.fixed, true); assert.equal(stripRow.qty, 1); assert.equal(stripRow.cost, 25); assert.equal(stripRow.perUnit, null);

// Test it at 100 SF: the condition's total ($548 + $25) and the same split
const t = testAssembly(asm, { area_sf: 100, perimeter_lf: 40 }, book);
assert.ok(Math.abs(t.total - 573) < 1e-9);
assert.equal(t.fixed, 25);
assert.ok(Math.abs(t.perUnit - 5.48) < 1e-9, `per SF leaves the fixed part out, got ${t.perUnit}`);
// the same per-unit figure whatever the test area: it is a rate, not the total ÷ the area
assert.ok(Math.abs(testAssembly(asm, { area_sf: 1000, perimeter_lf: 40 }, book).perUnit - roll.total) < 1e-9);

// a fixed part with no quantity stated is not priced (the estimate flags it), in both
const blank = { ...asm, components: [asm.components[0], { ...asm.components[1], manual_qty: null }] };
assert.equal(assemblyRollup(blank, book).missing, 1);
assert.equal(assemblyRollup(blank, book).fixed, 0);
assert.equal(testAssembly(blank, { area_sf: 100 }, book).missing, 1);
// a stated 0 is no quantity either (engines/takeoff.py: a non-positive manual quantity flags)
assert.equal(testAssembly({ ...asm, components: [{ ...asm.components[1], manual_qty: 0 }] }, { area_sf: 100 }, book).missing, 1);

// waste and whole-piece rounding apply to the fixed quantity as the estimate applies them: 3 EA + 10 % orders 4
const wasted = { measure_kind: "area", components: [{ ...asm.components[1], manual_qty: 3, waste_pct: 0.1 }] };
assert.equal(assemblyRollup(wasted, book).fixed, 100);
assert.equal(testAssembly(wasted, { area_sf: 100 }, book).fixed, 100);
console.log("assembly fixed part: priced once per condition, the same in Test it and the condition panel");
