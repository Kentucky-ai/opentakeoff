// Ported from Kentucky AI research opentakeoff/web/src/lib/linear/exemplar.ts @ e019c60 (Apache-2.0, (c) Kentucky AI). Provenance: untagged.
// "Trace lines like this one" (plans/03-research/04-general-linear-takeoff-
// research.md §8). Pure, React-free, DOM-free; shared by the canvas Trace tool
// and MCP trace_run.
//
// The default trace follows only ink strokes.ts classified as duct/pipe
// routing, and deliberately rejects long straight outline-like lines (the
// wall-vouch exclusion, docs/LINEAR-TRACE-EVAL.md Finding 1) — exactly what
// an eave, a curb, a fence or a property line is. Exemplar mode instead takes
// the segment the user clicked as the definition of "the line I mean" and
// indexes every segment drawn the same way: same pen-weight nibble, same dash
// flag, same CAD layer (when the PDF carries layers), same stroke luminance
// and colour. The walk itself is unchanged — `walkBothDirections` over that
// index, with all its stop reasons, dash-gap bridging and caps — so this is a
// second candidate set, not a second tracing algorithm.
import { SEG_CLIP, SEG_FILLONLY, type SubPath } from "../oneclick.ts";
import KDBush from "kdbush";
import { bandCenterlines, bandUnder, snapBandJoints } from "./band.ts";
import { buildSegmentIndex, nearestSegment, segmentsInBox, type SegmentHit, type SegmentIndex } from "./index.ts";
import { DASH_PATTERN_GAP_PER_STROKE, DASH_PATTERN_MAX_GAP_PX } from "./walk.ts";

export interface ExemplarInks {
  segs: number[];
  meta: Uint8Array;
  dash?: Uint8Array | null;
  layerOf?: Int32Array | null;
  lum?: Uint8Array | null;
  strokeRgb?: Uint8Array | null;
  /** 1 where a stroke is hidden under a later opaque fill (occlusion.ts). */
  occluded?: Uint8Array | null;
  /** Figures (oneclick.ts): a heavy line drawn as a closed outline or a
   *  triangle mesh is recognised by them (band.ts). */
  subpaths?: SubPath[] | null;
  /** Strokes whose ends run on under something painted later (oneclick.ts
   *  hiddenEnds: [k, t0, t1, …]): a trace follows only the part that shows. */
  hiddenEnds?: readonly number[] | null;
  /** The widest hollow band at the sheet's scale (band.ts bandMaxPxAt). */
  bandMaxPx?: number;
}

const spanCache = new WeakMap<readonly number[], Map<number, [number, number]>>();
/** The part of segment k that shows, or null when none of it does; the
 *  segment itself when nothing hides an end of it. */
export function visibleSpan(ink: ExemplarInks, k: number): [number, number, number, number] | null {
  const s = ink.segs, x1 = s[k * 4], y1 = s[k * 4 + 1], x2 = s[k * 4 + 2], y2 = s[k * 4 + 3];
  const he = ink.hiddenEnds;
  if (!he?.length) return [x1, y1, x2, y2];
  const v = spansOf(he).get(k);
  if (!v) return [x1, y1, x2, y2];
  const [t0, t1] = v;
  if (t1 <= t0) return null;
  const dx = x2 - x1, dy = y2 - y1;
  return [x1 + dx * t0, y1 + dy * t0, x1 + dx * t1, y1 + dy * t1];
}

function spansOf(he: readonly number[]): Map<number, [number, number]> {
  let m = spanCache.get(he);
  if (!m) { m = new Map(); for (let i = 0; i < he.length; i += 3) m.set(he[i], [he[i + 1], he[i + 2]]); spanCache.set(he, m); }
  return m;
}

/** Two strokes of one line meet when their ends are this close (image px). */
const JOIN_PX = 2;
/** A stroke goes on across a dash gap to one within this angle (degrees) and
 *  this far off its line (px). */
const ON_DEG = 5, ON_PX = 1.5;
/** The candidates cut to what shows — but only at the line's own ends. A
 *  stroke end hidden where the line goes on — the next stroke meeting it, or
 *  the next dash of a dashed line straight on across a gap the walk would
 *  bridge, so long as some of it shows — is a mask over the line's middle (Tinker AFB sheet 7's gas
 *  line passes under a label's white box, a dash ending beneath it and the
 *  next showing past it, then runs on to the title band): the trace goes
 *  through it. An end with nothing visible beyond it is where the visible
 *  line stops. A stroke hidden end to end is kept only between two that go
 *  on. Drops the dropped from `ids`; a copy of the segments when any is cut;
 *  the cut ends (x, y pairs) — each where the line runs on under something,
 *  as an end under a fill does (underFillEnds); and a bridge (x1,y1,x2,y2,
 *  and the stroke it leaves) across each gap hidden ends go on over. */
