// Shared sheet/plan-text helpers for the Takeoff Canvas and the Sheet Gallery:
// sheet-key codec, standard scales, title-block sheet numbers, drawn-scale notes.
import * as pdfjsLib from "pdfjs-dist";

export const RENDER_SCALE = 2.0;

// Side-by-side panel cap — shared by the canvas group logic and the gallery's
// open-side-by-side gate so the two can never disagree. Each panel renders at
// the full auto budget, so a 4-up of large sheets is memory-heavy.
export const MAX_GROUP = 4;
// "Open all selected" opens at most this many tabs at once (a whole 112-sheet set opened as 112 tabs, saved and restored
// on every open); the rest stay in the gallery
export const MAX_OPEN_AT_ONCE = 12;

// Standard architectural/engineering scales → units_per_px (real feet per image
// pixel). A plan PDF plotted to size has 72 pt = 1 paper inch; we raster at
// RENDER_SCALE, so 1 paper inch = 72*RENDER_SCALE px. For "1/4\"=1'-0\"", 1 paper
// inch = 4 ft, so feet/px = 4 / (72*RENDER_SCALE). (Use Calibrate for scans.)
const PX_PER_IN = 72 * RENDER_SCALE;
const arch = (inPerFt) => (1 / inPerFt) / PX_PER_IN;   // inPerFt e.g. 0.25 for 1/4"=1'
const eng = (ftPerIn) => ftPerIn / PX_PER_IN;          // ftPerIn e.g. 20 for 1"=20'
// Metric ratio scales (EU plans): 1:R means 1 paper unit = R real units, so one
// paper inch = R real inches = R/12 real feet. upp stays in FEET per px — the
// unit system only changes what the UI displays (lib/units.js).
const metric = (r) => (r / 12) / PX_PER_IN;
export const STANDARD_SCALES = [
  { label: '1/16" = 1\'-0"', upp: arch(1 / 16) },
  { label: '3/32" = 1\'-0"', upp: arch(3 / 32) },
  { label: '1/8" = 1\'-0"', upp: arch(1 / 8) },
  { label: '3/16" = 1\'-0"', upp: arch(3 / 16) },
  { label: '1/4" = 1\'-0"', upp: arch(1 / 4) },
  { label: '3/8" = 1\'-0"', upp: arch(3 / 8) },
  { label: '1/2" = 1\'-0"', upp: arch(1 / 2) },
  { label: '3/4" = 1\'-0"', upp: arch(3 / 4) },
  { label: '1" = 1\'-0"', upp: arch(1) },
  { label: '1-1/2" = 1\'-0"', upp: arch(1.5) },
  { label: '3" = 1\'-0"', upp: arch(3) },
  { label: '1" = 10\'', upp: eng(10) },
  { label: '1" = 15\'', upp: eng(15) },
  { label: '1" = 20\'', upp: eng(20) },
  { label: '1" = 25\'', upp: eng(25) },
  { label: '1" = 30\'', upp: eng(30) },
  { label: '1" = 40\'', upp: eng(40) },
  { label: '1" = 50\'', upp: eng(50) },
  { label: '1" = 60\'', upp: eng(60) },
  { label: '1" = 70\'', upp: eng(70) },
  { label: '1" = 80\'', upp: eng(80) },
  { label: '1" = 90\'', upp: eng(90) },
  { label: '1" = 100\'', upp: eng(100) },
  { label: '1" = 150\'', upp: eng(150) },
  { label: '1" = 200\'', upp: eng(200) },
  { label: '1" = 300\'', upp: eng(300) },
  { label: '1" = 400\'', upp: eng(400) },
  { label: '1" = 500\'', upp: eng(500) },
  { label: "1:20", upp: metric(20) },
  { label: "1:25", upp: metric(25) },
  { label: "1:50", upp: metric(50) },
  { label: "1:75", upp: metric(75) },
  { label: "1:100", upp: metric(100) },
  { label: "1:125", upp: metric(125) },
  { label: "1:200", upp: metric(200) },
  { label: "1:250", upp: metric(250) },
  { label: "1:500", upp: metric(500) },
];

