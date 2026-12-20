// "Merge into…": every takeoff of a condition moves to another in one step, nothing counts twice, undo restores it all.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { planConditionMerge, mergedTarget, mergeBlocker, mergeTargets, describeMerge } from "../frontend/src/lib/conditionMerge.js";
import { applyShapeCommand } from "../frontend/src/lib/shapeCommands.js";
import { planConditionDelete } from "../frontend/src/lib/conditionDelete.js";

const row = (key, item, role = "material", extra = {}) => ({ key, item, role, ...extra });
const conds = [
  { id: "c-base", finish_tag: "BC-1", trade: "millwork", measure_kind: "linear", buildup: [row("r1", "Base cabinet", "material"), row("r2", "Install labor", "labor")] },
  { id: "c-base2", finish_tag: "BC", trade: "millwork", measure_kind: "linear", buildup: [row("x1", "base cabinet", "material"), row("x2", "Pulls", "hardware")] },
  { id: "c-base3", finish_tag: "BC-2", trade: "millwork", measure_kind: "linear", buildup: [row("y1", "Pulls", "hardware"), row("y2", "Toe kick", "material", { origin: { reviewed: false, op: "add" } })] },
  { id: "c-top", finish_tag: "CT-1", trade: "millwork", measure_kind: "area", buildup: [] },
  { id: "c-floor", finish_tag: "LVT", flooring_type: "lvt", buildup: [] },
];
const sh = (id, cid, lf) => ({ id, condition_id: cid, measure_role: "linear", computed: { perimeter_lf: lf } });
const shapes = [sh("s1", "c-base", 10), sh("s2", "c-base2", 7.5), sh("s3", "c-base2", 2.25), sh("s4", "c-base3", 4), sh("s5", "c-top", 99)];
const lf = (ss, cid) => ss.filter((s) => s.condition_id === cid).reduce((a, s) => a + s.computed.perimeter_lf, 0);

// blockers: only like with like
assert.match(mergeBlocker(conds[1], conds[3]), /do not measure the same way/);
assert.match(mergeBlocker(conds[1], conds[4]), /millwork condition and LVT is a finish/);
assert.equal(mergeBlocker(conds[1], conds[0]), "");
assert.match(mergeBlocker(conds[0], conds[0]), /itself/);
assert.deepEqual(mergeTargets(conds, "c-base2").map((c) => c.id), ["c-base", "c-base3"]);

// plan: the takeoffs of both sources move; rows the target lacks come along once; a row it has is kept once
const plan = planConditionMerge({ conditions: conds, shapes }, ["c-base2", "c-base3"], "c-base");
assert.equal(plan.ok, true);
assert.deepEqual(plan.moveIds.sort(), ["s2", "s3", "s4"]);
assert.deepEqual(plan.carried.map((c) => c.row.item), ["Pulls"]);       // Pulls from BOTH sources, carried once
assert.deepEqual(plan.skipped.map((x) => x.item), ["base cabinet", "Pulls"]);   // "base cabinet" the target has (case-insensitive); the second Pulls is the one already carried
assert.ok(!plan.carried.some((c) => c.row.item === "Toe kick"));         // a pencilled add is not a row yet
const target = mergedTarget(plan, (() => { let n = 0; return () => `k${++n}`; })());
assert.deepEqual(target.buildup.map((r) => r.item), ["Base cabinet", "Install labor", "Pulls"]);
assert.equal(target.buildup[2].key, "k1");
assert.equal(plan.target.buildup.length, 2, "the plan never mutates the target");
assert.match(describeMerge(plan), /3 takeoffs move to BC-1; 1 build-up row it did not have comes along and prices all of its takeoffs; 2 rows it already has are kept once\. 2 conditions are removed\./);

// refusals, with a reason
assert.equal(planConditionMerge({ conditions: conds, shapes }, ["c-top"], "c-base").ok, false);
assert.equal(planConditionMerge({ conditions: conds, shapes }, [], "c-base").ok, false);
assert.equal(planConditionMerge({ conditions: conds, shapes }, ["c-base"], "gone").ok, false);
assert.equal(planConditionMerge({ conditions: conds, shapes }, ["c-base"], "c-base").ok, false);

