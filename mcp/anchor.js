// Where a verdict mark ANCHORS on a committed shape — its own module so the
// conformance stub can share it WITHOUT importing server.js (whose base URL is
// read at module load; a static import from the stub would freeze it before
// the stub's env is set). backend/main.py `_verdict_anchor` is the Python port
// — pinned by backend/tests/test_agent_verdicts.py against these semantics.
//
// A seal always renders at its own point (that is what keeps a later shape
// delete from orphaning the glyph), so the anchor is computed once, at mint:
//   floor_area / deduct  the ring's AREA centroid — an L-shaped room's average
//                        vertex sits outside the room; its area centroid does not
//   linear               the true ON-PATH midpoint, walked by arc length, so the
//                        mark lands on the run rather than on the chord between
//                        its ends (a curved corridor's bbox center is off in space)
//   count                the marker's own point
import { ringCentroid } from "../frontend/src/lib/roombinder.js";

export function verdictAnchor(shape) {
  const v = shape.verts_norm || [];
  if (!v.length) return null;
  const role = shape.measure_role || "floor_area";
  if (role === "count" || v.length === 1) return [v[0][0], v[0][1]];
  if (role === "linear") {
    let total = 0;
    for (let i = 1; i < v.length; i++) total += Math.hypot(v[i][0] - v[i - 1][0], v[i][1] - v[i - 1][1]);
    if (total <= 0) return [v[0][0], v[0][1]];
    let want = total / 2;
    for (let i = 1; i < v.length; i++) {
      const d = Math.hypot(v[i][0] - v[i - 1][0], v[i][1] - v[i - 1][1]);
      if (d >= want) {
        const t = d === 0 ? 0 : want / d;
        return [v[i - 1][0] + (v[i][0] - v[i - 1][0]) * t, v[i - 1][1] + (v[i][1] - v[i - 1][1]) * t];
      }
      want -= d;
    }
    return [v[v.length - 1][0], v[v.length - 1][1]];
  }
  return ringCentroid(v);
}