function trimHiddenEnds(ink: ExemplarInks, ids: number[]): { segs: readonly number[]; cut: number[]; bridges: number[]; bridgeOf: number[] } {
  const spans = spansOf(ink.hiddenEnds!), s = ink.segs, cut: number[] = [];
  if (!ids.some((i) => spans.has(i))) return { segs: s, cut, bridges: [], bridgeOf: [] };
  const len = (j: number) => Math.hypot(s[j * 4 + 2] - s[j * 4], s[j * 4 + 3] - s[j * 4 + 1]);
  // the ends of the candidates any of which shows (a mask over a dashed line's middle can hide one
  // dash's end and the next one's start together)
  const pts: number[] = [], who: number[] = [];
  for (const j of ids) {
    const sp = spans.get(j);
    if (sp && sp[1] <= sp[0]) continue;
    for (const e of [0, 1]) { pts.push(s[j * 4 + e * 2], s[j * 4 + e * 2 + 1]); who.push(j); }
  }
  const kd = new KDBush(who.length);
  for (let q = 0; q < who.length; q++) kd.add(pts[q * 2], pts[q * 2 + 1]);
  kd.finish();
  const cosOn = Math.cos(ON_DEG * Math.PI / 180);
  // does the line go on visibly past end (x, y) of i, heading (ux, uy)?
  // where it goes on: the next stroke's end (null: the visible line stops here)
  const goesOn = (i: number, x: number, y: number, ux: number, uy: number): number[] | null => {
    for (const q of kd.within(x, y, DASH_PATTERN_MAX_GAP_PX)) {
      const j = who[q];
      if (j === i) continue;
      const px = pts[q * 2], py = pts[q * 2 + 1], d = Math.hypot(px - x, py - y);
      // its other end: a stroke lying back over this one (a duplicate copy) does not go on
      const ox = s[j * 4] === px && s[j * 4 + 1] === py ? s[j * 4 + 2] : s[j * 4], oy = s[j * 4] === px && s[j * 4 + 1] === py ? s[j * 4 + 3] : s[j * 4 + 1];
      if ((ox - x) * ux + (oy - y) * uy < -JOIN_PX) continue;
      if (d <= JOIN_PX) return [px, py];
      if (d > DASH_PATTERN_GAP_PER_STROKE * Math.max(len(i), len(j))) continue;
      const along = (px - x) * ux + (py - y) * uy;
      if (along <= 0 || Math.abs((px - x) * -uy + (py - y) * ux) > ON_PX) continue;
      const jx = s[j * 4 + 2] - s[j * 4], jy = s[j * 4 + 3] - s[j * 4 + 1], jl = Math.hypot(jx, jy);
      if (jl > 1e-9 && Math.abs(jx * ux + jy * uy) / jl >= cosOn) return [px, py];
    }
    return null;
  };
  // a hidden end going on across a gap the mask hides is bridged straight through it: the walk would
  // stop at a gap no dash pattern explains (Tinker sheet 7's gas line runs under a notes box, 39.6 px
  // between strokes, and comes out the other side to its meter)
  const bridges: number[] = [], bridgeOf: number[] = [], bridged = new Set<string>();
  const bridge = (i: number, x: number, y: number, to: number[] | null) => {
    if (!to || Math.hypot(to[0] - x, to[1] - y) <= JOIN_PX) return;
    const k = [x, y, to[0], to[1]].map((v) => Math.round(v * 10)).join(","), r = [to[0], to[1], x, y].map((v) => Math.round(v * 10)).join(",");
    if (bridged.has(k) || bridged.has(r)) return;
    bridged.add(k); bridges.push(x, y, to[0], to[1]); bridgeOf.push(i);
  };
  const out = s.slice() as number[];
  const keep: number[] = [];
  for (const i of ids) {
    const sp = spans.get(i);
    if (!sp) { keep.push(i); continue; }
    const x1 = s[i * 4], y1 = s[i * 4 + 1], x2 = s[i * 4 + 2], y2 = s[i * 4 + 3], L = Math.hypot(x2 - x1, y2 - y1) || 1;
    const ux = (x2 - x1) / L, uy = (y2 - y1) / L;
    const a = goesOn(i, x1, y1, -ux, -uy), b = goesOn(i, x2, y2, ux, uy);
    if (sp[1] <= sp[0]) { if (a && b) { keep.push(i); bridge(i, x1, y1, a); bridge(i, x2, y2, b); } continue; }
    if (sp[0] > 0) bridge(i, x1, y1, a);
    if (sp[1] < 1) bridge(i, x2, y2, b);
    const t0 = a ? 0 : sp[0], t1 = b ? 1 : sp[1];
    out[i * 4] = x1 + (x2 - x1) * t0; out[i * 4 + 1] = y1 + (y2 - y1) * t0;
    out[i * 4 + 2] = x1 + (x2 - x1) * t1; out[i * 4 + 3] = y1 + (y2 - y1) * t1;
    if (t0 > 0) cut.push(out[i * 4], out[i * 4 + 1]);
    if (t1 < 1) cut.push(out[i * 4 + 2], out[i * 4 + 3]);
    keep.push(i);
  }
  // no spread: a sheet's commonest pen gives hundreds of thousands of ids, past the call stack's limit
  ids.length = keep.length;
  for (let i = 0; i < keep.length; i++) ids[i] = keep[i];
  return { segs: out, cut, bridges, bridgeOf };
}

/** Every visible stroked segment — the pool a click picks its exemplar from.
 *  A stroke hidden under a later opaque fill is not visible. */
export function visibleInkCandidates(meta: Uint8Array, occluded?: Uint8Array | null, ink?: ExemplarInks): Uint8Array {
  const out = new Uint8Array(meta.length);
  for (let i = 0; i < meta.length; i++) out[i] = meta[i] & (SEG_CLIP | SEG_FILLONLY) || occluded?.[i] || (ink?.hiddenEnds?.length && !visibleSpan(ink, i)) ? 0 : 1;
  return out;
}

/** Index over all visible ink (for finding the clicked segment). */
export function buildInkIndex(ink: ExemplarInks): SegmentIndex {
  return buildSegmentIndex(ink.segs, ink.meta, { candidate: visibleInkCandidates(ink.meta, ink.occluded, ink) });
}

/** Strokes closer than this to the nearest one count as "under the click"
 *  together (image px): a heavy dashed fence drawn over a hairline outline
 *  sits on it exactly. */
const SEED_TIE_PX = 1.5;

/** The segment a click means. A stroke that only meets another there — ending at the click, more
 *  than SEED_MEETS_DEG across a stroke the click lies along (a stall stripe ending on the curb, Hamburg
 *  NY C4.0; an island's hatch lines ending on its edge, Wichita KS) — is passed over for it. Then,
 *  where several lie on top of each other, the heaviest pen wins — it is the line the person sees — then
 *  the one painted last. */
