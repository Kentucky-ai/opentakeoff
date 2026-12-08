// Revision overlay helpers (revisions P1) — pure, no DOM, node-testable (scripts/test_revision_view.mjs).
// The compare itself runs on the server (backend/revision_compare.py); this file holds what the canvas overlay does
// with its answer: the two-point alignment the estimator picks, the CSS transform that lays the new sheet over the
// earlier one for the cross-fade, the pixel colouring of a scan compare, the earlier issues of a sheet, and the
// "Check after revision" review list. Design: docs/design/REVISION_OVERLAY.md.
//
// Frames: canvas px of each sheet (2 per PDF point, the canvas's RENDER_SCALE). An alignment maps an INCOMING point
// onto the BASE sheet:  p_base = scale · R(rotation°) · p_incoming + (dx, dy).
import { tx } from "../i18n/index.js";

// A changed region's kind, in words (backend revision_compare.py: added, removed, or modified when it has both).
// i18n: translate values
const REGION_KIND = { added: "added", removed: "removed", modified: "modified", unchanged: "unchanged" };
export const regionKindWord = (type) => (REGION_KIND[type] ? tx(REGION_KIND[type]) : type);

// The compare's notes backend/revision_api.py sends in English, listed here so they are translated.
// i18n: translate values
const COMPARE_NOTES = {
  pixelFailed: "text and ink changes could not be checked on this pair (pixel compare failed); only linework was compared",
  speckled: "the pages differ in many small places that are not linework (a re-plot or re-render): only linework changes are listed — check the sheet by eye",
  noText: "the sheets' text could not be compared here; only drawn changes are listed",
  retypeset: "the sheets' text differs almost everywhere (re-typeset, or the sheets are misaligned): text changes are not listed — check the sheet by eye",
  textCap: "a sheet has more text than one read returns; text past the cap is not compared",
  lineCap: "a sheet has more linework than one read returns; its linework past the cap is not compared",
  scan: "one sheet is a scan; vector compare there sees only its frame — raster is the fallback",
  misaligned: "most of the sheet differs: the sheets may be misaligned — align them by two points",
};
void COMPARE_NOTES;
const COUNTED_NOTES = [
  [/^(\d+) changes? in text or shading that has no linework change \(a retyped tag, note or number\): found by comparing the pages' pixels, check each on the sheet$/,
    (n) => tx("{{count}} change{{v1}} in text or shading that has no linework change (a retyped tag, note or number): found by comparing the pages' pixels, check each on the sheet", { count: n, v1: n === 1 ? "" : "s" })],
  [/^(\d+) pixel changes? on text that reads the same on both sheets \(re-split or re-rendered, not retyped\) left out$/,
    (n) => tx("{{count}} pixel change{{v1}} on text that reads the same on both sheets (re-split or re-rendered, not retyped) left out", { count: n, v1: n === 1 ? "" : "s" })],
  [/^(\d+) text changes? \(retyped, added or removed text\) read from the sheets' text: each is listed with its region$/,
    (n) => tx("{{count}} text change{{v1}} (retyped, added or removed text) read from the sheets' text: each is listed with its region", { count: n, v1: n === 1 ? "" : "s" })],
  [/^raster compare at (\d+) dpi: changed pixels, not lines — scans and re-plots show noise; check each region on the sheet$/,
    (n) => tx("raster compare at {{dpi}} dpi: changed pixels, not lines — scans and re-plots show noise; check each region on the sheet", { dpi: n })],
];
/** A note from the compare, in the app's language (one the app does not know stays as sent). */
export function compareNote(text) {
  for (const [re, say] of COUNTED_NOTES) { const m = re.exec(text); if (m) return say(Number(m[1])); }
  return tx(text);
}

const rad = (deg) => (deg * Math.PI) / 180;

/** incoming → base */
export function applyAlignment(al, x, y) {
  const s = al?.scale || 1, r = rad(al?.rotation || 0);
  const c = Math.cos(r) * s, n = Math.sin(r) * s;
  return [c * x - n * y + (al?.dx || 0), n * x + c * y + (al?.dy || 0)];
}

/** base → incoming */
export function invertAlignment(al, x, y) {
  const s = al?.scale || 1, r = rad(al?.rotation || 0);
  const px = x - (al?.dx || 0), py = y - (al?.dy || 0);
  const c = Math.cos(-r) / s, n = Math.sin(-r) / s;
  return [c * px - n * py, n * px + c * py];
}

/**
 * The alignment from two matching point pairs the estimator clicked: A and B on the earlier sheet (`base`) and the
 * same two places on the new one (`incoming`), canvas px. Solves translation, uniform scale and rotation, so a
 * re-plot at another size or a sheet nudged a degree lines up exactly. One pair only → a translation.
 */
