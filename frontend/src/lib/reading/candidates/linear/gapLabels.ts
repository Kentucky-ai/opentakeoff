// Ported from Kentucky AI research opentakeoff/web/src/lib/linear/gapLabels.ts @ e019c60 (Apache-2.0, (c) Kentucky AI). Provenance: untagged.
// A linetype's inline label: utility and site lines are drawn broken around a
// short text that names them ("SS", "W", "FW", "UGE", "COMM"). Where the
// labels repeat, the gaps they leave are periodic and the dash-pattern rule
// in walk.ts bridges them; a run between two manholes often carries only one
// label (LAMBDA C-101's sanitary sewer: a 57 px stroke, a 27 px gap holding
// a 22 px "SS", then the rest of the run), and one gap cannot confirm a
// pattern. This test says a gap is filled by such a label: a short text whose
// box covers at least half the gap along the line and sits centred on it.
//
// Pure; shared by the canvas Trace tool and MCP trace_run through
// WalkOptions.gapText (exemplar walks only).
import Flatbush from "flatbush";

export interface LabelBox { x0: number; y0: number; x1: number; y1: number; str: string }

/** A linetype label is a few characters: "SS", "FW", "UGTV", "COMM". */
const MAX_LABEL_CHARS = 6;
/** Its box on the 144 dpi render, along its own length. */
const MAX_LABEL_PX = 80;

/** How much of the gap along the line a label's box must cover: a text box carries its letters' spacing,
 *  lettering drawn as strokes only its ink (GLYPH_GAP_SHARE). */
