// Ported from Kentucky AI research opentakeoff/web/src/lib/linear/walk.ts @ e019c60 (Apache-2.0, (c) Kentucky AI). Provenance: untagged.
// The bidirectional walker — Stage 3's final piece (WP3.4,
// opentakeoff-corpus/goals/LINEAR_TAKEOFF.md, plan §6.4). Pure: no React,
// no DOM, no pdf.js. Consumes `graph.ts`'s `frontier()` (WP3.3) one
// frontier at a time, exactly the way the throwaway probe
// (plans/03-research/probes/trace-proto.mts) walked a chain, hardened per
// the plan's own pseudocode: same-family continuity, named stop reasons,
// hop/length caps.
//
// This module reuses WP1's own `RunVertexKind` (`types.ts`) rather than
// inventing a parallel vertex-kind vocabulary — `elbow`/`tee`/`crossing`/
// `size_change`/`riser`/`equipment`/`symbol_gap` were ALL already present
// in that type before this file existed (WP1 never produces them itself —
// only an explicit `vertex_overrides` entry could — but the type clearly
// anticipated a real trace producing them). `WalkStopReason` is its own
// type: five of its eight reasons (`dead_end`, `sheet_edge`,
// `branch_joins_main`, `ambiguous`, `family_change`, `cap`) describe why
// the WALK stopped, not what a vertex IS, and have no `RunVertexKind`
// analog at all.
//
// Two real, honest gaps this checkpoint does NOT close, both documented
// rather than faked:
//   - `equipment`/`riser` stop-reason detection needs a symbol/equipment
//     recognition signal at the dead-end point (an equipment tag, an
//     up/down riser glyph) that no existing module surfaces in a directly
//     queryable form yet. Every "end" this walker reaches that isn't
//     within `sheetEdgeTolPx` of the page bounds reports `dead_end` — the
//     honest, conservative default plan §6.2's own refusal doctrine calls
//     for, not a guessed equipment/riser label.
//   - Curved (`SEG_CURVE`) segment chains are NOT collapsed to one arc
//     vertex with a fitted radius yet (plan §6.4's own "reuse
//     markPolylineArcs' circle fit"). A walk that reaches a curve chord
//     currently treats it like any other candidate segment (each chord
//     its own hop, no `angleDeg`-based node typing since a curve chord's
//     own two directions rarely land in a clean elbow/collinear band) —
//     real behavior, not a crash, but not the single fitted-radius vertex
//     the plan calls for. Flagged as follow-up, not silently skipped.
//
// Dash-gap continuation (added post-WP3.8, GATE 3 eval finding #2,
// docs/LINEAR-TRACE-EVAL.md): a dash-dot line is drawn as many short,
// individually-disconnected strokes — real corpus measurement (Bessemer
// P101's own "CW" main) found ~9-26px dashes with ~9px gaps between them,
// at a scale where 1 ft = 36px. Ungapped, `dead_end` fires after the
// first dash every time, which is why this was GATE 3's single biggest
// recall miss. This is NOT the same mechanism as `mepconnectivity.ts`'s
// own `bridgeDanglingGaps` — checked directly before building this: that
// function requires a fitting/equipment symbol sitting IN the gap ("never
// bridged on proximity alone") and would not fire on a plain dash gap
// with no symbol in it even if wired in.
//
// The trigger is segment LENGTH, not the per-segment `dash` flag —
// checked directly against the real P101 case before assuming otherwise:
// its "CW" main's own dash marks each read `dash: 0`. The PDF does not
// use a native dash-array stroke at all; a CAD export flattened the
// dash-dot linetype into many separate SOLID short strokes, which is
// indistinguishable from a real dash pattern by the `dash` flag alone.
// `bridgeDashGap` below is walk.ts-native and narrow on purpose: it only
// triggers when the dead-ending segment is itself short (real drawn
// duct/pipe RUNS between meaningful features are rarely sub-foot; an
// isolated short stroke that dead-ends is either a print-artifact
// fragment or genuinely nothing to bridge to), when NOTHING else (any
// family) welds at the dead end either (so a real fitting/junction there
// still reports its own honest reason first), only bridges to a segment
// sharing the exact `sameFamilyContinuity` this walker already requires
// for every other hop, and only within `DASH_BRIDGE_FT` — small enough
// that a genuine physical break (a valve gap, a stub that really does
// dead-end) stays a `dead_end`, not silently swallowed.
import type { RunVertexKind } from "./types.ts";
import { angleClassOf, ELBOW_MAX_DEG, ELBOW_MIN_DEG, frontier, weldTolerancePx, type Continuation, type FrontierNode } from "./graph.ts";
import { endpointsNear, nearestSegment, segmentsInBox, type SegmentIndex } from "./index.ts";

/** Same formula as graph.ts's own private helper — folded angular
 *  difference [0,180], reused here to find which incident continues
 *  straight through a crossing. Duplicated rather than imported: both are
 *  tiny, stable, and this codebase's own convention for small geometric
 *  primitives (`index.ts`'s `projectToSeg` mirrors `geometry.js`'s
 *  `distToSeg` the same way) is to copy them, not thread a shared export
 *  through modules that otherwise have no reason to depend on each other's
 *  internals. */
function angleDiff(a: number, b: number): number {
  const d = Math.abs(a - b) % 360;
  return d > 180 ? 360 - d : d;
}
function deviationFromStraight(a: number, b: number): number {
  return 180 - angleDiff(a, b);
}

// `loop` (RELEASE-PT-R001): the walk came back onto a segment it already walked (a closed run: a loop main, a ring
// duct). The recovered continuation keeps a visited set for exactly this; without it a closed run circled until `cap`,
// summing its length once per lap (a 400 px square reported 399,900 px).
// `until`: the person ended the trace there (trimWalk) — the line may go on, they said where it stops.
export type WalkStopReason = "dead_end" | "equipment" | "sheet_edge" | "riser" | "branch_joins_main" | "ambiguous" | "family_change" | "cap" | "loop" | "until";

export interface WalkVertex {
  kind: Extract<RunVertexKind, "elbow" | "tee" | "crossing">;
  x: number; y: number;
  turnDeg?: number;              // elbow only
  angleClass?: "45" | "90" | "custom";   // elbow only
  branchSeg?: number;            // tee only — the segment index NOT taken
}

export interface WalkStop {
  reason: WalkStopReason;
  x: number; y: number;
  /** present only for `ambiguous` — the fan of candidates a UI would offer
   *  as continuations, per plan §6.3's own "offer them as continuations." */
  candidates?: Continuation[];
  /** `loop` only: the walk came round alongside its own seed stroke (a ring
   *  whose faces it changed on the way round) and closed onto it. */
  ring?: boolean;
}

export interface WalkResult {
  /** the walked polyline, in travel order, including both segment ends. */
  points: [number, number][];
  /** total walked length in the caller's own coordinate units (chord
   *  length only — see this file's header on curve chains). */
  length: number;
  vertices: WalkVertex[];
  stop: WalkStop;
  hops: number;
  /** original segment indices, one per hop, in travel order — `segs[0]` is
   *  always the seed. WP3.6's own trace receipt (plan §6.8: "the segment
   *  indices walked") needs this; nothing in WP3.4 itself consumed it, so
   *  it did not exist until that checkpoint needed it. */
  segs: number[];
  /** count of print-style dash gaps this walk jumped (see this file's
   *  header) — 0 for a solid line, or any walk that never needed one. */
  dashBridges: number;
}

export interface WalkOptions {
  maxHops?: number;
  maxLengthPx?: number;
  /** image px — an "end" within this distance of `pageBounds` reports
   *  `sheet_edge` instead of `dead_end`. */
  sheetEdgeTolPx?: number;
  pageBounds?: { minX: number; minY: number; maxX: number; maxY: number };
  /** The line is the one the person pointed at (exemplar trace, "like
   *  this line"): also bridge periodic dash gaps at any scale, turn corners
   *  whose strokes stop just short, and stop at junctions drawn with a gap.
   *  Off for the duct/pipe walk, where those rules over-trace (measured on
   *  bench:linear: precision 0.98 → 0.77). */
  exemplar?: boolean;
  /** segments already walked — shared by walkBothDirections so the second direction stops where the first closed a
   *  loop; a walk adds every segment it takes. */
  visited?: Set<number>;
  /** A dash pattern shared between the two directions of one exemplar walk
   *  (walkBothDirections): read as the gap already known, written when this
   *  walk establishes one. */
  pattern?: { gap: number | null };
  /** Exemplar walks: whether a gap (from one stroke end to the next) is
   *  filled by the linetype's inline label (gapLabels.ts) — bridged then
   *  even when it is the line's only gap. */
  gapText?: (ax: number, ay: number, bx: number, by: number) => boolean;
}

const DEFAULT_MAX_HOPS = 2000;         // trace-proto.mts's own loop ceiling
const DEFAULT_MAX_LENGTH_PX = 1e7;     // effectively unbounded unless the caller states a real sheet-scaled cap
const DEFAULT_SHEET_EDGE_TOL_PX = 3;

function segLength(index: SegmentIndex, seg: number): number {
  const dx = index.segs[seg * 4 + 2] - index.segs[seg * 4], dy = index.segs[seg * 4 + 3] - index.segs[seg * 4 + 1];
  return Math.hypot(dx, dy);
}

function pointOf(index: SegmentIndex, seg: number, end: 0 | 1): [number, number] {
  return [index.segs[seg * 4 + end * 2], index.segs[seg * 4 + end * 2 + 1]];
}

/** plan §6.4's own family-continuity rule: "pen ± 1 nibble, same dash
 *  code, same layer when layered." Reads pen/dash straight off `meta`/
 *  `dash` (the same per-segment arrays `strokes.ts` already reads them
 *  from) rather than needing the caller to resolve a `StrokeFamily`
 *  record for every hop — a family object only tells you the CURRENT
 *  segment's own group, not a neighbor's, until it's looked up too. */
function sameFamilyContinuity(index: SegmentIndex, dash: Uint8Array | null | undefined, layerOf: Int32Array | null | undefined, fromSeg: number, toSeg: number): boolean {
  const penFrom = index.meta[fromSeg] >> 4, penTo = index.meta[toSeg] >> 4;
  if (Math.abs(penFrom - penTo) > 1) return false;
  const dashFrom = dash?.[fromSeg] ?? 0, dashTo = dash?.[toSeg] ?? 0;
  if (dashFrom !== dashTo) return false;
  if (layerOf && layerOf.length) {
    const lFrom = layerOf[fromSeg] ?? -1, lTo = layerOf[toSeg] ?? -1;
    if (lFrom >= 0 && lTo >= 0 && lFrom !== lTo) return false;
  }
  return true;
}

function isNearBounds(x: number, y: number, bounds: WalkOptions["pageBounds"], tol: number): boolean {
  if (!bounds) return false;
  return x <= bounds.minX + tol || x >= bounds.maxX - tol || y <= bounds.minY + tol || y >= bounds.maxY - tol;
}

/** Widest gap (feet) a dash-gap bridge may jump — see this file's header.
 *  0.5 ft comfortably clears the one real measured case (~0.24 ft) with
 *  headroom for a coarser dash pattern elsewhere, while staying far below
 *  `mepconnectivity.ts`'s own 2 ft fitting-verified bridge (a deliberately
 *  smaller number: nothing here confirms a symbol sits in the gap, only
 *  that it's small enough to be print artifact rather than a real break). */
const DASH_BRIDGE_FT = 0.5;
/** How far the line past an inline label may turn from the line before it (gapLabels.ts). */
const LABEL_TURN_MAX_DEG = 35;
const DASH_BRIDGE_ANGLE_TOL_DEG = 10;   // a shade looser than the 8° collinear-join band (real dash drift, not a junction)
// Widest a dead-ending segment may be and still be treated as a candidate
// dash mark rather than a real run — see this file's header on why LENGTH,
// not the `dash` flag, is the trigger. 1 ft comfortably clears the longest
// real dash measured (~26px = 0.72ft at the P101 scale) with headroom,
// while a real supply/return trunk segment between two labeled features
// is essentially never this short.
const DASH_LIKE_MAX_FT = 1;

