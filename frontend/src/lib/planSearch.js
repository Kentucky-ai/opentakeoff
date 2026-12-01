// Find in drawings — the pure half. The backend (plan_search.py) searches every
// plan sheet's text layer and answers in the canvas frame; this turns that
// reply into what the dialog lists (matches grouped under their sheet) and what
// the canvas opens (a focus walk over every match, the same view the Decisions
// evidence uses: the sheet opens, the match is framed and highlighted, ◀ ▶
// steps). No DOM, no React — scripts/test_plansearch.mjs.

import { normBox } from "./decisionFocus.js";
import { tx } from "../i18n/index.js";

// A one-word box framed on its own zooms past legibility of the room around
// it; frame at least this much of the page, centred on the match.
export const MIN_FRAME = 0.15;

/** The region the canvas frames for one match: the match box, grown to at
 *  least MIN_FRAME of the page on each axis and kept on the page. */
export function frameFor(box, min = MIN_FRAME) {
  const b = normBox(box);
  if (!b) return null;
  const grow = (lo, hi) => {
    const span = Math.max(min, hi - lo);
    const c = (lo + hi) / 2;
    let a = c - span / 2;
    a = Math.max(0, Math.min(1 - span, a));
    return [a, a + span];
  };
  const [x0, x1] = grow(b[0], b[2]);
  const [y0, y1] = grow(b[1], b[3]);
  return [x0, y0, x1, y1];
}

/** "A-101 · FLOOR FINISH PLAN" — the sheet as the title block names it, else
 *  the file and page. `label` is the canvas's own tab label when it has one
 *  (it reads title blocks too), and wins over the server's. */
export function sheetHeading(sheet, label = "") {
  const no = String(label || sheet?.sheet_no || "").trim();
  const title = String(sheet?.title || "").trim();
  if (no && title) return `${no} · ${title}`;
  if (no) return no;
  if (title) return title;
  const file = String(sheet?.file || sheet?.sheet_id || "");
  return sheet?.page > 1 ? tx("{{file}} · page {{page}}", { file, page: sheet.page }) : file;
}

/** The reply as the dialog lists it: one group per sheet, in plan order, each
 *  match carrying its index into the flat hit list (the focus walk's order). */
export function groupHits(result, labelFor = () => "") {
  const hits = Array.isArray(result?.hits) ? result.hits : [];
  const meta = new Map((result?.sheets || []).filter((s) => s?.sheet_id).map((s) => [s.sheet_id, s]));
  const groups = [];
  const byKey = new Map();
  hits.forEach((h, idx) => {
    if (!h?.sheet_id || !normBox(h.bbox_norm)) return;
    let g = byKey.get(h.sheet_id);
    if (!g) {
      const s = meta.get(h.sheet_id) || { sheet_id: h.sheet_id };
      g = { sheet_id: h.sheet_id, heading: sheetHeading(s, labelFor(h.sheet_id)), count: s.count || 0,
            superseded: !!s.superseded_by, matches: [] };
      byKey.set(h.sheet_id, g);
      groups.push(g);
    }
    g.matches.push({ idx, text: h.text || "" });
  });
  for (const g of groups) g.count = Math.max(g.count, g.matches.length);
  return groups;
}

/** One line under the box: what was found and what could not be looked at. */
export function summaryLine(result) {
  if (!result) return "";
  const n = result.count || 0;
  const sheets = new Set((result.hits || []).map((h) => h.sheet_id)).size;
  const parts = [n
    ? `${n}${result.truncated ? "+" : ""} match${n === 1 ? "" : "es"} on ${sheets} sheet${sheets === 1 ? "" : "s"}`
    : `No matches for “${result.q}”`];
  const scans = (result.no_text_pages || []).length;
  if (scans) parts.push(`${scans} scanned page${scans === 1 ? "" : "s"} with no text layer not searched`);
  if (result.partial) parts.push(`stopped after ${result.pages_searched} page${result.pages_searched === 1 ? "" : "s"} — narrow the search`);
  else if (result.truncated) parts.push("showing the first matches — narrow the search for the rest");
  return parts.join(" · ");
}

/** The focus walk the canvas opens: every match a spot, `i` the one picked.
 *  Same shape lib/decisionFocus.js decodes, with kind "Search" so the bar
 *  says what it is walking. */
export function searchFocus(result, i = 0, labelFor = () => "") {
  const metaBy = new Map((result?.sheets || []).filter((s) => s?.sheet_id).map((s) => [s.sheet_id, s]));
  const spots = [];
  let pick = 0;
  (result?.hits || []).forEach((h, idx) => {
    const box = normBox(h?.bbox_norm);
    if (!h?.sheet_id || !box) return;
    if (idx === i) pick = spots.length;
    spots.push({
      sheet_id: h.sheet_id,
      label: sheetHeading(metaBy.get(h.sheet_id) || { sheet_id: h.sheet_id }, labelFor(h.sheet_id)),
      ref: h.text || "", opt: "",
      box: frameFor(box), hl: [box],
    });
  });
  if (!spots.length) return null;
  return { kind: "Search", q: `search:${result.q}`, n: 0, title: tx("Find “{{q}}”", { q: result.q }), i: pick, spots };
}
