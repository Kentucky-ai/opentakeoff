import { isCeilingByName, ceilingHeightOf, ceilingGridOf, soffitDrops } from "./scene3dCeilings.js";
import { tx } from "../i18n/index.js";
// Based on Kevin Murphy's OpenTakeoff 3D takeoff view (knmurphy/opentakeoff feat/3d-takeoff-view,
// web/src/lib/scene3d.js). Copyright 2026 Kevin N. Murphy and the OpenTakeoff contributors,
// licensed under the Apache License, Version 2.0 (http://www.apache.org/licenses/LICENSE-2.0).
// Modified for OpenTakeoff Premium, 2026-09-27 (changes listed in docs/design/3D_VIEW.md, "What changed from upstream"):
//   * the handedness fix — sheet y maps to world +Z (was −Z, a north-south mirror of the sheet);
//   * the app's condition model drives the render mode (flooring_type: base → vertical ribbon at the
//     condition's height_ft, transition / other linear → flush strip), no new extrude_* fields;
//   * counts render only when their condition has a height, at a real 2" post (was a 2-ft column);
//   * a free deduct of the same condition inside a floor is that floor's HOLE (the roll plan's #354
//     rule), not a red "excluded" volume; coplanar floors of different conditions STACK as layers;
//   * id Maps and a bbox grid replace the per-transition shapes.find (Kevin's P2 scaling note);
//   * surface_area runs are left to the wall model (lib/scene3dWalls.js) when one is supplied;
//   * dropped: manufacturer textures, pastel / backdrop / grid toggles, section cut (review 04 §5).
//
// Kevin's original header follows.
// Pure 3D scene builder — no three import, node:test-able. Doctrine:
// docs/superpowers/specs/2026-08-26-3d-takeoff-view-design.md.
// World mapping (pinned): [x_ft, height_up, +y_ft]. Image y grows DOWN and so
// does three's +Z as seen from the default north-up camera (above, screen-up =
// −Z), so the plan renders as itself, not its mirror image: x → screen right,
// y → screen down. Rings are still normalized on import (ringCCW outer / ringCW
// holes) so every consumer sees one winding. The renderer draws DoubleSide as
// insurance.

export const NOMINAL_THICKNESS_FT = 1 / 24; // floor slab visual thickness — display constant, not user data
export const NOMINAL_HEIGHT_FT = 3;         // unset post/ribbon HEIGHT nominal (tall dimension; never borrow the thickness nominal)
export const NOMINAL_BASE_FT = 4 / 12;      // a base condition with no height_ft: 4" (the common cove base), flagged nominal
export const EXCLUDED_COLOR = "#b03a26";    // ui.js SVG.danger literal
export const MITER_LIMIT = 4;               // miter offset × ribbon half-width before bevel fallback
export const RIBBON_HALF_FT = 1 / 24;       // vertical ribbon half-width
export const FLUSH_HALF_FT = 1 / 12;        // flush strip half-width
export const POST_RADIUS_FT = 1 / 12;       // a count with a height (corner guard): a 2" post, not Kevin's 2-ft column
export const STACK_GAP_FT = 1 / 96;         // between stacked layers, so two coplanar floors never z-fight

// feet → 7'-4½" (nearest ⅛"), the chip and export label
const EIGHTHS = ["", "⅛", "¼", "⅜", "½", "⅝", "¾", "⅞"];
export function ftIn(ft) {
  if (!Number.isFinite(ft)) return "";
  const e = Math.round(Math.abs(ft) * 96), f = Math.floor(e / 96), r = e - f * 96;
  return `${ft < 0 ? "-" : ""}${f}'-${Math.floor(r / 8)}${EIGHTHS[r % 8]}"`;
}

export function toWorldFt(verts_norm, sheet) {
  // `|| 0` folds IEEE-754 −0 to +0 — ny === 0 otherwise yields −0, which
  // assert/strict deepEqual (SameValue) distinguishes from 0 and fails tests.
  return (verts_norm || []).map(([nx, ny]) => [nx * sheet.widthPx * sheet.upp || 0, ny * sheet.heightPx * sheet.upp || 0]);
}

export function planPlane(sheet) {
  if (!(sheet.upp > 0)) throw new Error("Set the sheet scale first — 3D is feet-true or nothing.");
  const wFt = sheet.widthPx * sheet.upp;
  const hFt = sheet.heightPx * sheet.upp;
  return { wFt, hFt, cx: wFt / 2, cw: hFt / 2 };
}

/** The part of the sheet the plan underlay shows: the extent of the shapes drawn on it plus a margin (the larger of
 * MARGIN_FT and MARGIN_FRAC of the extent), clamped to the page; the whole page when nothing is drawn. Other plans
 * printed on the same page no longer float beside the model (demo 2026-11-21, H1.1 orbit). Page fractions. */
