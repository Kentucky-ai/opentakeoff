// Edge insert — press anywhere along a selected shape's edge to drop a new
// vertex there and drag it out, no modifier and no hunting for the midpoint.
//
// The canvas shows a "+" ghost riding the edge under the cursor; this module
// is the pure read behind it: which edge, where on it, and whether that spot
// is clear of the gestures that keep priority (the corner handles and the
// midpoint grip). Kept DOM-free and frame-agnostic — pass points and the
// pointer in the same space (the canvas uses panel px) — so it is
// unit-tested in scripts/test_edgeinsert.mjs.

// Clearances, in multiples of the canvas's hit threshold `thr`. The canvas
// grabs a corner within thr*1.6 and the midpoint grip within thr*1.4; the
// insert zone stays a margin past both so the ghost never shadows a grip.
export const CORNER_CLEAR = 1.8;
export const MID_CLEAR = 1.6;

/** The nearest insert point on an edge of `pts`, or null.
 *  pts    — the shape's vertices, [[x, y], …]
 *  p      — the pointer, same frame
 *  thr    — the hit distance (the canvas passes 8 screen px in stage units)
 *  closed — a ring (area / deduct) also has the last→first edge; a run
 *           (linear / surface) does not
 *  → { i, j, t, d, qx, qy }: the edge runs pts[i] → pts[j], the insert point
 *    is t (0..1) along it at (qx, qy), d px from the pointer. */
export function edgeInsertHit(pts, p, thr, closed) {
  if (!Array.isArray(pts) || pts.length < 2 || !Array.isArray(p) || !(thr > 0)) return null;
  const edges = closed ? pts.length : pts.length - 1;
  let best = null;
  for (let i = 0; i < edges; i++) {
    const j = (i + 1) % pts.length;
    const a = pts[i], b = pts[j];
    const dx = b[0] - a[0], dy = b[1] - a[1];
    const len2 = dx * dx + dy * dy;
    if (!len2) continue;
    const t = Math.max(0, Math.min(1, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / len2));
    const qx = a[0] + t * dx, qy = a[1] + t * dy;
    const d = Math.hypot(qx - p[0], qy - p[1]);
    if (d >= thr || (best && d >= best.d)) continue;
    if (Math.hypot(qx - a[0], qy - a[1]) < thr * CORNER_CLEAR || Math.hypot(qx - b[0], qy - b[1]) < thr * CORNER_CLEAR) continue;
    if (Math.hypot((a[0] + b[0]) / 2 - qx, (a[1] + b[1]) / 2 - qy) < thr * MID_CLEAR) continue;
    best = { i, j, t, d, qx, qy };
  }
  return best;
}

/** A copy of `verts` with `v` inserted after index i — between pts[i] and
 *  pts[i+1], or at the end for a ring's closing edge (i = last). */
export function insertVertexAt(verts, i, v) {
  return [...verts.slice(0, i + 1), v, ...verts.slice(i + 1)];
}
