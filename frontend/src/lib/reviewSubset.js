// A reviewed subset (ported from the contributor's bulk-select review, PR #667): in review mode the estimator ticks a
// smaller group of suggestions, sees them together on the plan, and keeps just that group through the canvas's one
// Keep path (acceptBinderShapes: the agent-scale gate, the correction record, one Undo entry for the batch).
//
// The ticked set is transient view state: these helpers never alter a measurement and never invent a review state.
// Only a suggestion (origin.reviewed === false exactly, lib/suggestions.isSuggestion) with a real place on a sheet is
// ever offered to Keep; kept work, a legacy record with no review state, and a shape with no usable vertices stay out.
//
// Pure (no React) so scripts/test_review_subset.mjs pins it.
import { flattenCurve } from "./curve.js";
import { isSuggestion } from "./suggestions.js";

/** A shape the plan can show: a sheet and at least one finite [x, y] vertex. */
export function canLocateShape(shape) {
  return !!shape && typeof shape.sheet_id === "string" && !!shape.sheet_id
    && Array.isArray(shape.verts_norm) && shape.verts_norm.length > 0
    && shape.verts_norm.every((v) => Array.isArray(v) && v.length === 2 && v.every(Number.isFinite));
}

/**
 * What the ticked ids are, read against the live shapes (stale and duplicate ids drop out, in shape order).
 * { rows, locatable, keepIds, sheetIds }: keepIds = the suggestions among the locatable rows (what Keep changes);
 * sheetIds = the sheets the locatable rows are on, in first-seen order.
 */
export function reviewSubset(shapes, ids) {
  const want = new Set(ids || []);
  const rows = (shapes || []).filter((s) => s && want.has(s.id));
  const locatable = rows.filter(canLocateShape);
  return {
    rows, locatable,
    keepIds: locatable.filter(isSuggestion).map((s) => s.id),
    sheetIds: [...new Set(locatable.map((s) => s.sheet_id))],
  };
}

/** Toggle `ids` in the ticked list (a row, or a condition's whole group): all ticked → all off, else all on. */
export function toggleSubset(current, ids) {
  const cur = Array.isArray(current) ? current : [];
  const have = new Set(cur);
  const list = (ids || []).filter(Boolean);
  if (list.length && list.every((id) => have.has(id))) {
    const drop = new Set(list);
    return cur.filter((id) => !drop.has(id));
  }
  const out = cur.slice();
  for (const id of list) if (!have.has(id)) { have.add(id); out.push(id); }
  return out;
}

/** The rings of a shape in its panel's image pixels; a curved run uses the renderer's flattening. */
export function subsetPaths(shape, panel) {
  const px = (verts) => verts.map(([x, y]) => [x * panel.img.w, y * panel.img.h]);
  const outer = px(shape.verts_norm);
  const holes = Array.isArray(shape.verts_norm_holes) ? shape.verts_norm_holes.filter(Array.isArray).map(px) : [];
  return [shape.measure_role === "linear" && shape.curved ? flattenCurve(outer) : outer, ...holes];
}

/**
 * The stage-space box around every locatable shape: panel pixels plus each panel's side-by-side xOffset.
 * null when nothing is locatable or a shape's sheet has no laid-out panel yet (the caller waits for it).
 * A loop, never Math.min(...big): a long traced run must not overflow the argument list.
 */
export function subsetBounds(shapes, panels) {
  let b = null;
  for (const s of (shapes || []).filter(canLocateShape)) {
    const p = (panels || []).find((pp) => pp.key === s.sheet_id);
    if (!p?.img?.w || !p.img.h) return null;
    for (const ring of subsetPaths(s, p)) {
      for (const [px, y] of ring) {
        const x = px + (p.xOffset || 0);
        if (!b) b = { x0: x, y0: y, x1: x, y1: y };
        else { if (x < b.x0) b.x0 = x; if (y < b.y0) b.y0 = y; if (x > b.x1) b.x1 = x; if (y > b.y1) b.y1 = y; }
      }
    }
  }
  return b;
}

/**
 * The view transform that shows `bounds` whole inside a vw × vh viewport, `margin` px clear on every side (a lone count
 * still gets `minSpan` px of context), never closer than `maxScale` nor further than the canvas's own floor (`minScale`, TakeoffCanvas MIN_SCALE). null for a missing box or an empty viewport.
 */
export function subsetFrame(bounds, vw, vh, { margin = 48, maxScale = 2.5, minScale = 0.03, minSpan = 120 } = {}) {
  if (!bounds || !(vw > 0) || !(vh > 0)) return null;
  const bw = Math.max(minSpan, bounds.x1 - bounds.x0), bh = Math.max(minSpan, bounds.y1 - bounds.y0);
  const aw = Math.max(1, vw - 2 * margin), ah = Math.max(1, vh - 2 * margin);
  const scale = Math.max(minScale, Math.min(maxScale, aw / bw, ah / bh));
  const cx = (bounds.x0 + bounds.x1) / 2, cy = (bounds.y0 + bounds.y1) / 2;
  return { x: vw / 2 - cx * scale, y: vh / 2 - cy * scale, scale };
}