function angleOf(x1: number, y1: number, x2: number, y2: number): number {
  let a = Math.atan2(y2 - y1, x2 - x1) * 180 / Math.PI;
  if (a < 0) a += 360;
  return a;
}

/** A gap wider than `DASH_BRIDGE_FT` is still a dash gap when the line is
 *  visibly periodic — the same gap repeats. Dash patterns are drawn in paper
 *  space, so at 1"=40' a construction fence's 1/8" dashes and gaps are 5 ft
 *  each (VA 589A4 AS101); no foot limit can tell those from a real break.
 *  The pattern can: a gap no wider than ½" of paper (72 px on the 144 dpi
 *  render — CAD linetype gaps run 1/16"–3/8") and at most twice the longer
 *  stroke beside it, confirmed by the NEXT gap matching it (or by the gap
 *  this walk already established) within `DASH_PATTERN_TOL`. A wall end with
 *  a jamb never reaches here (something welds there), and a one-off
 *  collinear stroke a few feet on has no repeat to confirm it. Measured
 *  false bridge this rules out: a 4" floor stripe's end jumping 242 px onto
 *  a corner-guard tick (VA 589A4 AF101). */
export const DASH_PATTERN_MAX_GAP_PX = 72;
/** A hairpin (walkOneDirection): its short leg at most a band's width
 *  (band.ts BAND_MAX_PX), both long legs at least this many times it, the
 *  second heading back within this of the first. */
const HAIRPIN_MAX_PX = 18, HAIRPIN_LEG_RATIO = 3, HAIRPIN_BACK_DEG = 20;
/** A second lap: a step running the same way alongside a part of the walk at
 *  least LAP_MIN_TRAVEL_PX back, within a band's width (HAIRPIN_MAX_PX), parallel
 *  within LAP_PARALLEL_DEG, alongside it for LAP_MIN_OVERLAP_PX or more. */
const LAP_MIN_TRAVEL_PX = 6 * HAIRPIN_MAX_PX, LAP_PARALLEL_DEG = 5, LAP_MIN_OVERLAP_PX = HAIRPIN_MAX_PX;

/** A cap leg's ends turn at least this sharply (a radius return meets its
 *  cap square; a rounded nose's chords turn a few degrees each). */
const CAP_CORNER_DEG = 60;

/** The index of the point where a strip drawn as loose lines ended, when the
 *  walk has gone a long leg (HAIRPIN_LEG_RATIO × HAIRPIN_MAX_PX) past a short
 *  leg across it: that leg at most HAIRPIN_MAX_PX, a corner of CAP_CORNER_DEG
 *  or more at each of its ends, the walk a long leg before it and the walk
 *  since heading opposite ways within HAIRPIN_BACK_DEG, and the walk's end a
 *  band's width at most from the line it came in on. Null otherwise. Checked
 *  once per cap, as the walk passes a long leg beyond it. */
function capBehind(points: readonly [number, number][]): number | null {
  const n = points.length - 1, LONG = HAIRPIN_LEG_RATIO * HAIRPIN_MAX_PX;
  const step = (k: number) => Math.hypot(points[k + 1][0] - points[k][0], points[k + 1][1] - points[k][1]);
  const lastStep = step(n - 1);
  const turn = (a: number, b: number, c: number) => {
    const ux = points[b][0] - points[a][0], uy = points[b][1] - points[a][1], vx = points[c][0] - points[b][0], vy = points[c][1] - points[b][1];
    const U = Math.hypot(ux, uy), V = Math.hypot(vx, vy);
    return U < 1e-6 || V < 1e-6 ? 0 : Math.acos(Math.max(-1, Math.min(1, (ux * vx + uy * vy) / (U * V)))) * 180 / Math.PI;
  };
  // after: the walk from the cap's far end (k1) to the walk's end; it crossed LONG with the last step
  let after = lastStep;
  for (let k1 = n - 1; k1 >= 2; k1--) {
    if (k1 < n - 1) after += step(k1);
    if (after - lastStep >= LONG) break;
    if (after < LONG) continue;
    const k0 = k1 - 1, lb = step(k0);
    if (lb < 1 || lb > HAIRPIN_MAX_PX) continue;
    if (turn(k0 - 1, k0, k1) < CAP_CORNER_DEG || turn(k0, k1, k1 + 1) < CAP_CORNER_DEG) continue;
    // before: the walk a long leg back from the cap's near end
    let j = k0, back = 0;
    while (j > 0 && back < LONG) { back += step(j - 1); j--; }
    if (back < HAIRPIN_LEG_RATIO * lb) continue;
    const ax = points[k0][0] - points[j][0], ay = points[k0][1] - points[j][1], A = Math.hypot(ax, ay);
    const cx = points[n][0] - points[k1][0], cy = points[n][1] - points[k1][1], C = Math.hypot(cx, cy);
    if (A < 1e-6 || C < 1e-6 || (ax * cx + ay * cy) / (A * C) > -Math.cos(HAIRPIN_BACK_DEG * Math.PI / 180)) continue;
    if (Math.abs((points[n][0] - points[j][0]) * ay - (points[n][1] - points[j][1]) * ax) / A > HAIRPIN_MAX_PX) continue;
    return k0;
  }
  return null;
}

/** The earliest part of the walk the step (x,y)→(nx,ny) runs alongside the
 *  same way, and the point on the step abreast of where that part begins (the
 *  step's start when it is alongside from the first). Null when it runs
 *  alongside nothing walked. */
function lapAlongside(points: readonly [number, number][], x: number, y: number, nx: number, ny: number): { i: number; at: [number, number] } | null {
  const dx = nx - x, dy = ny - y, L = Math.hypot(dx, dy);
  if (L < 1e-6) return null;
  const ux = dx / L, uy = dy / L;
  // the walk back from (x,y): parts closer than LAP_MIN_TRAVEL_PX are the way it came
  let travel = Math.hypot(x - points[points.length - 1][0], y - points[points.length - 1][1]), last = points.length - 1;
  while (last > 0 && travel < LAP_MIN_TRAVEL_PX) { travel += Math.hypot(points[last][0] - points[last - 1][0], points[last][1] - points[last - 1][1]); last--; }
  for (let i = 0; i < last; i++) {
    const [ax, ay] = points[i], [bx, by] = points[i + 1], ex = bx - ax, ey = by - ay, E = Math.hypot(ex, ey);
    if (E < 1e-6 || (ex * ux + ey * uy) / E < Math.cos(LAP_PARALLEL_DEG * Math.PI / 180)) continue;
    const ta = (ax - x) * ux + (ay - y) * uy, tb = (bx - x) * ux + (by - y) * uy;
    if (Math.min(tb, L) - Math.max(ta, 0) < Math.min(LAP_MIN_OVERLAP_PX, E / 2)) continue;
    const off = (px: number, py: number) => Math.abs((px - x) * uy - (py - y) * ux);
    const s0 = Math.max(ta, 0), s1 = Math.min(tb, L);
    // the earlier part's distance from the step's line where the two overlap
    const at = (t: number) => { const f = (t - ta) / (tb - ta); return off(ax + ex * f, ay + ey * f); };
    if (at(s0) > HAIRPIN_MAX_PX || at(s1) > HAIRPIN_MAX_PX) continue;
    return { i, at: [x + ux * s0, y + uy * s0] };
  }
  return null;
}
export const DASH_PATTERN_GAP_PER_STROKE = 2;
const DASH_PATTERN_TOL = 0.35;

type Bridge = { seg: number; end: 0 | 1; gapDist: number; patterned: boolean };

/** Same-family strokes whose near end sits within `r` of (x, y) and which
 *  continue straight on along `travelDeg`, nearest first. */
function straightOnCandidates(
  index: SegmentIndex, dash: Uint8Array | null | undefined, layerOf: Int32Array | null | undefined,
  curSeg: number, x: number, y: number, travelDeg: number, r: number, turnTolDeg = DASH_BRIDGE_ANGLE_TOL_DEG,
): { seg: number; end: 0 | 1; gapDist: number }[] {
  const out: { seg: number; end: 0 | 1; gapDist: number }[] = [];
  for (const { seg, end } of endpointsNear(index, x, y, r, (seg) => seg !== curSeg && sameFamilyContinuity(index, dash, layerOf, curSeg, seg))) {
    const [nx, ny] = pointOf(index, seg, end);
    const gapDist = Math.hypot(nx - x, ny - y);
    if (gapDist < 1e-9) continue;   // touching, not a gap — frontier() would already have welded this
    if (angleDiff(travelDeg, angleOf(x, y, nx, ny)) > DASH_BRIDGE_ANGLE_TOL_DEG) continue;
    const [fx, fy] = pointOf(index, seg, end === 0 ? 1 : 0);
    if (angleDiff(travelDeg, angleOf(nx, ny, fx, fy)) > turnTolDeg) continue;
    out.push({ seg, end, gapDist });
  }
  return out.sort((a, b) => a.gapDist - b.gapDist);
}

/** The original foot-limited bridge: nearest straight-on stroke within `r`. */
function bridgeWithin(
  index: SegmentIndex, dash: Uint8Array | null | undefined, layerOf: Int32Array | null | undefined,
  curSeg: number, x: number, y: number, travelDeg: number, r: number,
): Bridge | null {
  if (!(r > 0)) return null;
  const c = straightOnCandidates(index, dash, layerOf, curSeg, x, y, travelDeg, r)[0];
  return c ? { ...c, patterned: false } : null;
}

const gapMatches = (g: number, ref: number) => Math.abs(g - ref) <= DASH_PATTERN_TOL * ref + 1;

/** Attempt to jump a print-style dash gap at a dead end: the nearest
 *  same-family segment whose approach direction AND own onward direction
 *  both continue roughly straight through — not just "something
 *  family-matched is nearby," which would just as happily bridge a parallel
 *  run a dash pitch away. `travelDeg` is the direction the walk is heading.
 *  Two ways a gap qualifies: within `DASH_BRIDGE_FT` from a dash-sized
 *  stroke (`shortStroke`), or periodic at any scale (see
 *  `DASH_PATTERN_GAP_PER_STROKE`); `patternGap` is the gap this walk has
 *  already bridged that way. Returns null on no qualifying candidate (the
 *  normal case for a solid line, or a real dead end past the last dash). */
function bridgeDashGap(
  index: SegmentIndex, dash: Uint8Array | null | undefined, layerOf: Int32Array | null | undefined,
  curSeg: number, x: number, y: number, travelDeg: number, ppf: number, shortStroke: boolean, patternGap: number | null, patterns: boolean,
  dashLen = 0,
): Bridge | null {
  const footR = DASH_BRIDGE_FT * (ppf || 0);
  // the dash the gap follows, on a line already walked as dashed: on a curve one dash is several chords,
  // and the last chord alone is shorter than the gaps of its own pattern (Johns Creek GA's road frontage,
  // 7 px chords of 18 px dashes round its arc). A solid line has no pattern, and keeps its stroke's length.
  const curLen = patternGap != null ? Math.max(segLength(index, curSeg), dashLen) : segLength(index, curSeg);
  if (!patterns) return shortStroke ? bridgeWithin(index, dash, layerOf, curSeg, x, y, travelDeg, footR) : null;
  const r = Math.max(shortStroke ? footR : 0, Math.min(DASH_PATTERN_MAX_GAP_PX, DASH_PATTERN_GAP_PER_STROKE * curLen), patternGap ? patternGap * (1 + DASH_PATTERN_TOL) + 1 : 0);
  if (!(r > 0)) return null;
  for (const c of straightOnCandidates(index, dash, layerOf, curSeg, x, y, travelDeg, r)) {
    if (shortStroke && c.gapDist <= footR) return { ...c, patterned: false };
    const candLen = segLength(index, c.seg);
    if (c.gapDist > DASH_PATTERN_MAX_GAP_PX || c.gapDist > DASH_PATTERN_GAP_PER_STROKE * Math.max(curLen, candLen)) continue;
    if (patternGap != null) {
      if (gapMatches(c.gapDist, patternGap)) return { ...c, patterned: true };
      continue;
    }
    // No pattern yet: the next gap along must repeat this one.
    const [fx, fy] = pointOf(index, c.seg, c.end === 0 ? 1 : 0);
    const reach = c.gapDist * (1 + DASH_PATTERN_TOL) + 1;
    const next = straightOnCandidates(index, dash, layerOf, c.seg, fx, fy, travelDeg, reach)
      .find((n) => n.seg !== curSeg && gapMatches(n.gapDist, c.gapDist));
    if (next) return { ...c, patterned: true };
  }
  return null;
}

