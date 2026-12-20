// Dragging a count marker onto another marker of the same condition stacked two (tester W15): placing a count there is
// refused ("Already counted here for this condition"), moving one there was not. The move is refused the same way and the
// marker goes back; a marker of another condition, or an empty spot, takes it.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { stackedCountMove } from "../frontend/src/lib/manualAssistance.js";

const dims = { w: 1000, h: 800 };
const dimsOf = () => dims;
const shapes = [
  { id: "m1", sheet_id: "A1", condition_id: "c1", measure_role: "count", verts_norm: [[0.1, 0.1]] },
  { id: "m2", sheet_id: "A1", condition_id: "c1", measure_role: "count", verts_norm: [[0.5, 0.5]] },
  { id: "o1", sheet_id: "A1", condition_id: "c2", measure_role: "count", verts_norm: [[0.3, 0.3]] },
  { id: "x1", sheet_id: "B2", condition_id: "c1", measure_role: "count", verts_norm: [[0.7, 0.7]] },
];
const move = (id, to) => [{ id, verts_norm: [to] }];
assert.equal(stackedCountMove(shapes, move("m1", [0.5, 0.501]), dimsOf, 4)?.id, "m2", "onto its own condition's marker: refused");
assert.equal(stackedCountMove(shapes, move("m1", [0.3, 0.3]), dimsOf, 4), null, "onto another condition's marker: fine");
assert.equal(stackedCountMove(shapes, move("m1", [0.7, 0.7]), dimsOf, 4), null, "the same spot on another sheet: fine");
assert.equal(stackedCountMove(shapes, move("m1", [0.2, 0.2]), dimsOf, 4), null, "an empty spot: fine");
assert.equal(stackedCountMove(shapes, [{ id: "m1", verts_norm: [[0.5, 0.5]] }, { id: "m2", verts_norm: [[0.9, 0.9]] }], dimsOf, 4), null,
  "two markers moving together: the spot the other leaves is free");

const canvas = readFileSync(new URL("../frontend/src/pages/TakeoffCanvas.jsx", import.meta.url), "utf8");
assert.ok(canvas.includes("stackedCountMove(shapes, plan.targets"), "the drag's drop checks it");
console.log("count drag never stacks: ok");
