// Node tests for the edge-insert gesture (lib/edgeInsert.js): where a press
// along a selected shape's edge drops a new vertex, and where it must NOT
// (on a corner handle or the midpoint grip, which keep their own gestures).
// Also pins that the inserted vertex leaves area and length unchanged until
// it is dragged — an unmoved insert is a collinear point, not a new measure.
// Run: node scripts/test_edgeinsert.mjs   — exits non-zero on any failure.
import { edgeInsertHit, insertVertexAt } from "../frontend/src/lib/edgeInsert.js";
import { closedMetrics, openLen } from "../frontend/src/lib/geometry.js";

let failed = 0;
const ok = (cond, name, detail = "") => {
  if (cond) console.log(`  ✓ ${name}`);
  else { failed++; console.error(`  ✗ ${name} ${detail}`); }
};
const approx = (a, b, tol = 1e-9) => Math.abs(a - b) <= tol;

// a 400 × 200 room in panel px; thr 8 → corners clear at 14.4, mid at 12.8
const ROOM = [[0, 0], [400, 0], [400, 200], [0, 200]];
const THR = 8;

console.log("1. a press near an edge, clear of the grips, hits that edge");
{
  const h = edgeInsertHit(ROOM, [100, 3], THR, true);
  ok(h && h.i === 0 && h.j === 1, "top edge", JSON.stringify(h));
  ok(h && approx(h.qx, 100) && approx(h.qy, 0), "projected onto the edge", JSON.stringify(h));
  ok(h && approx(h.t, 0.25) && approx(h.d, 3), "t and distance");
  const r = edgeInsertHit(ROOM, [397, 150], THR, true);
  ok(r && r.i === 1 && approx(r.qx, 400) && approx(r.qy, 150), "right edge, pointer just inside");
}

console.log("2. the closing edge exists on a ring, not on a run");
{
  const ring = edgeInsertHit(ROOM, [2, 60], THR, true);
  ok(ring && ring.i === 3 && ring.j === 0, "ring: last → first edge", JSON.stringify(ring));
  const run = edgeInsertHit(ROOM, [2, 60], THR, false);
  ok(run === null, "run: no closing edge", JSON.stringify(run));
}

console.log("3. corners and the midpoint grip keep priority");
ok(edgeInsertHit(ROOM, [10, 2], THR, true) === null, "inside a corner's clearance");
ok(edgeInsertHit(ROOM, [200, 2], THR, true) === null, "on the midpoint grip");
ok(edgeInsertHit(ROOM, [212, 2], THR, true) === null, "just inside the midpoint clearance");
ok(edgeInsertHit(ROOM, [214, 2], THR, true) !== null, "just past the midpoint clearance");
ok(edgeInsertHit(ROOM, [16, 2], THR, true) !== null, "just past the corner clearance");

console.log("4. too far from every edge, or nothing to hit");
ok(edgeInsertHit(ROOM, [100, 9], THR, true) === null, "9 px off with thr 8");
ok(edgeInsertHit(ROOM, [200, 100], THR, true) === null, "middle of the room");
ok(edgeInsertHit([[0, 0]], [0, 0], THR, false) === null, "a single point");
ok(edgeInsertHit([[0, 0], [0, 0], [10, 10]], [0, 0], THR, false) === null, "zero-length edge skipped");
ok(edgeInsertHit(ROOM, [100, 3], 0, true) === null, "no threshold");

console.log("5. the nearest edge wins when two are in reach");
{
  // a thin 400 × 6 strip: the pointer sits 2 px from the top and 4 from the bottom
  const strip = [[0, 0], [400, 0], [400, 6], [0, 6]];
  const h = edgeInsertHit(strip, [100, 2], THR, true);
  ok(h && h.i === 0, "top edge is nearer", JSON.stringify(h));
  const b = edgeInsertHit(strip, [100, 5], THR, true);
  ok(b && b.i === 2, "bottom edge is nearer", JSON.stringify(b));
}

console.log("6. insertVertexAt — order, and quantities unchanged until dragged");
{
  const h = edgeInsertHit(ROOM, [100, 3], THR, true);
  const vn = insertVertexAt(ROOM, h.i, [h.qx, h.qy]);
  ok(vn.length === 5 && vn[1][0] === 100 && vn[1][1] === 0, "inserted between 0 and 1", JSON.stringify(vn));
  ok(ROOM.length === 4, "input untouched");
  const before = closedMetrics(ROOM), after = closedMetrics(vn);
  ok(approx(before.area, after.area) && approx(before.perim, after.perim), "ring area/perimeter unchanged", JSON.stringify({ before, after }));
  const closing = edgeInsertHit(ROOM, [2, 60], THR, true);
  const vc = insertVertexAt(ROOM, closing.i, [closing.qx, closing.qy]);
  ok(vc.length === 5 && vc[4][0] === 0 && approx(vc[4][1], 60), "closing-edge insert lands at the end of the ring");
  const run = [[0, 0], [300, 0], [300, 100]];
  const rh = edgeInsertHit(run, [100, -4], THR, false);
  const rv = insertVertexAt(run, rh.i, [rh.qx, rh.qy]);
  ok(approx(openLen(run), openLen(rv)), "run length unchanged");
}

if (failed) { console.error(`\n${failed} failed`); process.exit(1); }
console.log("\nall edge-insert checks passed");