export function pickExemplarSeed(inkIndex: SegmentIndex, x: number, y: number, maxDist: number): SegmentHit | null {
  const hit = nearestSegment(inkIndex, x, y, maxDist);
  if (!hit) return null;
  const reach = hit.dist + SEED_TIE_PX, S = inkIndex.segs;
  const hits = [hit];
  for (const seg of segmentsInBox(inkIndex, x - reach, y - reach, x + reach, y + reach)) {
    if (seg === hit.seg) continue;
    const near = nearestSegment(inkIndex, x, y, reach, (k) => k === seg);
    if (near) hits.push(near);
  }
  const endsHere = (seg: number) => Math.min(Math.hypot(S[seg * 4] - x, S[seg * 4 + 1] - y), Math.hypot(S[seg * 4 + 2] - x, S[seg * 4 + 3] - y)) <= reach;
  const deg = (seg: number) => ((Math.atan2(S[seg * 4 + 3] - S[seg * 4 + 1], S[seg * 4 + 2] - S[seg * 4]) * 180 / Math.PI) % 180 + 180) % 180;
  const across = (a: number, b: number) => { const d = Math.abs(deg(a) - deg(b)); return Math.min(d, 180 - d) > SEED_MEETS_DEG; };
  const along = hits.filter((h) => !endsHere(h.seg));
  // ends on a stroke the click lies along, across it
  const endsOn = (seg: number, t: number) => {
    const ax = S[t * 4], ay = S[t * 4 + 1], L = Math.hypot(S[t * 4 + 2] - ax, S[t * 4 + 3] - ay);
    if (L < 1e-9) return false;
    return [0, 1].some((e) => Math.abs((S[t * 4 + 2] - ax) * (S[seg * 4 + e * 2 + 1] - ay) - (S[t * 4 + 3] - ay) * (S[seg * 4 + e * 2] - ax)) / L <= 2 * SEED_TIE_PX
      && Math.hypot(S[seg * 4 + e * 2] - x, S[seg * 4 + e * 2 + 1] - y) <= reach + 2 * SEED_TIE_PX);
  };
  const meets = (seg: number) => along.some((h) => h.seg !== seg && across(seg, h.seg) && endsOn(seg, h.seg));
  let best = hits[0];
  for (const h of hits.slice(1)) {
    const mh = meets(h.seg), mb = meets(best.seg);
    if (mh !== mb) { if (!mh) best = h; continue; }
    const pen = inkIndex.meta[h.seg] >> 4, bestPen = inkIndex.meta[best.seg] >> 4;
    if (pen > bestPen || (pen === bestPen && h.seg > best.seg)) best = h;
  }
  return best;
}
/** Degrees: a stroke ending at the click this far or more across one passing through it only meets it. */
const SEED_MEETS_DEG = 20;

/** A stable description of how one segment is drawn. */
export function exemplarSignature(ink: ExemplarInks, seg: number, extraLayers: readonly number[] = []): string {
  const layer = layerOfSeg(ink, seg);
  return exemplarStyle(ink, seg).replace("|", `:${[layer, ...extraLayers.filter((l) => l !== layer)].join("+")}:`);
}
function layerOfSeg(ink: ExemplarInks, seg: number): number {
  return ink.layerOf?.length ? ink.layerOf[seg] ?? -1 : -1;
}
/** How a segment is drawn, its CAD layer aside. */
function exemplarStyle(ink: ExemplarInks, seg: number): string {
  const pen = ink.meta[seg] >> 4;
  const dash = ink.dash?.[seg] ?? 0;
  const lum = ink.lum?.length ? ink.lum[seg] : -1;
  const rgb = ink.strokeRgb?.length ? `${ink.strokeRgb[seg * 3]},${ink.strokeRgb[seg * 3 + 1]},${ink.strokeRgb[seg * 3 + 2]}` : "";
  return `${pen}:${dash}|${lum}:${rgb}${ink.meta[seg] & SEG_FILLONLY ? ":fill" : ""}`;
}

/** Segments drawn like `seed`. Luminance may differ by `lumTol` (anti-aliasing
 *  and export rounding); pen weight, dash, layer and colour must match. A
 *  fill-only seed (a band's face, exemplarBandAt) gathers fill-only outlines;
 *  any other gathers strokes. */
export function exemplarCandidates(ink: ExemplarInks, seed: number, lumTol = 24, extraLayers: readonly number[] = [], hidden = false): Uint8Array {
  const n = ink.meta.length;
  const out = new Uint8Array(n);
  const fill = ink.meta[seed] & SEG_FILLONLY;
  const pen = ink.meta[seed] >> 4;
  const dash = ink.dash?.[seed] ?? 0;
  const layer = ink.layerOf?.length ? ink.layerOf[seed] ?? -1 : -1;
  const lum = ink.lum?.length ? ink.lum[seed] : -1;
  const rgb = ink.strokeRgb?.length ? [ink.strokeRgb[seed * 3], ink.strokeRgb[seed * 3 + 1], ink.strokeRgb[seed * 3 + 2]] : null;
  for (let i = 0; i < n; i++) {
    // `hidden`: the strokes drawn like the seed that are hidden under a fill, instead of the visible ones
    if (ink.meta[i] & SEG_CLIP || (ink.meta[i] & SEG_FILLONLY) !== fill || !!ink.occluded?.[i] !== hidden) continue;
    if ((ink.meta[i] >> 4) !== pen) continue;
    if ((ink.dash?.[i] ?? 0) !== dash) continue;
    if (layer >= 0 && ink.layerOf?.length && (ink.layerOf[i] ?? -1) !== layer && !extraLayers.includes(ink.layerOf[i] ?? -1)) continue;
    if (lum >= 0 && ink.lum?.length && Math.abs(ink.lum[i] - lum) > lumTol) continue;
    if (rgb && ink.strokeRgb?.length && (ink.strokeRgb[i * 3] !== rgb[0] || ink.strokeRgb[i * 3 + 1] !== rgb[1] || ink.strokeRgb[i * 3 + 2] !== rgb[2])) continue;
    out[i] = 1;
  }
  return out;
}

/** Image px — strokes on one line (direction within half a degree, offset
 *  within this) that overlap by more than `MERGE_OVERLAP_PX` are one stroke:
 *  a line exported twice, or two dash series out of phase (USDA 018 AD101's
 *  demolished fence, 4.5 px dashes overlapping by ~1 px), would otherwise
 *  meet at every node as a fan of duplicates. */
const MERGE_OFFSET_PX = 0.75;
const MERGE_OVERLAP_PX = 0.25;
const MERGE_ANGLE_BIN_DEG = 0.5;

/** Collinear overlapping strokes merged, each merged stroke running between
 *  the two original endpoints farthest apart along it; strokes that merely
 *  touch end to end stay apart, so a node where a branch leaves stays a node.
 *  `origin[k]` lists the original segments merged into stroke k. */
