// Ported from Kentucky AI research opentakeoff/web/src/lib/linear/band.ts @ e019c60 (Apache-2.0, (c) Kentucky AI). Provenance: untagged.
// A heavy line drawn as a shape. CAD exports a wide polyline either as its
// closed outline (Tinker AFB IWCS C-sheet's new COMM trench: a 10 px strip,
// one closed subpath, both long sides 10 px apart) or as a mesh of stroked
// triangles (h59 chiller addition's 6' fence: a 14 px band, every triangle a
// closed figure with one edge on each face of the band). The person sees one
// thick line and clicks it; walking either face, or the triangle edges, gets
// the run wrong (the outline twice over, or a zig-zag). This finds the band
// under the click and builds the walkable centerline of every band drawn
// like it, so "like this line" measures what the person sees.
//
// A band is two parallel strokes `w` apart (BAND_MIN_PX..BAND_MAX_PX) whose
// strip between them is enclosed by the figures they belong to: a point a
// quarter of the way across lies inside the closed subpath of the near face,
// and one three quarters across inside the closed subpath of the far face.
// Two loose parallel lines — a double-line wall drawn as separate strokes, a
// road's two edges — are not a band: neither is a closed figure.
//
// Pure, React-free; shared by the canvas Trace tool and MCP trace_run through
// exemplar.ts.
import Flatbush from "flatbush";
import type { SubPath } from "../oneclick.ts";

/** Image px. Under 3 px a heavy line is drawn as a stroke; over 18 px
 *  (1/8" of paper at 144 dpi) a strip is a drawn object — a 4 ft walk at
 *  1"=20' is 29 px — not a line. */
export const BAND_MIN_PX = 3;
export const BAND_MAX_PX = 18;
/** Where the sheet's scale is known, a hollow band (one closed, unfilled
 *  outline) may be wider: up to BAND_MAX_FT across at that scale, within
 *  BAND_MAX_SCALED_PX. Tinker AFB's 2 ft COMM trench is a 10 px strip on its
 *  1"=30' C-104 and a 29 px one on the 1"=10' enlarged plan (sheet 7); a 4 ft
 *  walk is still a drawn object at any scale. Wider than BAND_MAX_PX it must
 *  also run at least WIDE_BAND_MIN_RATIO widths long — a 2 ft × 3 ft pad's
 *  outline is not a line. */
export const BAND_MAX_FT = 2.5;
export const BAND_MAX_SCALED_PX = 40;
const WIDE_BAND_MIN_RATIO = 4;
/** The widest band at a sheet scale of `ftPerPx` (unknown: BAND_MAX_PX). */
export function bandMaxPxAt(ftPerPx: number | null | undefined): number {
  return ftPerPx && ftPerPx > 0 ? Math.min(BAND_MAX_SCALED_PX, Math.max(BAND_MAX_PX, BAND_MAX_FT / ftPerPx)) : BAND_MAX_PX;
}
/** Faces within 3° of parallel: a short arm's coordinates rounded to the
 *  PDF's precision tilt it a degree or so; both ends must still sit at the
 *  band's width (WIDTH_TOL_*), which is the test that matters. */
const PARALLEL_SIN = Math.sin(3 * Math.PI / 180);
/** A band's two faces stay this close to its width (px, and share of it). */
const WIDTH_TOL_PX = 1, WIDTH_TOL_SHARE = 0.12;
/** A square end: a stroke across the band (within this of perpendicular)
 *  joining both faces' ends. */
const CAP_DEG = 25;
const CAP_REACH_PX = 2;
/** Two bands nearer the click than each other by no more than this are under it alike. */
const TIE_PX = 0.5;
/** A figure ending this close to its start is closed. */
const CLOSE_PX = 0.5;

export interface BandInk {
  segs: readonly number[];
  subpaths?: readonly SubPath[] | null;
  /** The widest hollow band on this sheet (bandMaxPxAt its scale); BAND_MAX_PX when unset. */
  bandMaxPx?: number;
  /** Stroke luminance per segment (0 black – 255 white), when known: of two bands under a click, the darker is seen. */
  lum?: ArrayLike<number> | null;
}

export function subpathOf(subpaths: readonly SubPath[], seg: number): SubPath | null {
  let lo = 0, hi = subpaths.length - 1;
  while (lo <= hi) {
    const mid = (lo + hi) >> 1;
    const sp = subpaths[mid];
    if (seg < sp.i0) hi = mid - 1;
    else if (seg >= sp.i1) lo = mid + 1;
    else return sp;
  }
  return null;
}

