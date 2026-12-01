// Split and merge for suggested rooms (audit #26) — the geometry half, pure and node-tested
// (scripts/test_suggestion_edit.mjs). The canvas turns the result into ONE shape command, so a split or a merge is
// one undo step, and the pieces stay suggestions: nothing here keeps anything.
//
//   mergeRings([{ ring, holes }...])  → { ring, holes } | { error }   rooms that touch become one outline
//   splitRing({ ring, holes }, a, b)  → [{ ring, holes }, …] | { error }   a line across a room makes two
//
// Rings are verts_norm ([x, y] page fractions, not closed). Both operations are affine-invariant, so working in page
// fractions is exact for the shapes' own frame. JTS (jsts) does the noding — the same port lib/polyarr.ts trusts for
// room faces — so a cut through a notched room or a shared edge drawn with different vertex counts still resolves.
import GeometryFactory from "jsts/org/locationtech/jts/geom/GeometryFactory.js";
import Coordinate from "jsts/org/locationtech/jts/geom/Coordinate.js";
import Polygonizer from "jsts/org/locationtech/jts/operation/polygonize/Polygonizer.js";
import UnaryUnionOp from "jsts/org/locationtech/jts/operation/union/UnaryUnionOp.js";
import BufferOp from "jsts/org/locationtech/jts/operation/buffer/BufferOp.js";
import BufferParameters from "jsts/org/locationtech/jts/operation/buffer/BufferParameters.js";
import InteriorPointArea from "jsts/org/locationtech/jts/algorithm/InteriorPointArea.js";
import RelateOp from "jsts/org/locationtech/jts/operation/relate/RelateOp.js";
import { tx } from "../i18n/index.js";

const gf = new GeometryFactory();
// Two suggested rooms traced on the same edge rarely share it to the last digit; this closes slivers well under a
// pixel on a sheet (1e-5 of the page ≈ 0.05 px at 5000 px) without bridging a wall.
const WELD = 1e-5;

const closed = (ring) => {
  const c = ring.map(([x, y]) => new Coordinate(x, y));
  c.push(new Coordinate(ring[0][0], ring[0][1]));
  return c;
};
function toPolygon({ ring, holes = [] }) {
  if (!Array.isArray(ring) || ring.length < 3) return null;
  return gf.createPolygon(gf.createLinearRing(closed(ring)), (holes || []).filter((h) => h && h.length >= 3).map((h) => gf.createLinearRing(closed(h))));
}
const coords = (lr) => { const c = lr.getCoordinates(); return c.slice(0, c.length - 1).map((p) => [p.x, p.y]); };
// The weld leaves near-duplicate corner points and straight-run midpoints behind; a reviewer drags vertices, so drop
// them (a point within a few welds of its neighbour, or on the line between its neighbours).
function tidy(ring) {
  let r = ring.filter((p, i) => i === 0 || Math.hypot(p[0] - ring[i - 1][0], p[1] - ring[i - 1][1]) > 4 * WELD);
  if (r.length > 3 && Math.hypot(r[0][0] - r[r.length - 1][0], r[0][1] - r[r.length - 1][1]) <= 4 * WELD) r = r.slice(0, -1);
  const out = r.filter((p, i) => {
    const a = r[(i - 1 + r.length) % r.length], b = r[(i + 1) % r.length];
    const cross = (p[0] - a[0]) * (b[1] - a[1]) - (p[1] - a[1]) * (b[0] - a[0]);
    return Math.abs(cross) > 1e-9;
  });
  return out.length >= 3 ? out : ring;
}
function fromPolygon(p) {
  const holes = [];
  for (let i = 0; i < p.getNumInteriorRing(); i++) holes.push(tidy(coords(p.getInteriorRingN(i))));
  return { ring: tidy(coords(p.getExteriorRing())), holes };
}

/** One outline for rooms that touch or overlap; an error when they are apart (a wall between two rooms is not floor
 *  either room carries, so it is never bridged). */
export function mergeRings(shapes) {
  const polys = (shapes || []).map(toPolygon).filter(Boolean);
  if (polys.length < 2) return { error: tx("Select two or more suggested rooms that touch.") };
  // mitred joins keep square corners square through the weld and back
  const mitre = new BufferParameters(8, BufferParameters.CAP_FLAT, BufferParameters.JOIN_MITRE, 10);
  const grown = polys.map((p) => BufferOp.bufferOp(p, WELD, mitre));
  const u = BufferOp.bufferOp(UnaryUnionOp.union(gf.createGeometryCollection(grown)), -WELD, mitre);
  if (u.getGeometryType() !== "Polygon" || u.isEmpty()) return { error: tx("These rooms don't touch — keep them as separate shapes, or trace the space with Area.") };
  return fromPolygon(u);
}

/** Cut a room along the line through a and b (page fractions; the line runs on past both points so a click on the
 *  wall still crosses the edge). Two or more pieces, largest first, or an error when the line misses the room. */
export function splitRing(shape, a, b) {
  const poly = toPolygon(shape || {});
  if (!poly || !a || !b) return { error: tx("Select one suggested room, then click across it.") };
  const dx = b[0] - a[0], dy = b[1] - a[1], len = Math.hypot(dx, dy);
  if (len < 1e-6) return { error: tx("Click two different points across the room.") };
  const ext = 0.02 / len;   // 2 % of the page past each click
  const line = gf.createLineString([new Coordinate(a[0] - dx * ext, a[1] - dy * ext), new Coordinate(b[0] + dx * ext, b[1] + dy * ext)]);
  const noded = UnaryUnionOp.union(gf.createGeometryCollection([poly.getBoundary(), line]));
  const pz = new Polygonizer();
  pz.add(noded);
  const pieces = [];
  for (let it = pz.getPolygons().iterator(); it.hasNext();) {
    const p = it.next();
    const inside = gf.createPoint(new InteriorPointArea(p).getInteriorPoint());
    if (RelateOp.relate(poly, inside).isContains()) pieces.push(p);
  }
  if (pieces.length < 2) return { error: tx("That line doesn't cross the room from wall to wall — click on two opposite sides.") };
  return pieces.sort((p, q) => q.getArea() - p.getArea()).map(fromPolygon);
}
