// Symbol Sweep's "already counted" is per condition (frontend/src/lib/sweepReview.js countedPoints): a doors estimator
// counts the door, the frame and the hardware set at the same opening. Checked against every condition, a frame sweep
// after the doors were counted left out every frame ("10 already counted"), and Keep wrote only the rest.
import assert from "node:assert/strict";
import { commitCount, countedPoints, markCounted } from "../frontend/src/lib/sweepReview.js";

const dims = { w: 1000, h: 500 };
const mark = (id, cond, x, y) => ({ id, sheet_id: "A131.pdf", measure_role: "count", condition_id: cond, verts_norm: [[x / dims.w, y / dims.h]] });
const shapes = [mark("d1", "door", 100, 100), mark("d2", "door", 200, 100), mark("f1", "frame", 300, 100), mark("x", "door", 100, 100)];
shapes[3].sheet_id = "A701.pdf";   // another sheet's marker never counts here
const sweep = { matches: [{ at: [200, 100] }, { at: [300, 100] }, { at: [400, 100] }], withheld: [], seed: { center: [100, 100] }, seedCounted: true };

assert.deepEqual(countedPoints(shapes, "A131.pdf", dims, "frame"), [[300, 100]]);
assert.deepEqual(countedPoints(shapes, "A131.pdf", dims, ""), []);   // a condition Keep will make has nothing counted
// sweeping FRAMES over openings whose doors are counted: only the one frame already counted is left out
assert.equal(commitCount(markCounted(sweep, countedPoints(shapes, "A131.pdf", dims, "frame"), 8)), 3);
// sweeping DOORS again: the seed and the door at 200 are already counted
assert.equal(commitCount(markCounted(sweep, countedPoints(shapes, "A131.pdf", dims, "door"), 8)), 2);
console.log("sweep counted per condition ok");
