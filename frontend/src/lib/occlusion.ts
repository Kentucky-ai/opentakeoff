// Ported from Kentucky AI research opentakeoff/web/src/lib/occlusion.ts @ e019c60 (Apache-2.0, (c) Kentucky AI). Provenance: untagged.
// Strokes on the page that nobody can see: painted first, then covered by an
// opaque fill-only figure painted after them (a new-paving fill laid over the
// existing linework of a civil site plan — LAMBDA C-101's existing pavement
// edge runs on under the grey fill, welded to the fence the estimator is
// tracing). PDF paints in op order, so "after" is a higher segment index.
//
// A stroke segment is occluded when points beside it — 10%, 50% and 90% along,
// SIDE_PX to each side — all lie inside fills painted after it (even-odd over
// each fill path's subpaths, so a hole shows what is under it). The fills may
// be different figures: CAD exports tessellate one paving region into
// triangles (LAMBDA C-101's grey fill is filled-and-stroked triangles), and a
// line under the mesh crosses many of them. A stroke along a fill's outer
// edge has one side outside, so it stays visible; so does one only partly
// covered. Fills under 0.99 alpha never reach here (the extractor keeps washes
// out of `fillPaths`).
//
// Pure: segments in, one byte per segment out. Read by the "like this line"
// candidate set (linear/exemplar.ts), which must never walk a hidden line.
import Flatbush from "flatbush";
import type { SubPath } from "./oneclick.ts";

const SEG_CLIP = 2, SEG_FILLONLY = 4;   // oneclick.ts's flags (it imports this module)
const SIDE_PX = 1.5;
const ALONG = [0.1, 0.5, 0.9];
const ALL = (1 << (ALONG.length * 2)) - 1;
/** A fill this small (bbox area, px²) is a glyph, an arrowhead or a dot: it
 *  hides nothing a trace would follow, and there are thousands of them. */
const MIN_FILL_AREA_PX2 = 400;

type Ring = number[];   // x0,y0,x1,y1,… closed implicitly

function insideEvenOdd(rings: Ring[], x: number, y: number): boolean {
  let inside = false;
  for (const r of rings) {
    for (let i = 0, j = r.length - 2; i < r.length; j = i, i += 2) {
      const xi = r[i], yi = r[i + 1], xj = r[j], yj = r[j + 1];
      if ((yi > y) !== (yj > y) && x < ((xj - xi) * (y - yi)) / (yj - yi) + xi) inside = !inside;
    }
  }
  return inside;
}
/** `fillPaths` holds [i0, i1) segment ranges of opaque fill-only paths. */
export function occludedStrokes(segs: readonly number[], meta: Uint8Array, subpaths: readonly SubPath[], fillPaths: readonly number[]): Uint8Array {
  const n = meta.length;
  const out = new Uint8Array(n);
  if (!fillPaths.length || !n) return out;
  // only stroked segments can be hidden
  const strokeIds: number[] = [];
  for (let k = 0; k < n; k++) if (!(meta[k] & (SEG_CLIP | SEG_FILLONLY))) strokeIds.push(k);
  if (!strokeIds.length) return out;
  const bush = new Flatbush(strokeIds.length);
  for (const k of strokeIds) {
    const x1 = segs[k * 4], y1 = segs[k * 4 + 1], x2 = segs[k * 4 + 2], y2 = segs[k * 4 + 3];
    bush.add(Math.min(x1, x2), Math.min(y1, y2), Math.max(x1, x2), Math.max(y1, y2));
  }
  bush.finish();
  const covered = new Uint8Array(n);   // one bit per sample point beside the stroke
  let s = 0;   // subpaths are in segment order, like fillPaths
  for (let f = 0; f < fillPaths.length; f += 2) {
    const i0 = fillPaths[f], i1 = fillPaths[f + 1];
    while (s < subpaths.length && subpaths[s].i0 < i0) s++;
    const rings: Ring[] = [];
    let minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity;
    for (let t = s; t < subpaths.length && subpaths[t].i0 < i1; t++) {
      const sp = subpaths[t];
      const r: Ring = [];
      for (let k = sp.i0; k < sp.i1; k++) r.push(segs[k * 4], segs[k * 4 + 1]);
      r.push(segs[(sp.i1 - 1) * 4 + 2], segs[(sp.i1 - 1) * 4 + 3]);
      if (r.length >= 6) rings.push(r);
      minX = Math.min(minX, sp.x0); minY = Math.min(minY, sp.y0); maxX = Math.max(maxX, sp.x1); maxY = Math.max(maxY, sp.y1);
    }
    if (!rings.length || (maxX - minX) * (maxY - minY) < MIN_FILL_AREA_PX2) continue;
    for (const hit of bush.search(minX, minY, maxX, maxY)) {
      const k = strokeIds[hit];
      if (k >= i0 || covered[k] === ALL) continue;   // painted after the fill, or already hidden
      const x1 = segs[k * 4], y1 = segs[k * 4 + 1], x2 = segs[k * 4 + 2], y2 = segs[k * 4 + 3];
      const L = Math.hypot(x2 - x1, y2 - y1) || 1, nx = -(y2 - y1) / L * SIDE_PX, ny = (x2 - x1) / L * SIDE_PX;
      let bits = covered[k];
      for (let a = 0; a < ALONG.length; a++) {
        const px = x1 + (x2 - x1) * ALONG[a], py = y1 + (y2 - y1) * ALONG[a];
        for (let side = 0; side < 2; side++) {
          const bit = 1 << (a * 2 + side);
          if (bits & bit) continue;
          const sx = side ? px - nx : px + nx, sy = side ? py - ny : py + ny;
          if (sx >= minX && sx <= maxX && sy >= minY && sy <= maxY && insideEvenOdd(rings, sx, sy)) bits |= bit;
        }
      }
      covered[k] = bits;
    }
  }
  for (let k = 0; k < n; k++) if (covered[k] === ALL) out[k] = 1;
  return out;
}