// no double count: the merged condition's quantity is exactly the sum of what the three held, and the sources hold none
const before = lf(shapes, "c-base") + lf(shapes, "c-base2") + lf(shapes, "c-base3");
const moved = applyShapeCommand(shapes, { type: "reassign", ids: plan.moveIds, condition_id: "c-base", ts: "t" });
assert.equal(lf(moved.shapes, "c-base"), before);
assert.equal(lf(moved.shapes, "c-base"), 23.75);
assert.equal(lf(moved.shapes, "c-base2") + lf(moved.shapes, "c-base3"), 0);
assert.equal(lf(moved.shapes, "c-top"), 99, "a condition outside the merge is untouched");
const left = planConditionDelete({ conditions: conds, shapes: moved.shapes }, plan.del);
assert.equal(left.doomed.size, 0, "after the move the source delete takes no takeoff with it");

// one undo brings every takeoff back to its condition, verbatim; redo moves them again
const undone = applyShapeCommand(moved.shapes, moved.inverse);
assert.deepEqual(undone.shapes.map((s) => [s.id, s.condition_id]), shapes.map((s) => [s.id, s.condition_id]));
assert.equal(lf(undone.shapes, "c-base2"), 9.75);
const redone = applyShapeCommand(undone.shapes, { type: "reassign", ids: plan.moveIds, condition_id: "c-base", ts: "t" });
assert.equal(lf(redone.shapes, "c-base"), 23.75);

// the canvas wires it as ONE history entry, and the dialog is reachable from the condition panel
const canvas = readFileSync(new URL("../frontend/src/pages/TakeoffCanvas.jsx", import.meta.url), "utf8");
assert.match(canvas, /function mergeConditionsInto\(sourceIds, targetId, \{ record = true \} = \{\}\)/);
assert.match(canvas, /merge: \{ targetId, sourceIds: \[\.\.\.del\], carriedKeys, linked \}/);
assert.match(canvas, /if \(e\.merge\) undoConditionMerge\(e\); else restoreDeletedConditions\(e\);/);
assert.match(canvas, /if \(e\.merge\) mergeConditionsInto\(e\.merge\.sourceIds, e\.merge\.targetId, \{ record: false \}\);/);
assert.match(canvas, /buildup: \[\.\.\.\(c\.buildup \|\| \[\]\), \.\.\.carriedRows\]/, "the carried rows are written onto the survivor (e2e/condition-merge.mjs caught them missing)");
assert.match(canvas, /Merge into…/);
assert.match(canvas, /<MergeConditionDialog/);
console.log("condition merge: all checks passed");

// QA 2026-12-15: a Floors & Rooms result with no finish match lands as "UNASSIGNED FLOOR" (no measure_kind, no
// flooring_type); Merge into said "No other condition measures the same way" though LVT, CPT and CT are all Area (SF)
{
  const floors = [
    { id: "u", finish_tag: "UNASSIGNED FLOOR", buildup: [] },
    { id: "lvt", finish_tag: "LVT-1", flooring_type: "lvt", buildup: [] },
    { id: "cpt", finish_tag: "CPT-1", flooring_type: "carpet", buildup: [] },
    { id: "ct", finish_tag: "CT-1", flooring_type: "tile", measure_kind: "area", buildup: [] },
    { id: "cnt", finish_tag: "FD-1", flooring_type: "lvt", measure_kind: "count", buildup: [] },
    { id: "mw", finish_tag: "CT-2", trade: "millwork", measure_kind: "area", buildup: [] },
  ];
  assert.deepEqual(mergeTargets(floors, "u").map((c) => c.id), ["cpt", "ct", "lvt"], "every Area (SF) flooring condition is offered");
  assert.equal(mergeBlocker(floors[0], floors[1]), "");
  assert.match(mergeBlocker(floors[0], floors[4]), /do not measure the same way/, "a count is still not an area");
  assert.match(mergeBlocker(floors[0], floors[5]), /millwork/, "another trade is still not offered");
  assert.ok(planConditionMerge({ conditions: floors, shapes: [] }, ["u"], "lvt").ok);
  console.log("merge: UNASSIGNED FLOOR into LVT, CPT, CT ok");
}