/** A linetype's text (linetypeTextBridge): the longest gap it fills (image px; its box is at most 80 px
 *  and leaves room either side), how short its strokes are (1/8" SHX lettering at 144 dpi is 11-16 px),
 *  how far off the line's axis its letters reach, how many strokes it takes, how many must run across
 *  the line (a dash pattern's pieces all lie along it), and how far off the axis the line must resume. */
const LINETYPE_TEXT_MAX_GAP_PX = 160, LINETYPE_TEXT_STROKE_PX = 16, LINETYPE_TEXT_HALF_PX = 12;
const LINETYPE_TEXT_MIN_STROKES = 6, LINETYPE_TEXT_ACROSS = 3, LINETYPE_TEXT_ACROSS_DEG = 30, LINETYPE_TEXT_AXIS_PX = 1.5;
/** The share of the gap its text spans along the line, at least (gapLabels.ts GLYPH_GAP_SHARE). */
const LINETYPE_TEXT_GAP_SHARE = 0.35;

/** At a dead end, the line resuming on its own axis past a gap filled by its own name: a CAD linetype
 *  draws its text in the line's pen and layer, so it is in the exemplar index with the line. The gap holds
 *  only short strokes (no other line of the pen crosses it), at least LINETYPE_TEXT_MIN_STROKES of them
 *  within LINETYPE_TEXT_HALF_PX of the axis, LINETYPE_TEXT_ACROSS or more of them at
 *  LINETYPE_TEXT_ACROSS_DEG or more to it, spanning LINETYPE_TEXT_GAP_SHARE of the gap; and the stroke
 *  beyond starts within LINETYPE_TEXT_AXIS_PX of the axis and heads on along it. The nearest such stroke,
 *  or null. */
function linetypeTextBridge(
  index: SegmentIndex, dash: Uint8Array | null | undefined, layerOf: Int32Array | null | undefined,
  curSeg: number, x: number, y: number, travelDeg: number, visited: Set<number>,
): { seg: number; end: 0 | 1; gapDist: number } | null {
  const ux = Math.cos(travelDeg * Math.PI / 180), uy = Math.sin(travelDeg * Math.PI / 180);
  const across = (px: number, py: number) => (px - x) * -uy + (py - y) * ux, along = (px: number, py: number) => (px - x) * ux + (py - y) * uy;
  const beyond = straightOnCandidates(index, dash, layerOf, curSeg, x, y, travelDeg, LINETYPE_TEXT_MAX_GAP_PX, 5)
    .filter((c) => !visited.has(c.seg) && Math.abs(across(...pointOf(index, c.seg, c.end))) <= LINETYPE_TEXT_AXIS_PX);
  for (const c of beyond) {
    const [nx, ny] = pointOf(index, c.seg, c.end), gap = along(nx, ny);
    if (gap < 2 * LINETYPE_TEXT_HALF_PX) continue;
    const bx = [x, nx, x - uy * LINETYPE_TEXT_HALF_PX, x + uy * LINETYPE_TEXT_HALF_PX, nx - uy * LINETYPE_TEXT_HALF_PX, nx + uy * LINETYPE_TEXT_HALF_PX];
    const by = [y, ny, y + ux * LINETYPE_TEXT_HALF_PX, y - ux * LINETYPE_TEXT_HALF_PX, ny + ux * LINETYPE_TEXT_HALF_PX, ny - ux * LINETYPE_TEXT_HALF_PX];
    let n = 0, crossing = 0, other = false, lo = Infinity, hi = -Infinity;
    for (const k of segmentsInBox(index, Math.min(...bx), Math.min(...by), Math.max(...bx), Math.max(...by))) {
      if (k === curSeg || k === c.seg) continue;
      const [ax, ay] = pointOf(index, k, 0), [ex, ey] = pointOf(index, k, 1);
      const ta = along(ax, ay), te = along(ex, ey), qa = across(ax, ay), qe = across(ex, ey);
      // only what reaches into the gap, within its letters' reach of the axis (a line across it does)
      const H = LINETYPE_TEXT_HALF_PX;
      if (Math.max(ta, te) <= 0 || Math.min(ta, te) >= gap || (qa > H && qe > H) || (qa < -H && qe < -H)) continue;
      const L = Math.hypot(ex - ax, ey - ay);
      if (L > LINETYPE_TEXT_STROKE_PX || Math.min(ta, te) < 0 || Math.max(ta, te) > gap || Math.max(Math.abs(qa), Math.abs(qe)) > H) { other = true; break; }
      n++;
      lo = Math.min(lo, ta, te); hi = Math.max(hi, ta, te);
      if (L > 1e-6 && Math.abs(qe - qa) / L >= Math.sin(LINETYPE_TEXT_ACROSS_DEG * Math.PI / 180)) crossing++;
    }
    // and the text fills the gap, as a label does (gapLabels.ts GLYPH_GAP_SHARE): a short mark in a long break is not its name
    if (!other && n >= LINETYPE_TEXT_MIN_STROKES && crossing >= LINETYPE_TEXT_ACROSS && hi - lo >= LINETYPE_TEXT_GAP_SHARE * gap) return c;
    // the nearest resumption decides: one farther on is past more than this gap
    return null;
  }
  return null;
}

/** Image px — how close an unwelded stroke end must come to a node to count
 *  as an arm leaving it: the run going on round a corner whose strokes do
 *  not quite meet, or a junction. About 1/18" on the 144 dpi render. */
const NEAR_MISS_PX = 8;
/** The longest last piece an exemplar walk drops for leading on under a fill
 *  (index.underEnds): 4 ft, and at least 24 px where the scale is unknown. */
const UNDER_FILL_STUB_FT = 4;
const UNDER_FILL_STUB_PX = 24;

/** An arm is a stroke of real length — at least twice the near-miss reach
 *  and half the stroke we arrived on — so a gate leaf's chord or a tick
 *  ending beside the line never turns or stops the walk. */
function armHasLength(index: SegmentIndex, arm: number, curSeg: number): boolean {
  return segLength(index, arm) >= Math.max(2 * NEAR_MISS_PX, 0.5 * segLength(index, curSeg));
}

function nearMissArms(index: SegmentIndex, node: FrontierNode, curSeg: number, x: number, y: number, familyFilter: (seg: number) => boolean): Continuation[] {
  const incidentSegs = new Set(node.incident.map((c) => c.seg));
  const out: Continuation[] = [];
  for (const { seg, end } of endpointsNear(index, x, y, NEAR_MISS_PX, (k) => k !== curSeg && !incidentSegs.has(k) && familyFilter(k) && segLength(index, k) >= MICRO_STROKE_PX)) {
    const [nx, ny] = pointOf(index, seg, end);
    const [fx, fy] = pointOf(index, seg, end === 0 ? 1 : 0);
    if (Math.hypot(fx - x, fy - y) <= Math.hypot(nx - x, ny - y)) continue;   // its far end is no farther: not an arm leaving here
    const deg = angleOf(x, y, fx, fy);
    // along an incident (a parallel or overlapping stroke) is not an arm
    if (node.incident.some((c) => angleDiff(c.angleDeg, deg) <= DASH_BRIDGE_ANGLE_TOL_DEG)) continue;
    if (!out.some((c) => c.seg === seg)) out.push({ seg, end, angleDeg: deg });
  }
  return out;
}

/** Image px — strokes shorter than this at a node are marks on the line (a
 *  survey point's tick, an "x" of a fence linetype, a leader's barb), not
 *  where an exemplar line goes on. */
const MICRO_STROKE_PX = 3;
const EXEMPLAR_COLLINEAR_DEG = 8;   // graph.ts's collinear band

/** An exemplar walk's second reading of a node `frontier()` left ambiguous:
 *  set aside marks shorter than `MICRO_STROKE_PX` and strokes that merely
 *  overlap the one we arrived on or each other (a line drawn twice), then
 *  no onward stroke is an end, one onward stroke is the line — straight on through anything
 *  crossing it (the x's drawn through a fence), or round any bend short of a
 *  hairpin (a property line's 10° deflection is a corner, not a junction) —
 *  and two onward strokes with exactly one straight-through pair are a tee.
 *  Anything else stays ambiguous. */
/** Image px: a symbol's marks on a line are strokes this short, and what is welded to them reaches no
 *  stroke longer than SYMBOL_ARM_PX within this far of where they leave the node. */
const SYMBOL_ARM_PX = 16, SYMBOL_REACH_PX = 20;
/** Degrees: the way on past a symbol runs within this of straight (Newark's fence steps 24° round its post). */
const SYMBOL_WAY_DEG = 35;
/** The first stroke longer than SYMBOL_ARM_PX the arm `seg` (leaving a node at its end `end`) is, or
 *  reaches through strokes welded on from its far end within SYMBOL_REACH_PX, nearest first; `curSeg`
 *  when it comes back to the stroke the walk arrived on; -1 when it reaches none. */
function reachesLong(index: SegmentIndex, seg: number, end: 0 | 1, curSeg: number): number {
  if (segLength(index, seg) > SYMBOL_ARM_PX) return seg;
  const seen = new Set<number>([seg]);
  let front: { at: [number, number]; run: number }[] = [{ at: pointOf(index, seg, end === 0 ? 1 : 0), run: segLength(index, seg) }];
  while (front.length) {
    const next: typeof front = [];
    let best = -1, bestRun = Infinity;
    for (const f of front) {
      if (f.run > SYMBOL_REACH_PX) continue;
      for (const { seg: k, end: e } of endpointsNear(index, f.at[0], f.at[1], 0.75, (k) => !seen.has(k))) {
        seen.add(k);
        if (k === curSeg) { if (f.run < bestRun) { best = curSeg; bestRun = f.run; } continue; }
        const L = segLength(index, k);
        if (L > SYMBOL_ARM_PX) { if (f.run < bestRun) { best = k; bestRun = f.run; } continue; }
        next.push({ at: pointOf(index, k, e === 0 ? 1 : 0), run: f.run + L });
      }
    }
    if (best >= 0) return best;
    if (seen.size > 200) return seg;   // a dense tangle is not a small symbol: let it stand as its own way
    front = next;
  }
  return arcGoesOn(index, seg, end, curSeg);
}
/** Degrees: how near parallel to the line walked the line a rung reaches must run (rungAcross), and
 *  the least a rung leaves the line walked at. */
const RUNG_PARALLEL_DEG = 15, RUNG_ACROSS_DEG = 30;
/** A rung is one of a band's fill: at least this many other strokes of about its length (half to
 *  twice) lie within its length of the node, within RUNG_FILL_DEG of parallel to it. A hairpin
 *  stall stripe's one cap has none. */
const RUNG_FILL_MIN = 3, RUNG_FILL_DEG = 10;
/** Whether the arm `c`, leaving the node the walk reached on `mine`, is a rung of a band: no longer
 *  than SYMBOL_ARM_PX, leaving across the line walked, with its far end on a stroke at least twice its
 *  length that runs parallel to the line walked — the line's other edge — and one of a fill of such
 *  strokes (RUNG_FILL_MIN). A curb drawn as two edges
 *  filled with short hairline strokes (Newburgh NY 17K's curb, its zigzag fill ending on the edges'
 *  joints round the radius) or a hatched wall's edge is one line; its rungs are no way on. */