export function twoPointAlignment(base, incoming) {
  if (!Array.isArray(base) || !Array.isArray(incoming) || base.length !== incoming.length || !base.length) {
    throw new Error("pick the same points on both sheets");
  }
  if (base.length === 1) {
    return { dx: base[0][0] - incoming[0][0], dy: base[0][1] - incoming[0][1], scale: 1, rotation: 0, method: "manual" };
  }
  const [b1, b2] = base, [i1, i2] = incoming;
  const vb = [b2[0] - b1[0], b2[1] - b1[1]], vi = [i2[0] - i1[0], i2[1] - i1[1]];
  const lb = Math.hypot(...vb), li = Math.hypot(...vi);
  if (lb < 1e-6 || li < 1e-6) throw new Error("pick two points apart from each other on each sheet");
  const scale = lb / li;
  let rotation = ((Math.atan2(vb[1], vb[0]) - Math.atan2(vi[1], vi[0])) * 180) / Math.PI;
  rotation = ((rotation + 540) % 360) - 180;
  const al = { dx: 0, dy: 0, scale, rotation };
  const [x, y] = applyAlignment(al, i1[0], i1[1]);
  return { dx: b1[0] - x, dy: b1[1] - y, scale, rotation, method: "manual_two_point" };
}

/**
 * CSS `matrix(...)` (transform-origin 0 0) that lays the incoming sheet's image over the base sheet's image. Both
 * images are drawn at `perPx` display px per canvas px (the base image's display width / its canvas width), the
 * incoming one at its own size × perPx.
 */
export function overlayMatrix(al, perPx) {
  const s = al?.scale || 1, r = rad(al?.rotation || 0);
  const a = s * Math.cos(r), b = s * Math.sin(r);
  const f = (v) => Number(v.toFixed(6));
  return `matrix(${f(a)}, ${f(b)}, ${f(-b)}, ${f(a)}, ${f((al?.dx || 0) * perPx)}, ${f((al?.dy || 0) * perPx)})`;
}