/** Fill luminance (0 black – 255 white) at or under which a filled figure
 *  is drawn ink. A band made of several figures (a triangle mesh) or of a
 *  fill-only figure must be this dark: LAMBDA C-101's pale paving tints (fill
 *  lum 179 and 214) are meshes of filled-and-stroked triangles too, and their
 *  parallel edges are not a line. A mid grey is ink: Bryan TX SP25-027's
 *  proposed 15" storm drain is a lum-136 mesh of dashes. A band that is one
 *  stroked outline (Tinker's COMM strip) needs no fill. */
export const FILL_BAND_MAX_LUM = 160;
const SEG_FILLONLY = 4;   // oneclick.ts's flag

/** (x, y) inside the closed figure segment `seg` belongs to (even-odd). */
function insideOwnFigure(ink: BandInk, seg: number, x: number, y: number): boolean {
  const sp = ink.subpaths ? subpathOf(ink.subpaths, seg) : null;
  if (!sp || x < sp.x0 || x > sp.x1 || y < sp.y0 || y > sp.y1) return false;
  const s = ink.segs;
  // closed by a closepath, or drawn back onto its own start (`closed` records only the former)
  if (!sp.closed && Math.hypot(s[(sp.i1 - 1) * 4 + 2] - s[sp.i0 * 4], s[(sp.i1 - 1) * 4 + 3] - s[sp.i0 * 4 + 1]) > CLOSE_PX) return false;
  let inside = false;
  for (let k = sp.i0; k < sp.i1; k++) {
    const xi = s[k * 4], yi = s[k * 4 + 1], xj = s[k * 4 + 2], yj = s[k * 4 + 3];
    if ((yi > y) !== (yj > y) && x < ((xj - xi) * (y - yi)) / (yj - yi) + xi) inside = !inside;
  }
  // a figure whose last point is not its first closes implicitly
  const xa = s[(sp.i1 - 1) * 4 + 2], ya = s[(sp.i1 - 1) * 4 + 3], xb = s[sp.i0 * 4], yb = s[sp.i0 * 4 + 1];
  if (xa !== xb || ya !== yb) {
    if ((ya > y) !== (yb > y) && x < ((xb - xa) * (y - ya)) / (yb - ya) + xa) inside = !inside;
  }
  return inside;
}

interface Pair { /** signed offset of b from a's line at a's lo/hi along-stations */ o0: number; o1: number; lo: number; hi: number; ux: number; uy: number; nx: number; ny: number; ax: number; ay: number }

/** `b` as the far face of a band whose near face is `a`: parallel, every
 *  overlapping point `w`±tol across (any width in range when `w` is 0), and
 *  the strip between them enclosed by both faces' figures. */