function rungAcross(index: SegmentIndex, c: Continuation, mine: Continuation): boolean {
  const L = segLength(index, c.seg);
  if (L > SYMBOL_ARM_PX || L < 1e-6) return false;
  const across = deviationFromStraight(mine.angleDeg, c.angleDeg);
  if (180 - across < RUNG_ACROSS_DEG || across < RUNG_ACROSS_DEG) return false;
  const S = index.segs, [nx, ny] = pointOf(index, c.seg, c.end), [fx, fy] = pointOf(index, c.seg, c.end === 0 ? 1 : 0), tol = 0.75;
  const rungDeg = c.angleDeg % 180;
  let fill = 0;
  for (const k of segmentsInBox(index, nx - L, ny - L, nx + L, ny + L)) {
    if (k === c.seg) continue;
    const kL = segLength(index, k);
    if (kL < L / 2 || kL > 2 * L) continue;
    const d = Math.abs(angleOf(S[k * 4], S[k * 4 + 1], S[k * 4 + 2], S[k * 4 + 3]) % 180 - rungDeg);
    if (Math.min(d, 180 - d) <= RUNG_FILL_DEG && ++fill >= RUNG_FILL_MIN) break;
  }
  if (fill < RUNG_FILL_MIN) return false;
  const lineDeg = mine.angleDeg % 180;
  for (const k of segmentsInBox(index, fx - tol - L, fy - tol - L, fx + tol + L, fy + tol + L)) {
    if (k === c.seg || k === mine.seg) continue;
    const ax = S[k * 4], ay = S[k * 4 + 1], bx = S[k * 4 + 2], by = S[k * 4 + 3], len = Math.hypot(bx - ax, by - ay);
    if (len < 2 * L) continue;
    const d = Math.abs(angleOf(ax, ay, bx, by) % 180 - lineDeg);
    if (Math.min(d, 180 - d) > RUNG_PARALLEL_DEG) continue;
    // on it, or on it run on a rung's length past its end (an edge gone on on another CAD layer)
    const t = Math.max(-L / len, Math.min(1 + L / len, ((fx - ax) * (bx - ax) + (fy - ay) * (by - ay)) / (len * len)));
    if (Math.hypot(ax + t * (bx - ax) - fx, ay + t * (by - ay) - fy) <= tol) return true;
  }
  return false;
}
/** Image px of chord an arc may be followed along (arcGoesOn): a few times SYMBOL_REACH_PX. */
const ARC_FOLLOW_PX = 3 * SYMBOL_REACH_PX;
/** An arm that is the start of a line drawn in short chords, one way on at every joint, that gets
 *  farther than SYMBOL_REACH_PX from the node — a curb face round an inlet's bump, 1.5 px chords
 *  (Palm Beach Gardens FL 20425) — goes on: the stroke where it got that far. A symbol's round
 *  stays within its own diameter of the node. -1 otherwise. */
function arcGoesOn(index: SegmentIndex, seg: number, end: 0 | 1, curSeg: number): number {
  const [x0, y0] = pointOf(index, seg, end);
  let k = seg, at = pointOf(index, seg, end === 0 ? 1 : 0), run = segLength(index, seg);
  const seen = new Set<number>([seg]);
  while (run <= ARC_FOLLOW_PX) {
    if (Math.hypot(at[0] - x0, at[1] - y0) > SYMBOL_REACH_PX) return k;
    const on = endpointsNear(index, at[0], at[1], 0.75, (j) => !seen.has(j));
    if (on.length !== 1 || on[0].seg === curSeg) return -1;
    k = on[0].seg; seen.add(k);
    at = pointOf(index, k, on[0].end === 0 ? 1 : 0);
    run += segLength(index, k);
  }
  return -1;
}
/** Whether the arm leads on at all (reachesLong finds a stroke of real length that is not the one arrived on). */
function leadsOn(index: SegmentIndex, seg: number, end: 0 | 1): boolean {
  return reachesLong(index, seg, end, -1) >= 0;
}

/** Degrees: the turn per joint a run of chords must keep to be an arc (ARC_TURN_MIN..MAX_DEG), how far
 *  its joints may differ, and how many joints back it is read from. */
const ARC_TURN_MIN_DEG = 2, ARC_TURN_MAX_DEG = 30, ARC_TURN_SPREAD_DEG = 4, ARC_JOINTS = 3;
/** On an arc — the walk's last ARC_JOINTS joints each turning the same way by about the same amount —
 *  the one arm at an ambiguous node that turns on the same way by that amount is the arc going on:
 *  Neptune NJ PF-17-31's hatched curb rounds its corner in 11° steps and meets a hatch line's mitre
 *  at the last joint, 26° the other way. Undefined when none does, or more than one. */
function arcWayOn(points: readonly [number, number][], mine: Continuation | undefined, others: readonly Continuation[]): Continuation | undefined {
  const n = points.length;
  if (!mine || n < ARC_JOINTS + 2) return undefined;
  const heading = (i: number) => angleOf(points[i - 1][0], points[i - 1][1], points[i][0], points[i][1]);
  const signed = (a: number, b: number) => ((b - a + 540) % 360) - 180;
  const turns: number[] = [];
  for (let i = n - ARC_JOINTS; i < n; i++) turns.push(signed(heading(i - 1), heading(i)));
  const side = Math.sign(turns[0]);
  if (turns.some((t) => Math.sign(t) !== side || Math.abs(t) < ARC_TURN_MIN_DEG || Math.abs(t) > ARC_TURN_MAX_DEG)) return undefined;
  if (Math.max(...turns) - Math.min(...turns) > ARC_TURN_SPREAD_DEG) return undefined;
  const mean = turns.reduce((a, b) => a + b, 0) / turns.length, travel = (mine.angleDeg + 180) % 360;
  const keep = others.filter((c) => Math.abs(signed(travel, c.angleDeg) - mean) <= ARC_TURN_SPREAD_DEG);
  // one way on (a stroke drawn twice is one way)
  return keep.length && keep.every((c) => angleDiff(c.angleDeg, keep[0].angleDeg) <= 1) ? keep[0] : undefined;
}

/** Degrees and px: how near parallel, and how near the line walked, the strokes of a set must lie
 *  (setAlong), and the fewest besides the arm. */
const SET_PARALLEL_DEG = 2, SET_END_PX = 1, SET_MIN_OTHERS = 3, SET_SPACING_MIN_PX = 4, SET_SPACING_TOL = 0.25;
/** Whether `arm`, leaving `line` at its corner (cx, cy), is one of a set: at least SET_MIN_OTHERS other
 *  strokes parallel to it, half to twice its length, each with an end on `line` (within SET_END_PX of
 *  it, inside its extent), spaced along it — a quarter of the arm's length or more from the corner and
 *  from each other, and evenly (SET_SPACING_TOL). A curb's other faces turning at the same corner end
 *  beside it, not along the line; its other legs along the line are a few, at no pitch. */
function setAlong(index: SegmentIndex, line: number, arm: number, cx: number, cy: number): boolean {
  const S = index.segs, L = segLength(index, arm);
  if (L < 1e-6) return false;
  const ax = S[line * 4], ay = S[line * 4 + 1], bx = S[line * 4 + 2], by = S[line * 4 + 3], len = Math.hypot(bx - ax, by - ay);
  if (len < 1e-6) return false;
  const deg = angleOf(S[arm * 4], S[arm * 4 + 1], S[arm * 4 + 2], S[arm * 4 + 3]) % 180;
  const onLine = (px: number, py: number) => {
    const t = ((px - ax) * (bx - ax) + (py - ay) * (by - ay)) / (len * len);
    return t >= 0 && t <= 1 && Math.abs((bx - ax) * (py - ay) - (by - ay) * (px - ax)) / len <= SET_END_PX;
  };
  const gap = Math.max(SET_SPACING_MIN_PX, L / 4), at: number[] = [0];
  for (const k of segmentsInBox(index, Math.min(ax, bx) - 2 * L, Math.min(ay, by) - 2 * L, Math.max(ax, bx) + 2 * L, Math.max(ay, by) + 2 * L)) {
    if (k === arm || k === line) continue;
    const kL = segLength(index, k);
    if (kL < L / 2 || kL > 2 * L) continue;
    const d = Math.abs(angleOf(S[k * 4], S[k * 4 + 1], S[k * 4 + 2], S[k * 4 + 3]) % 180 - deg);
    if (Math.min(d, 180 - d) > SET_PARALLEL_DEG) continue;
    for (const e of [0, 1]) {
      const px = S[k * 4 + e * 2], py = S[k * 4 + e * 2 + 1];
      if (!onLine(px, py)) continue;
      const from = Math.hypot(px - cx, py - cy);
      if (at.every((t) => Math.abs(t - from) >= gap)) at.push(from);
      break;
    }
  }
  if (at.length <= SET_MIN_OTHERS) return false;
  // evenly spaced from the corner on, as a hatch's lines or a row's stalls are
  at.sort((p, q) => p - q);
  const gaps = at.slice(1).map((t, i) => t - at[i]).sort((p, q) => p - q), mid = gaps[gaps.length >> 1];
  return gaps.every((g) => Math.abs(g - mid) <= SET_SPACING_TOL * mid);
}

/** Whether no stroke of a micro-stroke's length or more goes on from stroke `seg`'s end `end`, welded
 *  end to end there: a hatch line that stops on its outline's far side (touching it mid-stroke) leads on
 *  to nothing. */
function endsFree(index: SegmentIndex, seg: number, end: 0 | 1): boolean {
  const [px, py] = pointOf(index, seg, end);
  return !endpointsNear(index, px, py, 0.75).some((c) => c.seg !== seg && segLength(index, c.seg) >= MICRO_STROKE_PX);
}

function exemplarNode(index: SegmentIndex, node: FrontierNode, curSeg: number): FrontierNode {
  if (node.type !== "ambiguous") return node;
  const mine = node.incident.find((c) => c.seg === curSeg);
  if (!mine) return node;
  // marks set aside; a stroke lying back along the one we arrived on overlaps
  // it (a line drawn twice, out of phase); one stroke per onward direction
  const onward: Continuation[] = [];
  // a band's fill strokes, crossing to its other edge, are no way on (rungAcross)
  const away = (c: Continuation) => c.seg !== curSeg && angleDiff(c.angleDeg, mine.angleDeg) > EXEMPLAR_COLLINEAR_DEG && !rungAcross(index, c, mine);
  for (const c of node.incident
    .filter((c) => away(c) && segLength(index, c.seg) >= MICRO_STROKE_PX)
    .sort((a, b) => segLength(index, b.seg) - segLength(index, a.seg))) {
    if (!onward.some((o) => angleDiff(o.angleDeg, c.angleDeg) <= EXEMPLAR_COLLINEAR_DEG)) onward.push(c);
  }
  // with no way on of a micro-stroke's length or more, a shorter chord is still the line where it is the
  // one way on, near enough straight (a fence rounding its corner post on 2-3 px chords, a survey point's
  // circle drawn through it); otherwise the node is an end, as before (the dash rules look past it)
  if (!onward.length) {
    const ways = new Map<number, Continuation>();
    for (const c of node.incident.filter(away)) {
      const to = reachesLong(index, c.seg, c.end, curSeg);
      if (to < 0 || to === curSeg) continue;
      const had = ways.get(to);
      if (!had || deviationFromStraight(mine.angleDeg, c.angleDeg) < deviationFromStraight(mine.angleDeg, had.angleDeg)) ways.set(to, c);
    }
    const [only] = ways.values();
    if (ways.size === 1 && deviationFromStraight(mine.angleDeg, only.angleDeg) <= SYMBOL_WAY_DEG) onward.push(only);
  }
  // A symbol drawn on the line at the node (a survey point's circle and X over a fence's corner post,
  // Newark DE C-2's chain-link fence): an arm that reaches no stroke of real length within
  // SYMBOL_REACH_PX, or reaches only the line it came in on, is its mark; arms that reach the same
  // stroke (the line, and the circle it runs through) are one way on, the most nearly straight. Set
  // aside when one way on is left.
  if (onward.length > 1) {
    const ways = new Map<number, Continuation>();
    for (const c of onward) {
      const to = reachesLong(index, c.seg, c.end, curSeg);
      if (to < 0 || to === curSeg) continue;
      const had = ways.get(to);
      if (!had || deviationFromStraight(mine.angleDeg, c.angleDeg) < deviationFromStraight(mine.angleDeg, had.angleDeg)) ways.set(to, c);
    }
    // the one way left goes on past the symbol, near enough straight; a turn there is the run's end or a junction
    if (ways.size === 1) {
      const [only] = ways.values();
      if (deviationFromStraight(mine.angleDeg, only.angleDeg) <= SYMBOL_WAY_DEG) onward.splice(0, onward.length, only);
    }
  }
  const kept = [mine, ...onward];
  if (!onward.length) return { ...node, incident: kept, crossing: [], type: "end" };
  if (onward.length === 1) {
    const dev = deviationFromStraight(mine.angleDeg, onward[0].angleDeg);
    if (dev < EXEMPLAR_COLLINEAR_DEG) return { ...node, incident: kept, type: node.crossing.length ? "crossing" : "collinear" };
    if (dev <= ELBOW_MAX_DEG) return { ...node, incident: kept, crossing: [], type: "elbow", elbow: { turnDeg: dev, angleClass: angleClassOf(dev) } };
    return node;
  }
  if (onward.length === 2) {
    const all = [mine, ...onward];
    const pairs: [number, number, number][] = [[0, 1, 2], [0, 2, 1], [1, 2, 0]];
    const through = pairs.filter(([a, b]) => deviationFromStraight(all[a].angleDeg, all[b].angleDeg) < EXEMPLAR_COLLINEAR_DEG);
    if (through.length === 1) {
      const [a, b, br] = through[0];
      const idx = (c: Continuation) => kept.indexOf(c);
      return { ...node, incident: kept, type: "tee", tee: { mainA: idx(all[a]), mainB: idx(all[b]), branch: idx(all[br]) } };
    }
  }
  return node;
}