export function mergeCollinearStrokes(segs: readonly number[], ids: readonly number[], offsetPx = MERGE_OFFSET_PX): { segs: number[]; origin: number[][] } {
  type S = { id: number; deg: number; d: number; t0: number; t1: number; p0: [number, number]; p1: [number, number] };
  const groups = new Map<number, S[]>();
  for (const id of ids) {
    const x1 = segs[id * 4], y1 = segs[id * 4 + 1], x2 = segs[id * 4 + 2], y2 = segs[id * 4 + 3];
    let deg = Math.atan2(y2 - y1, x2 - x1) * 180 / Math.PI;
    if (deg < 0) deg += 180;
    if (deg >= 180 - MERGE_ANGLE_BIN_DEG / 2) deg -= 180;
    const key = Math.round(deg / MERGE_ANGLE_BIN_DEG);
    // offsets and stations in the bin's own frame: in each stroke's own frame a tenth of a degree's
    // tilt moves the offset of a stroke 1,700 px from the origin by 2 px, and two faces of a curb
    // 1.6 px apart read as one line (Yorktown 380 Downing)
    const r = key * MERGE_ANGLE_BIN_DEG * Math.PI / 180, c = Math.cos(r), sn = Math.sin(r);
    const ta = x1 * c + y1 * sn, tb = x2 * c + y2 * sn;
    const s: S = { id, deg, d: (-sn * (x1 + x2) + c * (y1 + y2)) / 2, t0: Math.min(ta, tb), t1: Math.max(ta, tb), p0: ta <= tb ? [x1, y1] : [x2, y2], p1: ta <= tb ? [x2, y2] : [x1, y1] };
    (groups.get(key) ?? groups.set(key, []).get(key)!).push(s);
  }
  const out: number[] = [];
  const origin: number[][] = [];
  for (const group of groups.values()) {
    group.sort((a, b) => a.d - b.d);
    // lines: runs of strokes whose offsets lie within MERGE_OFFSET_PX of the run's first
    for (let i = 0; i < group.length;) {
      let j = i + 1;
      while (j < group.length && group[j].d - group[i].d <= offsetPx) j++;
      const line = group.slice(i, j).sort((a, b) => a.t0 - b.t0);
      i = j;
      let cur = { ...line[0], ids: [line[0].id] };
      const flush = () => { out.push(cur.p0[0], cur.p0[1], cur.p1[0], cur.p1[1]); origin.push(cur.ids); };
      for (const s of line.slice(1)) {
        if (s.t0 < cur.t1 - MERGE_OVERLAP_PX) {
          cur.ids.push(s.id);
          if (s.t1 > cur.t1) { cur.t1 = s.t1; cur.p1 = s.p1; }
        } else { flush(); cur = { ...s, ids: [s.id] }; }
      }
      flush();
    }
  }
  return { segs: out, origin };
}

/** Image px: a chord shorter than this is under twice the walker's weld tolerance (arrangement.ts
 *  WELD_TOL), so a node finds the chord's far end too and reads it as a second arm. */
const MICRO_CHORD_PX = 1.5;
/** Image px: how far a re-drawn chord may stray from the points it replaces, and how close two
 *  chords' ends must be to count as joined. */
const RECHORD_DEV_PX = 0.25, CHORD_JOIN_PX = 0.05;
/** Image px: a re-drawn chord stays shorter than walk.ts's MICRO_STROKE_PX, so it is still a micro
 *  chord to the walker (a mark beside the line, a corner post's round) and only the joints change. */
const RECHORD_MAX_PX = 2.9;
/** Degrees: the most a run of micro chords may turn at one joint and still be one arc. */
const RECHORD_TURN_DEG = 30;
/** The fewest micro chords that make an arc worth re-drawing (and at least 2 × MICRO_CHORD_PX long). */
const RECHORD_MIN_CHORDS = 3;

/** Runs of micro chords (MICRO_CHORD_PX) joined end to end, two to a joint, turning gently
 *  (RECHORD_TURN_DEG), re-drawn as the fewest chords of at most RECHORD_MAX_PX that stay within
 *  RECHORD_DEV_PX of every point: Tallahassee FL TSP210054's curb radius is
 *  0.72 px chords, and at each joint the walker met the chord's own far end as another way on. The
 *  run's own two ends are kept, so it still meets what it met. */
export function rechordMicroArcs(segs: number[], origin: number[][]): { segs: number[]; origin: number[][] } {
  const n = origin.length, len = (k: number) => Math.hypot(segs[k * 4 + 2] - segs[k * 4], segs[k * 4 + 3] - segs[k * 4 + 1]);
  const micro: number[] = [];
  for (let k = 0; k < n; k++) if (len(k) < MICRO_CHORD_PX) micro.push(k);
  if (micro.length < 2) return { segs, origin };
  const ends = new KDBush(n * 2);
  for (let k = 0; k < n; k++) { ends.add(segs[k * 4], segs[k * 4 + 1]); ends.add(segs[k * 4 + 2], segs[k * 4 + 3]); }
  ends.finish();
  const isMicro = new Uint8Array(n);
  for (const k of micro) isMicro[k] = 1;
  // the one other micro chord whose end meets end e of chord k, at a joint of exactly two ends
  const joined = (k: number, e: number): { k: number; e: number } | null => {
    const at = ends.within(segs[k * 4 + e * 2], segs[k * 4 + e * 2 + 1], CHORD_JOIN_PX);
    if (at.length !== 2) return null;
    const o = at[0] === k * 2 + e ? at[1] : at[0], ok = o >> 1, oe = o & 1;
    if (!isMicro[ok] || ok === k) return null;
    // an arc's joint turns a little; a pixel staircase's (Yorktown NY 380 Downing) turns square
    const ax = segs[k * 4 + e * 2] - segs[k * 4 + (1 - e) * 2], ay = segs[k * 4 + e * 2 + 1] - segs[k * 4 + (1 - e) * 2 + 1];
    const bx = segs[ok * 4 + (1 - oe) * 2] - segs[ok * 4 + oe * 2], by = segs[ok * 4 + (1 - oe) * 2 + 1] - segs[ok * 4 + oe * 2 + 1];
    const la = Math.hypot(ax, ay), lb = Math.hypot(bx, by);
    if (la < 1e-9 || lb < 1e-9 || (ax * bx + ay * by) / (la * lb) < Math.cos(RECHORD_TURN_DEG * Math.PI / 180)) return null;
    return { k: ok, e: oe };
  };
  const used = new Uint8Array(n), drop = new Uint8Array(n);
  const addSegs: number[] = [], addOrigin: number[][] = [];
  for (const k0 of micro) {
    if (used[k0]) continue;
    // back to the run's start, then forward along it
    let k = k0, e = 0, guard = 0;
    for (let j = joined(k, e); j && j.k !== k0 && guard++ < n; j = joined(k, e)) { k = j.k; e = 1 - j.e; }
    const run: number[] = [];
    const pts: [number, number][] = [[segs[k * 4 + e * 2], segs[k * 4 + e * 2 + 1]]];
    for (let cur: { k: number; e: number } | null = { k, e }; cur && !used[cur.k];) {
      used[cur.k] = 1; run.push(cur.k);
      const f = 1 - cur.e;
      pts.push([segs[cur.k * 4 + f * 2], segs[cur.k * 4 + f * 2 + 1]]);
      cur = joined(cur.k, f);
    }
    // an arc, not a speck: a few chords and a few px (two 0.48 px ticks of a hatch's pixel edge are left be)
    if (run.length < RECHORD_MIN_CHORDS || pts.reduce((L, p, i) => i ? L + Math.hypot(p[0] - pts[i - 1][0], p[1] - pts[i - 1][1]) : 0, 0) < 2 * MICRO_CHORD_PX) continue;
    for (const r of run) drop[r] = 1;
    const ids = run.flatMap((r) => origin[r]);
    // greedy: the longest chord from each kept point that stays within RECHORD_DEV_PX of the points it spans
    for (let a = 0; a < pts.length - 1;) {
      let b = a + 1;
      while (b + 1 < pts.length) {
        const [ax, ay] = pts[a], [bx, by] = pts[b + 1], L = Math.hypot(bx - ax, by - ay);
        if (L < 1e-9 || L > RECHORD_MAX_PX) break;
        let ok = true;
        for (let i = a + 1; i <= b && ok; i++) ok = Math.abs((bx - ax) * (pts[i][1] - ay) - (by - ay) * (pts[i][0] - ax)) / L <= RECHORD_DEV_PX;
        if (!ok) break;
        b++;
      }
      addSegs.push(pts[a][0], pts[a][1], pts[b][0], pts[b][1]);
      addOrigin.push(ids);
      a = b;
    }
  }
  if (!addOrigin.length) return { segs, origin };
  const outSegs: number[] = [], outOrigin: number[][] = [];
  for (let k = 0; k < n; k++) if (!drop[k]) { outSegs.push(segs[k * 4], segs[k * 4 + 1], segs[k * 4 + 2], segs[k * 4 + 3]); outOrigin.push(origin[k]); }
  return { segs: outSegs.concat(addSegs), origin: outOrigin.concat(addOrigin) };
}