/** White: a stroke this light, painted over a line, hides it (a CAD wipeout
 *  drawn as dense white hatch strokes — Tinker AFB sheet 7's title band). */
const WHITE_LUM = 250;
/** A white stroke within this angle of the line it covers is a highlight on
 *  that line (a hollow pipe's white core), not a wipeout across it. */
const WIPE_MIN_DEG = 20;
/** End probes march inward this far per step (image px); an end hidden by
 *  less than HIDDEN_MIN_PX is a line meeting a fill's edge. */
const STEP_PX = 1;
const HIDDEN_MIN_PX = 2;

/** The part of each stroke that shows where one or both of its ENDS run on
 *  under something painted later: an opaque fill, or white strokes crossing
 *  it. A site plan's gas line runs on past its viewport under the title
 *  band's wipeout (Tinker AFB IWCS sheet 7: 59 px of stroke under white
 *  hatch and a white mesh); the drawing shows it stopping at the band. A
 *  stroke covered only in its middle (a label's mask over a line) keeps its
 *  ends — the line visibly goes on. Strokes `occluded` wholly are left out.
 *
 *  Returns [k, t0, t1, …]: segment k shows from t0 to t1 of its length (t1
 *  ≤ t0 when nothing of it shows). Which hidden end a trace should stop at
 *  is the reader's call (exemplar.ts): an end that meets the next stroke of
 *  the same line is a mask over the line's middle, not where it ends. Pure. */
