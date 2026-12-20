// The plan's words as the backend serves them (the Plan Indexer's reads), in the shapes the canvas's engines already
// take. The browser reads no plan text itself (no pdf.js getTextContent for plan reading): the sheet's placed words
// come from GET /canvas/sheet-words, its printed scale from the plan index (summary rows / GET /canvas/plan-scale), its
// room finish schedule from POST /canvas/schedule-read and the plan-wide room reconcile from POST
// /canvas/rooms-reconcile. Pure: no React, no fetch, so the Node suites can import it.
import { scaleFromLabel } from "./sheets.js";

const num = (v) => (Number.isFinite(+v) ? +v : 0);

/** sheet-words reply words ({str, x0, y0, x1, y1} page fractions) → extractTextMarks' {str, x, y, w, h} in image px
 *  (x is the left edge, y the BOTTOM of the box, as extractTextMarks places them). */
export function wordsToMarks(words, W, H) {
  const out = [];
  for (const w of words || []) {
    const str = String(w?.str ?? "").trim();
    if (!str) continue;
    const x0 = num(w.x0) * W, x1 = num(w.x1) * W, y0 = num(w.y0) * H, y1 = num(w.y1) * H;
    out.push({ str, x: Math.min(x0, x1), y: Math.max(y0, y1), w: Math.abs(x1 - x0), h: Math.abs(y1 - y0) });
  }
  return out;
}

/** The identity viewport transform: items from wordsToItems are placed in image px already. */
export const IMAGE_PX_TRANSFORM = Object.freeze([1, 0, 0, 1, 0, 0]);

/** sheet-words → pdf.js-like text items placed in image px (origin = the word's baseline start, i.e. its left/bottom
 *  corner), for the readers that take `items` + a viewport transform (roombinder.findRoomLabels,
 *  oneclick.textSpansInBox): pass IMAGE_PX_TRANSFORM as their `vt`. */
export function wordsToItems(words, W, H) {
  return wordsToMarks(words, W, H).map((m) => ({ str: m.str, width: m.w, height: m.h, transform: [m.h || 1, 0, 0, m.h || 1, m.x, m.y] }));
}

/** sheet-words inside a rect (image px) → extractRegionText's tokens {str, x, y, h} (x the left edge, y the baseline). */
export function wordsInRect(words, W, H, rect) {
  const x0 = Math.min(rect.x0, rect.x1), x1 = Math.max(rect.x0, rect.x1);
  const y0 = Math.min(rect.y0, rect.y1), y1 = Math.max(rect.y0, rect.y1);
  return wordsToMarks(words, W, H)
    .filter((m) => m.x >= x0 && m.x <= x1 && m.y >= y0 && m.y <= y1)
    .map((m) => ({ str: m.str, x: m.x, y: m.y, h: m.h }));
}

/** A plan-scale suggestion ({label, why, ...}) → detectScale's shape ({upp, label, multi}) plus its why/source; null when
 *  the label is not one standard scale. */
export function scaleFromSuggestion(s) {
  if (!s || !s.label) return null;
  const got = scaleFromLabel(String(s.label));
  if (!got) return null;
  return { ...got, ...(s.multi ? { multi: true } : {}), ...(s.why ? { why: s.why } : {}), ...(s.source ? { source: s.source } : {}), ...(s.ai ? { ai: true } : {}) };
}

/** A plan-index summary row's scale (a {label, upp?, multi?} object, or a bare label) → detectScale's shape, or null. */
export function scaleFromIndexRow(row) {
  const s = row?.scale;
  if (!s) return null;
  if (typeof s === "string") return scaleFromLabel(s);
  if (typeof s !== "object" || !s.label) return null;
  const got = scaleFromLabel(String(s.label));
  if (!got) return null;
  return { ...got, ...(Number.isFinite(+s.upp) && +s.upp > 0 ? { upp: +s.upp } : {}), multi: !!s.multi };
}

/** The printed scales the plan-index summary has for one file's pages, sheet by sheet as they are read, that the canvas
 *  does not offer yet: {sheet_id: detectScale's shape}. A row with no scale yet (its page not read) is left out, so each
 *  sheet's scale chip comes up the moment its own page is read, not when the whole set is (time-to-value 2026-12-15);
 *  a sheet already offered (``have``: its own plan-scale answer, which says why) keeps that offer. */
export function indexedScalesOf(index, file, have = {}) {
  const out = {};
  for (const row of index?.sheets || []) {
    if (row?.file !== file || !row.sheet_id || have?.[row.sheet_id]) continue;
    const det = scaleFromIndexRow(row);
    if (det) out[row.sheet_id] = det;
  }
  return out;
}