/** The walkable index for one exemplar: candidates drawn like `seed`, with
 *  collinear overlapping strokes merged (`mergeCollinearStrokes`), all in
 *  family 0, so the walker's same-family continuity holds along that pen.
 *  Its segment ids are its own: walk it with no per-segment dash/layer
 *  arrays (every candidate already shares the seed's). `ids` are the
 *  candidates (original segment ids), for `buildBandIndex`. */
export interface ExemplarIndex { index: SegmentIndex; candidates: number; origin: number[][]; ids: number[] }
export function buildExemplarIndex(ink: ExemplarInks, seed: number, lumTol = 24, extraLayers: readonly number[] = []): ExemplarIndex {
  const candidate = exemplarCandidates(ink, seed, lumTol, extraLayers);
  const ids: number[] = [];
  for (let i = 0; i < candidate.length; i++) if (candidate[i]) ids.push(i);
  const { segs, cut, bridges, bridgeOf } = ink.hiddenEnds?.length ? trimHiddenEnds(ink, ids) : { segs: ink.segs, cut: [] as number[], bridges: [] as number[], bridgeOf: [] as number[] };
  const collinear = mergeCollinearStrokes(segs, ids);
  const merged = rechordMicroArcs(collinear.segs, collinear.origin);
  // the bridges through masks, each walkable as the stroke it leaves
  for (let b = 0; b < bridgeOf.length; b++) { merged.segs.push(bridges[b * 4], bridges[b * 4 + 1], bridges[b * 4 + 2], bridges[b * 4 + 3]); merged.origin.push([bridgeOf[b]]); }
  const n = merged.origin.length;
  const meta = new Uint8Array(n);
  for (let k = 0; k < n; k++) meta[k] = ink.meta[merged.origin[k][0]];
  const index = buildSegmentIndex(merged.segs, meta, { candidate: new Uint8Array(n).fill(1), family: new Int16Array(n) });
  let under = ink.occluded?.some((v) => v) ? underFillEnds(ink, seed, lumTol, extraLayers, merged.segs) : null;
  // a merged end where a stroke was cut to what shows leads under too
  for (let c = 0; c < cut.length; c += 2) for (let k = 0; k < n; k++) for (const e of [0, 1]) {
    if (Math.hypot(merged.segs[k * 4 + e * 2] - cut[c], merged.segs[k * 4 + e * 2 + 1] - cut[c + 1]) < 0.5) (under ??= new Uint8Array(n * 2))[k * 2 + e] = 1;
  }
  if (under) index.underEnds = under;
  return {
    index,
    candidates: ids.length,
    origin: merged.origin,
    ids,
  };
}

/** Image px: how close a stroke end must come to a hidden one to lead under the fill — a drafting
 *  gap's worth (LAMBDA C-101's pavement edge resumes 2.9 px on, under the fill). */
const UNDER_FILL_PX = 4;
/** Per merged-stroke end, 1 where it meets an end of a stroke drawn the same
 *  way that is hidden under a fill (occlusion.ts): the line goes on under the
 *  fill from there (LAMBDA C-101's existing pavement edge, welded to the
 *  fence's corner, shows 2.5 ft before the new paving covers it). */
function underFillEnds(ink: ExemplarInks, seed: number, lumTol: number, extraLayers: readonly number[], segs: readonly number[]): Uint8Array | null {
  const hidden = exemplarCandidates(ink, seed, lumTol, extraLayers, true);
  const pts: number[] = [];
  for (let i = 0; i < hidden.length; i++) if (hidden[i]) pts.push(ink.segs[i * 4], ink.segs[i * 4 + 1], ink.segs[i * 4 + 2], ink.segs[i * 4 + 3]);
  if (!pts.length) return null;
  const bush = new KDBush(pts.length / 2);
  for (let j = 0; j < pts.length; j += 2) bush.add(pts[j], pts[j + 1]);
  bush.finish();
  const n = segs.length >> 2, out = new Uint8Array(n * 2);
  let any = false;
  for (let k = 0; k < n; k++) for (const e of [0, 1]) {
    if (bush.within(segs[k * 4 + e * 2], segs[k * 4 + e * 2 + 1], UNDER_FILL_PX).length) { out[k * 2 + e] = 1; any = true; }
  }
  return any ? out : null;
}

