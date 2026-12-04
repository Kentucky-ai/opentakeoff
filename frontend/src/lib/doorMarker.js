// One marker for every counted door (review 2026-12-03, "three different looks for one door"): the door's opening boxed in
// its colour. Shared by the Doors suite's overlay (components/CvSuite.jsx) and the canvas's door count shapes
// (pages/TakeoffCanvas.jsx), so a schedule-matched door, a drawn door with no tag and a door-model find all look alike.
// Pure: no React, no DOM.

/** A door's box (sheet fractions [x0,y0,x1,y1]) in image px, grown about its centre to at least `min` px a side so a
 *  door read from a hinge point or a tiny swing still reads as a box on the opening. */
export function doorMarkBox(bbox, w, h, min = 0) {
  const [x0, y0, x1, y1] = [bbox[0] * w, bbox[1] * h, bbox[2] * w, bbox[3] * h];
  const cx = (x0 + x1) / 2, cy = (y0 + y1) / 2;
  const hw = Math.max((x1 - x0) / 2, min / 2), hh = Math.max((y1 - y0) / 2, min / 2);
  return [cx - hw, cy - hh, cx + hw, cy + hh];
}

/** Is this condition a door count? Its name or tag says door (DR FRAME, DR LEAF, "Doors", "Door type A", ...). */
export function isDoorCondition(cond) {
  const t = `${cond?.name || ""} ${cond?.finish_tag || ""}`;
  return /\bdoors?\b|^\s*DR\b/i.test(t);
}

/** The door box a count placed on a door's TAG belongs to: the nearest door box (sheet fractions) whose edge is within
 *  `reach` of the point (default: twice the door's own size, at least 1.5% of the sheet). null when none is near, so a
 *  count with no door near stays where it was put. */
export function doorBoxNear(pt, boxes, reach = null) {
  if (!Array.isArray(pt) || !boxes?.length) return null;
  let best = null, bestD = Infinity;
  for (const b of boxes) {
    if (!Array.isArray(b) || b.length !== 4) continue;
    const dx = Math.max(b[0] - pt[0], 0, pt[0] - b[2]), dy = Math.max(b[1] - pt[1], 0, pt[1] - b[3]);
    const d = Math.hypot(dx, dy);
    const lim = reach ?? Math.max(0.015, 2 * Math.max(b[2] - b[0], b[3] - b[1]));
    if (d <= lim && d < bestD) { best = b; bestD = d; }
  }
  return best;
}

/** Door TAGS paired with door boxes (sheet fractions), one box per tag and one tag per box, nearest pairs first: a tag
 *  printed a door-width or two off its opening still lands on ITS door, not on a closer door another tag owns.
 *  `reach` caps the gap (edge distance, default 6% of the sheet). -> one box (or null) per point. */
export function matchTagsToDoors(points, boxes, reach = 0.06) {
  const pairs = [];
  (points || []).forEach((pt, i) => (boxes || []).forEach((b, j) => {
    if (!Array.isArray(pt) || !Array.isArray(b) || b.length !== 4) return;
    const d = Math.hypot(Math.max(b[0] - pt[0], 0, pt[0] - b[2]), Math.max(b[1] - pt[1], 0, pt[1] - b[3]));
    if (d <= reach) pairs.push([d, i, j]);
  }));
  pairs.sort((a, b) => a[0] - b[0]);
  const out = (points || []).map(() => null), used = new Set();
  for (const [, i, j] of pairs) if (out[i] == null && !used.has(j)) { out[i] = j; used.add(j); }
  return out.map((j) => (j == null ? null : boxes[j]));
}
