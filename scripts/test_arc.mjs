// Three-point arc suite — pins the contract the estimator actually leans on:
// the arc passes through the point clicked ON the bow, it goes the way that
// point says (including the long way round, past 180°), a flat bow degrades to
// a straight segment instead of a giant circle, and a ring that mixes straight
// walls with an arc closes with the right AREA — which is the number that
// reaches the bid.
import { circleThrough, flattenArc, arcLength, arcPathD, flattenArcRing } from "../frontend/src/lib/arc.js";
import assert from "node:assert/strict";

const len = (pts) => pts.slice(1).reduce((L, p, i) => L + Math.hypot(p[0] - pts[i][0], p[1] - pts[i][1]), 0);
const ringArea = (pts) => {
  let a = 0;
  for (let i = 0; i < pts.length; i++) {
    const q = pts[(i + 1) % pts.length];
    a += pts[i][0] * q[1] - q[0] * pts[i][1];
  }
  return Math.abs(a) / 2;
};
const near = (got, want, tol, what) =>
  assert.ok(Math.abs(got - want) <= tol, `${what}: got ${got}, want ${want} ±${tol}`);

// §1 the circle is the circumcircle, and the arc lands on it
{
  const c = circleThrough([100, 0], [70.7106781, 70.7106781], [0, 100]);
  near(c.cx, 0, 1e-6, "center x");
  near(c.cy, 0, 1e-6, "center y");
  near(c.r, 100, 1e-6, "radius");
  const pts = flattenArc([100, 0], [70.7106781, 70.7106781], [0, 100]);
  assert.ok(pts.length >= 8, "a quarter circle is worth more than a couple of chords");
  for (const p of pts) near(Math.hypot(p[0], p[1]), 100, 1e-6, "every point sits on the circle");
  near(arcLength([100, 0], [70.7106781, 70.7106781], [0, 100]), Math.PI * 50, 1e-4, "quarter-arc length");
}

// §2 interior only — the caller owns its corners, so neither end comes back
{
  const a = [100, 0], m = [70.7106781, 70.7106781], b = [0, 100];
  const pts = flattenArc(a, m, b);
  const same = (p, q) => Math.hypot(p[0] - q[0], p[1] - q[1]) < 1e-9;
  assert.ok(!pts.some((p) => same(p, a)), "start is not re-emitted");
  assert.ok(!pts.some((p) => same(p, b)), "end is not re-emitted");
}

// §3 the bow point picks the direction — INCLUDING the long way round
{
  // 0° → 180° → 270°: three quarters, not one
  near(arcLength([100, 0], [-100, 0], [0, -100]), Math.PI * 150, 1e-4, "reflex arc, one way");
  // mirror it: same bow, other end — still three quarters, other direction
  near(arcLength([100, 0], [-100, 0], [0, 100]), Math.PI * 150, 1e-4, "reflex arc, other way");
  const d1 = arcPathD([100, 0], [-100, 0], [0, -100]);
  const d2 = arcPathD([100, 0], [-100, 0], [0, 100]);
  assert.match(d1, /A 100 100 0 1 1 /, "reflex sets the large-arc flag, positive sweep");
  assert.match(d2, /A 100 100 0 1 0 /, "the mirror is large-arc, negative sweep");
  // and the flattened points really do go round the far side
  assert.ok(flattenArc([100, 0], [-100, 0], [0, -100]).some((p) => p[1] > 90), "passes the bow point's side");
}

// §4 a flat bow is a straight line, not a circle the size of the county
{
  assert.equal(circleThrough([0, 0], [50, 0], [100, 0]), null, "collinear has no circle");
  assert.deepEqual(flattenArc([0, 0], [50, 0], [100, 0]), [], "…so it contributes no interior points");
  near(arcLength([0, 0], [50, 0], [100, 0]), 100, 1e-9, "length falls back to the chord");
  assert.equal(arcPathD([0, 0], [50, 0], [100, 0]), "M 0 0 L 100 0", "…and the path to a line");
  // a bow half a pixel off a 100 px chord is a real (very flat) arc, not a blow-up
  const c = circleThrough([0, 0], [50, 0.5], [100, 0]);
  assert.ok(c && Number.isFinite(c.r), "a near-flat bow still solves");
  near(arcLength([0, 0], [50, 0.5], [100, 0]), 100, 0.05, "…and measures barely over the chord");
}