/** A click inside a heavy line drawn as a shape (band.ts): the face stroke
 *  to take as the exemplar, and the band's width (image px). Checked before
 *  `pickExemplarSeed`, over all visible ink: the band is what the person
 *  sees, even where a thinner line runs inside it. */
export function exemplarBandAt(ink: ExemplarInks, inkIndex: SegmentIndex, x: number, y: number, reach: number, fillIndex?: SegmentIndex | null): { seg: number; width: number } | null {
  const figures = ink.subpaths;
  if (!figures?.length) return null;
  const query = (x0: number, y0: number, x1: number, y1: number) => fillIndex
    ? segmentsInBox(inkIndex, x0, y0, x1, y1).concat(segmentsInBox(fillIndex, x0, y0, x1, y1))
    : segmentsInBox(inkIndex, x0, y0, x1, y1);
  // a filled band is a line only when it is dark (band.ts FILL_BAND_MAX_LUM): a pale strip is a wash
  return bandUnder(ink, query, x, y, reach, (a, b) => exemplarSignature(ink, a) === exemplarSignature(ink, b));
}

/** Index over the outlines of fill-only figures, for exemplarBandAt: a wide
 *  polyline exported as a filled polygon has no stroke at all. */
export function buildFillIndex(ink: ExemplarInks): SegmentIndex {
  const n = ink.meta.length, candidate = new Uint8Array(n);
  for (let i = 0; i < n; i++) candidate[i] = ink.meta[i] & SEG_FILLONLY && !(ink.meta[i] & SEG_CLIP) ? 1 : 0;
  return buildSegmentIndex(ink.segs, ink.meta, { candidate });
}

/** The walkable centerlines of the bands `width` px wide drawn like the
 *  exemplar (band.ts), the duplicate midlines a mesh's shared edges give
 *  merged (within a sixth of the width — two near-equal face pairs of one
 *  band are one centerline). `origin[k]` lists the face strokes under
 *  centerline k. */
export function buildBandIndex(ink: ExemplarInks, ex: ExemplarIndex, width: number, hidden: readonly number[] = []): { index: SegmentIndex; origin: number[][] } {
  const mid = bandCenterlines(ink, ex.ids, width, hidden);
  // the face pairs' midlines merged; a bend's chords (from curveFrom) kept as they are, joined end to end —
  // merged, its first chord would fold into the leg it leaves and break the joint
  const merged = mergeCollinearStrokes(mid.segs, Array.from({ length: mid.curveFrom }, (_, k) => k), Math.max(MERGE_OFFSET_PX, width / 6));
  snapBandJoints(merged.segs, width);   // the pairs' joints; a bend's chords already meet the legs they join
  for (let k = mid.curveFrom; k < mid.origin.length; k++) { merged.segs.push(mid.segs[k * 4], mid.segs[k * 4 + 1], mid.segs[k * 4 + 2], mid.segs[k * 4 + 3]); merged.origin.push([k]); }
  const n = merged.origin.length;
  const pen = ex.ids.length ? ink.meta[ex.ids[0]] : 0;
  return {
    index: buildSegmentIndex(merged.segs, new Uint8Array(n).fill(pen & 0xf0), { candidate: new Uint8Array(n).fill(1), family: new Int16Array(n) }),
    origin: merged.origin.map((ks) => [...new Set(ks.flatMap((k) => mid.origin[k]))]),
  };
}

/** What a like_seed click resolves to: the exemplar stroke, the band width
 *  when the click is inside a heavy line drawn as a shape (0 otherwise), and
 *  the other CAD layers the person's through picks carried the trace onto.
 *  A through pick on a line drawn exactly like the seed — same pen, dash,
 *  luminance, colour, band width — but on another layer is the person saying
 *  "this too" (Tinker AFB's COMM trench goes on west as a separate object on
 *  the next layer); without a pick, the layer still bounds the trace. */
export interface LikeSeedAt {
  seg: number; band: number; layers: number[];
  /** A lighter, much longer stroke the heavier pick lies along (lighterRetry). */
  lighter?: number;
  /** Another line, drawn differently, running along this one under the click (otherLineAlong):
   *  the line a `{ other: true }` click takes instead. */
  other?: number;
}
export function likeSeedAt(ink: ExemplarInks, inkIndex: SegmentIndex, fillIndex: SegmentIndex | null, x: number, y: number, reach: number,
  through: readonly (readonly number[])[] = [], opts: { other?: boolean } = {}): LikeSeedAt | null {
  const seedAt = (px: number, py: number) => {
    const band = exemplarBandAt(ink, inkIndex, px, py, reach, fillIndex);
    if (band) return { seg: band.seg, band: band.width };
    const hit = pickExemplarSeed(inkIndex, px, py, reach);
    return hit ? { seg: hit.seg, band: 0 } : null;
  };
  let at = seedAt(x, y);
  if (!at) return null;
  // the heavier pen wins the click; a lighter line drawn along it there is offered, and taken when asked
  // (Newark DE's chain-link fence, a grey pen-1 line under the black pen-3 property line it follows)
  let other = otherLineAlong(ink, inkIndex, at.seg, x, y, reach, at.band, fillIndex);
  if (opts.other && other != null) { const was = at.seg; at = { seg: other, band: 0 }; other = was; }
  const layer = layerOfSeg(ink, at.seg), style = exemplarStyle(ink, at.seg), layers: number[] = [];
  if (layer >= 0) {
    for (const [px, py] of through) {
      const p = seedAt(px, py);
      if (!p || exemplarStyle(ink, p.seg) !== style || Math.abs(p.band - at.band) > Math.max(1, 0.12 * at.band) || !!p.band !== !!at.band) continue;
      const l = layerOfSeg(ink, p.seg);
      if (l !== layer && !layers.includes(l)) layers.push(l);
    }
  }
  const lighter = at.band || opts.other ? undefined : lighterLineUnder(ink, inkIndex, at.seg, reach);
  return { seg: at.seg, band: at.band, layers: layers.sort((a, b) => a - b), ...(lighter != null ? { lighter } : {}), ...(other != null ? { other } : {}) };
}