export const UNDERLAY_MARGIN_FT = 12;
export const UNDERLAY_MARGIN_FRAC = 0.08;
export function underlayCrop(shapes, sheet, sheetId = null) {
  let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
  for (const s of shapes || []) {
    if (sheetId && s.sheet_id && s.sheet_id !== sheetId) continue;
    for (const v of s.verts_norm || []) {
      if (!Array.isArray(v) || !Number.isFinite(v[0]) || !Number.isFinite(v[1])) continue;
      x0 = Math.min(x0, v[0]); y0 = Math.min(y0, v[1]); x1 = Math.max(x1, v[0]); y1 = Math.max(y1, v[1]);
    }
  }
  if (!(x1 >= x0 && y1 >= y0)) return { x0: 0, y0: 0, x1: 1, y1: 1 };
  const wFt = sheet.widthPx * sheet.upp, hFt = sheet.heightPx * sheet.upp;
  const mx = Math.max(UNDERLAY_MARGIN_FT, UNDERLAY_MARGIN_FRAC * (x1 - x0) * wFt) / wFt;
  const my = Math.max(UNDERLAY_MARGIN_FT, UNDERLAY_MARGIN_FRAC * (y1 - y0) * hFt) / hFt;
  return { x0: Math.max(0, x0 - mx), y0: Math.max(0, y0 - my), x1: Math.min(1, x1 + mx), y1: Math.min(1, y1 + my) };
}

export function worldWindingCCW(ring) {
  let a = 0;
  for (let i = 0; i < ring.length; i++) {
    const [x1, y1] = ring[i], [x2, y2] = ring[(i + 1) % ring.length];
    a += x1 * y2 - x2 * y1;
  }
  return a > 0;
}

export const ringCCW = (ring) => (worldWindingCCW(ring) ? ring : [...ring].reverse());
export const ringCW = (ring) => (worldWindingCCW(ring) ? [...ring].reverse() : ring);

export function centroid2(ring) {
  let x = 0, y = 0;
  for (const p of ring) { x += p[0]; y += p[1]; }
  return [x / (ring.length || 1), y / (ring.length || 1)];
}
export function bbox2(ring) {
  let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
  for (const [x, y] of ring || []) { if (x < x0) x0 = x; if (x > x1) x1 = x; if (y < y0) y0 = y; if (y > y1) y1 = y; }
  return [x0, y0, x1, y1];
}
export function pointInRing2(x, y, ring) {
  let c = false;
  for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) {
    const [xi, yi] = ring[i], [xj, yj] = ring[j];
    if ((yi > y) !== (yj > y) && x < ((xj - xi) * (y - yi)) / (yj - yi) + xi) c = !c;
  }
  return c;
}
export function ringAreaAbs(ring) {
  let a = 0;
  for (let i = 0; i < ring.length; i++) { const [x1, y1] = ring[i], [x2, y2] = ring[(i + 1) % ring.length]; a += x1 * y2 - x2 * y1; }
  return Math.abs(a) / 2;
}
// a point strictly inside a ring (the centroid when it is inside, else the first interior sample)
export function interiorPoint(ring) {
  const c = centroid2(ring);
  if (pointInRing2(c[0], c[1], ring)) return c;
  const [x0, y0, x1, y1] = bbox2(ring);
  for (let k = 1; k < 8; k++) for (let j = 1; j < 8; j++) {
    const p = [x0 + ((x1 - x0) * k) / 8, y0 + ((y1 - y0) * j) / 8];
    if (pointInRing2(p[0], p[1], ring)) return p;
  }
  return c;
}

// ── a uniform bbox grid — the O(n log n) replacement for "every item against every item" ──────
// items: [{ bbox:[x0,y0,x1,y1], ... }]; query(x, y) → the items whose bbox holds the point;
// queryBox(bb) → the items whose bbox overlaps bb. Cell size from the items' own median extent.
export function bboxGrid(items) {
  const list = (items || []).filter((it) => it.bbox && Number.isFinite(it.bbox[0]));
  if (!list.length) return { query: () => [], queryBox: () => [] };
  let gx0 = Infinity, gy0 = Infinity, gx1 = -Infinity, gy1 = -Infinity;
  const ext = [];
  for (const it of list) {
    const [a, b, c, d] = it.bbox;
    gx0 = Math.min(gx0, a); gy0 = Math.min(gy0, b); gx1 = Math.max(gx1, c); gy1 = Math.max(gy1, d);
    ext.push(Math.max(c - a, d - b));
  }
  ext.sort((p, q) => p - q);
  const cell = Math.max(ext[Math.floor(ext.length / 2)] || 1, (Math.max(gx1 - gx0, gy1 - gy0) || 1) / 512, 1e-9);
  const cells = new Map();
  const key = (i, j) => i * 1048576 + j;
  const ci = (x) => Math.floor((x - gx0) / cell), cj = (y) => Math.floor((y - gy0) / cell);
  for (const it of list) {
    const [a, b, c, d] = it.bbox;
    for (let i = ci(a); i <= ci(c); i++) for (let j = cj(b); j <= cj(d); j++) {
      const k = key(i, j);
      if (!cells.has(k)) cells.set(k, []);
      cells.get(k).push(it);
    }
  }
  const query = (x, y) => (cells.get(key(ci(x), cj(y))) || []).filter((it) => x >= it.bbox[0] && x <= it.bbox[2] && y >= it.bbox[1] && y <= it.bbox[3]);
  const queryBox = (bb) => {
    const seen = new Set(), out = [];
    for (let i = ci(bb[0]); i <= ci(bb[2]); i++) for (let j = cj(bb[1]); j <= cj(bb[3]); j++) {
      for (const it of cells.get(key(i, j)) || []) {
        if (seen.has(it)) continue;
        seen.add(it);
        if (it.bbox[0] <= bb[2] && it.bbox[2] >= bb[0] && it.bbox[1] <= bb[3] && it.bbox[3] >= bb[1]) out.push(it);
      }
    }
    return out;
  };
  return { query, queryBox };
}