/** The scale a sheet was set to on the canvas, as words: the standard scale it equals (within 0.5 %), else "Calibrated".
 *  The Documents list shows it with "· set by hand" where no scale was read (owner decision 2026-11-21). */
export function handScaleLabel(upp) {
  const v = Number(upp);
  if (!Number.isFinite(v) || v <= 0) return "";
  const hit = STANDARD_SCALES.find((s) => Math.abs(s.upp - v) / s.upp < 0.005);
  return hit ? hit.label : "Calibrated";
}

// Inverse of sheetKey (page 1 = bare file name; pages 2+ = "name#page"): split on
// the LAST '#' and only when the tail is numeric — file names may contain '#'.
export function parseSheetKey(key) {
  const i = key.lastIndexOf("#");
  if (i > 0 && /^\d+$/.test(key.slice(i + 1))) return { file: key.slice(0, i), page: parseInt(key.slice(i + 1), 10) };
  return { file: key, page: 1 };
}

// The older reader's floor on a sheet number's glyph height (1.2-3.7 % of the
// page height on the sets measured). The reader below judges size against the
// page's own body text instead; the constant stays for the server copy
// (backend/sheet_index.py MIN_SHEET_NO_FRAC).
export const MIN_SHEET_NO_FRAC = 0.0075;