function facePair(ink: BandInk, a: number, b: number, w: number): Pair | null {
  const s = ink.segs;
  const ax = s[a * 4], ay = s[a * 4 + 1], La = Math.hypot(s[a * 4 + 2] - ax, s[a * 4 + 3] - ay);
  if (La < 1e-6) return null;
  const ux = (s[a * 4 + 2] - ax) / La, uy = (s[a * 4 + 3] - ay) / La, nx = -uy, ny = ux;
  const bx1 = s[b * 4], by1 = s[b * 4 + 1], bx2 = s[b * 4 + 2], by2 = s[b * 4 + 3];
  const Lb = Math.hypot(bx2 - bx1, by2 - by1);
  if (Lb < 1e-6) return null;
  if (Math.abs(((bx2 - bx1) * nx + (by2 - by1) * ny) / Lb) > PARALLEL_SIN) return null;
  const t1 = (bx1 - ax) * ux + (by1 - ay) * uy, t2 = (bx2 - ax) * ux + (by2 - ay) * uy;
  const q1 = (bx1 - ax) * nx + (by1 - ay) * ny, q2 = (bx2 - ax) * nx + (by2 - ay) * ny;
  const lo = Math.max(0, Math.min(t1, t2)), hi = Math.min(La, Math.max(t1, t2));
  const at = (t: number) => (Math.abs(t2 - t1) < 1e-9 ? q1 : q1 + (q2 - q1) * (t - t1) / (t2 - t1));
  const o0 = at(lo), o1 = at(hi);
  if (Math.sign(o0) !== Math.sign(o1) || !o0) return null;
  const width = (Math.abs(o0) + Math.abs(o1)) / 2;
  if (w) {
    const tol = Math.max(WIDTH_TOL_PX, WIDTH_TOL_SHARE * w);
    if (Math.abs(Math.abs(o0) - w) > tol || Math.abs(Math.abs(o1) - w) > tol) return null;
  } else if (width < BAND_MIN_PX || width > (ink.bandMaxPx ?? BAND_MAX_PX) || Math.abs(Math.abs(o0) - Math.abs(o1)) > WIDTH_TOL_PX) return null;
  if (hi - lo < Math.max(2 * width, 6)) return null;
  const fa = ink.subpaths ? subpathOf(ink.subpaths, a) : null, fb = ink.subpaths ? subpathOf(ink.subpaths, b) : null;
  if (!fa || !fb) return null;
  // wider than a fixed-width band only as one hollow outline, and a long one
  if (width > BAND_MAX_PX + WIDTH_TOL_PX && (fa !== fb || fa.flags & SEG_FILLONLY || hi - lo < WIDE_BAND_MIN_RATIO * width)) return null;
  if ((fa !== fb || fa.flags & SEG_FILLONLY) && (fa.fillLum > FILL_BAND_MAX_LUM || fb.fillLum > FILL_BAND_MAX_LUM)) return null;
  const tm = (lo + hi) / 2, om = at(tm);
  const px = ax + ux * tm, py = ay + uy * tm;
  if (!insideOwnFigure(ink, a, px + nx * om * 0.25, py + ny * om * 0.25)) return null;
  if (!insideOwnFigure(ink, b, px + nx * om * 0.75, py + ny * om * 0.75)) return null;
  return { o0, o1, lo, hi, ux, uy, nx, ny, ax, ay };
}

function bushOver(segs: readonly number[], ids: readonly number[]): Flatbush | null {
  if (!ids.length) return null;
  const bush = new Flatbush(ids.length);
  for (const k of ids) {
    const x1 = segs[k * 4], y1 = segs[k * 4 + 1], x2 = segs[k * 4 + 2], y2 = segs[k * 4 + 3];
    bush.add(Math.min(x1, x2), Math.min(y1, y2), Math.max(x1, x2), Math.max(y1, y2));
  }
  bush.finish();
  return bush;
}

/** The band a click at (x, y) is inside, if any: the nearest face stroke
 *  within `reach` whose partner face (`same` pen, layer, luminance) makes a
 *  band with the click between the two faces (or on one), and its width. A
 *  solid band beats a thinner line drawn inside it — black on a black band,
 *  that line cannot be seen (h59's fence carries one); a hollow one does not. `query` lists strokes
 *  whose bboxes meet a box. */