// ── condition → how it renders ────────────────────────────────────────────────────────
// No schema change: flooring_type / labor_class already say what a condition is.
const WALL_CLASSES = new Set(["wall", "thin_brick", "wall_tile"]);
export const isWallCondition = (c) => !!c && WALL_CLASSES.has(c.labor_class || "");
export const isBaseCondition = (c) => !!c && (c.flooring_type === "base" || /\bBASE\b/i.test(`${c.finish_tag || ""} ${c.name || ""}`) && c.flooring_type !== "transition");
// underlayment / sealer / prep layers sit UNDER the finish when two conditions share a footprint
const UNDER_RE = /UNDERLAY|GYP|PRIMER|SEALER|\bPREP\b|MEMBRANE|CUSHION|\bPAD\b|LEVEL|SKIM|MOISTURE|ACOUSTIC/i;
export const isUnderLayer = (c) => !!c && UNDER_RE.test(`${c.finish_tag || ""} ${c.name || ""}`);
// a condition's height lives on it (height_ft) or in its params (an add-condition with params.height_ft, the walls
// takeoff's framing conditions): either stands a wall up
export const heightOf = (s, c) => (s?.height_override === true ? Number(s.height_ft) || 0
  : Number(s?.height_ft) || Number(c?.height_ft) || Number(c?.params?.height_ft) || 0);
export const isCeilingCondition = c => ['ceiling', 'ceilings'].includes(String(c?.trade || '').trim().toLowerCase());
// a fur-down / soffit's underside elevation (condition params.bottom_ft, set from its note; a shape's own wins)
export const bottomOf = (s, c) => Number(s?.bottom_ft) || Number(c?.params?.bottom_ft) || Number(c?.bottom_ft) || 0;
export const NOMINAL_SOFFIT_FT = 2;         // a fur-down with no ceiling height: a 2-ft band, flagged nominal
export const ceilingElevation = c => typeof c?.params?.elevation_ft === 'number' && Number.isFinite(c.params.elevation_ft) && c.params.elevation_ft > 0 ? c.params.elevation_ft : null;

/**
 * Shapes on ONE sheet → slabs / ribbons / posts / notes, in world feet.
 *   shapes      the sheet's committed shapes (any condition, hidden ones filtered by the caller)
 *   conditions  the canvas conditions
 *   sheet       { widthPx, heightPx, upp } — the sheet's logical page size (sheetDims) and feet/px
 *   wallRunIds  Set of surface_area shape ids the wall model draws (skipped here)
 */
