// Live test #50 follow-up: deleting a condition then pressing Undo must bring back its measurements (shapes), not only
// the condition. The delete records ONE "condition" history entry carrying the shape delete's inverse; undo applies it.
// Pure pieces (lib/conditionDelete.js plan, lib/shapeCommands.js apply) plus the canvas wiring. Fictional data.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { planConditionDelete } from "../frontend/src/lib/conditionDelete.js";
import { applyShapeCommand } from "../frontend/src/lib/shapeCommands.js";

const sq = (id, cid, x) => ({ id, gid: `g-${id}`, condition_id: cid, sheet_id: "A101.pdf#1", kind: "area",
  verts_norm: [[x, 0.1], [x + 0.1, 0.1], [x + 0.1, 0.2], [x, 0.2]], computed: { area_sf: 100 } });
const shapes = [sq("s1", "lvt", 0.1), sq("s2", "base", 0.3), sq("s3", "lvt", 0.5)];
const conditions = [{ id: "lvt", finish_tag: "LVT" }, { id: "base", finish_tag: "RB-1" }];
const plan = planConditionDelete({ conditions, shapes, markups: [], palette: ["lvt"], activeCond: "lvt" }, new Set(["lvt"]));
assert.deepEqual([...plan.doomed].sort(), ["s1", "s3"]);
const del = applyShapeCommand(shapes, { type: "delete", ids: [...plan.doomed] });
assert.deepEqual(del.shapes.map((s) => s.id), ["s2"]);
assert.ok(del.inverse, "the delete leaves an inverse for the history entry");
const back = applyShapeCommand(del.shapes, del.inverse);
assert.deepEqual(back.shapes, shapes, "undo puts every measurement back, verbatim and in order");
assert.deepEqual(plan.before.conditions, conditions);

const canvas = readFileSync(new URL("../frontend/src/pages/TakeoffCanvas.jsx", import.meta.url), "latin1");
assert.match(canvas, /recordCommand\(undoStackRef\.current, \{ family: "condition", ids: \[\.\.\.del\], before, shapesRevert: shapeRes\?\.inverse/);
assert.match(canvas, /if \(e\.shapesRevert\) \{\s*const res = applyShapeCommand\(shapes, e\.shapesRevert/);
assert.match(canvas, /if \(e\.family === "condition"\) \{[^}]*restoreDeletedConditions\(e\)/);
console.log("condition delete undo: ok");
