// Snap to where two plan lines cross (frontend/src/lib/snapCrossing.js): the wall corner whose lines run through each
// other, with no line end at the corner. Fictional geometry.
import assert from "node:assert/strict";
import { buildSegIndex, nearestCrossing } from "../frontend/src/lib/snapCrossing.js";
import { buildSnapGrid, nearestSnap } from "../frontend/src/lib/geometry.js";

const CELL = 12;
// the double-line wall box of the geometry fixture (e2e/geometry-plan.py), 4.5 pt per foot: lines at d = 0 and 3
const segs = [];
const line = (a, b, c, d) => segs.push(a, b, c, d);
for (const d of [0, 3]) { line(200, 300 + d, 1200, 300 + d); line(200, 900 + d, 1200, 900 + d); line(200 + d, 300, 200 + d, 903); line(1200 + d, 300, 1200 + d, 903); }
const index = buildSegIndex(segs, CELL);
const ends = []; for (let i = 0; i < segs.length; i += 4) ends.push([segs[i], segs[i + 1]], [segs[i + 2], segs[i + 3]]);
const grid = buildSnapGrid(ends, CELL);

// a click on the inner top-left corner (203, 303): the horizontal line runs 200..1200, the vertical 300..903, so neither
// ends there. The line-end snap alone goes to a line end 3 pt (0.67 ft) away; the crossing is the true corner.
const end = nearestSnap(grid, 203, 303, 11);
assert.deepEqual([Math.hypot(end[0] - 203, end[1] - 303)], [3], "before: the nearest line end is 3 pt off the corner");
assert.deepEqual(nearestCrossing(index, segs, 203, 303, 11), [203, 303], "the crossing is the corner itself");
assert.deepEqual(nearestCrossing(index, segs, 205, 306, 11), [203, 303], "a click a little off still lands on it");
// the radius is respected, and a lone line has no crossing
assert.equal(nearestCrossing(index, segs, 600, 600, 11), null, "nothing near the middle of the room");
assert.equal(nearestCrossing(index, segs, 600, 300, 11), null, "two parallel faces of a wall never cross");
// where two lines both start (the outer corner) the crossing is that shared end
assert.deepEqual(nearestCrossing(index, segs, 201, 301, 11), [200, 300]);
// nearly parallel lines do not make a crossing; a T-junction (one line ending on another) does
const t = [0, 0, 100, 0, 50, 0, 50, 40], ti = buildSegIndex(t, CELL);
assert.deepEqual(nearestCrossing(ti, t, 52, 3, 11), [50, 0], "a T-junction");
const par = [0, 0, 100, 0, 0, 1, 100, 3], pi = buildSegIndex(par, CELL);
assert.equal(nearestCrossing(pi, par, 50, 1, 11), null, "lines under ~6 degrees apart are not a corner");
// a dense sheet stays quick: 20,000 lines of noise, 1,000 queries
const big = []; for (let i = 0; i < 20000; i++) { const x = (i * 37) % 2000, y = (i * 91) % 3000; big.push(x, y, x + 20, y + 15); }
const bi = buildSegIndex(big, CELL), t0 = Date.now();
for (let i = 0; i < 1000; i++) nearestCrossing(bi, big, (i * 13) % 2000, (i * 29) % 3000, 11);
assert(Date.now() - t0 < 2000, `1,000 queries on 20,000 lines took ${Date.now() - t0} ms`);
console.log("snapcrossing: all passed");