// Pull the drawing's sheet number (e.g. A003, A-101, S1.1, MH-101-4, M-C1-1) from the title block —
// the largest sheet-number-shaped token in the lower-right region of the page that the title block could hold.
// A trailing "-4" is a phase or package number some owners add (the VA's "MH-101-4", "G-001-4"); without it the
// pattern found no number on such a sheet and took whatever else in the region had the shape. A letter may lead the
// number after the discipline and its hyphen or dot (NIH's "M-C1-1": mechanical, section C1, sheet 1); without one the
// letter is part of a word ("ITD D3", a project's district, read without its space as ITDD3).
// A building's number may lead the discipline: "607-M-402" (pn029, Building 607), "1M-805", "1.M-203" (VA campus
// building 1), "001-FP-400"; without it the reader took the sheet's view bubble ("B4", "F7"), a key plan's room or its
// sheet count instead. After a building's number the sheet's own number has at least two digits (a legend's wall tag
// "0B4B" does not). Two levels of decimal are allowed ("A7.5.1").
// A sheet type or group may follow the discipline before the sheet's own number: "A3-101" (architectural, plans group 3,
// sheet 101), "T24-301" (Title 24 energy), "S3-201" (the City of Porterville's ADU set, 2026-12-02: none of its A, T or
// S sheets was read). After the group the number has at least two digits ("A3-1" stays a sheet A3, part 1).
const SHEET_NO_RE = /^(?:\d{1,4}[-.]?[A-Z]{1,3}(?:[-.][A-Z]|[-. ]?)\d{2,3}|[A-Z]{1,3}\d{1,2}[-.]\d{2,3}|[A-Z]{1,3}(?:[-.][A-Z]|[-. ]?)\d{1,3})(\.\d{1,2}){0,2}[A-Z]?(-\d{1,2})?$/;
// a DRAWING NO printed after a long project code in one item ("<code>-D-ATCT- A100", Plan Indexer fix 13)
const PREFIX_CODE_RE = /^(?=.{6,})(?=[A-Z0-9._-]*[-_])[A-Z0-9]+(?:[-_.][A-Z0-9]+)*[-_.]?$/;
export function prefixedSheetNumber(text) {
  const words = String(text || "").trim().toUpperCase().split(/\s+/);
  if (words.length !== 2 || !PREFIX_CODE_RE.test(words[0])) return null;
  const last = words[1];
  return last.length >= 2 && last.length <= 11 && SHEET_NO_RE.test(last) ? last : null;
}
// A number the title block labels ("SHEET NO.", "DWG NO.", the VA's "CAD DETAIL NO.: SD230923-11.DWG") is the
// sheet's number whatever its shape, read from the label's own row; a CAD file extension printed after it is not.
const SHEET_NO_LABEL_RE = /(?:SHEET|DWG|DRAWING|DETAIL)(?:NO\.?|NUMBER|#):?$/;
// It names a sheet, so it carries a letter: a "DWG #" box holding the set's sequence ("88", VA Northport) is no number.
// Its parts may be joined by an underscore, as file names are ("SD226219_74-01").
const LABELLED_NO_RE = /^(?=[A-Z0-9._-]*\d)(?=[A-Z0-9._-]*[A-Z])[A-Z0-9]{1,8}(?:[-._][A-Z0-9]{1,6}){0,3}$/;
const CAD_EXT_RE = /\.(?:DWG|DXF|PDF)$/;
// A number the title block prints with its drawing file's type after it, as ".DWG" or as a word, names the drawing
// as a label would (the VA's 2020 title block: "SD232111-02 DWG" alone, no label); joined without spaces, the type
// follows the number's last digit.
const DRAWING_FILE_RE = /^(.*\d)\.?(?:DWG|DXF)$/;
export function extractSheetNumber(textContent, viewport) {
  const W = viewport.width, H = viewport.height;

  // CAD exports often split one drawn string into several glyph runs — "M-121A"
  // arrives as "M" + "-" + "121A", and no single item matches the sheet-number
  // shape while some other lone token (a sheet-issue row's "GMP-3") does. So
  // collect the title-block region's items positioned, then test BOTH the
  // singles and the baseline-joined runs; a join that isn't a sheet number
  // simply fails the regex, so joining can only add candidates, never hide one.
  //
  // A title block drawn turned a quarter (the VA's details print theirs up the right edge) is read in its own frame
  // when the page as shown holds no number: each item's position is then taken in the frame where its text runs left
  // to right (`rot`, quarter turns), and the lower-right region, the corner and the rows are judged there. The page as
  // shown comes first: a sheet turned by /Rotate (D_25_CO) draws its number at the shown lower right, running up.
  // `strip`: in the bottom strip but left of the lower-right region, where only a labelled number is read (a bottom
  // title strip the sheet's full width: VA SD220511-01's "CAD DETAIL NO.:" at mid-width, SD235239-03's
  // "SD235239-03.DWG" at 58% of a strip turned up the sheet's edge).
  const placed = [];
  // Every text item's glyph height, for the page's body text height (their median): a title block draws its sheet
  // number larger than the drawing's notes and tags, or puts it in its corner.
  const heights = [];
  // pdf.js item.width is font-scaled user units — device width scales by the
  // viewport scale alone, not the glyph transform
  const vscale = Math.hypot(viewport.transform?.[0] ?? 1, viewport.transform?.[1] ?? 0) || 1;
  const items = [];
  for (const it of textContent.items || []) {
    const raw = (it.str || "").trim().toUpperCase().replace(/\s+/g, "");
    if (!raw) continue;
    const t = pdfjsLib.Util.transform(viewport.transform, it.transform);
    const h = Math.hypot(t[2], t[3]) || it.height || 0;
    if (h > 0) heights.push(h);
    // quarter turns of the text's run direction on the page (y down): 0 → right, 1 → down, 2 → left, 3 → up
    const rot = ((Math.round(Math.atan2(t[1], t[0]) / (Math.PI / 2)) % 4) + 4) % 4;
    const w = it.width != null ? it.width * vscale : raw.length * 0.62 * h; // gap math only
    items.push({ raw, t, h, w, rot, tail: prefixedSheetNumber(it.str) });
  }
  const place = (ownFrame) => {
    placed.length = 0;
    for (const { raw, t, h, w, rot, tail } of items) {
      const r = ownFrame ? rot : 0;
      const [x, y, fw, fh] =
        r === 0 ? [t[4], t[5], W, H]
        : r === 3 ? [H - t[5], t[4], H, W]
        : r === 1 ? [t[5], W - t[4], H, W]
        : [W - t[4], H - t[5], W, H];
      // title block lives lower-right; require it there
      const strip = x < fw * 0.60 || y < fh * 0.55;
      if (strip && y < fh * 0.85) continue;
      placed.push({ raw, x, y, h, w, rot: r, fw, fh, strip, tail });
    }
  };

  heights.sort((a, b) => a - b);
  const bodyH = heights.length ? heights[Math.floor(heights.length / 2)] : 0;

  let best = null, bestScore = 0, bestH = 0;
  let labelled = null, labelledScore = 0;
  let fileNo = null, fileScore = 0;
  const consider = (raw, p, h, end = p.x + p.w) => {
    if (p.strip) return;
    if (raw.length < 2 || raw.length > 11 || !SHEET_NO_RE.test(raw)) return;
    // "Sheet 7 of 25" in the corner: its "of" + "25" (or "7 of 25") joined has the shape of a number (pn029, 078_US)
    // and is a page count
    if (/^\d*OF\d+$/.test(raw)) return;
    const { x, y, fw, fh } = p;
    // Larger than the body text, or in the title block's corner (a bottom strip's right end, a right-hand column's
    // foot). Body-size text elsewhere in the region is the drawing's own content, and read as the sheet's number it
    // named the sheet wrongly in every citation and, on the server, made every tag with the same text a "sheet
    // callout" left out of the plan counts: a diffuser tag SD-2 beside its schedule (050_IL), room numbers (030_NY's
    // C273A), "O2" in a medical-gas legend, a key-note's NO.1, an AHU-01 label, finish tags (23_GA's VCT3, ACT-1).
    const large = bodyH > 0 && h >= bodyH * 1.3;
    // Judged where the text ends: NIH's number box (E-30-01 at body size) starts left of the corner and ends in it.
    const corner = (end >= fw * 0.88 && y >= fh * 0.88) || (x >= fw * 0.95 && y >= fh * 0.8);
    if (!large && !corner) return;
    // Many institutional title blocks put a large project code in the main
    // drawing-title column and the actual sheet identifier in the narrow
    // extreme-right sheet/revision column. Font size alone picked B950 over
    // the real S3.1 on a reviewed structural sheet. Preserve the normal
    // size/position ranking, but give the conventional rightmost column a
    // bounded boost strong enough to beat a nearby project-code lookalike.
    const rightmostSheetColumn = x >= fw * 0.9 ? 16 : 0;
    const score = h + (x / fw) * 4 + (y / fh) * 4 + rightmostSheetColumn;
    if (score > bestScore) { bestScore = score; best = raw; bestH = h; }
  };
  const considerLabelled = (raw, p, fromFile = false) => {
    const value = raw.replace(CAD_EXT_RE, "");
    if (value.length < 2 || value.length > 16 || !LABELLED_NO_RE.test(value)) return;
    const score = p.h + (p.x / p.fw) * 4 + (p.y / p.fh) * 4;
    if (fromFile) { if (score > fileScore) { fileScore = score; fileNo = value; } }
    else if (score > labelledScore) { labelledScore = score; labelled = value; }
  };

  const read = (ownFrame) => {
    place(ownFrame);
    best = null; bestScore = 0; bestH = 0; labelled = null; labelledScore = 0; fileNo = null; fileScore = 0;
    for (const p of placed) {
      consider(p.raw, p, p.h);
      if (p.tail) consider(p.tail, p, p.h);
      // "CADDETAILNO.:SD230923-11.DWG" in one item
      const m = /(?:SHEET|DWG|DRAWING|DETAIL)(?:NO\.?|NUMBER|#):?(.+)$/.exec(p.raw);
      if (m) considerLabelled(m[1], p);
      // unlabelled, a file name's underscore joins a project code to the sheet ("CAD DWG FILE: 150310_M014.dwg",
      // pn053): only a label vouches for an underscored number
      const file = DRAWING_FILE_RE.exec(p.raw);
      if (file && !file[1].includes("_")) considerLabelled(file[1], p, true);
    }

    // group into baseline rows (per frame), join adjacent fragments, test the joined runs
    const rows = [];
    for (const p of [...placed].sort((a, b) => a.rot - b.rot || a.y - b.y || a.x - b.x)) {
      const row = rows[rows.length - 1];
      if (row && row[0].rot === p.rot && Math.abs(p.y - row[0].y) <= Math.max(2, row[0].h * 0.35)) row.push(p);
      else rows.push([p]);
    }
    for (const row of rows) {
      row.sort((a, b) => a.x - b.x);
      // a label's value is the next text along its row, within a few characters' width; the label may arrive as
      // several items ("CADD" "DETAIL" "NO." ":" on the VA's PDF pages), so the last few before the value are joined
      row.forEach((p, i) => {
        const next = row[i + 1];
        if (!next || next.x - (p.x + p.w) > Math.max(p.h, next.h) * 6) return;
        const label = row.slice(Math.max(0, i - 3), i + 1).map((r) => r.raw);
        if (label.some((_, j) => SHEET_NO_LABEL_RE.test(label.slice(j).join("")))) considerLabelled(next.raw, next);
      });
      let run = [];
      const flush = () => {
        if (run.length > 1) {
          const h = Math.max(...run.map((r) => r.h));
          const last = run[run.length - 1];
          consider(run.map((r) => r.raw).join(""), run[0], h, last.x + last.w);
        }
        run = [];
      };
      for (const p of row.filter((q) => !q.strip)) {
        const prev = run[run.length - 1];
        if (prev && p.x - (prev.x + prev.w) > Math.max(...run.map((r) => r.h)) * 1.2) flush();
        run.push(p);
      }
      flush();
    }
    // A CAD file name ("CAD DWG FILE: K-301.DWG") is a weaker witness than the number the sheet prints large: drafters
    // copy a sheet's file to start the next one (SET32-01's K-401 and A-301 still named K-301.DWG and A-201.DWG).
    // It names the sheet only when no clearly large number does (the VA details print theirs in the file name alone).
    const printedLarge = best && bodyH > 0 && bestH >= bodyH * 2;
    return labelled ?? (printedLarge ? best : fileNo ?? best);
  };
  return read(false) ?? (items.some((i) => i.rot !== 0) ? read(true) : null);
}

// ── scale detect: read the drawn scale note off the page text ────────────────
// Plans state their scale ("SCALE: 1/8" = 1'-0"") in the title block and under
// viewports. Match the page text against STANDARD_SCALES — wrong scale is the
// top takeoff error source, and the note is sitting right there.
const _canonScaleText = (s) => s
  .replace(/(^|[^\w\-./])(1)\s*(?:INCH(?:ES)?|IN\.?)\s*=\s*(\d{1,3})\s*(?:FEET|FOOT|FT\.?)(?![A-Za-z])/gi, "$1$2\"=$3'")
  .replace(/[“”″]/g, '"').replace(/[‘’′]/g, "'")
  .replace(/\s+/g, "").toUpperCase();
const SCALE_KEYS = STANDARD_SCALES.map((s) => {
  const full = _canonScaleText(s.label);
  const keys = new Set([full]);
  if (full.endsWith("=1'-0\"")) keys.add(full.slice(0, -3));   // 1/8"=1'-0" also written 1/8"=1'
  else if (full.endsWith("'")) keys.add(`${full}-0"`);         // 1"=20' also written 1"=20'-0"
  return { ...s, keys: [...keys] };
});
function _findScales(canon) {
  const out = [];
  for (const sc of SCALE_KEYS) {
    let hit = false;
    for (const k of sc.keys) {
      let i = canon.indexOf(k);
      while (i !== -1 && !hit) {
        const prev = canon[i - 1];
        const next = canon[i + k.length];
        // boundary: "11/8"=1'" or "1-1/2"=…" must not read as 1/8" or 1/2";
        // and a metric "1:500" must not read as its "1:50" prefix
        if (!(prev >= "0" && prev <= "9") && prev !== "/" && prev !== "-"
            && !(next >= "0" && next <= "9")) hit = true;
        else i = canon.indexOf(k, i + 1);
      }
      if (hit) break;
    }
    if (hit) out.push(sc);
  }
  return out;
}
// → {upp, label, multi} or null. Title-block region is authoritative; a single
// page-wide note is accepted; several distinct scales with no title-block note
// is ambiguous (details are often drawn larger) → suggest nothing.
// A view title that names a floor-type plan, and the titles whose scale is never the plan's.
const _PLAN_TITLE = /\bPLANS?\b/i;
const _NOT_PLAN = /\b(DETAILS?|SECTIONS?|ELEVATIONS?|ENLARGED|WALL\s+BASE|TYP\.?|TYPICAL|PROFILE|SCHEDULES?)\b/i;

// The page's text as lines (items on one baseline, close together), in viewport px: a scale note split over items
// ('1/4"' '=' "1'-0\"") reads as one, and two notes that merely follow each other in the stream never fuse.
function _textLines(textContent, viewport) {
  const items = [];
  for (const it of textContent.items || []) {
    const str = it.str || "";
    if (!str.trim()) continue;
    const t = pdfjsLib.Util.transform(viewport.transform, it.transform);
    const h = Math.hypot(t[2], t[3]) || it.height || 8;
    const w = (it.width || 0) * (Math.hypot(viewport.transform[0], viewport.transform[1]) || 1);
    items.push({ str, x: t[4], y: t[5], h, w });
  }
  items.sort((a, b) => a.y - b.y || a.x - b.x);
  const lines = [];
  for (const it of items) {
    const ln = lines.find((l) => Math.abs(l.y - it.y) <= 0.5 * Math.max(l.h, it.h) && it.x >= l.x0 - it.h && it.x - l.x1 <= 2.5 * Math.max(l.h, it.h));
    if (ln) {
      // A whole number joins the fraction after it ("1" "1/2\"" -> 1-1/2") only when the two are one note: text heights
      // within 25% and the same baseline (the Plan Indexer's fix 9). A detail bubble's "1" beside a 1/2" note, or a
      // larger callout number on the row, is not part of the scale: kept apart, the note reads as printed.
      const mixed = /(?:^|\s)\d+$/.test(ln.str) && /^\s*\d+\/\d+/.test(it.str);
      const oneNote = Math.abs(ln.lastH - it.h) <= 0.25 * Math.max(ln.lastH, it.h) && Math.abs(ln.lastY - it.y) <= 0.15 * Math.min(ln.lastH, it.h);
      ln.str += (mixed && !oneNote ? " ; " : " ") + it.str;
      ln.x1 = Math.max(ln.x1, it.x + it.w); ln.x0 = Math.min(ln.x0, it.x); ln.lastH = it.h; ln.lastY = it.y;
    }
    else lines.push({ str: it.str, x0: it.x, x1: it.x + it.w, y: it.y, h: it.h, lastH: it.h, lastY: it.y });
  }
  return lines;
}

export function detectScale(textContent, viewport) {
  // Live 2026-10-19, Bank A-121 (a fresh upload): the canvas offered 'Use 3" = 1'-0"' — a detail's scale, read off
  // one long concatenation of the page's text — for a 1/4" = 1'-0" finish plan; one click would have made every
  // quantity 12x wrong. Read line by line; the scale printed with a PLAN view title wins, then the title block's,
  // then the page's single scale.
  const W = viewport.width, H = viewport.height;
  const lines = _textLines(textContent, viewport);
  const hits = [];
  // two numbers from different items stay apart ("A-121 1/4\"" must not read as "A-1211/4\"", which the boundary
  // guard rightly refuses)
  // "1 1/2"" is one mixed number (1-1/2"), never a 1/2" (live 2026-10-19, Restaurant A110's details)
  for (const ln of lines) for (const h of _findScales(_canonScaleText(ln.str.replace(/(?<![\w\-.\/])(\d)\s+(\d\/\d+)/g, "$1-$2").replace(/(\d)\s+(?=\d)/g, "$1|")))) hits.push({ ...h, ln });
  if (!hits.length) return null;
  const distinct = new Set(hits.map((h) => h.label));
  // nearest first, and of two titles at one height the one over the note (live 2026-10-19, Restaurant A110: "PLAN DETAIL @
  // CORNER BUMP OUT" sits level with "FLOOR PLAN (EAST)" further left; read first, it made the plan's 1/4" a detail's)
  const gap = (o, ln) => Math.max(0, o.x0 - ln.x1, ln.x0 - o.x1);
  const titleOf = (ln) => lines.filter((o) => o !== ln && Math.abs(o.y - ln.y) <= 4 * ln.h && o.x1 >= ln.x0 - 0.25 * W && o.x0 <= ln.x1 + 0.05 * W)
    .sort((a, b) => (Math.abs(a.y - ln.y) + gap(a, ln)) - (Math.abs(b.y - ln.y) + gap(b, ln)));
  const planHits = hits.filter((h) => {
    const own = h.ln.str;
    if (_NOT_PLAN.test(own)) return false;
    if (_PLAN_TITLE.test(own)) return true;
    const near = titleOf(h.ln).find((o) => _PLAN_TITLE.test(o.str) || _NOT_PLAN.test(o.str));
    return !!near && _PLAN_TITLE.test(near.str) && !_NOT_PLAN.test(near.str);
  });
  const planLabels = new Set(planHits.map((h) => h.label));
  if (planLabels.size === 1) return { upp: planHits[0].upp, label: planHits[0].label, multi: distinct.size > 1 };
  if (planLabels.size > 1) return null;              // two plans at two scales: the person picks
  const tb = hits.filter((h) => h.ln.x0 > W * 0.55 && h.ln.y > H * 0.5);
  const tbLabels = new Set(tb.map((h) => h.label));
  if (tbLabels.size === 1 && distinct.size === 1) return { upp: tb[0].upp, label: tb[0].label, multi: false };
  if (distinct.size === 1) return { upp: hits[0].upp, label: hits[0].label, multi: false };
  return null;                                      // several scales and no plan title says which: never guess
}

// ── marquee → tokens: the text-layer half of region extraction ───────────────
// Turn the page text layer into positioned tokens inside a viewport-px rect (the
// box the estimator dragged, e.g. around a finish schedule). x is the glyph's
// left edge, y grows downward, h is the cap height — exactly what
// parseSchedule() clusters on. A vector plan needs no OCR: this IS the
// extraction. Returns [] for a raster page (no text items in the box) so the
// caller can fall back to an OCR/AI path.
// ── positioned text for ink classification (net engine) ─────────────────────
// Every visible text item as a placed rectangle in image px — the evidence
// that tells a label box from a room (lib/ink.js classifyTagBoxSegs). x/y is
// the baseline start, matching extractRegionText's convention. OT #330 port.
export function extractTextMarks(textContent, viewport) {
  const out = [];
  const vs = Math.hypot(viewport.transform[0], viewport.transform[1]) || 1;
  for (const it of textContent.items || []) {
    if (!(it.str || "").trim()) continue;
    const t = pdfjsLib.Util.transform(viewport.transform, it.transform);
    const advance = (it.width || 0) * vs;
    const length = Math.hypot(t[0], t[1]) || 1;
    const dx = t[0] / length * advance, dy = t[1] / length * advance;
    const corners = [[t[4],t[5]],[t[4]+dx,t[5]+dy],
      [t[4]+t[2],t[5]+t[3]],[t[4]+dx+t[2],t[5]+dy+t[3]]];
    const xs = corners.map(p=>p[0]), ys = corners.map(p=>p[1]);
    const x = Math.min(...xs), y = Math.max(...ys);
    // x/y is the enclosure's left/bottom, also for rotated door tags. Using
    // horizontal advance for a vertical label turned its filled mask into wall.
    out.push({str:it.str.trim(),x,y,w:Math.max(...xs)-x,h:y-Math.min(...ys)});
  }
  return out;
}

export function extractRegionText(textContent, viewport, rect) {
  const x0 = Math.min(rect.x0, rect.x1), x1 = Math.max(rect.x0, rect.x1);
  const y0 = Math.min(rect.y0, rect.y1), y1 = Math.max(rect.y0, rect.y1);
  const out = [];
  for (const it of textContent.items || []) {
    const str = it.str || "";
    if (!str.trim()) continue;
    const t = pdfjsLib.Util.transform(viewport.transform, it.transform);
    const x = t[4], y = t[5], h = Math.hypot(t[2], t[3]) || it.height || 0;
    if (x < x0 || x > x1 || y < y0 || y > y1) continue;
    out.push({ str, x, y, h });
  }
  return out;
}

// Map an AI-read scale label back to a scale — the read-scale-with-AI reply
// path. Reuses the SAME canonicalizer + boundary-guarded matcher as the text
// path (1:500 never reads as 1:50); a single unambiguous hit only, so a
// rambling reply that names two scales suggests nothing. "UNKNOWN" → null.
export function scaleFromLabel(text) {
  if (!text || /^\s*UNKNOWN\s*$/i.test(text)) return null;
  const hits = _findScales(_canonScaleText(text));
  return hits.length === 1 ? { upp: hits[0].upp, label: hits[0].label, multi: false } : null;
}

// Line/dimension text ported from clean master-plan sheets.ts @ e019c60 (Apache-2.0).
export function extractLineLabels(textContent                 , viewport          )                  {
  const out                  = [];
  const vs = Math.hypot(viewport.transform[0], viewport.transform[1]) || 1;
  for (const it of textContent.items || []) {
    const str = (it.str || "").trim();
    if (!str || str.length > 6) continue;
    const t = pdfjsLib.Util.transform(viewport.transform, it.transform);
    const w = (it.width || 0) * vs, h = Math.hypot(t[2], t[3]) || (it.height || 0) * vs;
    // the baseline runs along the text matrix's first column from (t4, t5); the glyphs rise along its second
    const ul = Math.hypot(t[0], t[1]) || 1, vl = Math.hypot(t[2], t[3]) || 1;
    const dx = t[0] / ul, dy = t[1] / ul, ex = t[2] / vl, ey = t[3] / vl;
    const xs = [0, w].flatMap((a) => [0, h].map((b) => t[4] + dx * a + ex * b));
    const ys = [0, w].flatMap((a) => [0, h].map((b) => t[5] + dy * a + ey * b));
    out.push({ x0: Math.min(...xs), y0: Math.min(...ys), x1: Math.max(...xs), y1: Math.max(...ys), str });
  }
  return out;
}

// ── dimension-pattern text (#320) ────────────────────────────────────────────
// The positioned `12'-4"`-pattern text items the dim-string classifier anchors
// interior strings on (oneclick.sweepDimensionStrings path B). The pattern is
// a FULL-string match, deliberately: a room-size note (`19'-2" x 21'-1"`), a
// ceiling note (`9'-0" CLG`) or a leader with trailing words must never
// anchor a line. Rotation comes from the item's own baseline transform.
export const DIMTEXT_RE = /^\s*\d+'\s*(?:-?\s*\d+(?:\s+\d+\/\d+)?\s*")?\s*$/;
                                                                               
export function extractDimTexts(textContent                 , viewport          )                {
  const out                = [];
  const vs = Math.hypot(viewport.transform[0], viewport.transform[1]) || 1;
  for (const it of textContent.items || []) {
    const str = (it.str || "").trim();
    if (!str || !DIMTEXT_RE.test(str)) continue;
    const t = pdfjsLib.Util.transform(viewport.transform, it.transform);
    let ang = Math.atan2(t[1], t[0]) * 180 / Math.PI;
    ang = ((ang % 180) + 180) % 180;
    out.push({ x: t[4], y: t[5], ang, wPx: (it.width || 0) * vs });
  }
  return out;
}