export function buildScene({ shapes, conditions, sheet, wallRunIds = new Set() }) {
  if (!(sheet.upp > 0)) throw new Error("Set the sheet scale first — 3D is feet-true or nothing.");
  const condById = new Map((conditions || []).map((c) => [c.id, c]));
  const condOrder = new Map((conditions || []).map((c, i) => [c.id, i]));
  const slabs = [], ribbons = [], posts = [], notes = [];
  const noted = new Set(); // one note per (kind, tag)
  const note = (kind, tag, text, extra = {}) => {
    const key = `${kind}:${tag}`;
    if (noted.has(key)) return;
    noted.add(key);
    notes.push({ kind, tag, text, ...extra });
  };

  // ── floors first: rings, free deducts claimed as holes, stacking ──
  const floors = [];
  let wallFacesOnFloors = 0;
  for (const s of shapes || []) {
    if ((s.measure_role || "floor_area") !== "floor_area") continue;
    const c = condById.get(s.condition_id);
    if (!c || (s.verts_norm || []).length < 3) continue;
    const ceiling = isCeilingCondition(c) || isCeilingByName(c);
    // a ceiling stands at its height (scene3dCeilings.js — the open-source order): the authored elevation_ft, the
    // area's or condition's Ceiling AFF, a height in the label or tag, else a flagged 9'-0" allowance; never the floor
    const h = ceiling ? ceilingHeightOf(s, c, ceilingElevation(c)) : null;
    if (!ceiling && isWallCondition(c)) { wallFacesOnFloors++; continue; }   // a wall face drawn flat on an elevation — not a floor in plan
    const ring = toWorldFt(s.verts_norm, sheet);
    floors.push({ s, c, ceiling, h, ring, bbox: bbox2(ring), holes: (s.verts_norm_holes || []).map((h) => toWorldFt(h, sheet)).filter((h) => h.length >= 3), claimed: [] });
  }
  const ceilingItems = floors.filter((f) => f.ceiling);
  const allowance = ceilingItems.filter((f) => f.h.allowance);
  if (allowance.length) note("ceiling-allowance", "", tx("{{count}} ceiling area{{v1}} no height — drawn at a 9'-0\" ALLOWANCE (set the ceiling's elevation or Ceiling AFF, or write the RCP tag, e.g. 9'-0\")", { count: allowance.length, v1: allowance.length === 1 ? " has" : "s have" }));
  // soffits / bulkheads: a ceiling inside a higher one cuts its outline out of the host and drops down to it
  const ceilingQuads = soffitDrops(ceilingItems, { interiorPoint, pointInRing2 });
  if (wallFacesOnFloors) note("wall-faces-flat", "", tx("{{count}} wall face{{v1}} drawn flat (an elevation region) — not placed in the plan's 3D; trace the wall as a Surface run to see it standing", { count: wallFacesOnFloors, v1: wallFacesOnFloors === 1 ? "" : "s" }));
  const surfaceGrid = bboxGrid(floors);
  const floorGrid = bboxGrid(floors.filter(f => !f.ceiling));
  for (const s of shapes || []) {
    if (s.measure_role !== "deduct" || s.cuts_shape_id || (s.verts_norm || []).length < 3) continue;
    const c = condById.get(s.condition_id);
    if (!c) continue;
    const ring = toWorldFt(s.verts_norm, sheet);
    const [px, py] = interiorPoint(ring);
    // a free deduct of the SAME condition inside a floor is that floor's hole (#354: the roll plan
    // bands around it and the commit takes its area off) — never a red volume the plan contradicts
    const host = surfaceGrid.query(px, py).find((f) => f.c.id === c.id && pointInRing2(px, py, f.ring));
    if (host) { host.claimed.push({ ring, id: s.id }); continue; }
    const vf = ringCCW(ring);
    const t = Number(c.thickness_in) > 0 ? c.thickness_in / 12 : NOMINAL_THICKNESS_FT;
    const z0 = isCeilingCondition(c) || isCeilingByName(c) ? ceilingHeightOf(s, c, ceilingElevation(c)).ft : 0;
    slabs.push({ verts_ft: vf, holes_ft: [], z0, z1: z0 + t, color: EXCLUDED_COLOR, tag: c.finish_tag, kind: "excluded", shapeId: s.id, condId: c.id });
    note("excluded", c.finish_tag, tx("excluded area — see plan"), { at: centroid2(vf) });
  }
  // stacking: a floor whose interior point lies inside an EARLIER floor of another condition sits on
  // top of it (C&W's "GYP+UNDERLAY" ring under the "UNIT-LVT" ring of the same room). Under-layers
  // (underlayment / sealer / pad by name) go first, then the conditions' own order.
  const layerRank = (f) => (isUnderLayer(f.c) ? 0 : 1) * 1e6 + (condOrder.get(f.c.id) ?? 0);
  const ordered = floors.filter(f => !f.ceiling).sort((a, b) => layerRank(a) - layerRank(b));
  const placedGrid = [];
  const nominalTags = new Set();
  let stacked = 0;
  for (const f of ordered) {
    const t = Number(f.c.thickness_in) > 0 ? f.c.thickness_in / 12 : NOMINAL_THICKNESS_FT;
    const [px, py] = interiorPoint(f.ring);
    let z0 = 0;
    for (const g of placedGrid) {
      if (g.c.id === f.c.id || px < g.bbox[0] || px > g.bbox[2] || py < g.bbox[1] || py > g.bbox[3]) continue;
      if (pointInRing2(px, py, g.ring) && !g.holes.some((h) => pointInRing2(px, py, h))) z0 = Math.max(z0, g.z1 + STACK_GAP_FT);
    }
    if (z0 > 0) stacked++;
    f.z0 = z0; f.z1 = z0 + t;
    placedGrid.push(f);
    if (!(Number(f.c.thickness_in) > 0)) nominalTags.add(f.c.finish_tag);
  }
  if (nominalTags.size) note("nominal-thickness", "", tx("{{count}} floor condition{{v1}} no thickness set — slabs drawn at a nominal ½\" ({{tags}})", { count: nominalTags.size, v1: nominalTags.size === 1 ? " has" : "s have", tags: `${[...nominalTags].slice(0, 4).join(", ")}${nominalTags.size > 4 ? ", …" : ""}` }));
  if (stacked) note("stacked", "", tx("{{count}} floor{{v1}} share a footprint with another condition — shown stacked as layers (under-layers first)", { count: stacked, v1: stacked === 1 ? "" : "s" }));
  for (const f of floors.filter(f => f.ceiling)) {
    const t = Number(f.c.thickness_in) > 0 ? f.c.thickness_in / 12 : NOMINAL_THICKNESS_FT;
    f.z0 = f.h.ft; f.z1 = f.z0 + t;
    if (!f.h.allowance) note('ceiling-elevation', f.c.finish_tag, tx("{{tag}}: ceiling underside at {{height}} AFF ({{from}})", { tag: f.c.finish_tag, height: ftIn(f.z0), from: f.h.from }) + (Number(f.c.thickness_in) > 0 ? '' : tx('; visual thickness nominal ½ inch, not an assembly requirement')));
  }
  for (const f of floors) {
    slabs.push({
      verts_ft: ringCCW(f.ring),
      holes_ft: [...f.holes, ...f.claimed.map((h) => h.ring)].map((h) => ringCW(h)),
      z0: f.z0, z1: f.z1, color: f.c.color, tag: f.c.finish_tag, kind: f.ceiling ? "ceiling" : "floor", shapeId: f.s.id, condId: f.c.id,
      claimedDeducts: f.claimed.map((h) => h.id),
      ...(f.ceiling ? { ceiling: { ft: f.h.ft, from: f.h.from, allowance: f.h.allowance, hostFt: f.host ? f.host.h.ft : null }, grid: ceilingGridOf(f.c) ? f.c.id : undefined } : {}),
    });
  }
  const slabByShape = new Map(slabs.filter((x) => x.kind === "floor").map((x) => [x.shapeId, x]));
  let wallLinesOnFlats = 0;
  const floorTopAt = (x, y) => {
    let top = null;
    for (const f of floorGrid.query(x, y)) if (pointInRing2(x, y, f.ring)) top = Math.max(top ?? 0, f.z1);
    return top;
  };

  for (const s of shapes || []) {
    const c = condById.get(s.condition_id);
    if (!c) continue; // orphan on dead condition — totals' convention
    // ×N never duplicates geometry — note per condition, hoisted ABOVE the role dispatch
    if ((c.multiplier || 1) > 1) note("xn", c.finish_tag, tx("{{tag}}: ×{{multiplier}} applies at condition level (one copy drawn)", { tag: c.finish_tag, multiplier: c.multiplier }));
    const role = s.measure_role || "floor_area";
    if (role === "surface_area") {
      if (wallRunIds.has(s.id)) continue;                      // the wall model stands it up with its openings
      const h = heightOf(s, c);
      if ((s.verts_norm || []).length < 2) continue;
      ribbons.push({ path_ft: nudgePath(toWorldFt(s.verts_norm, sheet), -RIBBON_HALF_FT / 2), z0: 0, z1: h > 0 ? h : NOMINAL_HEIGHT_FT, side: "center",
        color: c.color, tag: c.finish_tag, mode: "vertical", shapeId: s.id, condId: c.id, derived: false, translucent: !(h > 0) });
      if (!(h > 0)) note("unset-height", c.finish_tag, tx("{{tag}} has no height set — shown at nominal", { tag: c.finish_tag }));
      continue;
    }
    if (role === "linear") {
      if ((s.verts_norm || []).length < 2) continue;
      if (isWallCondition(c)) { wallLinesOnFlats++; continue; }   // a trim run measured on an elevation — it belongs to that wall, not the plan
      if (String(c.trade || "").toLowerCase() === "framing") {
        // a framed wall run on the plan (the wall takeoff's centreline) stands up at its condition's height (live
        // 2026-12-04: walls with a confirmed height stayed flat strips on the floor in 3D)
        const h = heightOf(s, c);
        const bottom = bottomOf(s, c);
        if (bottom > 0) {
          // a fur-down / soffit hangs from the ceiling: from its documented underside (FINISHES AT 6'-8" A.F.F.) up to
          // the ceiling / condition height, never from the floor (fur-down keynote with bottom elevation AFF)
          const top = h > bottom ? h : bottom + NOMINAL_SOFFIT_FT;
          ribbons.push({ path_ft: toWorldFt(s.verts_norm, sheet), z0: bottom, z1: top, side: "center",
            color: c.color, tag: c.finish_tag, mode: "vertical", kind: "soffit", shapeId: s.id, condId: c.id, derived: false, translucent: !(h > bottom) });
          if (!(h > bottom)) note("unset-height", c.finish_tag, tx("{{tag}}: underside at {{bottom}} AFF; no ceiling height set — band shown {{depth}} deep (nominal)", { tag: c.finish_tag, bottom: ftIn(bottom), depth: ftIn(NOMINAL_SOFFIT_FT) }));
          continue;
        }
        ribbons.push({ path_ft: toWorldFt(s.verts_norm, sheet), z0: 0, z1: h > 0 ? h : NOMINAL_HEIGHT_FT, side: "center",
          color: c.color, tag: c.finish_tag, mode: "vertical", kind: "wall", shapeId: s.id, condId: c.id, derived: false, translucent: !(h > 0) });
        if (!(h > 0)) note("unset-height", c.finish_tag, tx("{{tag}} has no height set — shown at nominal", { tag: c.finish_tag }));
        continue;
      }
      const derived = !!s.origin?.derived;
      const raw = toWorldFt(s.verts_norm, sheet);
      if (isBaseCondition(c)) {
        const h = heightOf(s, c);
        // Interior offset (Kevin's Web3D B9): a derived run is the floor's own boundary — offset it INTO
        // the room so it does not sit coincident with the slab edge. the derived base is an OPEN
        // run with its door gaps (derive_base fills, #332), so it is nudged toward its source room
        // rather than inset as a closed ring. Hand-traced runs center on the path, nudged so a base and
        // a wainscot sharing one wall line never share literal coordinates.
        const host = derived ? slabByShape.get(s.origin.derived.from_shape_id) : null;
        const path = host ? nudgePath(raw, sideToward(raw, host.verts_ft) * RIBBON_HALF_FT) : nudgePath(raw, RIBBON_HALF_FT / 2);
        const zf = host ? host.z1 : floorTopBeside(raw, floorTopAt) ?? 0;
        ribbons.push({ path_ft: path, z0: zf, z1: zf + (h > 0 ? h : NOMINAL_BASE_FT), side: host ? "interior" : "center",
          color: c.color, tag: c.finish_tag, mode: "vertical", kind: "base", shapeId: s.id, condId: c.id, derived, translucent: !(h > 0) });
        if (!(h > 0)) note("unset-height", c.finish_tag, tx("{{tag}} has no height set — base shown at a nominal 4\"", { tag: c.finish_tag }));
        continue;
      }
      // transitions and every other linear line: a flush strip on the higher adjoining floor
      const z0 = flushBase(s, raw, slabByShape, floorTopAt, c, note);
      const t = Number(c.thickness_in) > 0 ? c.thickness_in / 12 : NOMINAL_THICKNESS_FT;
      ribbons.push({ path_ft: raw, z0, z1: z0 + t, side: "center", color: c.color, tag: c.finish_tag, mode: "flush",
        kind: c.flooring_type === "transition" ? "transition" : "linear", shapeId: s.id, condId: c.id, derived, translucent: false });
      continue;
    }
    if (role === "count") {
      const h = heightOf(s, c);
      const pt = toWorldFt(s.verts_norm, sheet)[0];
      if (!pt) continue;
      // a device / fixture with a mount height (receptacle +18", switch +46") sits at that height (live 2026-12-04: the
      // Assistant's electrical heights never showed in 3D). The shape's own height wins over its condition's.
      const mount = Number(s.mount_height_ft) || Number(s.params?.mount_height_ft) || Number(c.params?.mount_height_ft) || Number(c.mount_height_ft) || 0;
      if (!(h > 0) && mount > 0) {
        const pencil = s.status === "pencil" || s.review_state === "pencil" || !!s.proposal;
        posts.push({ pt_ft: pt, z0: Math.max(0, mount - 0.25), z1: mount + 0.25, color: c.color, tag: c.finish_tag, shapeId: s.id, condId: c.id,
          kind: "device", translucent: pencil });
        continue;
      }
      if (!(h > 0)) continue;             // only a count WITH a height stands up (corner guards) — GRDs, drains, boxes stay flat
      posts.push({ pt_ft: pt, z0: 0, z1: h, color: c.color, tag: c.finish_tag, shapeId: s.id, condId: c.id, translucent: false });
    }
  }
  if (wallLinesOnFlats) note("wall-lines-flat", "", tx("{{count}} line{{v1}} of a wall condition measured on an elevation — not placed in the plan's 3D", { count: wallLinesOnFlats, v1: wallLinesOnFlats === 1 ? "" : "s" }));
  return { slabs, ribbons, posts, notes, ceilingQuads };
}