/** Walk from `seedSeg`, starting at whichever of its own two ends is
 *  `atEnd`, heading away from the segment (i.e., the chain begins with
 *  `seedSeg`'s OTHER end, then `seedSeg`'s `atEnd` point, then continues
 *  outward) — the probe's own `follow(k0, fromEnd)` convention exactly.
 *  ONE direction only; `walkBothDirections` below is the estimator-facing
 *  entry point that combines both. */
export function walkOneDirection(
  index: SegmentIndex, seedSeg: number, atEnd: 0 | 1, ppf: number,
  ctx: { dash?: Uint8Array | null; layerOf?: Int32Array | null },
  opts: WalkOptions = {},
): WalkResult {
  const maxHops = opts.maxHops ?? DEFAULT_MAX_HOPS;
  const maxLengthPx = opts.maxLengthPx ?? DEFAULT_MAX_LENGTH_PX;
  const sheetEdgeTolPx = opts.sheetEdgeTolPx ?? DEFAULT_SHEET_EDGE_TOL_PX;
  const exemplar = !!opts.exemplar;

  const otherEnd = pointOf(index, seedSeg, atEnd === 0 ? 1 : 0);
  const startEnd = pointOf(index, seedSeg, atEnd);
  const points: [number, number][] = [otherEnd, startEnd];
  const vertices: WalkVertex[] = [];
  const segs: number[] = [seedSeg];
  let length = segLength(index, seedSeg);
  let hops = 1;
  let curSeg = seedSeg;
  let [x, y] = startEnd;
  let dashBridges = 0;
  // a dash pattern the other direction already established (walkBothDirections shares one holder)
  let patternGap: number | null = opts.pattern?.gap ?? null;
  const visited = opts.visited ?? new Set<number>();
  visited.add(seedSeg);

  // exemplar walks: the drawn length since the last gap bridged, the dash the walk is on (bridgeDashGap)
  let dashRun = exemplar ? segLength(index, seedSeg) : 0;
  // the walk as it stood before its last step, for taking that step back (a reversal, below)
  let before = { n: points.length, length, segs: segs.length, vertices: vertices.length, hops, x, y, curSeg };
  // the walk's state at each step, for cutting it back to a strip's end (capBehind, below)
  const marks = [before];
  while (true) {
    if (hops >= maxHops || length >= maxLengthPx) return { points, length, vertices, segs, dashBridges, stop: { reason: "cap", x, y }, hops };
    // A step that heads straight back alongside the leg it ends, a band's width off at most, with no
    // leg across between them, is a strip drawn as two close lines walked out along one face and back
    // along the other (Yorktown 380 Downing's curb, its faces 2 px apart). Whatever path took the step
    // (a joint, a bridged gap), the run ends where it turned.
    if (exemplar && points.length > before.n && before.n >= 2) {
      const k = before.n - 1, [bx, by] = points[k];
      // the way it came: from the point at least a long leg's length back along the walk
      let j = k - 1, back = 0;
      while (j > 0 && (back += Math.hypot(points[j + 1][0] - points[j][0], points[j + 1][1] - points[j][1])) < HAIRPIN_LEG_RATIO * HAIRPIN_MAX_PX) j--;
      const [ax, ay] = points[j], [cx, cy] = points[points.length - 1];
      const la = Math.hypot(bx - ax, by - ay), lc = Math.hypot(cx - bx, cy - by);
      if (la > 1e-6 && lc >= HAIRPIN_LEG_RATIO * HAIRPIN_MAX_PX && ((bx - ax) * (cx - bx) + (by - ay) * (cy - by)) / (la * lc) <= -Math.cos(HAIRPIN_BACK_DEG * Math.PI / 180)
        && Math.abs((cx - ax) * (by - ay) - (cy - ay) * (bx - ax)) / la <= HAIRPIN_MAX_PX) {
        points.length = before.n; segs.length = before.segs; vertices.length = before.vertices;
        return { points, length: before.length, vertices, segs, dashBridges, stop: { reason: "dead_end", x: before.x, y: before.y }, hops: before.hops };
      }
    }
    // The same end drawn round its corners: a curb whose back and face are loose lines, each turning
    // into the end on a radius return before the short cap across (Indian Trail NC's curb and gutter,
    // a 7.5 px strip with R3' returns at 1" = 40'). The chords either side of the cap are a pixel or
    // two, so neither test about the straight legs sees it. Here the legs are the walk itself, a long
    // leg's length either side of the cap: once the walk has gone that far past a short leg with a
    // sharp corner at each end, heading back within a band's width of where it came from, the run
    // ended at the cap. A rounded nose (an island's) has no sharp corners and is walked round.
    if (exemplar && points.length >= 5) {
      const cut = capBehind(points);
      if (cut != null) {
        let mark = marks[0];
        for (const m of marks) if (m.n <= cut + 1) mark = m;
        for (let k = points.length - 1; k > cut; k--) length -= Math.hypot(points[k][0] - points[k - 1][0], points[k][1] - points[k - 1][1]);
        const kept = new Set(points.slice(1, cut).map(([px, py]) => `${px},${py}`));
        points.length = cut + 1;
        segs.length = Math.min(segs.length, mark.segs + (cut + 1 - mark.n));
        while (vertices.length && !kept.has(`${vertices[vertices.length - 1].x},${vertices[vertices.length - 1].y}`)) vertices.pop();
        const [ex, ey] = points[cut];
        return { points, length, vertices, segs, dashBridges, stop: { reason: "dead_end", x: ex, y: ey }, hops: mark.hops + (cut + 1 - mark.n) };
      }
    }
    before = { n: points.length, length, segs: segs.length, vertices: vertices.length, hops, x, y, curSeg };
    marks.push(before);

    // Node typing is restricted to curSeg's own family — validated against
    // real extraction (Bessemer M101 p6), NOT assumed from the plan text
    // alone: an earlier version ran `frontier()` unfiltered (plan §6.3's
    // own decision tree never mentions family, so that reading seemed
    // textually defensible), and it was measurably wrong. A real sheet's
    // candidate segments include every trace-eligible family at once —
    // duct at one pen, piping or a second duct system at another, whatever
    // else `strokes.ts` didn't exclude — and near any real junction,
    // several of them share a footprint. Unfiltered, degree balloons past
    // what the SAME duct run actually presents, and short real walks
    // (Bessemer's own 12"x6" label, plan's own cited ground truth: 18.2 ft
    // over 5 hops) hit a spurious "ambiguous" after 1-2 hops instead — the
    // exact failure mode `trace-proto.mts`'s own pen-restricted candidate
    // pool (`if ((m>>4) !== PEN) continue`) was built to avoid. Filtering
    // HERE, not just on the chosen continuation, is what actually
    // reproduces the probe's own validated hop counts.
    const familyFilter = (candidate: number) => sameFamilyContinuity(index, ctx.dash, ctx.layerOf, curSeg, candidate);
    const raw: FrontierNode = frontier(index, x, y, ppf, familyFilter);
    const node = exemplar ? exemplarNode(index, raw, curSeg) : raw;
    const mine = node.incident.find((c) => c.seg === curSeg);
    const others = node.incident.filter((c) => c.seg !== curSeg);

    if (node.type === "end") {
      // Filtered to degree 1 — but is that because nothing else is here at
      // all, or because something IS here and it just isn't our family?
      // One extra, UNFILTERED frontier() call at the terminal step only
      // (never on every hop) answers that distinction plan §6.4's own
      // family_change reason exists to preserve.
      // (an exemplar walk does not count marks shorter than MICRO_STROKE_PX as something else being here)
      const unfiltered = frontier(index, x, y, ppf);
      const elsewhere = exemplar ? unfiltered.incident.filter((c) => c.seg === curSeg || segLength(index, c.seg) >= MICRO_STROKE_PX).length : unfiltered.incident.length;
      // A print-style dash gap is a real candidate BEFORE settling for
      // dead_end: a short gap from a dash-sized stroke (real `dash` flag or
      // not — see this file's header), or a periodic gap at any scale.
      const dashLike = !!ctx.dash?.[curSeg] || segLength(index, curSeg) <= DASH_LIKE_MAX_FT * (ppf || 0);
      // A family_change point keeps that reason unless the dashes visibly go
      // on past it at the same pitch — a thin outline drawn under a dashed
      // fence touches every dash it crosses without ending the fence — or,
      // on an exemplar walk, the line's own next stroke goes on straight
      // past a print gap (a gate's swing arc touching the fence line).
      const crossed = elsewhere > 1;
      // The line's own name, drawn in its own pen in the gap it leaves (a CAD linetype's text): the line
      // goes on past it, before any dash rule can step onto a letter (Tallahassee FL C7.0's "4''SAN").
      if (exemplar && !crossed) {
        const travelDeg = ((mine?.angleDeg ?? 0) + 180) % 360;
        const lt = linetypeTextBridge(index, ctx.dash, ctx.layerOf, curSeg, x, y, travelDeg, visited);
        if (lt) {
          visited.add(lt.seg);
          const [nx, ny] = pointOf(index, lt.seg, lt.end);
          const [fx, fy] = pointOf(index, lt.seg, lt.end === 0 ? 1 : 0);
          points.push([nx, ny], [fx, fy]);
          length += lt.gapDist + segLength(index, lt.seg);
          segs.push(lt.seg);
          dashBridges++;
          hops++;
          dashRun = segLength(index, lt.seg);
          curSeg = lt.seg;
          x = fx; y = fy;
          continue;
        }
      }
      {
        const travelDeg = ((mine?.angleDeg ?? 0) + 180) % 360;
        const found = bridgeDashGap(index, ctx.dash, ctx.layerOf, curSeg, x, y, travelDeg, ppf, dashLike, patternGap, exemplar, dashRun);
        const bridge = found && (!crossed || found.patterned || exemplar) ? found : null;
        if (bridge && visited.has(bridge.seg)) return { points, length, vertices, segs, dashBridges, stop: { reason: "loop", x, y }, hops };
        if (bridge) {
          visited.add(bridge.seg);
          const [nx, ny] = pointOf(index, bridge.seg, bridge.end);
          const [fx, fy] = pointOf(index, bridge.seg, bridge.end === 0 ? 1 : 0);
          points.push([nx, ny], [fx, fy]);
          length += bridge.gapDist + segLength(index, bridge.seg);
          segs.push(bridge.seg);
          dashBridges++;
          if (bridge.patterned && patternGap == null) { patternGap = bridge.gapDist; if (opts.pattern) opts.pattern.gap = patternGap; }
          hops++;
          dashRun = segLength(index, bridge.seg);
          curSeg = bridge.seg;
          x = fx; y = fy;
          continue;
        }
      }
      // A corner or a drafting break drawn with a gap: one same-family
      // stroke starts just short of this end — go on along it, the gap
      // counted like a dash bridge. Two or more such strokes are a junction.
      if (!crossed && exemplar) {
        const arms = nearMissArms(index, node, curSeg, x, y, familyFilter);
        if (arms.length > 1) return { points, length, vertices, segs, dashBridges, stop: { reason: "ambiguous", x, y, candidates: arms }, hops };
        // only a stroke of real length: a gate leaf or tick touching the end is not the run turning
        if (arms.length === 1 && !visited.has(arms[0].seg) && armHasLength(index, arms[0].seg, curSeg)) {
          const arm = arms[0];
          const [nx, ny] = pointOf(index, arm.seg, arm.end);
          const [fx, fy] = pointOf(index, arm.seg, arm.end === 0 ? 1 : 0);
          const turnDeg = angleDiff(((mine?.angleDeg ?? 0) + 180) % 360, arm.angleDeg);
          if (turnDeg <= ELBOW_MAX_DEG) {
            visited.add(arm.seg);
            if (turnDeg >= EXEMPLAR_COLLINEAR_DEG) vertices.push({ kind: "elbow", x: nx, y: ny, turnDeg, angleClass: angleClassOf(turnDeg) });
            points.push([nx, ny], [fx, fy]);
            length += Math.hypot(nx - x, ny - y) + segLength(index, arm.seg);
            segs.push(arm.seg);
            dashBridges++;
            hops++;
            curSeg = arm.seg;
            x = fx; y = fy;
            continue;
          }
        }
      }
      // Last, before a dead end: the gap holds the line's own inline label ("SS", "FW" —
      // gapLabels.ts), so the line goes on past its name, even where that is its only gap.
      if (!crossed && exemplar && opts.gapText) {
        const travelDeg = ((mine?.angleDeg ?? 0) + 180) % 360;
        // a linetype often bends at its label: the line past it may turn (up to LABEL_TURN_MAX_DEG)
        const lb = straightOnCandidates(index, ctx.dash, ctx.layerOf, curSeg, x, y, travelDeg, DASH_PATTERN_MAX_GAP_PX, LABEL_TURN_MAX_DEG)
          .filter((c) => !visited.has(c.seg) && segLength(index, c.seg) >= 2 * NEAR_MISS_PX)
          .sort((a, b) => a.gapDist - b.gapDist)
          .find((c) => { const [sx, sy] = pointOf(index, c.seg, c.end); return opts.gapText!(x, y, sx, sy); });
        if (lb) {
          visited.add(lb.seg);
          const [nx, ny] = pointOf(index, lb.seg, lb.end);
          const [fx, fy] = pointOf(index, lb.seg, lb.end === 0 ? 1 : 0);
          const turnDeg = angleDiff(travelDeg, angleOf(nx, ny, fx, fy));
          if (turnDeg >= EXEMPLAR_COLLINEAR_DEG) vertices.push({ kind: "elbow", x: nx, y: ny, turnDeg, angleClass: angleClassOf(turnDeg) });
          points.push([nx, ny], [fx, fy]);
          length += lb.gapDist + segLength(index, lb.seg);
          segs.push(lb.seg);
          dashBridges++;
          hops++;
          dashRun = segLength(index, lb.seg);
          curSeg = lb.seg;
          x = fx; y = fy;
          continue;
        }
      }
      const reason: WalkStopReason = elsewhere > 1
        ? "family_change"
        : isNearBounds(x, y, opts.pageBounds, sheetEdgeTolPx) ? "sheet_edge" : "dead_end";
      // A short last piece, turned onto at a corner, whose end leads on under an opaque fill
      // (index.underEnds) is the visible start of a line going under the fill — not the run:
      // LAMBDA C-101's fence corner is welded to an existing pavement edge that shows 2.5 ft
      // before the new paving covers it. The walk ends at the corner.
      if (exemplar && reason === "dead_end" && index.underEnds && segs.length > 1) {
        const [ax, ay] = pointOf(index, curSeg, 0);
        const end = Math.hypot(ax - x, ay - y) < 1e-6 ? 0 : 1;
        const [ox, oy] = pointOf(index, curSeg, end === 0 ? 1 : 0);
        const v = vertices[vertices.length - 1];
        if (index.underEnds[curSeg * 2 + end] && v?.kind === "elbow" && Math.hypot(v.x - ox, v.y - oy) <= NEAR_MISS_PX
          && segLength(index, curSeg) <= Math.max(UNDER_FILL_STUB_PX, UNDER_FILL_STUB_FT * (ppf || 0))) {
          // back to the corner: drop the stub and the turn onto it
          while (points.length > 2) {
            const [px, py] = points[points.length - 1], [qx, qy] = points[points.length - 2];
            length -= Math.hypot(px - qx, py - qy);
            points.pop();
            if (Math.hypot(qx - v.x, qy - v.y) <= 1e-6) break;
          }
          segs.pop();
          vertices.pop();
          return { points, length, vertices, segs, dashBridges, stop: { reason: "dead_end", x: v.x, y: v.y }, hops: hops - 1 };
        }
      }
      return { points, length, vertices, segs, dashBridges, stop: { reason, x, y }, hops };
    }
    if (node.type === "ambiguous") {
      const arc = exemplar ? arcWayOn(points, mine, others) : undefined;
      if (!arc) return { points, length, vertices, segs, dashBridges, stop: { reason: "ambiguous", x, y, candidates: others }, hops };
      // the arc goes on: walked as a joint of it (the walk's own turn is kept in its points)
      node.type = "collinear";
      others.splice(0, others.length, arc);
    }

    // A welded turn where the line's own next dash also goes on straight
    // past a print gap (a fence running on under the open leaf of a gate) is
    // a tee: the line is the straight way, the turn the branch.
    if (exemplar && node.type === "elbow") {
      const travelDeg = ((mine?.angleDeg ?? 0) + 180) % 360;
      const dashLike = !!ctx.dash?.[curSeg] || segLength(index, curSeg) <= DASH_LIKE_MAX_FT * (ppf || 0);
      const straight = bridgeDashGap(index, ctx.dash, ctx.layerOf, curSeg, x, y, travelDeg, ppf, dashLike, patternGap, true, dashRun);
      if (straight && !visited.has(straight.seg)) {
        vertices.push({ kind: "tee", x, y, branchSeg: others[0].seg });
        visited.add(straight.seg);
        const [nx, ny] = pointOf(index, straight.seg, straight.end);
        const [fx, fy] = pointOf(index, straight.seg, straight.end === 0 ? 1 : 0);
        points.push([nx, ny], [fx, fy]);
        length += straight.gapDist + segLength(index, straight.seg);
        segs.push(straight.seg);
        dashBridges++;
        if (straight.patterned && patternGap == null) { patternGap = straight.gapDist; if (opts.pattern) opts.pattern.gap = patternGap; }
        hops++;
        dashRun = segLength(index, straight.seg);
        curSeg = straight.seg;
        x = fx; y = fy;
        continue;
      }
    }

    // A welded corner where another same-family stroke of real length ENDS
    // just short of the node and leaves at an angle is a junction drawn with
    // a gap (a fence corner shared with an enclosure,
    // where the fence's dashes stop 5 px short — VA 589A4 AS101). Taking the
    // welded turn would silently pick one arm; stop and offer them instead.
    // Only at a real corner: on a straight run or a gentle bend (an arc's chords) a box's corner drawn
    // beside the line — a meter cabinet beside a conduit (SET04 E-107) — is not the line branching.
    if (exemplar && node.type === "elbow" && node.elbow!.turnDeg >= ELBOW_MIN_DEG) {
      const miss = nearMissArms(index, node, curSeg, x, y, familyFilter).filter((c) => armHasLength(index, c.seg, curSeg));
      if (miss.length) return { points, length, vertices, segs, dashBridges, stop: { reason: "ambiguous", x, y, candidates: [...others, ...miss] }, hops };
    }

    let next: Continuation | undefined;
    if (node.type === "collinear") {
      next = others[0];
    } else if (node.type === "elbow") {
      next = others[0];
      vertices.push({ kind: "elbow", x, y, turnDeg: node.elbow!.turnDeg, angleClass: node.elbow!.angleClass });
    } else if (node.type === "tee") {
      const { mainA, mainB, branch } = node.tee!;
      const mainAIdx = node.incident[mainA], mainBIdx = node.incident[mainB], branchIdx = node.incident[branch];
      if (mine && branchIdx.seg === mine.seg) {
        // arrived via the branch — the main run is its own trace; stop here.
        return { points, length, vertices, segs, dashBridges, stop: { reason: "branch_joins_main", x, y }, hops };
      }
      next = mine && mainAIdx.seg === mine.seg ? mainBIdx : mainAIdx;
      vertices.push({ kind: "tee", x, y, branchSeg: branchIdx.seg });
    } else if (node.type === "crossing") {
      // continue on whichever incident is collinear with the segment we
      // arrived on (our own straight-through pair) — the crossing segment
      // itself (in `node.crossing`, or the other collinear pair among 4
      // incidents) is never a continuation candidate.
      next = others.find((c) => deviationFromStraight(mine?.angleDeg ?? 0, c.angleDeg) < 8) ?? others[0];
      vertices.push({ kind: "crossing", x, y });
    }

    if (!next) return { points, length, vertices, segs, dashBridges, stop: { reason: "dead_end", x, y }, hops };
    // A corner onto a stroke that leads nowhere and is one of a set ending along the line walked (a
    // hatch's lines, a row's stripes) is the run's end: Casa Grande AZ's hatched walk zone, its edge
    // walked to the corner and the corner's 45° hatch line taken as the way on. A leg that leads on is
    // the line, whatever runs beside it (Ramsey MN's curb turns parallel to the stalls it heads).
    // A corner onto one of a band's fill strokes (rungAcross) is where the band's edge ends: Newburgh
    // NY 17K's curb edge, gone on on another CAD layer, its fill's stroke there no turn of the line.
    if (exemplar && node.type === "elbow" && (mine && rungAcross(index, next, mine)
      || endsFree(index, next.seg, next.end === 0 ? 1 : 0) && setAlong(index, curSeg, next.seg, x, y))) {
      vertices.pop();
      return { points, length, vertices, segs, dashBridges, stop: { reason: "dead_end", x, y }, hops };
    }
    if (!sameFamilyContinuity(index, ctx.dash, ctx.layerOf, curSeg, next.seg)) {
      return { points, length, vertices, segs, dashBridges, stop: { reason: "family_change", x, y }, hops };
    }

    if (visited.has(next.seg)) return { points, length, vertices, segs, dashBridges, stop: { reason: "loop", x, y }, hops };
    // A hairpin no wider than a band — a long leg, a short one across, and the next heading back
    // alongside the first — is the end of a strip drawn as loose parallel lines, not a run doubling
    // back: VA589 AE103's existing gutter is ten separate lines (faces, lip) joined by short end
    // ticks, and the walk would go round it. The run ends at the corner before the tick.
    if (exemplar && points.length >= 3) {
      const [nx, ny] = pointOf(index, next.seg, next.end === 0 ? 1 : 0);
      // the leg walked since the last turn (its pieces may be split by tees), and the one before it
      const legBack = (k: number): number => {
        const [px, py] = points[k - 1], [qx, qy] = points[k], L = Math.hypot(qx - px, qy - py);
        let j = k - 1;
        while (j > 0) {
          const [ox, oy] = points[j - 1], M = Math.hypot(px - ox, py - oy);
          if (!L || !M || ((qx - px) * (px - ox) + (qy - py) * (py - oy)) / (L * M) < Math.cos(5 * Math.PI / 180)) break;
          j--;
        }
        return j;
      };
      const k0 = legBack(points.length - 1);
      if (k0 >= 1) {
        const k1 = legBack(k0);
        const [ax, ay] = points[k1], [bx, by] = points[k0];
        const la = Math.hypot(bx - ax, by - ay), lb = Math.hypot(x - bx, y - by), lc = Math.hypot(nx - x, ny - y);
        if (lb <= HAIRPIN_MAX_PX && la >= HAIRPIN_LEG_RATIO * lb && lc >= HAIRPIN_LEG_RATIO * lb
          && ((bx - ax) * (nx - x) + (by - ay) * (ny - y)) / (la * lc) <= -Math.cos(HAIRPIN_BACK_DEG * Math.PI / 180)) {
          // back to the corner before the short leg
          while (points.length - 1 > k0) {
            const [px, py] = points[points.length - 1], [qx, qy] = points[points.length - 2];
            length -= Math.hypot(px - qx, py - qy);
            points.pop(); segs.pop(); hops--;
          }
          while (vertices.length && Math.hypot(vertices[vertices.length - 1].x - bx, vertices[vertices.length - 1].y - by) > 1e-6) vertices.pop();
          vertices.pop();
          return { points, length, vertices, segs, dashBridges, stop: { reason: "dead_end", x: bx, y: by }, hops };
        }
      }
    }
    // A step running on alongside the walk's own earlier path is a second lap: a ring drawn as two
    // faces (a curb) that the walk changed faces on as it came round — Hamburg NY C4.1's walk curb
    // goes round on its inner face, crosses where the south side is one line, and would go round
    // again on the outer face. Abreast of where that earlier part began, the lap is complete; when
    // the earlier part is the seed's own stroke, the ring closes onto the seed.
    if (exemplar && points.length >= 3) {
      const [nx, ny] = pointOf(index, next.seg, next.end === 0 ? 1 : 0);
      const lap = lapAlongside(points, x, y, nx, ny);
      if (lap) {
        const [qx, qy] = lap.at, step = Math.hypot(qx - x, qy - y);
        if (step > 1e-6) { points.push([qx, qy]); segs.push(next.seg); length += step; hops++; }
        if (lap.i === 0) {
          const [hx, hy] = points[0];
          length += Math.hypot(hx - qx, hy - qy);
          points.push([hx, hy]);
          return { points, length, vertices, segs, dashBridges, stop: { reason: "loop", x: hx, y: hy, ring: true }, hops };
        }
        return { points, length, vertices, segs, dashBridges, stop: { reason: "loop", x: qx, y: qy }, hops };
      }
    }
    visited.add(next.seg);
    curSeg = next.seg;
    segs.push(next.seg);
    const [nx, ny] = pointOf(index, next.seg, next.end === 0 ? 1 : 0);
    points.push([nx, ny]);
    length += segLength(index, next.seg);
    if (exemplar) dashRun += segLength(index, next.seg);
    hops++;
    x = nx; y = ny;
  }
}