/** Image px: how far apart two lines drawn along each other may be (a fence drawn along a property line). */
const OTHER_LINE_PX = 3;
/** Another stroke drawn differently (pen, dash, luminance or colour) running along `seg` under the click:
 *  parallel within 2°, within OTHER_LINE_PX of it and of the click, the click falling inside its extent.
 *  The nearest to the click, or undefined. When `seg` is a face of a band `band` px wide, the other line
 *  may run along either face, more than half a pixel and within OTHER_LINE_PX outside it, but not on a
 *  face or inside the strip, which the band hides: Indian Trail NC's 6" curb is a hairline drawn against the car wash's 3.5 px wall. */
function otherLineAlong(ink: ExemplarInks, inkIndex: SegmentIndex, seg: number, x: number, y: number, reach: number, band = 0, fillIndex?: SegmentIndex | null): number | undefined {
  const s = ink.segs, style = exemplarStyle(ink, seg);
  const ax = s[seg * 4], ay = s[seg * 4 + 1], bx = s[seg * 4 + 2], by = s[seg * 4 + 3], L = Math.hypot(bx - ax, by - ay);
  if (L < 1e-6) return undefined;
  const r = reach + OTHER_LINE_PX + band;
  // a band's inside: the side of the face its other face (drawn alike, parallel, a width off) is on
  const signed = (px: number, py: number) => ((px - ax) * (by - ay) - (py - ay) * (bx - ax)) / L;
  let inside = 0;
  if (band) {
    // (a filled band's faces are fill-only outlines, in the fill index)
    const faces = segmentsInBox(inkIndex, x - r, y - r, x + r, y + r).concat(fillIndex ? segmentsInBox(fillIndex, x - r, y - r, x + r, y + r) : []);
    for (const k of faces) {
      if (k === seg || exemplarStyle(ink, k) !== style) continue;
      const dx = s[k * 4 + 2] - s[k * 4], dy = s[k * 4 + 3] - s[k * 4 + 1], K = Math.hypot(dx, dy);
      if (K < 1e-6 || Math.abs(((bx - ax) * dy - (by - ay) * dx) / (L * K)) > Math.sin(3 * Math.PI / 180)) continue;
      const o = signed((s[k * 4] + s[k * 4 + 2]) / 2, (s[k * 4 + 1] + s[k * 4 + 3]) / 2);
      if (Math.abs(Math.abs(o) - band) <= Math.max(1, 0.12 * band)) { inside = Math.sign(o); break; }
    }
    if (!inside) return undefined;
  }
  let best: number | undefined, bestD = Infinity;
  for (const k of segmentsInBox(inkIndex, x - r, y - r, x + r, y + r)) {
    if (k === seg || ink.meta[k] & SEG_FILLONLY || ink.occluded?.[k] || exemplarStyle(ink, k) === style) continue;
    const kx = s[k * 4], ky = s[k * 4 + 1], dx = s[k * 4 + 2] - kx, dy = s[k * 4 + 3] - ky, K = Math.hypot(dx, dy);
    if (K < 1e-6 || Math.abs(((bx - ax) * dy - (by - ay) * dx) / (L * K)) > Math.sin(2 * Math.PI / 180)) continue;
    const t = ((x - kx) * dx + (y - ky) * dy) / (K * K);
    if (t < 0 || t > 1) continue;
    // its distance from the clicked line, at the click
    const px = kx + dx * t, py = ky + dy * t;
    if (band) {
      // outside the near face or the far one; a line lying on a face is the band's own drawing (the car
      // wash's pale footprint outline under its wall)
      const o = signed(px, py) * inside;
      if (!((o >= -OTHER_LINE_PX && o < -0.5) || (o > band + 0.5 && o <= band + OTHER_LINE_PX))) continue;
    } else if (Math.abs(signed(px, py)) > OTHER_LINE_PX) continue;
    const d = Math.hypot(px - x, py - y);
    if (d <= r && d < bestD) { best = k; bestD = d; }
  }
  return best;
}

/** A heavier pen wins the click (pickExemplarSeed) — the dashes of a fence
 *  over a hairline outline. But a short heavy piece lying along a lighter
 *  stroke at least LIGHTER_LINE_RATIO times its length may be a mark on that
 *  line, not a line of its own: LAMBDA C-101 sheet 66's sanitary sewer is one
 *  continuous pen-1 stroke with a few short, irregular pen-2 pieces over it.
 *  This finds that lighter stroke (collinear within 2°, the piece within 1 px
 *  of it and inside its extent). */
const LIGHTER_LINE_RATIO = 4;
function lighterLineUnder(ink: ExemplarInks, inkIndex: SegmentIndex, seg: number, reach: number): number | undefined {
  const s = ink.segs, pen = ink.meta[seg] >> 4;
  const ax = s[seg * 4], ay = s[seg * 4 + 1], bx = s[seg * 4 + 2], by = s[seg * 4 + 3], L = Math.hypot(bx - ax, by - ay);
  if (L < 1e-6) return undefined;
  const r = reach + L;
  let best: number | undefined, bestLen = 0;
  for (const k of segmentsInBox(inkIndex, Math.min(ax, bx) - r, Math.min(ay, by) - r, Math.max(ax, bx) + r, Math.max(ay, by) + r)) {
    if (k === seg || (ink.meta[k] >> 4) >= pen) continue;
    const kx = s[k * 4], ky = s[k * 4 + 1], dx = s[k * 4 + 2] - kx, dy = s[k * 4 + 3] - ky, K = Math.hypot(dx, dy);
    if (K < LIGHTER_LINE_RATIO * L) continue;
    if (Math.abs(((bx - ax) * dy - (by - ay) * dx) / (L * K)) > Math.sin(2 * Math.PI / 180)) continue;
    const off = (px: number, py: number) => Math.abs((px - kx) * dy - (py - ky) * dx) / K;
    const along = (px: number, py: number) => ((px - kx) * dx + (py - ky) * dy) / (K * K);
    if (off(ax, ay) > 1 || off(bx, by) > 1) continue;
    const ta = along(ax, ay), tb = along(bx, by);
    if (Math.min(ta, tb) < -0.01 || Math.max(ta, tb) > 1.01) continue;
    if (K > bestLen) { best = k; bestLen = K; }
  }
  return best;
}

/** After walking a like_seed pick: when the heavy piece the click took went
 *  nowhere (the walk is no longer than that piece and a pixel), and a lighter
 *  line runs on under it (LikeSeedAt.lighter), that line is what the person
 *  pointed at — walk it instead. Null when the first walk stands. */