/** The pages of one file the plan-index summary named: {page: sheet_no} (page numbers as numbers). */
export function indexedLabelsOf(index, file) {
  const out = {};
  for (const s of index?.sheets || []) {
    if (s?.file !== file || !s.sheet_no) continue;
    const page = Number(s.page) || 1;
    out[page] = String(s.sheet_no);
  }
  return out;
}

const scaleBox = (b, W, H) => (Array.isArray(b) && b.length === 4 ? [b[0] * W, b[1] * H, b[2] * W, b[3] * H] : null);

/** The schedule-read reply (read_room_finish_schedule's shape: tables[].rooms[] with cells_norm) → the canvas's tables
 *  (rooms with `cells` in the panel's image px, W × H), its finish tags and warnings. */
export function scheduleTablesFromReply(reply, W, H) {
  const tables = (reply?.tables || []).map((t) => ({
    headers: t.headers || [], region: null, warnings: [],
    rooms: (t.rooms || []).map((r) => {
      const { cells_norm: cn, ...room } = r;
      const cells = {};
      for (const [k, b] of Object.entries(cn || {})) { const px = scaleBox(b, W, H); if (px) cells[k] = px; }
      return { number: "", name: "", floor: [], base: [], walls: {}, ceiling: [], remarks: "", as_written: {}, ...room, cells };
    }),
  })).filter((t) => t.rooms.length);
  const check = reply?.check ? { ...reply.check, differs: (reply.check.differs || []).map((d) => ({ ...d, cell: scaleBox(d.cell, W, H) })) } : null;
  return { tables, tags: reply?.finishes || [], warnings: reply?.warnings || [], check };
}

/** The rooms-reconcile reply (reconcile_rooms' shape: bbox_norm per sheet_id) → the Plan view's {resolved, typical,
 *  unmatched, not_drawn, schedules} with `sheet` and `bbox` in each sheet's panel px. dimsOf(sheet) → {w, h} or null. */
export function planFromReconcileReply(reply, dimsOf) {
  const box = (sheet, b) => { const d = dimsOf(sheet); return d ? scaleBox(b, d.w, d.h) : null; };
  const at = (x) => ({ room: x.room, name: x.name || "", sheet: x.sheet_id, bbox: box(x.sheet_id, x.bbox_norm) });
  const cell = (c) => (c ? { sheet: c.sheet_id, bbox: box(c.sheet_id, c.bbox_norm) } : null);
  return {
    schedules: reply?.schedules || 0,
    resolved: (reply?.resolved || []).map((x) => ({ ...at(x), status: x.status, ...(x.reason ? { reason: x.reason } : {}),
      finishes: (x.finishes || []).map((f) => ({ surface: f.surface, code: f.code, cell: cell(f.cell),
        ...(f.product ? { product: f.product, product_cell: cell(f.product_cell) } : {}) })) })),
    typical: (reply?.typical || []).map((x) => ({ ...at(x), typical_row: x.typical_row })),
    unmatched: (reply?.unmatched || []).map((x) => ({ ...at(x), reason: x.reason })),
    not_drawn: (reply?.not_drawn || []).map((x) => ({ room: x.room, sheet: x.schedule_sheet_id })),
  };
}

/** Two passes of a bounded reconcile (the server's `remaining`): the earlier pass's rooms on the sheets the later pass
 *  did not re-read, then the later pass. A scheduled room drawn on an earlier pass's sheet is not "not drawn". */
export function mergePlans(prev, next, rereadSheets) {
  if (!prev) return next;
  const again = new Set(rereadSheets || []);
  const keep = (xs) => (xs || []).filter((x) => !again.has(x.sheet));
  const resolved = [...keep(prev.resolved), ...next.resolved];
  const typical = [...keep(prev.typical), ...next.typical];
  const drawn = new Set([...resolved, ...typical].map((x) => String(x.room).toUpperCase()));
  return { ...next, schedules: Math.max(prev.schedules || 0, next.schedules || 0), resolved, typical,
    unmatched: [...keep(prev.unmatched), ...next.unmatched],
    not_drawn: (next.not_drawn || []).filter((x) => !drawn.has(String(x.room).toUpperCase())) };
}

/** sheet-words → annotationTools.nativeTextRuns' runs ({text, quad, rect}) in image px (W × H): the quad runs along the
 *  word's top edge left to right, then its bottom edge back, as nativeTextRuns orders it. */
export function wordsToTextRuns(words, W, H) {
  return wordsToMarks(words, W, H).map((m) => {
    const x0 = m.x, x1 = m.x + m.w, yb = m.y, yt = m.y - m.h;
    return { text: m.str, quad: [[x0, yt], [x1, yt], [x1, yb], [x0, yb]], rect: [[x0, yt], [x1, yb]] };
  });
}