// +1 when the room (ring) lies on the path's LEFT normal (nudgePath's positive side), else −1 —
// voted over the segments so one segment along a notch never flips the whole run
export function sideToward(path, ring) {
  let vote = 0;
  for (let i = 0; i + 1 < path.length; i++) {
    const [ax, ay] = path[i], [bx, by] = path[i + 1];
    const L = Math.hypot(bx - ax, by - ay);
    if (!(L > 1e-6)) continue;
    const nx = -(by - ay) / L, ny = (bx - ax) / L, mx = (ax + bx) / 2, my = (ay + by) / 2, off = Math.min(0.5, L / 4);
    const l = pointInRing2(mx + nx * off, my + ny * off, ring), r = pointInRing2(mx - nx * off, my - ny * off, ring);
    if (l !== r) vote += (l ? 1 : -1) * L;
  }
  return vote < 0 ? -1 : 1;
}
// the highest floor top on either side of a line (samples a quarter foot off each segment)
function floorTopBeside(path, floorTopAt) {
  let top = null;
  for (let i = 0; i + 1 < path.length; i++) {
    const [ax, ay] = path[i], [bx, by] = path[i + 1];
    const L = Math.hypot(bx - ax, by - ay) || 1, nx = -(by - ay) / L, ny = (bx - ax) / L, off = 0.25;
    for (const t of [0.25, 0.5, 0.75]) {
      const mx = ax + (bx - ax) * t, my = ay + (by - ay) * t;
      for (const sg of [1, -1]) { const z = floorTopAt(mx + nx * off * sg, my + ny * off * sg); if (z != null) top = Math.max(top ?? 0, z); }
    }
  }
  return top;
}