/** The estimator-facing entry point (plan §6.4: "Walk from the seed in
 *  both directions"): combines `walkOneDirection` run from each of the
 *  seed segment's two ends into one continuous chain, the seed segment's
 *  own length counted exactly once. */
export function walkBothDirections(
  index: SegmentIndex, seedSeg: number, ppf: number,
  ctx: { dash?: Uint8Array | null; layerOf?: Int32Array | null },
  opts: WalkOptions = {},
): { points: [number, number][]; length: number; vertices: WalkVertex[]; segs: number[]; stops: { forward: WalkStop; backward: WalkStop }; hops: number; dashBridges: number } {
  const visited = new Set<number>(opts.visited ?? []);
  // An exemplar walk shares its dash pattern between directions: a line's last gap, past its last
  // inline label (Tinker C-104's "SS" sewer, 36 px label gaps, a 48 px end piece), has no next gap
  // to confirm it, but the gaps the other direction walked already did. The direction that stopped
  // at a dead end before any pattern was known walks again once the other found one.
  const pattern = opts.exemplar ? { gap: null as number | null } : undefined;
  let fwd = walkOneDirection(index, seedSeg, 1, ppf, ctx, { ...opts, visited, pattern });
  const fwdHadPattern = pattern?.gap != null;
  // the forward walk came round and closed onto the seed (a ring it changed faces on): that is the run
  if (fwd.stop.ring) return { points: fwd.points, vertices: fwd.vertices, segs: fwd.segs, length: fwd.length, stops: { forward: fwd.stop, backward: fwd.stop }, hops: fwd.hops, dashBridges: fwd.dashBridges };
  const back = walkOneDirection(index, seedSeg, 0, ppf, ctx, { ...opts, visited, pattern });
  if (pattern && !fwdHadPattern && pattern.gap != null && fwd.stop.reason === "dead_end") {
    const again = new Set<number>(opts.visited ?? []);
    for (const k of back.segs) again.add(k);
    again.delete(seedSeg);
    fwd = walkOneDirection(index, seedSeg, 1, ppf, ctx, { ...opts, visited: again, pattern });
  }
  const points = [...back.points.slice().reverse(), ...fwd.points.slice(2)];
  const vertices = [...back.vertices.slice().reverse(), ...fwd.vertices];
  // back.segs and fwd.segs both start with the SAME seedSeg (each direction
  // walks outward from it) — reverse back's own list (which puts seedSeg
  // last), drop that trailing duplicate, then append fwd's own list (which
  // still starts with it) so the seed appears exactly once, in its correct
  // middle position.
  const segs = [...back.segs.slice().reverse().slice(0, -1), ...fwd.segs];
  return {
    points, vertices, segs,
    length: fwd.length + back.length - segLength(index, seedSeg),
    stops: { forward: fwd.stop, backward: back.stop },
    hops: fwd.hops + back.hops,
    dashBridges: fwd.dashBridges + back.dashBridges,
  };
}

