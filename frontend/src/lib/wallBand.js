// A wall run drawn as what it is on the plan: both faces and the filled body between them, the centreline it is measured
// on down the middle (review 2026-12-03: "it just drew a line. it could show both faces of the wall and fill it in as
// well"; standing rule 11-26/11-28: clean vector shapes on the faces, never raw mask paint). Display only: the run's LF is
// still its centreline's.

// exterior blue, interior teal (matches cvSuite WALL_KIND_COLOR); an existing wall grey
export const WALL_BAND_COLOR = { exterior: "#1d4ed8", interior: "#0f766e", existing_poche: "#6b7280" };

const unit = (a, b) => {
  const dx = b[0] - a[0], dy = b[1] - a[1], l = Math.hypot(dx, dy);
  return l > 1e-9 ? [dx / l, dy / l] : null;
};

/** One face of a centreline polyline, offset by `d` (left of travel when d > 0), mitred at the bends (a miter past 4x
 * the half width is clipped to a bevel so a hairpin cannot spike). pts: [[x, y], ...] in any one unit. */
export function offsetPolyline(pts, d) {
  const p = (pts || []).filter((q, i, a) => i === 0 || Math.hypot(q[0] - a[i - 1][0], q[1] - a[i - 1][1]) > 1e-9);
  if (p.length < 2) return [];
  const out = [];
  for (let i = 0; i < p.length; i++) {
    const u0 = i > 0 ? unit(p[i - 1], p[i]) : null, u1 = i < p.length - 1 ? unit(p[i], p[i + 1]) : null;
    const n0 = u0 && [-u0[1], u0[0]], n1 = u1 && [-u1[1], u1[0]];
    if (!n0 || !n1) { const n = n0 || n1; out.push([p[i][0] + n[0] * d, p[i][1] + n[1] * d]); continue; }
    const m = [n0[0] + n1[0], n0[1] + n1[1]], ml = Math.hypot(m[0], m[1]);
    const cos = ml / 2;                          // cos of half the turn
    if (ml < 1e-6 || 1 / cos > 4) {              // a hairpin: bevel
      out.push([p[i][0] + n0[0] * d, p[i][1] + n0[1] * d], [p[i][0] + n1[0] * d, p[i][1] + n1[1] * d]);
      continue;
    }
    const k = d / cos;
    out.push([p[i][0] + (m[0] / ml) * k, p[i][1] + (m[1] / ml) * k]);
  }
  return out;
}

/** {left, right, body} of a wall band `width` wide about centreline `pts`: the two faces as open polylines and the body as
 * one closed ring (left face, then the right face back), all in the units of pts. null when it cannot be drawn. */
export function wallBand(pts, width) {
  const h = Number(width) / 2;
  if (!(h > 0) || !pts || pts.length < 2) return null;
  const left = offsetPolyline(pts, h), right = offsetPolyline(pts, -h);
  if (left.length < 2 || right.length < 2) return null;
  return { left, right, body: [...left, ...right.slice().reverse()] };
}

export const ringPathD = (ring) => (ring && ring.length ? "M" + ring.map((q) => `${q[0]},${q[1]}`).join("L") + "Z" : "");
export const linePathD = (line) => (line && line.length ? "M" + line.map((q) => `${q[0]},${q[1]}`).join("L") : "");