export function bandUnder(ink: BandInk, query: (x0: number, y0: number, x1: number, y1: number) => number[], x: number, y: number, reach: number,
  same: (a: number, b: number) => boolean): { seg: number; width: number } | null {
  if (!ink.subpaths?.length) return null;
  const s = ink.segs;
  const dist = (k: number) => {
    const x1 = s[k * 4], y1 = s[k * 4 + 1], dx = s[k * 4 + 2] - x1, dy = s[k * 4 + 3] - y1, L2 = dx * dx + dy * dy || 1;
    const t = Math.max(0, Math.min(1, ((x - x1) * dx + (y - y1) * dy) / L2));
    return Math.hypot(x - x1 - t * dx, y - y1 - t * dy);
  };
  const maxPx = ink.bandMaxPx ?? BAND_MAX_PX, r = reach + maxPx;
  const near = query(x - r, y - r, x + r, y + r).filter((k) => dist(k) <= r).sort((p, q) => dist(p) - dist(q));
  let best: { seg: number; width: number; d: number; lum: number } | null = null;
  const lumOf = (k: number) => (ink.lum?.length ? ink.lum[k] : 0);
  for (const a of near) {
    if (best && dist(a) > best.d + TIE_PX) break;
    const x1 = s[a * 4], y1 = s[a * 4 + 1], x2 = s[a * 4 + 2], y2 = s[a * 4 + 3], m = maxPx + 1;
    for (const b of query(Math.min(x1, x2) - m, Math.min(y1, y2) - m, Math.max(x1, x2) + m, Math.max(y1, y2) + m)) {
      if (b === a || !same(a, b)) continue;
      const p = facePair(ink, a, b, 0);
      if (!p) continue;
      const w = (Math.abs(p.o0) + Math.abs(p.o1)) / 2;
      // the click lies across the strip (or on a face) and along the pair's overlap
      const t = (x - p.ax) * p.ux + (y - p.ay) * p.uy, q = ((x - p.ax) * p.nx + (y - p.ay) * p.ny) * Math.sign(p.o0);
      if (t < p.lo - w / 2 || t > p.hi + w / 2 || q < -reach || q > w + reach) continue;
      // a hollow band (one closed outline, unfilled) shows the lines drawn inside it: a click nearer
      // one of those than the face it found is on that line (Tinker C-104's silt fence runs down the
      // middle of the COMM strip). A solid band (a dark mesh or a filled polygon) hides them.
      const fa = subpathOf(ink.subpaths!, a)!, fb = subpathOf(ink.subpaths!, b)!;
      if (fa === fb && !(fa.flags & SEG_FILLONLY)) {
        const da = dist(a);
        // a line running along inside the strip — not a glyph (linetype text is often stroked letters)
        // and not a line crossing it (another utility passing under the trench)
        // and down the strip's middle half: a line hugging a face is the strip's own drawing (VA589
        // AE103's existing gutter, a 8.6 px outline with its lip drawn 1.2 px inside the back face)
        const innerMin = Math.max(3 * w, 30);
        const along = (k: number) => {
          const dx = s[k * 4 + 2] - s[k * 4], dy = s[k * 4 + 3] - s[k * 4 + 1], L = Math.hypot(dx, dy);
          if (L < innerMin || Math.abs((dx * p.ux + dy * p.uy) / L) < Math.cos(20 * Math.PI / 180)) return false;
          const across = (((s[k * 4] + s[k * 4 + 2]) / 2 - p.ax) * p.nx + ((s[k * 4 + 1] + s[k * 4 + 3]) / 2 - p.ay) * p.ny) * Math.sign(p.o0);
          return across >= 0.25 * w && across <= 0.75 * w;
        };
        if (near.some((k) => (k < fa.i0 || k >= fa.i1) && dist(k) < da - 0.5 && along(k))) continue;
      }
      // inside the strip the click is on the band; outside it, only as near as the face itself. Of two
      // bands the click is on alike, the darker is what shows: Indian Trail NC's car wash wall is a black
      // mesh with the building's near-white (lum 235) footprint outline drawn on it, a band of its own
      // (a click on a face is on both, within TIE_PX)
      const d = q >= 0 && q <= w ? 0 : dist(a), lum = lumOf(a);
      const tie = best && Math.abs(d - best.d) <= TIE_PX;
      if (!best || (!tie && d < best.d) || (tie && (lum < best.lum || (lum === best.lum && (d < best.d || (d === best.d && w < best.width)))))) best = { seg: a, width: Math.round(w * 4) / 4, d, lum };
    }
  }
  return best && { seg: best.seg, width: best.width };
}

/** The centerlines of every band `w` wide drawn by the candidate strokes:
 *  one midline per face pair over their overlap, carried on by w/2 at each
 *  end into a corner or a joining band, but not past a square cap. Returns
 *  flat x1,y1,x2,y2 segments (duplicates and overlaps not yet merged) and the
 *  face pair each came from; from `curveFrom` on, the chords round a mesh
 *  band's bends (meshCurvePieces), already joined end to end. `hidden` are
 *  the strokes drawn like the candidates but hidden under a later fill: one
 *  is no face, but it still caps a band whose end goes under (Bryan TX
 *  SP25-027's 15" storm drain ends square inside the grate inlet drawn over
 *  it — without its cap the centerline ran half the pipe's width on). */