export function hiddenEnds(segs: readonly number[], meta: Uint8Array, lum: Uint8Array | null | undefined, subpaths: readonly SubPath[],
  fillPaths: readonly number[], occluded?: Uint8Array | null): number[] {
  const n = meta.length, out: number[] = [];
  if (!n) return out;
  // the opaque fills big enough to hide a line, by bounding box
  const fills: { i0: number; rings: Ring[] }[] = [], fbox: number[] = [];
  let s = 0;
  for (let f = 0; f < fillPaths.length; f += 2) {
    const i0 = fillPaths[f], i1 = fillPaths[f + 1];
    while (s < subpaths.length && subpaths[s].i0 < i0) s++;
    const rings: Ring[] = [];
    let minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity;
    for (let t = s; t < subpaths.length && subpaths[t].i0 < i1; t++) {
      const sp = subpaths[t], r: Ring = [];
      for (let k = sp.i0; k < sp.i1; k++) r.push(segs[k * 4], segs[k * 4 + 1]);
      r.push(segs[(sp.i1 - 1) * 4 + 2], segs[(sp.i1 - 1) * 4 + 3]);
      if (r.length >= 6) rings.push(r);
      minX = Math.min(minX, sp.x0); minY = Math.min(minY, sp.y0); maxX = Math.max(maxX, sp.x1); maxY = Math.max(maxY, sp.y1);
    }
    if (!rings.length || (maxX - minX) * (maxY - minY) < MIN_FILL_AREA_PX2) continue;
    fills.push({ i0, rings }); fbox.push(minX, minY, maxX, maxY);
  }
  // the white strokes, by bounding box grown by half their pen
  const whites: number[] = [];
  if (lum) for (let k = 0; k < n; k++) if (!(meta[k] & (SEG_CLIP | SEG_FILLONLY)) && lum[k] >= WHITE_LUM) whites.push(k);
  if (!fills.length && !whites.length) return out;
  const fbush = fills.length ? new Flatbush(fills.length) : null;
  if (fbush) { for (let i = 0; i < fills.length; i++) fbush.add(fbox[i * 4], fbox[i * 4 + 1], fbox[i * 4 + 2], fbox[i * 4 + 3]); fbush.finish(); }
  const half = (k: number) => Math.max(0.75, (meta[k] >> 4) / 2);
  const wbush = whites.length ? new Flatbush(whites.length) : null;
  if (wbush) {
    for (const k of whites) {
      const h = half(k), x1 = segs[k * 4], y1 = segs[k * 4 + 1], x2 = segs[k * 4 + 2], y2 = segs[k * 4 + 3];
      wbush.add(Math.min(x1, x2) - h, Math.min(y1, y2) - h, Math.max(x1, x2) + h, Math.max(y1, y2) + h);
    }
    wbush.finish();
  }
  const cosWipe = Math.cos(WIPE_MIN_DEG * Math.PI / 180);
  // is (x, y) beside stroke k (direction ux, uy) under something painted after k?
  const hidden = (k: number, ux: number, uy: number, x: number, y: number): boolean => {
    if (fbush) for (const f of fbush.search(x, y, x, y)) if (fills[f].i0 > k && insideEvenOdd(fills[f].rings, x, y)) return true;
    if (wbush) for (const w of wbush.search(x, y, x, y)) {
      const j = whites[w];
      if (j <= k) continue;
      const ax = segs[j * 4], ay = segs[j * 4 + 1], dx = segs[j * 4 + 2] - ax, dy = segs[j * 4 + 3] - ay, L2 = dx * dx + dy * dy;
      if (L2 < 1e-9 || Math.abs(dx * ux + dy * uy) / Math.sqrt(L2) > cosWipe) continue;
      const t = Math.max(0, Math.min(1, ((x - ax) * dx + (y - ay) * dy) / L2));
      if (Math.hypot(x - (ax + t * dx), y - (ay + t * dy)) <= half(j)) return true;
    }
    return false;
  };
  for (let k = 0; k < n; k++) {
    if (meta[k] & (SEG_CLIP | SEG_FILLONLY) || occluded?.[k]) continue;
    const x1 = segs[k * 4], y1 = segs[k * 4 + 1], x2 = segs[k * 4 + 2], y2 = segs[k * 4 + 3];
    const L = Math.hypot(x2 - x1, y2 - y1);
    if (L < 2 * HIDDEN_MIN_PX) continue;
    const ux = (x2 - x1) / L, uy = (y2 - y1) / L, nx = -uy * SIDE_PX, ny = ux * SIDE_PX;
    // both sides of the stroke, d px from (x1, y1), hidden
    const under = (d: number) => {
      const px = x1 + ux * d, py = y1 + uy * d;
      return hidden(k, ux, uy, px + nx, py + ny) && hidden(k, ux, uy, px - nx, py - ny);
    };
    let a = 0, b = L;
    if (under(STEP_PX / 2)) { a = STEP_PX / 2; while (a < L && under(a + STEP_PX)) a += STEP_PX; a += STEP_PX / 2; }
    if (under(L - STEP_PX / 2)) { b = L - STEP_PX / 2; while (b > a && under(b - STEP_PX)) b -= STEP_PX; b -= STEP_PX / 2; }
    if (a >= b) { out.push(k, 1, 0); continue; }   // hidden end to end
    if (a < HIDDEN_MIN_PX) a = 0;
    if (L - b < HIDDEN_MIN_PX) b = L;
    if (a === 0 && b === L) continue;
    out.push(k, a / L, b / L);
  }
  return out;
}
