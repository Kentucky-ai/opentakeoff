// With several takeoffs selected, clicking a condition row armed the tool instead of moving them (tester W15): the row
// pick read only a single selection. A selection of any size moves to the picked condition, under the measure rule
// (lib/measurePolicy.js reassignBlock): one takeoff a linear condition cannot hold refuses the move whole, with the reason.
// Suggestions not yet reviewed stay where they were proposed (a rail click never books a proposal by accident).
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { rowPickAction, rowMoveSplit } from "../frontend/src/lib/firstMeasure.js";
import { reassignBlock } from "../frontend/src/lib/measurePolicy.js";

const MT = ["area", "linear", "count", "rect"];
assert.equal(rowPickAction({ tool: "select", selectedCount: 3, measureTools: MT }), "reassign", "three selected: they move");
assert.equal(rowPickAction({ tool: "select", selectedId: "s1", selectedCount: 1, measureTools: MT }), "reassign");
assert.equal(rowPickAction({ tool: "select", selectedCount: 0, measureTools: MT }), "arm");
assert.equal(rowPickAction({ tool: "area", selectedCount: 3, measureTools: MT }), "arm", "a drawing tool is not a selection");

const shapes = [
  { id: "a", condition_id: "c1", measure_role: "floor_area" },
  { id: "b", condition_id: "c1", measure_role: "floor_area" },
  { id: "c", condition_id: "c2", measure_role: "floor_area" },          // already there
  { id: "p", condition_id: "c1", measure_role: "floor_area", origin: { reviewed: false } },
  { id: "z", condition_id: "c1", measure_role: "floor_area" },          // not selected
];
const r = rowMoveSplit(shapes, ["a", "b", "c", "p"], "c2");
assert.deepEqual(r.move.map((s) => s.id), ["a", "b"]);
assert.deepEqual(r.proposals.map((s) => s.id), ["p"]);

// the guard: areas never move under a linear-only condition
const linear = { id: "c3", finish_tag: "RB-1", flooring_type: "base" };
assert.ok(reassignBlock(linear, r.move).startsWith("Not moved"), "two areas under a base condition: refused, with the reason");

const canvas = readFileSync(new URL("../frontend/src/pages/TakeoffCanvas.jsx", import.meta.url), "utf8");
assert.ok(canvas.includes("selectedCount: selectedIds.length"), "the row pick counts the whole selection");
assert.ok(canvas.includes("rowMoveSplit(shapes, selectedIds, condId)"), "a multi-selection moves through the one split");
console.log("row pick moves the selection: ok");