export function bandCenterlines(ink: BandInk, candidates: readonly number[], w: number, hidden: readonly number[] = []): { segs: number[]; origin: number[][]; curveFrom: number } {
  const s = ink.segs, out: number[] = [], origin: number[][] = [];
  const bush = bushOver(s, candidates);
  if (!bush || !w) return { segs: out, origin, curveFrom: 0 };
  const m = w + Math.max(WIDTH_TOL_PX, WIDTH_TOL_SHARE * w) + 1;
  const near = (x: number, y: number, r: number) => bush.search(x - r, y - r, x + r, y + r).map((i) => candidates[i]);
  const hiddenBush = bushOver(s, hidden);
  const capsNear = (x: number, y: number, r: number) => {
    const out = near(x, y, r);
    if (hiddenBush) for (const i of hiddenBush.search(x - r, y - r, x + r, y + r)) out.push(hidden[i]);
    return out;
  };
  const capAt = (p: number[], q: number[], nx: number, ny: number) => {
    for (const c of capsNear(p[0], p[1], CAP_REACH_PX)) {
      const x1 = s[c * 4], y1 = s[c * 4 + 1], x2 = s[c * 4 + 2], y2 = s[c * 4 + 3], L = Math.hypot(x2 - x1, y2 - y1);
      if (L < 0.7 * w || L > 1.5 * w) continue;
      if (Math.abs(((x2 - x1) * nx + (y2 - y1) * ny) / L) < Math.cos(CAP_DEG * Math.PI / 180)) continue;   // across the strip, within CAP_DEG
      const d = (x: number, y: number, r: number[]) => Math.hypot(x - r[0], y - r[1]) <= CAP_REACH_PX;
      if ((d(x1, y1, p) && d(x2, y2, q)) || (d(x1, y1, q) && d(x2, y2, p))) return true;
    }
    return false;
  };
  for (const a of candidates) {
    const x1 = s[a * 4], y1 = s[a * 4 + 1], x2 = s[a * 4 + 2], y2 = s[a * 4 + 3];
    if (Math.hypot(x2 - x1, y2 - y1) < 2 * w) continue;
    for (const i of bush.search(Math.min(x1, x2) - m, Math.min(y1, y2) - m, Math.max(x1, x2) + m, Math.max(y1, y2) + m)) {
      const b = candidates[i];
      if (b <= a) continue;   // each pair once
      const p = facePair(ink, a, b, w);
      if (!p) continue;
      const station = (x: number, y: number) => (x - p.ax) * p.ux + (y - p.ay) * p.uy;
      const endNear = (k: number, t: number) => {
        const e0 = [s[k * 4], s[k * 4 + 1]], e1 = [s[k * 4 + 2], s[k * 4 + 3]];
        return Math.abs(station(e0[0], e0[1]) - t) <= Math.abs(station(e1[0], e1[1]) - t) ? e0 : e1;
      };
      const end = (t: number, o: number, dir: number) => {
        // a cap cut across the strip at a skew (Tinker sheet 7's COMM trench ends square to the
        // sheet, 18° off square to the strip) joins the two faces' own ends: the line ends at its middle
        const ea = endNear(a, t), eb = endNear(b, t);
        if (Math.abs(station(ea[0], ea[1]) - t) <= w && Math.abs(station(eb[0], eb[1]) - t) <= w && capAt(ea, eb, p.nx, p.ny)) return [(ea[0] + eb[0]) / 2, (ea[1] + eb[1]) / 2];
        const fx = p.ax + p.ux * t, fy = p.ay + p.uy * t;
        const far = [fx + p.nx * o, fy + p.ny * o];
        const ext = capAt([fx, fy], far, p.nx, p.ny) ? 0 : (w / 2) * dir;
        return [fx + p.nx * o / 2 + p.ux * ext, fy + p.ny * o / 2 + p.uy * ext];
      };
      const e0 = end(p.lo, p.o0, -1), e1 = end(p.hi, p.o1, 1);
      out.push(e0[0], e0[1], e1[0], e1[1]);
      origin.push([a, b]);
    }
  }
  // the bends' chords follow; they are already one polyline per bend, not to be merged with the pairs' midlines
  const curveFrom = origin.length;
  meshCurvePieces(ink, candidates, w, out, origin);
  return { segs: out, origin, curveFrom };
}

/** Where a triangle-mesh band bends, its triangles are short — each face
 *  edge a few px, under the face-pair overlap a midline needs — so no face
 *  pair forms and the centerline would stop at the bend (Ramsey 16182 C101's
 *  purple curb, a 3.8 px mesh round its R3.67' returns). In a strip each
 *  triangle has one edge on a face and two crossing the band, and the
 *  midpoint of an edge between the faces lies on the centerline: the piece
 *  between a short triangle's two crossing-edge midpoints is the centerline
 *  through it (half its face edge long, so a strip sums to its mean face
 *  length). Consecutive triangles share a crossing edge, so the pieces join
 *  end to end. Triangles with a face edge long enough for a pair are left to
 *  the face pairs. Appends to `out` / `origin`. */