export function lighterRetry(ink: ExemplarInks, at: LikeSeedAt, walkLengthPx: number): LikeSeedAt | null {
  if (at.lighter == null) return null;
  const s = ink.segs, L = Math.hypot(s[at.seg * 4 + 2] - s[at.seg * 4], s[at.seg * 4 + 3] - s[at.seg * 4 + 1]);
  if (walkLengthPx > L + 1) return null;
  return { seg: at.lighter, band: 0, layers: at.layers };
}

/** Image px: the shortest stroke offered as a continuation (about 1/4" of paper). */
const CONTINUATION_MIN_PX = 40;
/** Where a like_seed trace's ends meet a line drawn exactly like it on a CAD
 *  layer the trace is not on (the next object of the same run, as Tinker's
 *  COMM trench is): a point on that line for each such end, to offer as the
 *  ⌘-click / `through` that carries the trace on. Ends are image px. */
export function layerContinuations(ink: ExemplarInks, inkIndex: SegmentIndex, fillIndex: SegmentIndex | null, at: LikeSeedAt,
  ends: readonly (readonly number[])[], reach: number, traced: readonly (readonly number[])[] = []): number[][] {
  // a point already on the trace (a line on another layer drawn inside the band it walked) is not a continuation
  const onTrace = (px: number, py: number) => {
    for (let i = 0; i + 1 < traced.length; i++) {
      const [ax, ay] = traced[i], [bx, by] = traced[i + 1], dx = bx - ax, dy = by - ay, L2 = dx * dx + dy * dy || 1;
      const t = Math.max(0, Math.min(1, ((px - ax) * dx + (py - ay) * dy) / L2));
      if (Math.hypot(px - ax - t * dx, py - ay - t * dy) <= at.band / 2 + 1.5) return true;
    }
    return false;
  };
  const layer = layerOfSeg(ink, at.seg);
  if (layer < 0) return [];
  const style = exemplarStyle(ink, at.seg), out: number[][] = [];
  const r = reach + at.band / 2 + 1;
  for (const [x, y] of ends) {
    const near = segmentsInBox(inkIndex, x - r, y - r, x + r, y + r).concat(fillIndex ? segmentsInBox(fillIndex, x - r, y - r, x + r, y + r) : []);
    // it must start where the trace ends: within half the band (and a drafting gap) of the end, or the
    // walker's near-miss reach for a plain line — a parallel line running past the end is not the run
    const meet = at.band ? at.band / 2 + 2 : 8;
    let found: number[] | null = null, foundD = Infinity;
    for (const k of near) {
      const l = layerOfSeg(ink, k);
      if (l === layer || at.layers.includes(l) || exemplarStyle(ink, k) !== style) continue;
      // a point on it a little past the meeting, away from the end
      const x1 = ink.segs[k * 4], y1 = ink.segs[k * 4 + 1], x2 = ink.segs[k * 4 + 2], y2 = ink.segs[k * 4 + 3];
      // a run goes on along a line of some length; a symbol's short stroke touching the end (a sewer
      // line meeting the lift station's manhole drawn on another layer) is not where it goes on
      const L = Math.hypot(x2 - x1, y2 - y1);
      if (L < Math.max(2 * r, CONTINUATION_MIN_PX)) continue;
      const near1 = Math.hypot(x1 - x, y1 - y) <= Math.hypot(x2 - x, y2 - y);
      const t = Math.min(0.5, (2 * r) / L), px = near1 ? x1 + (x2 - x1) * t : x2 + (x1 - x2) * t, py = near1 ? y1 + (y2 - y1) * t : y2 + (y1 - y2) * t;
      const d = Math.min(Math.hypot(x1 - x, y1 - y), Math.hypot(x2 - x, y2 - y));
      if (d > meet || d >= foundD || onTrace(px, py)) continue;
      // the same kind of line there: the same band width, or no band
      const there = likeSeedAt(ink, inkIndex, fillIndex, px, py, reach);
      if (!there || exemplarStyle(ink, there.seg) !== style || Math.abs(there.band - at.band) > Math.max(1, 0.12 * at.band) || !!there.band !== !!at.band) continue;
      found = [Math.round(px * 10) / 10, Math.round(py * 10) / 10];
      foundD = d;
    }
    if (found) out.push(found);
  }
  return out;
}

/** The walkable index for a resolved like_seed click, built once per
 *  signature (and band width) into `cache` under `prefix` — the canvas keeps
 *  one per sheet, MCP one per sheet state. */
export function likeSeedIndex(ink: ExemplarInks, cache: Map<string, unknown>, prefix: string, at: LikeSeedAt): SegmentIndex {
  const sig = `${prefix}${exemplarSignature(ink, at.seg, at.layers)}`;
  let ex = cache.get(sig) as ExemplarIndex | undefined;
  if (!ex) { ex = buildExemplarIndex(ink, at.seg, 24, at.layers); cache.set(sig, ex); }
  if (!at.band) return ex.index;
  const bk = `${sig}|band${at.band}`;
  let bi = cache.get(bk) as SegmentIndex | undefined;
  if (!bi) {
    // the strokes drawn alike under a later fill: caps of the band's ends that go under (band.ts bandCenterlines)
    const hidden: number[] = [];
    if (ink.occluded?.some((v) => v)) { const c = exemplarCandidates(ink, at.seg, 24, at.layers, true); for (let i = 0; i < c.length; i++) if (c[i]) hidden.push(i); }
    bi = buildBandIndex(ink, ex, at.band, hidden).index; cache.set(bk, bi);
  }
  return bi;
}

/** The stroke family an exemplar trace reports in its receipt. The family is
 *  not inferred — the user pointed at it — so its evidence is "user-exemplar"
 *  and its stated confidence 0.9: high, but still below a CAD layer named for
 *  the system, and the receipt's own deductions (unnamed layer, ambiguous
 *  stop, unconfirmed scale) still apply to the walk on top of it. */
export const EXEMPLAR_FAMILY_CONFIDENCE = 0.9;
export function exemplarFamily(ink: ExemplarInks, seed: number): { id: number; pen: number; dash: number; confidence: number; evidence: string[] } {
  return { id: 0, pen: ink.meta[seed] >> 4, dash: ink.dash?.[seed] ?? 0, confidence: EXEMPLAR_FAMILY_CONFIDENCE, evidence: ["user-exemplar"] };
}