// Higher of the adjoining slab tops for a flush strip: the derived transition's between_shape_ids
// (Map lookup, not a shapes.find per strip), else point samples along the line on both sides.
function flushBase(s, path, slabByShape, floorTopAt, c, note) {
  const ids = s.origin?.derived?.between_shape_ids;
  let top = 0;
  if (Array.isArray(ids)) for (const id of ids) { const sl = slabByShape.get(id); if (sl) top = Math.max(top, sl.z1); }
  if (!(top > 0)) top = floorTopBeside(path, floorTopAt) || 0;
  if (top > 0) return top;
  note("nominal-thickness", c.finish_tag, tx("{{tag}} has no floor under it — strip sits at nominal", { tag: c.finish_tag }));
  return NOMINAL_THICKNESS_FT;
}

// Quad strip along an open path. θ = interior angle at a joint between the
// (prev→vertex) and (vertex→next) rays; miter length = halfWidth / sin(θ/2).
// A near-reversal drives θ→0 and the miter→∞; past MITER_LIMIT × halfWidth the
// joint bevels (each segment keeps its own normal offsets). Near-duplicate
// points collapse and zero-length segments drop BEFORE any normal math.
export function buildRibbon(pathFt, halfWidth) {
  const pts = [];
  for (const p of pathFt) {
    const last = pts[pts.length - 1];
    if (!last || Math.hypot(p[0] - last[0], p[1] - last[1]) > 1e-6) pts.push(p);
  }
  const positions = [];
  if (pts.length < 2) return { positions };
  const segU = (i) => {
    const a = pts[i], b = pts[i + 1];
    const l = Math.hypot(b[0] - a[0], b[1] - a[1]) || 1;
    return [(b[0] - a[0]) / l, (b[1] - a[1]) / l];
  };
  const off = (p, n) => [p[0] + n[0] * halfWidth, p[1] + n[1] * halfWidth];
  const leftN = (u) => [u[1], -u[0]];
  // Miter point at vertex i for uIn/uOut, or null to bevel. Valid only when
  // BOTH sides stay within the clamp (one-sided spikes are still spikes).
  const miter = (i, uIn, uOut) => {
    const cosT = -(uIn[0] * uOut[0] + uIn[1] * uOut[1]); // cos θ between the two rays
    const sinHalf = Math.sqrt(Math.max(0, (1 - cosT) / 2));
    if (sinHalf < 1e-6) return null;
    const len = halfWidth / sinHalf;
    if (len > MITER_LIMIT * halfWidth) return null;
    const nIn = leftN(uIn), nOut = leftN(uOut);
    let bx = nIn[0] + nOut[0], by = nIn[1] + nOut[1];
    const bl = Math.hypot(bx, by) || 1; bx /= bl; by /= bl;
    return [pts[i][0] + bx * len, pts[i][1] + by * len];
  };
  // Per-segment end points (x,y pairs), mitered where the joint allows.
  const endPair = (i, u) => {
    const n = leftN(u);
    return [off(pts[i], n), off(pts[i], [-n[0], -n[1]])]; // [left, right]
  };
  for (let i = 0; i < pts.length - 1; i++) {
    const u = segU(i);
    let aL, aR, bL, bR;
    if (i > 0) {
      const m = miter(i, segU(i - 1), u);
      if (m) { aL = m; aR = [2 * pts[i][0] - m[0], 2 * pts[i][1] - m[1]]; } // mirror through the vertex
      else { [aL, aR] = endPair(i, u); }
    } else { [aL, aR] = endPair(0, u); }
    if (i < pts.length - 2) {
      const m = miter(i + 1, u, segU(i + 1));
      if (m) { bL = m; bR = [2 * pts[i + 1][0] - m[0], 2 * pts[i + 1][1] - m[1]]; }
      else { [bL, bR] = endPair(i + 1, u); }
    } else { [bL, bR] = endPair(i + 1, u); }
    positions.push(aL[0], aL[1], bL[0], bL[1], bR[0], bR[1],
                   aL[0], aL[1], bR[0], bR[1], aR[0], aR[1]); // 2 triangles (DoubleSide covers orientation)
  }
  return { positions };
}

