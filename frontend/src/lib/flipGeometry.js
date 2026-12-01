// Pure flip/mirror geometry — no DOM, no React, node-testable (the
// lib/geometry.js convention: the canvas component's toolbox, one home for the
// math + a test file, scripts/test_flipgeometry.mjs).
//
// Mirrors point sets about their COMBINED axis-aligned bounding-box center:
//   axis "h" — flip horizontally = mirror across the VERTICAL centerline
//              (x → 2·cx − x, y unchanged);
//   axis "v" — flip vertically   = mirror across the HORIZONTAL centerline
//              (y → 2·cy − y, x unchanged).
// A mirror is an isometry per axis, so area and perimeter are unchanged — and
// because it never mixes x into y, flipping NORMALIZED verts (the persisted
// 0–1 shape frame) is exactly equivalent to flipping in panel pixels: the
// per-axis raster scale factors cancel. Feeding several shapes' point sets in
// one call mirrors them about the combined bbox, so the selection's relative
// layout mirrors too. Coordinate-space agnostic; callers pick the frame.

// Combined axis-aligned bbox of many point sets → [minX, minY, maxX, maxY],
// or null when there are no finite points at all.
export function bboxOf(pointSets) {
  let minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity, any = false;
  for (const pts of pointSets || []) {
    for (const p of pts || []) {
      const x = p?.[0], y = p?.[1];
      if (!Number.isFinite(x) || !Number.isFinite(y)) continue;
      any = true;
      if (x < minX) minX = x;
      if (x > maxX) maxX = x;
      if (y < minY) minY = y;
      if (y > maxY) maxY = y;
    }
  }
  return any ? [minX, minY, maxX, maxY] : null;
}

// Mirror every point set about the combined bbox center axis. Returns NEW
// arrays (inputs untouched — React state depends on that); point sets with no
// finite bbox come back as deep copies, unmoved. Applying the same flip twice
// is the identity (a mirror is an involution).
export function flipAboutBbox(pointSets, axis) {
  const sets = pointSets || [];
  const b = bboxOf(sets);
  if (!b) return sets.map((pts) => (pts || []).map((p) => [...p]));
  const cx = (b[0] + b[2]) / 2, cy = (b[1] + b[3]) / 2;
  return sets.map((pts) => (pts || []).map(([x, y]) => (axis === "h" ? [2 * cx - x, y] : [x, 2 * cy - y])));
}
