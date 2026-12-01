// A laid tile PIECE as an outline, and the cut of that outline to the surface it is drawn on — one
// implementation for every view that draws laid tile: the 3D view (lib/scene3dTile.js, whose
// contract these came from in #380) and the 2D developed elevation + printable installer sheet
// (lib/wallElevationSvg.js). The tile engine hands pieces over WHOLE and at their laid rotation (a
// herringbone plank stays at 45°, a tile across a fold is the whole tile); each view cuts them here,
// so a band's pieces end at the band's edge and at its openings the same way in 2D and 3D.
// Pure — no DOM, no three.js. Feet in any planar frame (plan x/y, or a face's s/v).
import GeometryFactory from "jsts/org/locationtech/jts/geom/GeometryFactory.js";
import Coordinate from "jsts/org/locationtech/jts/geom/Coordinate.js";
import OverlayOp from "jsts/org/locationtech/jts/operation/overlay/OverlayOp.js";
import IsValidOp from "jsts/org/locationtech/jts/operation/valid/IsValidOp.js";
import BufferOp from "jsts/org/locationtech/jts/operation/buffer/BufferOp.js";

// A piece → its outline polygon (feet, the surface's own frame).
export function piecePolygon(p) {
  if (!p) return null;
  if (Array.isArray(p.poly) && p.poly.length >= 3) return p.poly.map(([a, b]) => [Number(a), Number(b)]);
  if ([p.cx, p.cy, p.w, p.h].every((v) => Number.isFinite(Number(v)))) {
    const cx = Number(p.cx), cy = Number(p.cy), hw = Number(p.w) / 2, hh = Number(p.h) / 2, r = Number(p.rot) || 0;
    const c = Math.cos(r), s = Math.sin(r);
    return [[-hw, -hh], [hw, -hh], [hw, hh], [-hw, hh]].map(([x, y]) => [cx + x * c - y * s, cy + x * s + y * c]);
  }
  return null;
}

// ── clipping a piece to its surface ──────────────────────────────────────────────────────────
// jsts, the same JTS port the tile engine classifies with (tileGeometry/classify.js): its overlay
// ops are plain planar topology, so plan feet and a face's (s, v) feet are both fine. A region is
// prepared once per surface (shell minus each hole by DIFFERENCE, so a door opening that sits on
// the face's bottom edge or a deduct touching the room ring is still a valid region), and the
// common case — a piece wholly inside, nothing crossing it — never reaches jsts.
const GF = new GeometryFactory();
const area2 = (r) => { let a = 0; for (let i = 0, j = r.length - 1; i < r.length; j = i++) a += r[j][0] * r[i][1] - r[i][0] * r[j][1]; return a; };
const jPoly = (r) => {
  const pts = r.map(([x, y]) => new Coordinate(x, y));
  pts.push(new Coordinate(r[0][0], r[0][1]));
  return GF.createPolygon(GF.createLinearRing(pts), []);
};
const inRing = (x, y, r) => {
  let c = false;
  for (let i = 0, j = r.length - 1; i < r.length; j = i++) {
    const [xi, yi] = r[i], [xj, yj] = r[j];
    if ((yi > y) !== (yj > y) && x < ((xj - xi) * (y - yi)) / (yj - yi) + xi) c = !c;
  }
  return c;
};
const orient = (a, b, c) => (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0]);
// proper crossing OR a touch — a touch defers to jsts rather than risk a piece drawn past an edge
function segsMeet(a, b, c, d) {
  const d1 = orient(c, d, a), d2 = orient(c, d, b), d3 = orient(a, b, c), d4 = orient(a, b, d);
  if (((d1 > 0 && d2 < 0) || (d1 < 0 && d2 > 0)) && ((d3 > 0 && d4 < 0) || (d3 < 0 && d4 > 0))) return true;
  const on = (p, q, r) => Math.min(p[0], q[0]) - 1e-12 <= r[0] && r[0] <= Math.max(p[0], q[0]) + 1e-12 && Math.min(p[1], q[1]) - 1e-12 <= r[1] && r[1] <= Math.max(p[1], q[1]) + 1e-12;
  return (d1 === 0 && on(c, d, a)) || (d2 === 0 && on(c, d, b)) || (d3 === 0 && on(a, b, c)) || (d4 === 0 && on(a, b, d));
}
const bboxOf = (r) => { let a = Infinity, b = Infinity, c = -Infinity, d = -Infinity; for (const [x, y] of r) { if (x < a) a = x; if (y < b) b = y; if (x > c) c = x; if (y > d) d = y; } return [a, b, c, d]; };