function meshCurvePieces(ink: BandInk, candidates: readonly number[], w: number, out: number[], origin: number[][]): void {
  const figures = ink.subpaths;
  if (!figures?.length) return;
  const s = ink.segs, seen = new Set<SubPath>();
  const tol = Math.max(WIDTH_TOL_PX, WIDTH_TOL_SHARE * w), shortFace = Math.max(2 * w, 6);
  const pieces: Piece[] = [];
  // the mesh's triangles, once each (a fill and its stroke draw the same triangle twice)
  const vk = (q: number[]) => `${Math.round(q[0] * 20)},${Math.round(q[1] * 20)}`;
  const ek = (a: number[], b: number[]) => [vk(a), vk(b)].sort().join("|");
  const tris = new Map<string, { v: number[][]; ids: number[] }>();
  for (const k of candidates) {
    const sp = subpathOf(figures, k);
    if (!sp || seen.has(sp)) continue;
    seen.add(sp);
    const v: number[][] = [];
    for (let i = sp.i0; i < sp.i1; i++) for (const e2 of [0, 1]) {
      const x = s[i * 4 + e2 * 2], y = s[i * 4 + e2 * 2 + 1];
      if (!v.some((q) => Math.hypot(q[0] - x, q[1] - y) < 0.05)) v.push([x, y]);
    }
    if (v.length !== 3) continue;
    const key = v.map(vk).sort().join(";"), ids: number[] = [];
    for (let i = sp.i0; i < sp.i1; i++) ids.push(i);
    const had = tris.get(key);
    if (had) had.ids.push(...ids); else tris.set(key, { v, ids });
  }
  // an edge two triangles share crosses the strip; a face edge belongs to one
  const edgeUse = new Map<string, number>();
  for (const { v } of tris.values()) for (let e2 = 0; e2 < 3; e2++) { const k2 = ek(v[e2], v[(e2 + 1) % 3]); edgeUse.set(k2, (edgeUse.get(k2) ?? 0) + 1); }
  for (const { v, ids } of tris.values()) {
    const shared = [0, 1, 2].filter((e2) => (edgeUse.get(ek(v[e2], v[(e2 + 1) % 3])) ?? 0) >= 2);
    let face = shared.length === 2 ? [0, 1, 2].find((e2) => !shared.includes(e2))! : -1;
    // the face edge: the one its opposite vertex stands a band's width off
    const err = (e2: number) => {
      const a = v[e2], b = v[(e2 + 1) % 3], c = v[(e2 + 2) % 3], L = Math.hypot(b[0] - a[0], b[1] - a[1]);
      return L < 1e-6 ? Infinity : Math.abs(Math.abs((b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])) / L - w);
    };
    if (face < 0) { let bestErr = Infinity; for (let e2 = 0; e2 < 3; e2++) { const r = err(e2); if (r < bestErr) { bestErr = r; face = e2; } } }
    if (face < 0 || err(face) > 2 * tol) continue;
    const a = v[face], b = v[(face + 1) % 3], c = v[(face + 2) % 3];
    if (Math.hypot(b[0] - a[0], b[1] - a[1]) >= shortFace) continue;   // a face pair measures it
    pieces.push({ p: [(a[0] + c[0]) / 2, (a[1] + c[1]) / 2], q: [(b[0] + c[0]) / 2, (b[1] + c[1]) / 2], ids });
  }
  // the pieces chained end to end (a triangle drawn twice gives the same piece twice: kept once),
  // each chain simplified to chords within MESH_CHORD_PX of it — a walkable polyline round the bend
  const key = (pt: number[]) => `${Math.round(pt[0] * 20)},${Math.round(pt[1] * 20)}`;
  const uniq = new Map<string, Piece>();
  for (const pc of pieces) { const k1 = `${key(pc.p)}|${key(pc.q)}`, k2 = `${key(pc.q)}|${key(pc.p)}`; if (!uniq.has(k1) && !uniq.has(k2)) uniq.set(k1, pc); else (uniq.get(k1) ?? uniq.get(k2))!.ids.push(...pc.ids); }
  const list = [...uniq.values()], at = new Map<string, number[]>();
  list.forEach((pc, i) => { for (const e of [pc.p, pc.q]) (at.get(key(e)) ?? at.set(key(e), []).get(key(e))!).push(i); });
  const used = new Uint8Array(list.length);
  for (let i = 0; i < list.length; i++) {
    if (used[i]) continue;
    used[i] = 1;
    const pts = [list[i].p, list[i].q], ids = [...list[i].ids];
    for (const dir of [1, 0]) {   // grow from the q end, then from the p end
      for (;;) {
        const end = dir ? pts[pts.length - 1] : pts[0];
        const nxt = (at.get(key(end)) ?? []).find((j) => !used[j]);
        if (nxt == null) break;
        used[nxt] = 1; ids.push(...list[nxt].ids);
        const o = key(list[nxt].p) === key(end) ? list[nxt].q : list[nxt].p;
        if (dir) pts.push(o); else pts.unshift(o);
      }
    }
    const simple = simplify(pts, MESH_CHORD_PX);
    for (let k = 0; k + 1 < simple.length; k++) { out.push(simple[k][0], simple[k][1], simple[k + 1][0], simple[k + 1][1]); origin.push(ids); }
  }
}
interface Piece { p: number[]; q: number[]; ids: number[] }
/** A chained bend's chords stay this close to it (px): a 26 px return's chords run ~7 px. */
const MESH_CHORD_PX = 0.25;
/** Douglas–Peucker. */
function simplify(pts: number[][], eps: number): number[][] {
  if (pts.length < 3) return pts;
  const [a, b] = [pts[0], pts[pts.length - 1]], L = Math.hypot(b[0] - a[0], b[1] - a[1]);
  let worst = -1, wd = 0;
  for (let i = 1; i < pts.length - 1; i++) {
    const d = L < 1e-9 ? Math.hypot(pts[i][0] - a[0], pts[i][1] - a[1]) : Math.abs((b[0] - a[0]) * (pts[i][1] - a[1]) - (b[1] - a[1]) * (pts[i][0] - a[0])) / L;
    if (d > wd) { wd = d; worst = i; }
  }
  if (wd <= eps) return [a, b];
  return [...simplify(pts.slice(0, worst + 1), eps).slice(0, -1), ...simplify(pts.slice(worst), eps)];
}