// §5 THE NUMBER THAT REACHES THE BID — a square with one semicircular bay.
// 100×100 room, top wall bowed out through (50,150): the bow's circle is
// centred (50,100) r=50, so the ring is 10,000 + a half disc of 3,926.99.
{
  const ring = [[0, 0], [100, 0], [100, 100], [50, 150], [0, 100]];
  const flat = flattenArcRing(ring, [3], true);
  const want = 10000 + (Math.PI * 50 * 50) / 2;
  const got = ringArea(flat);
  assert.ok(got < want, "a chorded arc is inscribed — it can only under-measure");
  near(got, want, want * 0.005, "bowed-bay area");
  // the straight walls stay exactly where they were traced
  for (const corner of [[0, 0], [100, 0], [100, 100], [0, 100]])
    assert.ok(flat.some((p) => Math.hypot(p[0] - corner[0], p[1] - corner[1]) < 1e-9), `corner ${corner} survives`);
  // the bow point is ON the boundary, not a control point hovering off it
  assert.ok(flat.some((p) => Math.hypot(p[0] - 50, p[1] - 150) < 1e-6), "the clicked bow point is on the drawn boundary");
}

// §6 an arc closing the ring wraps the same as any other
{
  const ring = [[0, 100], [0, 0], [100, 0], [100, 100], [50, 150]];   // the marked point is LAST
  const flat = flattenArcRing(ring, [4], true);
  near(ringArea(flat), 10000 + (Math.PI * 50 * 50) / 2, 70, "wrapping arc gives the same area");
}

// §7 half-placed and ambiguous marks degrade to corners rather than guessing
{
  const open = [[0, 0], [100, 0], [150, 50]];
  // last point marked mid-gesture on an OPEN trace: no far end yet
  assert.deepEqual(flattenArcRing(open, [2], false), open, "a trailing bow is still just a point");
  assert.deepEqual(flattenArcRing(open, [0], false), open, "…so is a leading one");
  // two marks in a row have no clean triple between them
  assert.deepEqual(flattenArcRing([[0, 0], [50, 30], [60, 40], [100, 0]], [1, 2], false),
    [[0, 0], [50, 30], [60, 40], [100, 0]], "adjacent bows both demote");
  // but the same trace CLOSED gives the leading mark its neighbours
  assert.ok(flattenArcRing(open, [0], true).length > open.length, "closing the ring makes a leading bow real");
}

// §8 no marks is the identity, and the input is never mutated
{
  const sq = [[0, 0], [100, 0], [100, 100], [0, 100]];
  const snapshot = JSON.stringify(sq);
  assert.deepEqual(flattenArcRing(sq, []), sq);
  assert.deepEqual(flattenArcRing(sq, undefined), sq);
  assert.deepEqual(flattenArcRing(sq, new Set([2])).length > 4, true, "a Set works the same as an array");
  flattenArcRing(sq, [2], true);
  flattenArc(sq[0], sq[1], sq[2]);
  assert.equal(JSON.stringify(sq), snapshot, "input untouched");
}

// §9 the vertex budget holds — a sweeping arc can't mint a thousand-point shape
{
  const big = flattenArc([0, 0], [5000, 3000], [10000, 0]);
  assert.ok(big.length <= 96, `big arc capped, got ${big.length}`);
  const tiny = flattenArc([0, 0], [2, 1], [4, 0]);
  assert.ok(tiny.length >= 8, `small arc still smooth, got ${tiny.length}`);
  const ring = [[0, 0], [400, 0], [400, 400], [200, 900], [0, 400]];
  assert.ok(flattenArcRing(ring, [3], true).length <= 100, "a ring with an arc stays lean");
}

// §10 degenerate input doesn't throw
{
  assert.deepEqual(flattenArcRing([], [0]), []);
  assert.deepEqual(flattenArcRing([[1, 2]], [0]), [[1, 2]]);
  assert.equal(circleThrough([5, 5], [5, 5], [5, 5]), null, "coincident points have no circle");
  assert.deepEqual(flattenArc([5, 5], [5, 5], [9, 9]), [], "a bow on the start point is flat");
}

console.log("test_arc: ok");
