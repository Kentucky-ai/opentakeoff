// SPDX-License-Identifier: AGPL-3.0-only
// Snap to where two plan lines CROSS. The endpoint snap (geometry.js buildSnapGrid / nearestSnap) only knows line ends,
// so at a wall corner where two lines run through each other without either ending there, a click on the true corner
// moved to a line end up to a snap radius away. A crossing within the snap radius now wins over a line end.
//
// Pure (no DOM): segs is the flat [x0,y0,x1,y1,...] array the canvas already keeps per sheet (extractVectorGeometry), in
// the sheet's own px. The index is built once per sheet on first use and kept by the caller.

/** A spatial hash of the segments: each one is listed in every cell its line passes through. */
export function buildSegIndex(segs, cell) {
  const map = new Map();
  const n = segs.length >> 2;
  for (let i = 0; i < n; i++) {
    const x0 = segs[4 * i], y0 = segs[4 * i + 1], x1 = segs[4 * i + 2], y1 = segs[4 * i + 3];
    if (![x0, y0, x1, y1].every(Number.isFinite)) continue;
    const len = Math.hypot(x1 - x0, y1 - y0), steps = Math.max(1, Math.ceil(len / (cell / 2)));
    let last = "";
    for (let s = 0; s <= steps; s++) {
      const t = s / steps, k = `${Math.floor((x0 + (x1 - x0) * t) / cell)},${Math.floor((y0 + (y1 - y0) * t) / cell)}`;
      if (k === last) continue;
      last = k;
      let a = map.get(k); if (!a) { a = []; map.set(k, a); }
      if (a[a.length - 1] !== i) a.push(i);
    }
  }
  return { cell, map };
}

function distToSeg(px, py, ax, ay, bx, by) {
  const dx = bx - ax, dy = by - ay, l2 = dx * dx + dy * dy;
  const t = l2 ? Math.max(0, Math.min(1, ((px - ax) * dx + (py - ay) * dy) / l2)) : 0;
  return Math.hypot(px - (ax + t * dx), py - (ay + t * dy));
}

/** The crossing of two lines nearest (x, y) within maxDist, or null. Lines that run nearly parallel never cross here. */
export function nearestCrossing(index, segs, x, y, maxDist, { maxLines = 48 } = {}) {
  if (!index) return null;
  const { cell, map } = index;
  const r = Math.ceil(maxDist / cell), cx = Math.floor(x / cell), cy = Math.floor(y / cell);
  const seen = new Set(), near = [];
  for (let gx = cx - r; gx <= cx + r; gx++) for (let gy = cy - r; gy <= cy + r; gy++) {
    for (const i of map.get(`${gx},${gy}`) || []) {
      if (seen.has(i)) continue;
      seen.add(i);
      const d = distToSeg(x, y, segs[4 * i], segs[4 * i + 1], segs[4 * i + 2], segs[4 * i + 3]);
      if (d <= maxDist) near.push([d, i]);
    }
  }
  if (near.length < 2) return null;
  near.sort((a, b) => a[0] - b[0]);
  const use = near.slice(0, maxLines).map((q) => q[1]);
  let best = null, bestD = maxDist;
  for (let a = 0; a < use.length; a++) for (let b = a + 1; b < use.length; b++) {
    const i = use[a], j = use[b];
    const ax = segs[4 * i], ay = segs[4 * i + 1], bx = segs[4 * i + 2], by = segs[4 * i + 3];
    const cx2 = segs[4 * j], cy2 = segs[4 * j + 1], dx2 = segs[4 * j + 2], dy2 = segs[4 * j + 3];
    const rx = bx - ax, ry = by - ay, sx = dx2 - cx2, sy = dy2 - cy2;
    const den = rx * sy - ry * sx, lr = Math.hypot(rx, ry), ls = Math.hypot(sx, sy);
    if (!lr || !ls || Math.abs(den) / (lr * ls) < 0.1) continue;      // parallel, or crossing at under ~6 degrees
    const t = ((cx2 - ax) * sy - (cy2 - ay) * sx) / den, u = ((cx2 - ax) * ry - (cy2 - ay) * rx) / den;
    if (t < -1e-9 || t > 1 + 1e-9 || u < -1e-9 || u > 1 + 1e-9) continue;
    const px = ax + t * rx, py = ay + t * ry, d = Math.hypot(px - x, py - y);
    if (d < bestD) { bestD = d; best = [px, py]; }
  }
  return best;
}