export type TwoWayWalk = ReturnType<typeof walkBothDirections>;

/** How far apart two walks' ends may be and still join into one run when a
 *  person picks the next arm at a stop (image px): a corner where the dashes
 *  do not quite meet, at least 12 px (1/12" on the 144 dpi render), 1 ft at
 *  coarse scales. */
export function walkJoinTolPx(ppf: number): number {
  return Math.max(12, ppf || 0);
}

/** One walk continued by another at a shared end — what a click on the next
 *  arm past an ambiguous stop means. The free end of `a` nearest an end of
 *  `b` (within `tol`) joins it; a gap between them counts as drawn length,
 *  like a dash bridge. When the two remaining ends also meet, the run
 *  closes. Null when the walks do not touch. `stops.backward` stays the
 *  start of `points` and `stops.forward` its end. */
export function joinWalks(a: TwoWayWalk, b: TwoWayWalk, tol: number): (TwoWayWalk & { closed: boolean }) | null {
  const d = (p: [number, number], q: [number, number]) => Math.hypot(p[0] - q[0], p[1] - q[1]);
  const a0 = a.points[0], a1 = a.points[a.points.length - 1], b0 = b.points[0], b1 = b.points[b.points.length - 1];
  const rev = (w: TwoWayWalk): TwoWayWalk => ({ ...w, points: w.points.slice().reverse(), vertices: w.vertices.slice().reverse(), segs: w.segs.slice().reverse(), stops: { forward: w.stops.backward, backward: w.stops.forward } });
  const options: [number, () => [TwoWayWalk, TwoWayWalk]][] = [
    [d(a1, b0), () => [a, b]], [d(a1, b1), () => [a, rev(b)]],
    [d(a0, b1), () => [b, a]], [d(a0, b0), () => [rev(b), a]],
  ];
  options.sort((p, q) => p[0] - q[0]);
  if (!(options[0][0] <= tol)) return null;
  const [first, second] = options[0][1]();
  const gap = options[0][0];
  const points = [...first.points, ...(gap < 1e-9 ? second.points.slice(1) : second.points)];
  let length = first.length + second.length + gap;
  const head = points[0], tail = points[points.length - 1];
  const closeGap = d(head, tail);
  const closed = points.length > 3 && closeGap <= tol;
  if (closed && closeGap > 1e-9) { points.push([head[0], head[1]]); length += closeGap; }
  else if (closed) points[points.length - 1] = [head[0], head[1]];
  return {
    points, length, closed,
    vertices: [...first.vertices, ...second.vertices],
    segs: [...first.segs, ...second.segs],
    stops: closed ? { backward: { reason: "loop", x: head[0], y: head[1] }, forward: { reason: "loop", x: head[0], y: head[1] } } : { backward: first.stops.backward, forward: second.stops.forward },
    hops: first.hops + second.hops,
    dashBridges: first.dashBridges + second.dashBridges + (gap > 1e-9 ? 1 : 0),
  };
}

/** The picked line from where the trace's free end meets its middle, on the
 *  side the person picked — a tee or corner the walk ran into without
 *  ending there (a roof edge that is also a grid line running on past the
 *  corner). Null when neither end of the trace lies on the line. */
function armFrom(run: TwoWayWalk, line: TwoWayWalk, pick: readonly [number, number], tol: number): TwoWayWalk | null {
  const total = line.points.slice(1).reduce((acc, p, i) => acc + Math.hypot(p[0] - line.points[i][0], p[1] - line.points[i][1]), 0);
  const sPick = projectAlong(line.points, pick).s;
  for (const end of [run.points[0], run.points[run.points.length - 1]]) {
    const at = projectAlong(line.points, end);
    if (at.off > tol || at.s < 1e-6 || at.s > total - 1e-6) continue;
    const forward = sPick > at.s;
    const points = forward ? slicePolyline(line.points, at.s, total) : slicePolyline(line.points, 0, at.s).reverse();
    const length = points.slice(1).reduce((acc, p, i) => acc + Math.hypot(p[0] - points[i][0], p[1] - points[i][1]), 0);
    const near = (x: number, y: number) => projectAlong(points, [x, y]).off <= 1;
    const stop = forward ? line.stops.forward : line.stops.backward;
    return {
      ...line, points, length,
      vertices: line.vertices.filter((v) => near(v.x, v.y)),
      stops: { backward: { reason: "ambiguous", x: points[0][0], y: points[0][1] }, forward: stop },
    };
  }
  return null;
}

/** A trace through several picked segments: the first walk, then each
 *  further seed walked without re-walking what is already traced and joined
 *  on at a shared end. A seed already on the run adds nothing; one whose
 *  walk does not meet the run is reported in `unjoined`. */
export function walkThrough(
  index: SegmentIndex, seeds: readonly number[], ppf: number,
  ctx: { dash?: Uint8Array | null; layerOf?: Int32Array | null },
  opts: WalkOptions = {},
  /** where each seed after the first was picked (index px): when the trace's
   *  end lands on the middle of the picked line, the side of it picked is the
   *  way on */
  picked?: readonly (readonly [number, number])[],
): TwoWayWalk & { closed: boolean; unjoined: number[] } {
  const first = walkBothDirections(index, seeds[0], ppf, ctx, opts);
  // a ring whose two ends come back to the same junction is closed too
  const [h, t] = [first.points[0], first.points[first.points.length - 1]];
  let run: TwoWayWalk & { closed: boolean } = { ...first, closed: first.points.length > 3 && Math.hypot(h[0] - t[0], h[1] - t[1]) <= weldTolerancePx(ppf) };
  const unjoined: number[] = [];
  const tol = walkJoinTolPx(ppf);
  for (const seed of seeds.slice(1)) {
    if (run.closed || run.segs.includes(seed)) continue;
    const next = walkBothDirections(index, seed, ppf, ctx, { ...opts, visited: new Set(run.segs) });
    const pick = picked?.[seeds.indexOf(seed) - 1];
    const joined = joinWalks(run, next, tol) ?? (pick ? joinWalks(run, armFrom(run, next, pick, tol) ?? next, tol) : null);
    if (joined) run = joined; else unjoined.push(seed);
  }
  return { ...run, unjoined };
}

/** Where a point projects onto a polyline: distance along it and off it. */
function projectAlong(points: readonly [number, number][], p: readonly [number, number]): { s: number; off: number } {
  let best = { s: 0, off: Infinity }, acc = 0;
  for (let i = 0; i < points.length - 1; i++) {
    const [ax, ay] = points[i], [bx, by] = points[i + 1];
    const dx = bx - ax, dy = by - ay, L = Math.hypot(dx, dy);
    const t = L ? Math.max(0, Math.min(1, ((p[0] - ax) * dx + (p[1] - ay) * dy) / (L * L))) : 0;
    const off = Math.hypot(p[0] - (ax + t * dx), p[1] - (ay + t * dy));
    if (off < best.off) best = { s: acc + t * L, off };
    acc += L;
  }
  return best;
}

