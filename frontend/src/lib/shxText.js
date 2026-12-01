// Text AutoCAD drew as linework (ported from OpenTakeoff's shxText.ts). A
// drawing lettered in an SHX font prints its words as STROKES, so its page has
// no text where its labels are: on one real mechanical set every plan page
// carried 62 words, all in the title block, while the sheet showed 274 labels
// (tags, room names, sizes). AutoCAD keeps each such text object's words as a
// hidden comment over it — a borderless "Square" annotation titled "AutoCAD
// SHX Text" (its PDFSHX export setting, on by default). This module reads
// those comments back as text items placed on their boxes, so every reader of
// a page's text (room labels, symbol labels, scale notes, the schedule
// marquee, find) sees the labels the drawing shows. Pure; pdfjs-free.
//
// A comment over one line of text becomes one item; one drawn on end (a label
// along a vertical run) becomes a turned item. A comment over a PARAGRAPH is
// left out: its box spans several lines with no way to place each, and
// AutoCAD repeats fragments of its words there, so its text is not the
// drawing's text.
import { tx } from "../i18n/index.js";

export const SHX_COMMENT_TITLE = tx("AutoCAD SHX Text");

/** One line of drawn text advances at least this share of its height per
 * character (SHX simplex runs about 0.6–1.0 with its spaces). A paragraph's
 * box is several lines tall for the same run, so its advance per character
 * falls far below: a two-line label (73 × 28 pt, 23 characters) advances 0.11. */
const ONE_LINE_ADVANCE = 0.3;

/**
 * pdf.js annotations → pdf.js-shaped text items (user space: transform's last
 * two entries are the baseline start), each marked `shx: true`.
 * @param annotations page.getAnnotations()
 * @param drawn the page's own text items: a comment whose words are already
 *   there, at its place, is not added again (a label a PDF carries both ways
 *   counts once)
 */
export function shxTextItems(annotations, drawn = []) {
  const words = (text) => String(text ?? "").replace(/\s+/g, " ").trim().toUpperCase();
  const out = [];
  for (const a of annotations || []) {
    if (a?.titleObj?.str !== SHX_COMMENT_TITLE) continue;
    const str = String(a.contentsObj?.str ?? "").replace(/\s+/g, " ").trim();
    const r = a.rect;
    if (!str || !r || r.length !== 4 || !r.every(Number.isFinite)) continue;
    const x0 = Math.min(r[0], r[2]), y0 = Math.min(r[1], r[3]), x1 = Math.max(r[0], r[2]), y1 = Math.max(r[1], r[3]);
    const w = x1 - x0, h = y1 - y0;
    if (!(w > 0 && h > 0)) continue;
    const chars = [...str].length;
    // across the page unless the box stands on end with more than one character in it
    const across = w >= h || chars === 1;
    const run = across ? w : h;
    const size = across ? h : w;
    if (run / chars < ONE_LINE_ADVANCE * size) continue;
    const pad = size / 2;
    if (drawn.some((d) => d.transform && words(d.str) === words(str)
      && d.transform[4] >= x0 - pad && d.transform[4] <= x1 + pad && d.transform[5] >= y0 - pad && d.transform[5] <= y1 + pad)) continue;
    out.push(across
      // baseline along +x from the box's lower left, glyphs rising +y
      ? { str, transform: [size, 0, 0, size, x0, y0], width: run, height: size, dir: "ltr", fontName: "shx", hasEOL: false, shx: true }
      // read bottom to top (AutoCAD's 90° text): baseline along +y from the box's lower right, glyphs rising −x
      : { str, transform: [0, size, -size, 0, x1, y0], width: run, height: size, dir: "ltr", fontName: "shx", hasEOL: false, shx: true });
  }
  return out;
}

/** page.getTextContent() with the page's SHX labels merged in. A page with
 * none reads exactly as pdf.js reads it; an annotation read failure is never
 * an error (the page's own text still comes back). */
export async function pageText(page) {
  const tc = await page.getTextContent();
  let ann = [];
  try { ann = await page.getAnnotations(); } catch { /* no annotations readable — own text only */ }
  const shx = shxTextItems(ann, tc.items || []);
  return shx.length ? { ...tc, items: [...(tc.items || []), ...shx] } : tc;
}

/** The page's own text only. The sheet number is read from this: a drawing's
 * big SHX unit labels (AHU-1, RTU-2) on a control sheet otherwise read as
 * its number. */
export const ownText = (tc) => (tc && tc.items && tc.items.some((it) => it.shx)
  ? { ...tc, items: tc.items.filter((it) => !it.shx) } : tc);

// Paragraph reader ported from clean master-plan shxText.ts @ e019c60 (Apache-2.0).
export function shxParagraphs(annotations                                              )                 {
  const out                 = [];
  for (const a of annotations || []) {
    if (a?.titleObj?.str !== SHX_COMMENT_TITLE) continue;
    const str = String(a.contentsObj?.str ?? "").replace(/\s+/g, " ").trim();
    const r = a.rect;
    if (!str || !r || r.length !== 4 || !r.every(Number.isFinite)) continue;
    const x0 = Math.min(r[0], r[2]), y0 = Math.min(r[1], r[3]), x1 = Math.max(r[0], r[2]), y1 = Math.max(r[1], r[3]);
    const w = x1 - x0, h = y1 - y0;
    if (!(w > 0 && h > 0)) continue;
    const chars = [...str].length;
    const across = w >= h || chars === 1;
    if ((across ? w : h) / chars >= ONE_LINE_ADVANCE * (across ? h : w)) continue;
    out.push({ str, rect: [x0, y0, x1, y1] });
  }
  return out;
}
