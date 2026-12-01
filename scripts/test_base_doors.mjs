// Base minus doors on the canvas (frontend/src/lib/baseDoors.js): the server's answer lands on the runs as derive_base's
// openings_lf does, a run with none says why and drops an earlier door deduction, a run deducted by hand is kept.
import assert from "node:assert/strict";
import { applyBaseDoors, baseDoorsSummary } from "../frontend/src/lib/baseDoors.js";
import { computeShapeMetrics } from "../frontend/src/lib/shapeMetrics.js";

const run = (id, derived) => ({ id, sheet_id: "A.pdf", condition_id: "rb", measure_role: "linear",
  verts_norm: [[0, 0], [0.5, 0], [0.5, 0.5], [0, 0.5], [0, 0]], ...(derived ? { origin: { derived } } : {}) });
const shapes = [run("a"), run("b", { openings_lf: 4, openings_by: "doors" }), run("c", { openings_lf: 6, openings_by: "hand" }), run("d")];
const results = [
  { shape_id: "a", deducted: true, openings_lf: 3, doors: [{ mark: "D101", width_ft: 3, source: "door schedule row D101" }], note: "" },
  { shape_id: "b", deducted: false, openings_lf: 0, doors: [], note: "no door is placed in 102 on this sheet: not deducted" },
  { shape_id: "c", deducted: false, openings_lf: 0, doors: [], note: "deducted by hand: kept as you set it" },
];
const { shapes: out, changed } = applyBaseDoors(shapes, results);
const by = Object.fromEntries(out.map((s) => [s.id, s]));
assert.deepEqual(by.a.origin.derived, { openings_lf: 3, openings_by: "doors", openings_detail: results[0].doors, openings_note: "" });
assert.equal(by.b.origin.derived.openings_lf, undefined, "an earlier door deduction is taken back when no door is found");
assert.match(by.b.origin.derived.openings_note, /not deducted/);
assert.equal(by.c, shapes[2], "a run deducted by hand is never touched");
assert.equal(by.d, shapes[3], "a run with no answer is left as it was");
assert.deepEqual([...changed].sort(), ["a", "b"]);
// the deduction comes off the measured length on every recompute (100 ft page: the 4 sides are 200 LF)
const dims = { w: 100, h: 100 };
const gross = computeShapeMetrics(run("x"), dims, 2, { id: "rb" }).perimeter_lf;
assert.equal(+(gross - computeShapeMetrics(by.a, dims, 2, { id: "rb" }).perimeter_lf).toFixed(6), 3);
assert.equal(baseDoorsSummary(results), "1 door deducted from 1 run (3 LF); 2 runs not deducted — see each run's note");
console.log("base doors: applied, taken back, hand runs kept, re-subtracted on recompute");