/** The polyline between distances `a` and `b` along it (a < b). */
function slicePolyline(points: readonly [number, number][], a: number, b: number): [number, number][] {
  const out: [number, number][] = [];
  let acc = 0;
  const at = (i: number, t: number): [number, number] => [points[i][0] + (points[i + 1][0] - points[i][0]) * t, points[i][1] + (points[i + 1][1] - points[i][1]) * t];
  for (let i = 0; i < points.length - 1; i++) {
    const L = Math.hypot(points[i + 1][0] - points[i][0], points[i + 1][1] - points[i][1]);
    const s0 = acc, s1 = acc + L;
    acc = s1;
    if (s1 < a || s0 > b) continue;
    if (!out.length) out.push(L ? at(i, Math.max(0, (a - s0) / L)) : [...points[i]] as [number, number]);
    out.push(s1 <= b ? [...points[i + 1]] as [number, number] : at(i, (b - s0) / L));
    if (s1 >= b) break;
  }
  return out;
}

/** A trace ended where the person says (`until` points ON the traced line,
 *  within `tolPx`): the part holding `seed` between the nearest cut on each
 *  side, the walk's own end where there is none. A closed run with one cut
 *  opens there; with two, the side holding the seed is kept. The cut ends
 *  stop `until`; walked segments wholly outside the kept line drop out.
 *  `unmatched` are the cuts that are not on the traced line. */
export function trimWalk<W extends TwoWayWalk & { closed?: boolean }>(walk: W, seed: readonly [number, number], cuts: readonly (readonly [number, number])[], tolPx: number, index?: SegmentIndex): { walk: W; unmatched: number[] } {
  const unmatched: number[] = [];
  const total = walk.points.slice(1).reduce((acc, p, i) => acc + Math.hypot(p[0] - walk.points[i][0], p[1] - walk.points[i][1]), 0);
  const at = cuts.map((c, k) => { const pr = projectAlong(walk.points, c); if (pr.off > tolPx) unmatched.push(k); return pr; }).filter((_, k) => !unmatched.includes(k)).map((pr) => pr.s);
  if (!at.length) return { walk, unmatched };
  const s0 = projectAlong(walk.points, seed).s;
  let points: [number, number][];
  let startCut = false, endCut = false;
  if (walk.closed) {
    // the ring walked twice over, so any arc between two cuts is one interval of it
    const doubled = [...walk.points, ...walk.points.slice(1)];
    if (at.length === 1) points = slicePolyline(doubled, at[0], at[0] + total);
    else {
      const below = at.filter((v) => v <= s0), above = at.filter((v) => v > s0);
      const a = below.length ? Math.max(...below) : Math.max(...at) - total;
      const b = above.length ? Math.min(...above) : Math.min(...at) + total;
      const shift = a < 0 ? total : 0;
      points = slicePolyline(doubled, a + shift, b + shift);
    }
    startCut = true; endCut = true;
  } else {
    const below = at.filter((v) => v <= s0), above = at.filter((v) => v > s0);
    const a = below.length ? Math.max(...below) : 0, b = above.length ? Math.min(...above) : total;
    points = slicePolyline(walk.points, a, b);
    startCut = !!below.length; endCut = !!above.length;
  }
  const length = points.slice(1).reduce((acc, p, i) => acc + Math.hypot(p[0] - points[i][0], p[1] - points[i][1]), 0);
  // on the kept line itself — the click tolerance (`tolPx`, zoom-scaled on the canvas) is for finding the cuts
  const near = (x: number, y: number) => projectAlong(points, [x, y]).off <= 0.5;
  const segs = index ? walk.segs.filter((k) => near((index.segs[k * 4] + index.segs[k * 4 + 2]) / 2, (index.segs[k * 4 + 1] + index.segs[k * 4 + 3]) / 2)) : walk.segs;
  const head = points[0], tail = points[points.length - 1];
  return {
    unmatched,
    walk: {
      ...walk, points, length, segs, closed: false,
      vertices: walk.vertices.filter((v) => near(v.x, v.y)),
      stops: {
        backward: startCut ? { reason: "until", x: head[0], y: head[1] } : walk.stops.backward,
        forward: endCut ? { reason: "until", x: tail[0], y: tail[1] } : walk.stops.forward,
      },
    },
  };
}

export type TracePickError = { kind: "through_off_line" | "through_unjoined" | "until_off_line"; k: number };

/** A trace with the person's picks applied — the one place both the canvas
 *  Trace tool and MCP trace_run resolve them: `through` points (each ON a
 *  line, in order) continue the walk past a stop, `until` points (ON the
 *  traced line) end it there. Points are in the index's own px. A pick that
 *  misses comes back as `error` naming which one (`k`, its position in its
 *  own list), never silently dropped. */
/** Image px and degrees: how close a stroke lies along a longer one drawn alike to be a piece of another
 *  object drawn on that line. */
const ON_LINE_PX = 2, ON_LINE_DEG = 2, TURN_OFF_DEG = 45;
/** The stroke an exemplar walk starts from: the clicked one, or a longer one drawn alike that it lies
 *  along end to end (within ON_LINE_PX of it at both its ends, within ON_LINE_DEG, inside its extent)
 *  when the clicked stroke turns off it at both its ends (welded there only to strokes TURN_OFF_DEG or
 *  more from it): the clicked stroke is then another object's edge drawn on that line, and walking it
 *  turns off with the object (Newark DE C-2: a pad's U-shaped outline whose bottom lies 0.6-1.7 px off
 *  the chain-link fence, 0.6° apart — too far apart to merge as one line drawn twice). A stroke that
 *  goes on straight at either end is the line itself. The longest such, or the clicked one. */
function lineUnder(index: SegmentIndex, seg: number): number {
  const [ax, ay] = pointOf(index, seg, 0), [bx, by] = pointOf(index, seg, 1), L = Math.hypot(bx - ax, by - ay);
  if (L < 1e-6) return seg;
  const turnsOff = (end: 0 | 1) => {
    const [px, py] = end === 0 ? [ax, ay] : [bx, by], out = end === 0 ? angleOf(bx, by, ax, ay) : angleOf(ax, ay, bx, by);
    const arms = endpointsNear(index, px, py, 0.75, (k) => k !== seg);
    return arms.length > 0 && arms.every(({ seg: k, end: e }) => { const [qx, qy] = pointOf(index, k, e === 0 ? 1 : 0); return angleDiff(out, angleOf(px, py, qx, qy)) >= TURN_OFF_DEG; });
  };
  if (!turnsOff(0) || !turnsOff(1)) return seg;
  let best = seg, bestL = L;
  const pad = ON_LINE_PX + 1;
  for (const k of segmentsInBox(index, Math.min(ax, bx) - pad, Math.min(ay, by) - pad, Math.max(ax, bx) + pad, Math.max(ay, by) + pad)) {
    if (k === seg) continue;
    const [cx, cy] = pointOf(index, k, 0), [dx, dy] = pointOf(index, k, 1), K = Math.hypot(dx - cx, dy - cy);
    if (K <= bestL * 1.2) continue;
    const ux = (dx - cx) / K, uy = (dy - cy) / K;
    if (Math.abs(((bx - ax) * uy - (by - ay) * ux) / L) > Math.sin(ON_LINE_DEG * Math.PI / 180)) continue;
    const on = (px: number, py: number) => { const t = (px - cx) * ux + (py - cy) * uy; return t >= 0 && t <= K && Math.abs((px - cx) * uy - (py - cy) * ux) <= ON_LINE_PX; };
    if (on(ax, ay) && on(bx, by)) { best = k; bestL = K; }
  }
  return best;
}

export function walkTracePicks(
  index: SegmentIndex, seed: { seg: number; x: number; y: number }, ppf: number,
  ctx: { dash?: Uint8Array | null; layerOf?: Int32Array | null }, opts: WalkOptions,
  picks: { through?: readonly (readonly [number, number])[]; until?: readonly (readonly [number, number])[]; hitTolPx: number },
): { walk: TwoWayWalk & { closed: boolean }; error?: undefined } | { error: TracePickError; walked?: TwoWayWalk } {
  const throughSegs: number[] = [];
  for (const [k, p] of (picks.through ?? []).entries()) {
    const h = nearestSegment(index, p[0], p[1], picks.hitTolPx);
    if (!h) return { error: { kind: "through_off_line", k } };
    throughSegs.push(h.seg);
  }
  const seedSeg = opts.exemplar ? lineUnder(index, seed.seg) : seed.seg;
  const walked = walkThrough(index, [seedSeg, ...throughSegs], ppf, ctx, opts, picks.through);
  if (walked.unjoined.length) return { error: { kind: "through_unjoined", k: throughSegs.indexOf(walked.unjoined[0]) }, walked };
  // an exemplar trace commits its corners, not every dash it crossed
  const done = (w: TwoWayWalk & { closed: boolean }) => ({ walk: opts.exemplar ? dropCollinearPoints(w) : w });
  if (!picks.until?.length) return done(walked);
  const trimmed = trimWalk(walked, [seed.x, seed.y], picks.until, picks.hitTolPx, index);
  if (trimmed.unmatched.length) return { error: { kind: "until_off_line", k: trimmed.unmatched[0] }, walked };
  return done(trimmed.walk);
}

/** Points that lie on the straight line between their neighbours (within
 *  COLLINEAR_DROP_PX, turning under COLLINEAR_DROP_DEG) dropped: a dashed fence
 *  walked dash by dash is one segment per side, not one per dash. The bends
 *  of a curve turn more than that at each chord and stay. Length is the
 *  kept polyline's. */
const COLLINEAR_DROP_PX = 1;
const COLLINEAR_DROP_DEG = 2;
export function dropCollinearPoints<W extends TwoWayWalk>(w: W): W {
  const p = w.points;
  if (p.length < 3) return w;
  const out: [number, number][] = [p[0]];
  for (let i = 1; i < p.length - 1; i++) {
    const a = out[out.length - 1], b = p[i], c = p[i + 1];
    const abx = b[0] - a[0], aby = b[1] - a[1], bcx = c[0] - b[0], bcy = c[1] - b[1];
    const lab = Math.hypot(abx, aby), lbc = Math.hypot(bcx, bcy);
    if (lab < 1e-9) continue;   // a repeated point
    const acx = c[0] - a[0], acy = c[1] - a[1], lac = Math.hypot(acx, acy);
    const off = lac ? Math.abs(acx * (a[1] - b[1]) - acy * (a[0] - b[0])) / lac : lab;
    const turn = lbc ? Math.acos(Math.max(-1, Math.min(1, (abx * bcx + aby * bcy) / (lab * lbc)))) * 180 / Math.PI : 0;
    if (off <= COLLINEAR_DROP_PX && turn <= COLLINEAR_DROP_DEG) continue;
    out.push(b);
  }
  out.push(p[p.length - 1]);
  const length = out.slice(1).reduce((acc, q, i) => acc + Math.hypot(q[0] - out[i][0], q[1] - out[i][1]), 0);
  return { ...w, points: out, length };
}

/** Where each way on from a junction stop lies: a point on each candidate arm
 *  `alongPx` from the junction (at most halfway along it), the place a
 *  go-on pick lands — a ⌘/Ctrl-click, or the canvas's keyboard pick (N),
 *  which cycles through these. Index px. */
export function stopArmPoints(index: SegmentIndex, stop: WalkStop, alongPx = 12): [number, number][] {
  if (stop.reason !== "ambiguous" || !stop.candidates?.length) return [];
  const out: [number, number][] = [];
  for (const c of stop.candidates) {
    const s = index.segs, k = c.seg;
    const ax = s[k * 4 + c.end * 2], ay = s[k * 4 + c.end * 2 + 1], bx = s[k * 4 + (1 - c.end) * 2], by = s[k * 4 + (1 - c.end) * 2 + 1];
    const L = Math.hypot(bx - ax, by - ay);
    if (L < 1e-6) continue;
    const t = Math.min(0.5, alongPx / L);
    out.push([ax + (bx - ax) * t, ay + (by - ay) * t]);
  }
  return out;
}