/** A surface to clip pieces to: an outer ring and holes (feet, any winding, open or closed). */
export function clipRegion(ring, holes = []) {
  const open = (r) => (r.length > 1 && r[0][0] === r[r.length - 1][0] && r[0][1] === r[r.length - 1][1] ? r.slice(0, -1) : r).map(([x, y]) => [Number(x), Number(y)]);
  const R = open(ring || []);
  const H = (holes || []).map(open).filter((h) => h.length >= 3 && Math.abs(area2(h)) > 1e-9);
  if (R.length < 3 || !(Math.abs(area2(R)) > 1e-9)) return null;
  let geom = null;
  return {
    ring: R, holes: H, bbox: bboxOf(R),
    edges: [R, ...H].flatMap((r) => r.map((p, i) => [p, r[(i + 1) % r.length]])),
    geom() {
      if (geom) return geom;
      // (the modular jsts build has no Geometry#isValid / #buffer — the ops are called directly)
      let g = jPoly(R);
      try { if (!IsValidOp.isValid(g)) g = BufferOp.bufferOp(g, 0); } catch { /* keep the raw ring */ }
      for (const h of H) { try { g = OverlayOp.difference(g, jPoly(h)); } catch { /* a hole jsts cannot node is left undrawn-over, never a crash */ } }
      return (geom = g);
    },
  };
}

// polygons of a jsts geometry → [{ poly, holes }] (open rings, feet)
function partsOf(g, out = []) {
  if (!g || g.isEmpty()) return out;
  if (typeof g.getExteriorRing === "function") {
    const ring = (lr) => { const c = lr.getCoordinates().map((q) => [q.x, q.y]); c.pop(); return c; };
    const poly = ring(g.getExteriorRing());
    if (poly.length >= 3 && Math.abs(area2(poly)) > 2e-6) {
      const holes = [];
      for (let i = 0; i < g.getNumInteriorRing(); i++) { const h = ring(g.getInteriorRingN(i)); if (h.length >= 3) holes.push(h); }
      out.push(holes.length ? { poly, holes } : { poly });
    }
    return out;
  }
  for (let i = 0; i < g.getNumGeometries(); i++) { const c = g.getGeometryN(i); if (c !== g) partsOf(c, out); }
  return out;
}

/** One piece outline ∩ the region → the parts to draw ([] when it lies outside). */
export function clipPiece(poly, region) {
  if (!region) return [{ poly }];
  const [a, b, c, d] = bboxOf(poly), [A, B, C, D] = region.bbox;
  if (c <= A || a >= C || d <= B || b >= D) return [];
  const inside = poly.every(([x, y]) => inRing(x, y, region.ring) && !region.holes.some((h) => inRing(x, y, h)));
  if (inside) {
    let clean = true;
    const pe = poly.map((p, i) => [p, poly[(i + 1) % poly.length]]);
    for (const [p, q] of region.edges) {
      if (inRing(p[0], p[1], poly) || pe.some(([s, t]) => segsMeet(p, q, s, t))) { clean = false; break; }
    }
    if (clean) return [{ poly }];
  }
  try { return partsOf(OverlayOp.intersection(jPoly(poly), region.geom())); } catch { return []; }
}
