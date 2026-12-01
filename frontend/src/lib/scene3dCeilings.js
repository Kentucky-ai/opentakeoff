// SPDX-License-Identifier: AGPL-3.0-only
// CEILINGS IN 3D — the open-source app's rules (OpenTakeoff web/src/lib/scene3dCeilings.js + ceilingKind.js, the
// acoustical-ceilings suite's 3D view), carried into Premium's 3D view: a ceiling area stands at its ELEVATION, not on
// the floor; a soffit or bulkhead (a ceiling inside a higher one) cuts its outline out of the host plane and drops down
// to it; acoustical tile carries its grid.
//
// Height, first found wins (Premium's authored elevation first, then the open-source order):
//   0. the condition's authored params.elevation_ft (Premium's ceiling trade)
//   1. the shape's own `ceiling_ft`        2. the condition's `ceiling_ft`
//   3. a height written in the area's label/note, or the condition's tag/name ("9'-0\"", "8'-6\" AFF")
//   4. a 9'-0" ALLOWANCE — drawn, labelled and flagged in the notes, never silent
// Read-only: nothing here writes a quantity. Pure (no three).
import { tileGridOf } from "./scene3dTile.js";

export const CEILING_ALLOWANCE_FT = 9;
const ACT_RE = /\bACT\b|\bAPC\b|ACOUSTIC/i;
const FT_IN_RE = /(\d{1,2})\s*'\s*-?\s*(\d{1,2}(?:\.\d+)?)?(?:\s*(\d+)\/(\d+))?\s*"?/;
// the open-source ceilingKind.js: a ceiling by its finish type or its tag/name
const CEILING_RE = /\bACT\b|\bAPC\b|CEIL|\bCLG\b|\bSOFFIT\b|\bBULKHEAD\b|\bGWB\s*CLG|ACOUSTIC(AL)?\s*(CEILING|TILE|PANEL)/i;
const condText = (c) => `${c?.finish_tag || ""} ${c?.name || ""}`;

/** The open-source test: a ceiling by flooring type (ceiling / act) or by its tag or name. */
export const isCeilingByName = (c) => !!c && (c.flooring_type === "ceiling" || c.flooring_type === "act" || CEILING_RE.test(condText(c)));

/** "9'-0\"" / "8' 6\" AFF" → feet, or null */
export function parseFtIn(text) {
  const m = String(text || "").match(FT_IN_RE);
  if (!m) return null;
  const ft = Number(m[1]) + (m[2] ? Number(m[2]) / 12 : 0) + (m[3] ? Number(m[3]) / Number(m[4]) / 12 : 0);
  return ft > 0 && ft < 60 ? ft : null;
}

/** → { ft, from, allowance } (authored = Premium's params.elevation_ft, passed in) */
export function ceilingHeightOf(s, c, authored = null) {
  if (authored > 0) return { ft: authored, from: "authored elevation_ft", allowance: false };
  if (Number(s?.ceiling_ft) > 0) return { ft: Number(s.ceiling_ft), from: "this area", allowance: false };
  if (Number(c?.ceiling_ft) > 0) return { ft: Number(c.ceiling_ft), from: "the condition", allowance: false };
  const own = parseFtIn(`${s?.label || ""} ${s?.note || ""}`);
  if (own) return { ft: own, from: "the area's label", allowance: false };
  const tag = parseFtIn(condText(c));
  if (tag) return { ft: tag, from: "the condition's tag", allowance: false };
  return { ft: CEILING_ALLOWANCE_FT, from: `allowance (9'-0" — no height given)`, allowance: true };
}

/** the grid on a ceiling: the stated size, else ACT's common 2'×2' (labelled assumed); null for a plain ceiling */
export function ceilingGridOf(c) {
  const stated = tileGridOf({ ...c, flooring_type: "tile" });
  const grout = { color: "#f4f4f2", stated: false, text: "white tee" };
  if (stated) {
    // ceiling sizes are written in feet ("2x4") as often as inches ("24x48")
    const feet = stated.wFt * 12 <= 6 && stated.hFt * 12 <= 6;
    const w = feet ? stated.wFt * 12 : stated.wFt, h = feet ? stated.hFt * 12 : stated.hFt;
    return { ...stated, wFt: w, hFt: h, sizeText: `${w * 12}"×${h * 12}"`, jointFt: 1 / 12, jointIn: 1, grout, assumed: false };
  }
  if (!ACT_RE.test(condText(c)) && c?.flooring_type !== "act") return null;
  return { wFt: 2, hFt: 2, jointFt: 1 / 12, jointIn: 1, pattern: "stacked", grout, sizeText: `24"×24"`, assumed: true, jointStated: false };
}

/** Soffits: each ceiling item whose interior point lies inside a HIGHER ceiling gets the lowest such one as its host;
 * the host plane takes the soffit's outline as a hole and the soffit's edges drop to it. Mutates items (host, holes)
 * and returns the drop quads. `interiorPoint` / `pointInRing2` are scene3d.js's (passed to keep this module leaf). */
export function soffitDrops(items, { interiorPoint, pointInRing2 }) {
  for (const it of items) {
    const [px, py] = interiorPoint(it.ring);
    it.host = null;
    for (const o of items) {
      if (o === it || o.h.ft <= it.h.ft + 1e-6 || px < o.bbox[0] || px > o.bbox[2] || py < o.bbox[1] || py > o.bbox[3]) continue;
      if (pointInRing2(px, py, o.ring) && (!it.host || o.h.ft < it.host.h.ft)) it.host = o;
    }
    if (it.host) it.host.holes.push(it.ring);
  }
  const quads = [];
  for (const it of items) {
    if (!it.host) continue;
    const { s, c, ring, h, host } = it;
    for (let i = 0; i < ring.length; i++) {
      const a = ring[i], b = ring[(i + 1) % ring.length];
      quads.push({ pickId: `shape:${s.id}`, shapeId: s.id, condId: c.id, layer: "ceiling", color: c.color || "#c9ccd1",
        pts: [[a[0], h.ft, a[1]], [b[0], h.ft, b[1]], [b[0], host.h.ft, b[1]], [a[0], host.h.ft, a[1]]] });
    }
  }
  return quads;
}