/** Midlines of separate band pieces that meet at an angle (strips joined end
 *  to end, each carried on by w/2) cross or fall short instead of sharing a
 *  point; the walk would go to one end and double back to the other. Each
 *  pair of ends within `w` of one another, on lines more than 5° apart, moves
 *  to where the two lines cross when that point is within `w` of both.
 *  Mutates `segs` (flat x1,y1,x2,y2). */
export function snapBandJoints(segs: number[], w: number): void {
  const n = segs.length >> 2;
  if (n < 2) return;
  const bush = new Flatbush(n * 2);
  for (let k = 0; k < n; k++) for (const e of [0, 1]) bush.add(segs[k * 4 + e * 2], segs[k * 4 + e * 2 + 1], segs[k * 4 + e * 2], segs[k * 4 + e * 2 + 1]);
  bush.finish();
  const orig = segs.slice();
  const sin5 = Math.sin(5 * Math.PI / 180);
  for (let i = 0; i < n * 2; i++) {
    const k = i >> 1, e = i & 1;
    const x = orig[k * 4 + e * 2], y = orig[k * 4 + e * 2 + 1];
    let best: { d: number; px: number; py: number; j: number } | null = null;
    for (const j of bush.search(x - w, y - w, x + w, y + w)) {
      const m = j >> 1, f = j & 1;
      if (m === k) continue;
      const xa = orig[k * 4], ya = orig[k * 4 + 1], dax = orig[k * 4 + 2] - xa, day = orig[k * 4 + 3] - ya;
      const xb = orig[m * 4], yb = orig[m * 4 + 1], dbx = orig[m * 4 + 2] - xb, dby = orig[m * 4 + 3] - yb;
      const cross = dax * dby - day * dbx, La = Math.hypot(dax, day), Lb = Math.hypot(dbx, dby);
      if (!La || !Lb || Math.abs(cross) / (La * Lb) < sin5) continue;
      const t = ((xb - xa) * dby - (yb - ya) * dbx) / cross;
      const px = xa + dax * t, py = ya + day * t;
      const xo = orig[m * 4 + f * 2], yo = orig[m * 4 + f * 2 + 1];
      const d = Math.max(Math.hypot(px - x, py - y), Math.hypot(px - xo, py - yo));
      if (d > w) continue;
      if (!best || d < best.d) best = { d, px, py, j };
    }
    if (best) { segs[k * 4 + e * 2] = best.px; segs[k * 4 + e * 2 + 1] = best.py; }
  }
}