// Interior inset for derived base rings: ringCCW-normalized rings are CCW in
// world, so the interior lies LEFT of each directed edge; inward normal =
// rotate the edge direction +90°: n = (−uy, ux). Each vertex moves along the
// bisector of its two adjacent inward edge normals, clamped to the plain edge
// normal when degenerate (reflex corners) — a bounded inset, never a spike.
// (Kevin's comment above describes the pre-fix −y frame; after the handedness fix a CCW ring in
// (x, +y-down) world has its interior on the same side the formula below computes — pinned by
// scripts/test_scene3d.mjs "derived base inset lands inside the room".)
export function insetRing(ring, dist) {
  const r = ringCCW(ring);
  const n = r.length;
  const inward = (i) => {
    const a = r[i], b = r[(i + 1) % n];
    const l = Math.hypot(b[0] - a[0], b[1] - a[1]) || 1;
    return [-(b[1] - a[1]) / l, (b[0] - a[0]) / l];
  };
  return r.map((p, i) => {
    const nPrev = inward((i - 1 + n) % n), nNext = inward(i);
    let bx = nPrev[0] + nNext[0], by = nPrev[1] + nNext[1];
    const bl = Math.hypot(bx, by);
    if (bl < 1e-9) { bx = nNext[0]; by = nNext[1]; } else { bx /= bl; by /= bl; }
    return [p[0] + bx * dist, p[1] + by * dist];
  });
}

