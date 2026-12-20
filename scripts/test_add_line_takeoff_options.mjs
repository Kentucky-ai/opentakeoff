// Add line's "or from the takeoff" picker: one option per condition, in its own measure (tester 2026-12-15: a 220 sf
// floor VF3-LVT came with a stray "VF3-LVT · 62 lf", its perimeter, beside it) — lib/estimateGrid.js takeoffQuantities.
// Run: node scripts/test_add_line_takeoff_options.mjs
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { takeoffQuantities, takeoffQtyInUnit } from "../frontend/src/lib/estimateGrid.js";

const scope = [
  { id: "SI-1", finish_tag: "VF3-LVT", measure: { area_sf: 220, perimeter_lf: 62 } },
  { id: "SI-2", finish_tag: "RB-1", measure: { perimeter_lf: 140 } },
  { id: "SI-3", finish_tag: "WC-2", measure: { wall_sf: 480, perimeter_lf: 60 } },
  { id: "SI-4", finish_tag: "DR-1", measure: { count: 12, perimeter_lf: 3 } },
  { id: "SI-5", finish_tag: "X-1", excluded: true, measure: { area_sf: 10 } },
  { id: "SI-6", finish_tag: "N-1", measure: { area_sf: 0, perimeter_lf: 0 } },
];
const kinds = new Map([["vf3-lvt", "area"], ["rb-1", "linear"], ["wc-2", "area"], ["dr-1", "count"]]);
const opts = takeoffQuantities(scope, (si) => kinds.get(si.finish_tag.toLowerCase()) || "");
assert.deepEqual(opts.map((o) => o.label), ["VF3-LVT · 220 sf", "RB-1 · 140 lf", "WC-2 · 480 sf wall", "DR-1 · 12 ea"]);
assert.equal(new Set(opts.map((o) => o.key.split(":")[0])).size, opts.length, "one option per condition");
assert.deepEqual(opts[0], { key: "SI-1:area_sf", label: "VF3-LVT · 220 sf", qty: 220, unit: "sf" });
assert.ok(!opts.some((o) => /62 lf/.test(o.label)), "the floor's perimeter is no option of its own");
// a linear condition is bought by its run, even when its scope item carries an area too
assert.deepEqual(takeoffQuantities([{ id: "SI-7", finish_tag: "T-1", measure: { area_sf: 5, perimeter_lf: 30 } }], () => "linear").map((o) => o.label), ["T-1 · 30 lf"]);
// with no kind known, the scope item's one measured quantity is read the way the takeoff engine does (area before its outline)
assert.deepEqual(takeoffQuantities([scope[0]]).map((o) => o.label), ["VF3-LVT · 220 sf"]);
assert.deepEqual(takeoffQuantities([]), []);
assert.equal(takeoffQtyInUnit(opts[0].qty, opts[0].unit, "sy"), 24.44, "the picked quantity still converts");

const editor = readFileSync(new URL("../frontend/src/components/EstimateAddLine.jsx", import.meta.url), "utf8");
assert.match(editor, /takeoffQuantities\(scopeItems, \(si\) => conditionKinds\?\.get\?\.\(/, "the editor reads each condition's measure kind");
const wb = readFileSync(new URL("../frontend/src/components/EstimateWorkbench.jsx", import.meta.url), "utf8");
assert.match(wb, /<AddLineEditor key=\{a\.n\} book=\{book\} scopeItems=\{model\.scope_items \|\| \[\]\} conditionKinds=\{conditionKinds\}/);
console.log("add line takeoff options: ok");