const TEXT_GAP_SHARE = 0.5;
export const GLYPH_GAP_SHARE = 0.35;
export function gapLabelTest(boxes: readonly LabelBox[], share = TEXT_GAP_SHARE): ((ax: number, ay: number, bx: number, by: number) => boolean) | undefined {
  const keep = boxes.filter((b) => {
    const s = b.str.trim();
    return s.length > 0 && s.length <= MAX_LABEL_CHARS && /^[A-Z0-9"'\-/.]+$/i.test(s) && Math.max(b.x1 - b.x0, b.y1 - b.y0) <= MAX_LABEL_PX;
  });
  if (!keep.length) return undefined;
  const bush = new Flatbush(keep.length);
  for (const b of keep) bush.add(b.x0, b.y0, b.x1, b.y1);
  bush.finish();
  return (ax, ay, bx, by) => {
    const L = Math.hypot(bx - ax, by - ay);
    if (L < 4) return false;
    const ux = (bx - ax) / L, uy = (by - ay) / L, mx = (ax + bx) / 2, my = (ay + by) / 2;
    for (const i of bush.search(mx - 1.5, my - 1.5, mx + 1.5, my + 1.5)) {
      const b = keep[i];
      // the box's extent along the gap, and its centre's offset across the line
      const cs = [[b.x0, b.y0], [b.x1, b.y0], [b.x0, b.y1], [b.x1, b.y1]].map(([x, y]) => (x - ax) * ux + (y - ay) * uy);
      const along = Math.max(...cs) - Math.min(...cs);
      const cx = (b.x0 + b.x1) / 2, cy = (b.y0 + b.y1) / 2;
      const across = Math.abs((cx - ax) * -uy + (cy - ay) * ux);
      const half = Math.abs((b.x1 - b.x0) * uy) / 2 + Math.abs((b.y1 - b.y0) * ux) / 2;   // half the box across the line
      if (along >= share * L && across <= Math.max(3, half)) return true;
    }
    return false;
  };
}

/** Image px: the longest stroke of a letter drawn as lines (CAD text exported as SHX strokes, its curves as chords). */
const GLYPH_STROKE_PX = 6;
/** Image px: how close two strokes' ends come within one letter. */
const GLYPH_JOIN_PX = 3;
/** Image px: the space between two letters of one word. */
const GLYPH_WORD_PX = 4;
/** Fewer strokes than this are a tick or a dot, not lettering. */
const GLYPH_MIN_STROKES = 6;
/** Image px: lettering is one line of text this tall at most; a hatch or stipple filling a drawn object
 *  (Bristol PA's dumpster enclosure, which the fence meets) is broader both ways. */
const GLYPH_HEIGHT_PX = 24;

/** The boxes of lettering drawn as strokes among segments `ids`: short strokes (at most GLYPH_STROKE_PX)
 *  whose ends meet make letters, letters within GLYPH_WORD_PX make a word, and a word of at least
 *  GLYPH_MIN_STROKES strokes no more than MAX_LABEL_PX long and GLYPH_HEIGHT_PX tall is a label box. A
 *  long curve drawn as chords (a contour) is too long to be one, a stipple filling an object too broad. */
export function strokeGlyphBoxes(segs: ArrayLike<number>, ids: readonly number[]): LabelBox[] {
  const short = ids.filter((k) => Math.hypot(segs[k * 4 + 2] - segs[k * 4], segs[k * 4 + 3] - segs[k * 4 + 1]) <= GLYPH_STROKE_PX);
  if (short.length < GLYPH_MIN_STROKES) return [];
  const parent = short.map((_, i) => i);
  const find = (i: number): number => { while (parent[i] !== i) { parent[i] = parent[parent[i]]; i = parent[i]; } return i; };
  const join = (i: number, j: number) => { const a = find(i), b = find(j); if (a !== b) parent[a] = b; };
  // letters: strokes whose ends meet (few strokes near one gap, so pairwise)
  for (let i = 0; i < short.length; i++) for (let j = i + 1; j < short.length; j++) {
    const a = short[i], b = short[j];
    outer: for (let e = 0; e < 2; e++) for (let f = 0; f < 2; f++) {
      if (Math.hypot(segs[a * 4 + e * 2] - segs[b * 4 + f * 2], segs[a * 4 + e * 2 + 1] - segs[b * 4 + f * 2 + 1]) <= GLYPH_JOIN_PX) { join(i, j); break outer; }
    }
  }
  const box = (members: number[]) => {
    let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
    for (const i of members) { const k = short[i]; x0 = Math.min(x0, segs[k * 4], segs[k * 4 + 2]); y0 = Math.min(y0, segs[k * 4 + 1], segs[k * 4 + 3]); x1 = Math.max(x1, segs[k * 4], segs[k * 4 + 2]); y1 = Math.max(y1, segs[k * 4 + 1], segs[k * 4 + 3]); }
    return { x0, y0, x1, y1, count: members.length };
  };
  const groups = new Map<number, number[]>();
  short.forEach((_, i) => { const r = find(i); (groups.get(r) ?? groups.set(r, []).get(r)!).push(i); });
  const letters = [...groups.values()].map(box).filter((b) => b.count >= 2 && Math.max(b.x1 - b.x0, b.y1 - b.y0) <= MAX_LABEL_PX / 2);
  // words: letters within GLYPH_WORD_PX of each other
  const up = letters.map((_, i) => i);
  const root = (i: number): number => { while (up[i] !== i) { up[i] = up[up[i]]; i = up[i]; } return i; };
  for (let i = 0; i < letters.length; i++) for (let j = i + 1; j < letters.length; j++) {
    const b = letters[i], o = letters[j];
    if (Math.max(o.x0 - b.x1, b.x0 - o.x1) <= GLYPH_WORD_PX && Math.max(o.y0 - b.y1, b.y0 - o.y1) <= GLYPH_WORD_PX) { const a = root(i), c = root(j); if (a !== c) up[a] = c; }
  }
  const words = new Map<number, { x0: number; y0: number; x1: number; y1: number; count: number }>();
  letters.forEach((b, i) => {
    const r = root(i), w = words.get(r) ?? { x0: Infinity, y0: Infinity, x1: -Infinity, y1: -Infinity, count: 0 };
    w.x0 = Math.min(w.x0, b.x0); w.y0 = Math.min(w.y0, b.y0); w.x1 = Math.max(w.x1, b.x1); w.y1 = Math.max(w.y1, b.y1); w.count += b.count;
    words.set(r, w);
  });
  const out: LabelBox[] = [];
  for (const b of words.values()) if (b.count >= GLYPH_MIN_STROKES && Math.max(b.x1 - b.x0, b.y1 - b.y0) <= MAX_LABEL_PX && Math.min(b.x1 - b.x0, b.y1 - b.y0) <= GLYPH_HEIGHT_PX) out.push({ x0: b.x0, y0: b.y0, x1: b.x1, y1: b.y1, str: "glyph" });
  return out;
}

/** A gap test for lettering drawn as strokes, not text — Johns Creek GA's "SS" breaking its existing
 *  sanitary sewer is a cluster of 1–4 px chords and no text at all; a cleanout's circle drawn on the line
 *  reads the same way. Looked for only around the gap asked about (a sheet can carry a hundred thousand
 *  chords), among the strokes `inBox` returns; a glyph box's ink must cover GLYPH_GAP_SHARE of the gap,
 *  less than a text box, which carries its letters' spacing. */
export function glyphGapTest(segs: ArrayLike<number>, inBox: (x0: number, y0: number, x1: number, y1: number) => number[]): (ax: number, ay: number, bx: number, by: number) => boolean {
  return (ax, ay, bx, by) => {
    const L = Math.hypot(bx - ax, by - ay);
    if (L < 4 || L > 2 * MAX_LABEL_PX) return false;
    const r = MAX_LABEL_PX / 2;
    const ids = inBox(Math.min(ax, bx) - r, Math.min(ay, by) - r, Math.max(ax, bx) + r, Math.max(ay, by) + r);
    const boxes = strokeGlyphBoxes(segs, ids);
    return boxes.length ? gapLabelTest(boxes, GLYPH_GAP_SHARE)!(ax, ay, bx, by) : false;
  };
}

/** Either test says the gap is a label's. */
export function eitherGapTest(...tests: (((ax: number, ay: number, bx: number, by: number) => boolean) | null | undefined)[]): ((ax: number, ay: number, bx: number, by: number) => boolean) | undefined {
  const live = tests.filter((t): t is (ax: number, ay: number, bx: number, by: number) => boolean => !!t);
  if (!live.length) return undefined;
  return live.length === 1 ? live[0] : (ax, ay, bx, by) => live.some((t) => t(ax, ay, bx, by));
}