// Deterministic lateral nudge so two ribbons sharing one wall line (e.g. a
// hand-traced base + a wainscot trace over the same snapped centerline) never
// occupy identical world coordinates (spec Web3D B9). Offsets every vertex
// along its edge's left normal by delta — sign is the caller's role choice.
export function nudgePath(path, delta) {
  return path.map((p, i) => {
    // The LAST vertex has no next segment — offset along the PRECEDING
    // segment's left normal (cycle-3 bug: with b === p the direction was the
    // zero vector and the endpoint never moved; a 2-point wall run is the
    // common case and must separate at BOTH ends).
    const last = i === path.length - 1;
    const a = last ? path[i - 1] : p;
    const b = last ? p : path[i + 1];
    const dx = b[0] - a[0], dy = b[1] - a[1];
    const l = Math.hypot(dx, dy) || 1;
    return [p[0] + (-dy / l) * delta, p[1] + (dx / l) * delta];
  });
}

// ── Picking — ranges on merged meshes (Kevin's spec addendum r4 rev 3, part A) ─
// addMesh merges each batch's per-item geometries into one mesh; buildShapeRanges records where
// each source item landed in the merged, NON-INDEXED vertex buffer so a raycast faceIndex resolves
// back to the item. This app widens the key from a shapeId to any pick id ("face:…", "edge:…",
// "lane:…") — the range walk is unchanged. Non-indexed only: faceIndex×3 → vertex ordinal →
// range membership holds ONLY when every triangle's 3 vertices are unique entries.
export function assertNonIndexed(geometry, where) {
  if (geometry.index) throw new Error(`${where || "scene3d"}: indexed geometry unsupported (buildShapeRanges/resolveShapeAt assume non-indexed)`);
}

export function buildShapeRanges(items) {
  const ranges = [];
  let start = 0;
  for (const { shapeId, geometry } of items) {
    assertNonIndexed(geometry, "buildShapeRanges");
    const count = geometry.attributes.position.count;
    ranges.push({ shapeId, start, count });
    start += count;
  }
  return ranges;
}

// faceIndex×3 is the ordinal of a face's FIRST vertex in the merged buffer; outside every range →
// null, a guaranteed miss rather than a wrong hit.
export function resolveShapeAt(ranges, faceIndex) {
  const ordinal = faceIndex * 3;
  for (const r of ranges) {
    if (ordinal >= r.start && ordinal < r.start + r.count) return r.shapeId;
  }
  return null;
}

// Planar UVs in feet (Kevin's uvPlanar, kept with the fix's sign): u = x, v = −w so v grows toward
// sheet NORTH and an image with the default flipY reads upright from the north-up camera. This app
// uses it for the tile grout grid on floors: period = tile + joint.
export function uvPlanar(ptsFt, periodFt, periodVFt) {
  const p = periodFt || 1, q = periodVFt || p;
  return ptsFt.map(([x, w]) => [x / p, -w / q || 0]);
}