/** "#b3321c" / "rgb(179, 50, 28)" → [r, g, b] (theme tokens read with getComputedStyle) */
export function parseColor(css, fallback = [0, 0, 0]) {
  const t = String(css || "").trim();
  let m = t.match(/^#([0-9a-f]{6})$/i);
  if (m) return [0, 2, 4].map((i) => parseInt(m[1].slice(i, i + 2), 16));
  m = t.match(/^#([0-9a-f]{3})$/i);
  if (m) return [0, 1, 2].map((i) => parseInt(m[1][i] + m[1][i], 16));
  m = t.match(/^rgba?\(\s*(\d+)[ ,]+(\d+)[ ,]+(\d+)/i);
  if (m) return [+m[1], +m[2], +m[3]];
  return fallback;
}

/**
 * A scan compare, as pixels: `base` and `incoming` are RGBA buffers of one size, the incoming already drawn in the
 * base frame. Ink on both → grey (unchanged), base only → removed colour, incoming only → added colour, neither →
 * transparent. `dark` is the luminance below which a pixel is ink. Returns {pixels, removed, added, unchanged}.
 */
export function colourScanCompare(base, incoming, { removed, added, unchanged, dark = 160 } = {}) {
  const n = Math.min(base.length, incoming.length) >> 2;
  const out = new Uint8ClampedArray(n * 4);
  const lum = (d, i) => 0.299 * d[i] + 0.587 * d[i + 1] + 0.114 * d[i + 2];
  const counts = { removed: 0, added: 0, unchanged: 0 };
  for (let p = 0; p < n; p++) {
    const i = p * 4;
    const inB = base[i + 3] > 0 && lum(base, i) < dark, inI = incoming[i + 3] > 0 && lum(incoming, i) < dark;
    const c = inB && inI ? unchanged : inB ? removed : inI ? added : null;
    if (!c) continue;
    counts[inB && inI ? "unchanged" : inB ? "removed" : "added"]++;
    out[i] = c[0]; out[i + 1] = c[1]; out[i + 2] = c[2]; out[i + 3] = inB && inI ? 140 : 255;
  }
  return { pixels: out, ...counts };
}

const one = (k) => String(k || "").replace(/#1$/, "");

/**
 * The earlier issues of a sheet, newest first, from the canvas's page lineage (/canvas/sheets page_revisions:
 * {sheet_id: {revises, rev, sheet_no, addendum_label}}). [] when the sheet re-issues nothing.
 */
export function earlierIssues(pageRevisions, key) {
  const lin = pageRevisions || {};
  const out = [];
  const seen = new Set([one(key)]);
  let node = lin[key] || lin[one(key)];
  while (node && node.revises && !seen.has(one(node.revises))) {
    const prev = node.revises;
    seen.add(one(prev));
    const pn = lin[prev] || lin[one(prev)] || {};
    out.push({ key: prev, rev: pn.rev || 1, sheet_no: pn.sheet_no || node.sheet_no || "", label: pn.addendum_label || (pn.rev > 1 ? tx("Rev {{rev}}", { rev: pn.rev }) : tx("Bid set")) });
    node = pn;
  }
  return out;
}


const pageKey = (file, n) => (n > 1 ? `${file}#${n}` : file);

/**
 * The page lineage plus the file-level chain a same-name re-upload makes (the sheets manifest's revises/rev): page N of
 * the new file re-issues page N of the file it revises, for the pages both files have. The estimator started that chain
 * by uploading the file again, so it is offered (Compare with the previous version); it is only a starting pair: the
 * overlay's "earlier" list and the slip-sheet dialog let the person change it, and nothing is carried until they confirm.
 * A page the addendum records already place keeps its record.
 */
export function withFileRevisions(pageRevisions, sheets) {
  const lin = { ...(pageRevisions || {}) };
  const byName = new Map((sheets || []).map((f) => [f.name, f]));
  for (const f of sheets || []) {
    const prev = f.revises && byName.get(f.revises);
    if (!prev) continue;
    const n = Math.min(Number(f.pages) || 1, Number(prev.pages) || 1);
    for (let p = 1; p <= n; p++) {
      const nk = pageKey(f.name, p), pk = pageKey(prev.name, p);
      if (!lin[nk]) lin[nk] = { revises: pk, rev: f.rev || 2, file_level: true };
      if (!lin[pk]) lin[pk] = { rev: prev.rev || 1 };
      if (!lin[pk].superseded_by) lin[pk] = { ...lin[pk], superseded_by: nk, file_level: true };
    }
  }
  return lin;
}

/**
 * Is this sheet superseded? {by, label, count, fileLevel} or null. A superseded sheet stays open and its takeoff keeps
 * counting (nothing moves until the estimator carries it); the canvas says so, and offers the new sheet.
 */
export function supersededNotice(pageRevisions, key, shapes) {
  const lin = pageRevisions || {};
  const node = lin[key] || lin[one(key)];
  if (!node || !node.superseded_by) return null;
  const by = node.superseded_by;
  const next = lin[by] || lin[one(by)] || {};
  const count = (shapes || []).filter((s) => one(s.sheet_id) === one(key) && s.origin?.reviewed !== false).length;
  return { by, count, fileLevel: !!node.file_level, label: next.addendum_label || (node.file_level ? tx("a newer upload of this file") : tx("an addendum")) };
}

/** Is this a carried-forward suggestion waiting for "Check after revision"? */
export const isRevisionCheck = (s) => !!s && s.origin?.reviewed === false && !!s.origin?.carried && !!s.origin?.flagged_for_revision;

/**
 * The "Check after revision" review list: every carried shape that crosses changed linework, waiting for the
 * estimator, grouped per new sheet. Each row: {id, replaces, sheet, from, condition, qty, unit, reason, regions}.
 */
export function revisionReviewItems(shapes, conditions, { sheetId = "" } = {}) {
  const cond = new Map((conditions || []).map((c) => [c.id, c]));
  const rows = [];
  for (const s of shapes || []) {
    if (!isRevisionCheck(s) || (sheetId && one(s.sheet_id) !== one(sheetId))) continue;
    const o = s.origin;
    const c = cond.get(s.condition_id) || {};
    const comp = s.computed || {};
    const qty = s.measure_role === "count" ? 1 : Number(comp.area_sf) > 0 && s.measure_role !== "linear" ? Number(comp.area_sf)
      : Number(comp.length_lf || comp.perimeter_lf) || null;
    const unit = s.measure_role === "count" ? "EA" : Number(comp.area_sf) > 0 && s.measure_role !== "linear" ? "SF" : qty ? "LF" : "";
    rows.push({ id: s.id, replaces: o.replaces_shape_id || null, sheet: s.sheet_id, from: o.carried.from_sheet,
      condition: c.name || c.finish_tag || c.label || s.condition_id || "", qty, unit,
      reason: o.review_reason || tx("Check after revision"), regions: (o.intersected_change_regions || []).filter((r) => r !== "linked") });
  }
  rows.sort((a, b) => one(a.sheet).localeCompare(one(b.sheet)) || a.condition.localeCompare(b.condition));
  return rows;
}

/**
 * Markups the slip-sheet carried across changed linework, still unchecked. Markups never count, so they move with
 * the sheet; the flag asks the estimator to look at each. Rows: {id, type, text, sheet, from, regions}.
 */
export function revisionMarkupChecks(markups, { sheetId = "" } = {}) {
  return (markups || []).filter((m) => m?.carried?.flagged_for_revision && !m.carried.checked
    && (!sheetId || one(m.sheet_id) === one(sheetId)))
    .map((m) => ({ id: m.id, type: m.type || "markup", text: m.text || "", sheet: m.sheet_id, from: m.carried.from_sheet,
      regions: m.carried.intersected_change_regions || [] }));
}

/** The markup with its revision flag marked checked (by whom, when); unchanged otherwise. */
export function markupChecked(m, by = "", ts = new Date().toISOString()) {
  if (!m?.carried?.flagged_for_revision || m.carried.checked) return m;
  return { ...m, carried: { ...m.carried, checked: { by, ts } } };
}

/** A region's box (page fractions) padded and clamped, for zooming the overlay onto it. */
export function regionView(boundsNorm, pad = 0.02) {
  const [x0, y0, x1, y1] = boundsNorm;
  const c = (v) => Math.max(0, Math.min(1, v));
  return [c(x0 - pad), c(y0 - pad), c(x1 + pad), c(y1 + pad)];
}
