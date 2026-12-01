// Roll-goods layout — the shared packing/nesting/collision engine, ported
// verbatim from the original residential tool and decoupled from any room model: it operates
// on a polygon RING (array of {x,y} in feet) plus an optional hasDoorAtEdge(i)
// predicate. Used by BOTH the residential editor and the commercial takeoff
// canvas. Directions: 'ns' = strips run along world Y (lanes tile across X);
// 'ew' = strips run along world X (lanes tile across Y).

import { baseTagOf } from "../../../lib/variants.js";
import { primarySpecRow } from "../../../lib/buildup.js";

const OVERLAP_EPS_FT = 0.02; // ~1/4in — flush cuts aren't treated as overlapping
export function uid(p = "cut") { return p + Math.random().toString(36).slice(2, 9); }

// Which flooring_types are roll goods (get the roll-setup panel + cut overlay).
export const ROLL_FLOORING_TYPES = ["carpet", "sheet_vinyl", "rubber"];
export function isRollType(ft) { return ROLL_FLOORING_TYPES.includes(ft); }
// Roll-goods material colors — shared so the commercial takeoff colors its roll
// cuts the same warm tones the residential tool uses (carpet tan, vinyl/rubber grey),
// instead of the condition's line-palette color.
export const ROLL_TYPE_COLORS = { carpet: "#c9a876", sheet_vinyl: "#c9ccce", rubber: "#8a8f98" };
export function rollColorForType(ft) { return ROLL_TYPE_COLORS[ft] || "#c9a876"; }

// Sensible starter roll setup for a condition of the given flooring_type.
// price_unit is the UNIT the material sells in (sy/sf/lf) — a unit, never a
// dollar. No price field lives here: the stored takeoff is quantities-only
// by construction, and roll_setup rides the condition into revisions, exports,
// and the training corpus. Dollars join at the estimate layer.
//
// Pattern repeat (patterned broadloom, 2026-09-24): pattern_repeat_length_in /
// pattern_repeat_width_in are the manufacturer's repeat in INCHES (the spec
// sheet's `Pattern Rpt: 72"W x 140.6"L`), pattern_match is straight |
// half_drop. 0 = no repeat = plain goods, figured exactly as before.
//
// Pattern match SCOPE ("match only where drops seam
// together"): pattern_match_scope "all" rounds EVERY drop to whole repeats (the
// original rule); "seamed" rounds only the drops of a room that seams — a room
// that fits one lane has no neighbouring drop to match, so it is cut to its run.
// "all" is the default, so a stored spec without the field figures exactly as
// before; the estimator picks "seamed".
//
// "centered" ("with the corridors they probably want the
// patterns centered and consistent … we could make 2 runs out of one width … the
// smaller accent ones for the borders we can definitely make more than one run
// out of each piece") is the corridor match: a run one width repeat wide or
// narrower is cut on the pattern instead of room-laned — see centeredMode — and
// lengths round by the "seamed" rule, a field run only where runs butt end to end.
// ONE PIECE TO THE ROLL WIDTH ("rooms up to 12'0" wide =
// one piece, no side seam (stretch it)"; "a 1.5" wall trim is acceptable —
// we can reduce"). A single lane's capacity is roll − 2 × wall trim, so a room exactly one roll
// width wide (a 12.000 ft bedroom at 1.5" trim) used to seam a 3.5"
// sliver lane. With one_piece_to_roll_width, a room whose lane-axis width is ≤ the roll width
// is ONE lane: the side trim shrinks to what the roll leaves ((roll − width) / 2, never more
// than wall_overage_in, so a room that already fit keeps its full trim) and the run ends keep
// their wall / doorway overage. A room wider than the roll seams exactly as before.
// Decision D1 (01-roll-engine.md §7), option A carried: defaultRollSetup MINTS it true for a
// new spec; a STORED spec without the field reads false and figures exactly as before, so no
// live bid moves until the estimator ticks the box (Roll box, or set_roll_setup).
//
// FILL lanes: a lane of a seamed room narrower than FILL_LANE_UNDER_IN is a fill strip, not a
// real drop — tagged `fill` and counted on the plan (plan.flags), never a silent seam. And a
// seamed lane of a patterned plan whose seam edge does not land on a pattern column of the roll
// (k · width repeat across it) is tagged `offColumn`: that seam cannot side-match. Flags only —
// no quantity changes here (P2 decides what a fill or an off-column lane costs, D2).
export const FILL_LANE_UNDER_IN = 12;
// DROP / STAGGER (roll engine P3, 2026-09-27): where each lane of a matched room starts in the
// pattern, as a fraction f of the length repeat —
//   straight   every lane at 0
//   half_drop  lanes 0, ½, 0, ½ … (the shipped match; = drop ½ = stagger ½)
//   drop       PROGRESSIVE: lane i at (i · f) mod 1 — a quarter drop steps 0, ¼, ½, ¾, 0 …
//   stagger    ALTERNATING: lane i at (i mod 2) · f — 0, f, 0, f …, so the third drop lines up
//              with the first (the match a common flooring tool can only offset one way)
// pattern_drop_fraction carries f (0 < f < 1; absent or out of range = ½). Each offset is added at
// the drop's head BEFORE rounding to whole repeats, exactly as half-drop always was (see
// PATTERN REPEAT below), so every cut still starts and ends on a repeat boundary of the roll.
export const PATTERN_MATCHES = ["straight", "half_drop", "drop", "stagger"];
export function patternDropFraction(v) {
  const f = Number(v);
  return f > 0 && f < 1 ? f : 0.5;
}
// How a match reads on the readout, the Roll panel and the cut list.
export function fractionLabel(f) {
  const g = [[0.25, "¼"], [1 / 3, "⅓"], [0.5, "½"], [2 / 3, "⅔"], [0.75, "¾"]].find(([v]) => Math.abs(v - f) < 1e-3);
  return g ? g[1] : String(Math.round(f * 1000) / 1000);
}
export function patternMatchLabel(match, fraction) {
  if (match === "half_drop") return "half-drop";
  if (match === "drop") return `${fractionLabel(patternDropFraction(fraction))} drop (progressive)`;
  if (match === "stagger") return `${fractionLabel(patternDropFraction(fraction))} stagger (alternating)`;
  return "straight";
}
// The head offset of lane `lane` in REPEATS (0 ≤ offset < 1).
export function patternLaneOffset(match, fraction, lane) {
  const i = Math.max(0, Math.floor(Number(lane) || 0));
  if (match === "half_drop") return i % 2 === 1 ? 0.5 : 0;
  const f = patternDropFraction(fraction);
  if (match === "stagger") return i % 2 === 1 ? f : 0;
  if (match === "drop") {
    const v = (i * f) % 1;
    return v < 1e-6 || v > 1 - 1e-6 ? 0 : v;
  }
  return 0;
}
export const PATTERN_MATCH_SCOPES = ["all", "seamed", "centered"];
// ── the roll width an ITEM states (decision h, flooring trade check 2026-11-21) ──────────────────
// Sheet vinyl priced from "Sheet vinyl, 6' roll" was figured on a 12' roll. The width now comes from the finish row:
// its roll_width_ft, else its item / spec text read the way backend floor_auto.roll_spec reads a schedule cell
// ("6' roll", "6'-7\" wide", "2 m sheet", "Roll dimensions: 6'7\" x 65'5\""); 12' only when it states none.
const DIM = String.raw`(\d+(?:\.\d+)?)\s*(?:(['’]|FT\b|FEET\b|FOOT\b)\s*-?\s*(?:(\d+(?:\.\d+)?)\s*(?:"|”|''|IN(?:CH(?:ES)?)?\b))?|("|”|''|IN\b|INCH(?:ES)?\b))?`;
const ROLL_DIMS = new RegExp(String.raw`\bROLL\s+(?:DIMENSIONS?|SIZE)\s*:?\s*` + DIM + String.raw`\s*(?:[X×]|BY)\s*` + DIM, "i");
const ROLL_WIDTH_M = /(\d+(?:\.\d+)?)\s*(?:M|METERS?|METRES?)\b\s*(?:WIDE\s+)?(?:BROADLOOM|ROLL|SHEET|WIDE\b)/i;
const ROLL_WIDTH = [new RegExp(DIM + String.raw`\s*(?:W\b|WIDE\b|WIDTH\b)?\s*(?:BROADLOOM|ROLL|SHEET\s+(?:VINYL|GOODS|RUBBER))`, "i"),
  new RegExp(String.raw`\b(?:ROLL\s+)?WIDTH\s*:?\s*` + DIM, "i"), new RegExp(DIM + String.raw`\s*WIDE\b`, "i")];
const dimFt = (m, b) => {   // a foot or inch mark says which; a bare number is feet
  const v = parseFloat(m[b]);
  if (m[b + 1]) return v + (parseFloat(m[b + 2]) || 0) / 12;
  return m[b + 3] ? v / 12 : v;
};
export function rollWidthFromText(text) {
  const t = String(text || "");
  let m = ROLL_DIMS.exec(t);
  if (m) { const w = dimFt(m, 1); if (w >= 3 && w <= 20) return Math.round(w * 1e4) / 1e4; }
  m = ROLL_WIDTH_M.exec(t);
  if (m && parseFloat(m[1]) >= 1 && parseFloat(m[1]) <= 6) return Math.round(parseFloat(m[1]) * 3.28084 * 1e4) / 1e4;
  for (const re of ROLL_WIDTH) {
    m = re.exec(t);
    if (m) { const w = dimFt(m, 1); if (w >= 3 && w <= 20) return Math.round(w * 1e4) / 1e4; }
  }
  return null;
}
// The width the condition's finish item states, or null.
export function rollWidthFromItem(cond) {
  const row = primarySpecRow(cond?.buildup || [], cond?.flooring_type || "unknown");
  if (!row) return null;
  const n = Number(row.roll_width_ft);
  if (n > 0) return n;
  return rollWidthFromText(row.item) ?? rollWidthFromText(row.spec);
}
// Which width a plan used: the condition's own roll setup, the item's stated width, or the 12' default.
export function rollWidthSource(cond) {
  if (Number(cond?.roll_setup?.roll_width_ft) > 0) return "setup";
  return rollWidthFromItem(cond) ? "item" : "default";
}
// the spec a condition is figured on: its own roll setup, else the roll box default at the width its item states
export const rollSetupOf = (cond) => cond?.roll_setup
  || { ...defaultRollSetup(cond?.flooring_type), roll_width_ft: rollWidthFromItem(cond) || 12 };
export function defaultRollSetup(ft) {
  return { roll_width_ft: 12, roll_length_ft: 0, seam_allowance_in: 2, wall_overage_in: 3, doorway_overage_in: 1, direction: "auto", price_unit: ft === "carpet" ? "sy" : "sf",
    pattern_repeat_length_in: 0, pattern_repeat_width_in: 0, pattern_match: "straight", pattern_match_scope: "all",
    one_piece_to_roll_width: true };
}
// The engine config for a stored roll_setup — ONE mapping for every caller (the
// canvas cut memo, the seam memo). A spec stored before the pattern fields
// existed reads as no repeat.
export function rollConfigFromSetup(rs) {
  return {
    rollWidthFt: rs.roll_width_ft, rollLengthFt: rs.roll_length_ft || 0,
    seamAllowanceIn: rs.seam_allowance_in, wallOverageIn: rs.wall_overage_in, doorwayOverageIn: rs.doorway_overage_in,
    direction: rs.direction,
    patternRepeatLengthIn: Number(rs.pattern_repeat_length_in) || 0,
    patternRepeatWidthIn: Number(rs.pattern_repeat_width_in) || 0,
    patternMatch: PATTERN_MATCHES.includes(rs.pattern_match) ? rs.pattern_match : "straight",
    patternDropFraction: patternDropFraction(rs.pattern_drop_fraction),
    patternMatchScope: PATTERN_MATCH_SCOPES.includes(rs.pattern_match_scope) ? rs.pattern_match_scope : "all",
    // absent (a spec stored before the field) = false = the shipped rule
    onePieceToRollWidth: rs.one_piece_to_roll_width === true,
  };
}
// Figured roll quantity for a price unit, given order footage (lf of full-width roll).
export function rollQtyForUnit(orderFt, rollWidthFt, unit) {
  const w = rollWidthFt || 12;
  if (unit === "lf") return orderFt;
  if (unit === "sf") return orderFt * w;
  return (orderFt * w) / 9; // sy
}

// ── lane capacity / count (all inches) ──────────────────────────────────────
export function laneCapacityIn(n, i, rollWidthIn, seamIn, wallIn) {
  if (n === 1) return rollWidthIn - 2 * wallIn;
  const isEdge = (i === 0 || i === n - 1);
  return isEdge ? (rollWidthIn - seamIn - wallIn) : (rollWidthIn - 2 * seamIn);
}
export function totalCapacityIn(n, rollWidthIn, seamIn, wallIn) {
  let sum = 0; for (let i = 0; i < n; i++) sum += laneCapacityIn(n, i, rollWidthIn, seamIn, wallIn);
  return sum;
}
export function computeLaneCount(widthIn, rollWidthIn, seamIn, wallIn) {
  for (let n = 1; n <= 40; n++) if (totalCapacityIn(n, rollWidthIn, seamIn, wallIn) >= widthIn - 1e-6) return n;
  return 40;
}

// ── scanline run-extent over an arbitrary (possibly concave) ring ────────────
function scanlineCrossings(ring, laneAxis, runAxis, v) {
  const n = ring.length, vals = [];
  for (let i = 0; i < n; i++) {
    const a = ring[i], b = ring[(i + 1) % n];
    const av = a[laneAxis], bv = b[laneAxis];
    if ((av <= v && bv > v) || (bv <= v && av > v)) {
      const t = (v - av) / (bv - av);
      vals.push({ val: a[runAxis] + t * (b[runAxis] - a[runAxis]), edgeIndex: i });
    }
  }
  vals.sort((p, q) => p.val - q.val);
  return vals;
}
function laneSampleAxisValues(ring, laneAxis, lo, hi) {
  const eps = 1e-6;
  const vs = [Math.min(lo + eps, hi), Math.max(hi - eps, lo)];
  ring.forEach((p) => { if (p[laneAxis] > lo + eps && p[laneAxis] < hi - eps) vs.push(p[laneAxis]); });
  return vs;
}
export function computeLaneRunExtent(ring, laneAxis, lo, hi) {
  const runAxis = laneAxis === "x" ? "y" : "x";
  const samples = laneSampleAxisValues(ring, laneAxis, lo, hi);
  let best = null, bestMax = null;
  samples.forEach((v) => {
    const crossings = scanlineCrossings(ring, laneAxis, runAxis, v);
    if (!crossings.length) return;
    const first = crossings[0], last = crossings[crossings.length - 1];
    if (!best || first.val < best.val) best = first;
    if (!bestMax || last.val > bestMax.val) bestMax = last;
  });
  if (!best) return null;
  return { min: best.val, minEdgeIndex: best.edgeIndex, max: bestMax.val, maxEdgeIndex: bestMax.edgeIndex };
}

// ── render-only slab clip (true footprint within a lane) ─────────────────────
function intersectAxisRender(a, b, axis, bound) {
  const other = axis === "x" ? "y" : "x";
  const da = b[axis] - a[axis];
  const t = Math.abs(da) < 1e-12 ? 0 : (bound - a[axis]) / da;
  const ct = Math.max(0, Math.min(1, t));
  const pt = {}; pt[axis] = bound; pt[other] = a[other] + ct * (b[other] - a[other]);
  return pt;
}
function clipHalf(poly, axis, bound, keepGE) {
  const n = poly.length; if (n === 0) return [];
  const keep = (p) => keepGE ? (p[axis] >= bound - 1e-9) : (p[axis] <= bound + 1e-9);
  const out = [];
  for (let i = 0; i < n; i++) {
    const cur = poly[i], prev = poly[(i - 1 + n) % n];
    const curIn = keep(cur), prevIn = keep(prev);
    if (curIn) { if (!prevIn) out.push(intersectAxisRender(prev, cur, axis, bound)); out.push(cur); }
    else if (prevIn) out.push(intersectAxisRender(prev, cur, axis, bound));
  }
  return out;
}
export function clipRingToLaneSlab(ring, laneAxis, lo, hi) {
  return clipHalf(clipHalf(ring, laneAxis, lo, true), laneAxis, hi, false);
}

/**
 * BAND DECOMPOSITION — a border, frame or L/U/T corridor is straight bands, not a room.
 *
 * Laying lanes across a shape's bounding extent is right for a room and wrong for a band
 * that wraps a lounge: the lane slab is clipped to the ring, but its RUN spans the hole
 * (a 0.7-ft border around a 24.8 × 22.8-ft lounge figured +534 % over net). So an
 * axis-aligned ring whose area is at most BAND_FILL_MAX of its bounding box is cut into
 * rectangles, and each rectangle is laid as its own strip set along its LONG side (lane
 * width = its narrow dimension). Anything else — a diagonal edge, a compact room — returns
 * null and keeps the room-lane layout it always had.
 *
 * The decomposition, deterministically:
 *   1. snap: x and y values within BAND_SNAP_FT of a neighbour are one grid line (their
 *      mean) — trace jitter, never a real jog (a border band is 7"+ wide). After snapping
 *      every edge must be horizontal or vertical, or the ring is not banded.
 *   2. grid: the snapped x's and y's cut the bounding box into cells; a cell is in the
 *      shape when its centre is inside the snapped ring (even-odd, so a keyhole-traced
 *      closed frame works — the slit has no area).
 *   3. partition: an exhaustive search for the FEWEST rectangles covering exactly the
 *      inside cells (a frame → 4, an L → 2, a U → 3). Among partitions of that size it
 *      keeps the least total piece perimeter — the least cut length inside the shape, so a
 *      corridor that jogs from 6 ft to 5 ft wide is a 6-ft piece butted to a 5-ft piece,
 *      never a 5-ft run with a 1-ft sliver down its side — then the largest Σ(long side²):
 *      long unbroken runs, so a frame keeps its two long sides whole and its short sides fit
 *      between them. Ties keep the first found (row-major, widest first), so the same ring
 *      always gives the same bands.
 * The search is budgeted (BAND_SEARCH_BUDGET nodes over at most BAND_MAX_GRID lines a side);
 * a shape too intricate to settle keeps the room-lane layout rather than a guess.
 *
 * Returns [{ x0, y0, x1, y1 }] in the ring's units (snapped), or null. Σ piece areas = the
 * snapped ring's area — the traced area to within the snap.
 *
 * HOLES — a border drawn as an outer ring with its field cut out (a deduct of the same
 * condition, or a reconciled cutout's verts_norm_holes) is the same frame. `holes` are rings
 * in the same units; a cell inside any hole is not in the shape, the fill test uses the net
 * area, and hole edges must be axis-aligned like the ring's. Without this the planner cut
 * the border as if it covered the whole room (the ring's bounding lanes, hole included).
 */
const BAND_SNAP_FT = 0.125;         // 1½"
const BAND_FILL_MAX = 0.5;          // area ≤ half its bounding box
const BAND_MAX_GRID = 16;
const BAND_SEARCH_BUDGET = 50000;
function snapValues(vals, tol) {
  const u = [...new Set(vals)].sort((a, b) => a - b);
  const map = new Map(), reps = [];
  for (let i = 0; i < u.length;) {
    let j = i + 1;
    while (j < u.length && u[j] - u[j - 1] <= tol) j++;
    const g = u.slice(i, j), m = g.reduce((s, v) => s + v, 0) / g.length;
    g.forEach((v) => map.set(v, m)); reps.push(m); i = j;
  }
  return { map, reps };
}
function ringAreaAbs(ring) {
  let a = 0;
  for (let i = 0; i < ring.length; i++) { const p = ring[i], q = ring[(i + 1) % ring.length]; a += p.x * q.y - q.x * p.y; }
  return Math.abs(a) / 2;
}
export function ringBands(ring, holes = []) {
  if (!ring || ring.length < 4) return null;
  const hs = (holes || []).filter((h) => h && h.length >= 3);
  let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
  ring.forEach((p) => { x0 = Math.min(x0, p.x); y0 = Math.min(y0, p.y); x1 = Math.max(x1, p.x); y1 = Math.max(y1, p.y); });
  const box = (x1 - x0) * (y1 - y0);
  const net = ringAreaAbs(ring) - hs.reduce((s, h) => s + ringAreaAbs(h), 0);
  if (!(box > 0) || !(net > 0) || net > BAND_FILL_MAX * box) return null;
  const pts = ring.concat(...hs);
  const sx = snapValues(pts.map((p) => p.x), BAND_SNAP_FT), sy = snapValues(pts.map((p) => p.y), BAND_SNAP_FT);
  if (sx.reps.length > BAND_MAX_GRID || sy.reps.length > BAND_MAX_GRID) return null;
  // snap a ring onto the grid; null when an edge is a real diagonal (not banded)
  const snapRing = (r) => {
    const out = [];
    for (const p of r) {
      const q = { x: sx.map.get(p.x), y: sy.map.get(p.y) };
      const last = out[out.length - 1];
      if (!last || last.x !== q.x || last.y !== q.y) out.push(q);
    }
    while (out.length > 1 && out[0].x === out[out.length - 1].x && out[0].y === out[out.length - 1].y) out.pop();
    if (out.length < 4) return null;
    for (let i = 0; i < out.length; i++) {
      const a = out[i], b = out[(i + 1) % out.length];
      if (a.x !== b.x && a.y !== b.y) return null;
    }
    return out;
  };
  const snapped = snapRing(ring);
  if (!snapped) return null;
  const snappedHoles = hs.map(snapRing);
  if (snappedHoles.some((h) => !h)) return null;
  const xs = sx.reps, ys = sy.reps, nx = xs.length - 1, ny = ys.length - 1;
  const inRing = (r, px, py) => {
    let c = false;
    for (let i = 0, j = r.length - 1; i < r.length; j = i++) {
      const a = r[i], b = r[j];
      if ((a.y > py) !== (b.y > py) && px < ((b.x - a.x) * (py - a.y)) / (b.y - a.y) + a.x) c = !c;
    }
    return c;
  };
  const inside = (px, py) => inRing(snapped, px, py) && !snappedHoles.some((h) => inRing(h, px, py));
  // free[j][i]: an inside cell not yet covered by a piece
  const free = Array.from({ length: ny }, (_, j) => Array.from({ length: nx }, (_, i) => inside((xs[i] + xs[i + 1]) / 2, (ys[j] + ys[j + 1]) / 2)));
  const rects = [];
  let best = null, bestPerim = Infinity, bestScore = -1, nodes = 0;
  const dims = (r) => [xs[r.i + r.w] - xs[r.i], ys[r.j + r.h] - ys[r.j]];
  const perim = (r) => { const [w, h] = dims(r); return 2 * (w + h); };
  const longSq = (r) => Math.max(...dims(r)) ** 2;
  const mark = (r, v) => { for (let j = r.j; j < r.j + r.h; j++) for (let i = r.i; i < r.i + r.w; i++) free[j][i] = v; };
  const search = () => {
    if (++nodes > BAND_SEARCH_BUDGET) return;
    let fj = -1, fi = -1;
    for (let j = 0; j < ny && fj < 0; j++) for (let i = 0; i < nx; i++) if (free[j][i]) { fj = j; fi = i; break; }
    if (fj < 0) {
      const pm = rects.reduce((s, r) => s + perim(r), 0), score = rects.reduce((s, r) => s + longSq(r), 0);
      if (!best || rects.length < best.length || pm < bestPerim - 1e-6 || (Math.abs(pm - bestPerim) <= 1e-6 && score > bestScore + 1e-9)) {
        best = rects.slice(); bestPerim = pm; bestScore = score;
      }
      return;
    }
    if (best && rects.length + 1 > best.length) return;         // cannot tie the best any more
    // the first free cell (row-major) is the top-left of whichever piece covers it
    let maxW = 0;
    while (fi + maxW < nx && free[fj][fi + maxW]) maxW++;
    for (let w = maxW; w >= 1; w--) {
      let maxH = 1;
      while (fj + maxH < ny && free[fj + maxH].slice(fi, fi + w).every(Boolean)) maxH++;
      for (let h = maxH; h >= 1; h--) {
        const r = { i: fi, j: fj, w, h };
        mark(r, false); rects.push(r);
        search();
        rects.pop(); mark(r, true);
      }
    }
  };
  search();
  if (!best || best.length < 2 || nodes > BAND_SEARCH_BUDGET) return null;
  return best.map((r) => ({ x0: xs[r.i], y0: ys[r.j], x1: xs[r.i + r.w], y1: ys[r.j + r.h] }));
}

/**
 * CENTERED RUNS — pattern_match_scope "centered" (the corridor match).
 *
 * A patterned corridor wants its pattern centered and the same down every run. Where the
 * roll width is a whole multiple k of the width repeat Wr, the roll is k repeat COLUMNS,
 * and a run no wider than one column is cut on the pattern instead of room-laned:
 *   FIELD  (Wr/2 < run width ≤ Wr + 1"): one column, centered on the run, with NO side wall
 *          overage — the column's edges are the pattern's, trimmed at the wall. Up to k field
 *          runs share one roll width side by side (the packer keeps them on column lines),
 *          so two 6-ft corridors come out of one 12-ft width on a 72" repeat.
 *   ACCENT (run width ≤ Wr/2): a border band packs freely across the width, as many as fit —
 *          each keeps the seam/cut allowance on its long edges, never the 3" wall tuck.
 *   Anything wider than Wr + 1" is a room and keeps its lanes.
 * Run ENDS keep their wall / doorway overage either way.
 * Returns "field" | "accent" | null (not centered: another scope, no width repeat, or a
 * width repeat that does not divide the roll — patternWarnings flags that).
 */
const CENTER_TOL_IN = 1;
export function centeredMode(config, widthFt) {
  if (config.patternMatchScope !== "centered") return null;
  const wr = Number(config.patternRepeatWidthIn) || 0, rollIn = (Number(config.rollWidthFt) || 0) * 12;
  if (!(wr > 0) || !(rollIn > 0)) return null;
  const k = rollIn / wr;
  if (k < 1 - 1e-6 || Math.abs(k - Math.round(k)) > 1e-6) return null;
  const w = widthFt * 12;
  if (w <= wr / 2 + 1e-9) return "accent";
  if (w <= wr + CENTER_TOL_IN + 1e-9) return "field";
  return null;
}
// The run a centered ring takes under auto: along its long side, when its narrow side is a
// field run or an accent band. A square (or a room) returns null and picks as a room does.
export function centeredRunDirection(ring, config) {
  if (!ring || ring.length < 3) return null;
  let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
  ring.forEach((p) => { x0 = Math.min(x0, p.x); y0 = Math.min(y0, p.y); x1 = Math.max(x1, p.x); y1 = Math.max(y1, p.y); });
  const w = x1 - x0, h = y1 - y0;
  if (!(w > 0) || !(h > 0) || Math.abs(w - h) < 1e-9 || !centeredMode(config, Math.min(w, h))) return null;
  return w < h ? "ns" : "ew";
}

// A banded ring's strips: each band laid along its long side by layoutRingStrips (so
// centered runs and room lanes apply per band), then numbered across the whole shape —
// laneIndex/laneCount/id run over every strip of the ring (so a hand edit keys the same
// way as a room's lane), band/bandLane/bandLanes say which band and which lane of it.
// layoutAxis "bands" is what a hand edit records: the bands run both ways. Doors are not
// carried onto the pieces (hasDoorAtEdge indexes the traced ring's edges).
function layoutBandStrips(item, bands, config) {
  const out = [];
  bands.forEach((b, k) => {
    const ring = [{ x: b.x0, y: b.y0 }, { x: b.x1, y: b.y0 }, { x: b.x1, y: b.y1 }, { x: b.x0, y: b.y1 }];
    const dir = b.x1 - b.x0 >= b.y1 - b.y0 ? "ew" : "ns";      // run along the long side
    for (const s of layoutRingStrips({ id: item.id, name: item.name, ring }, dir, config)) {
      out.push({ ...s, band: k, bandLane: s.laneIndex, bandLanes: s.laneCount });
    }
  });
  out.forEach((s, i) => { s.id = `${item.id}:${i}`; s.laneIndex = i; s.laneCount = out.length; s.layoutAxis = "bands"; });
  // a FIELD run that butts another end to end (same axis, facing lanes, run end on run
  // start) is one line of pattern down the corridor — those are the runs that must match
  const cov = (s) => [s.runMin + (s.minOverageFt || 0), s.runMax - (s.maxOverageFt || 0)];
  for (const a of out) {
    if (a.centered !== "field") continue;
    const [a0, a1] = cov(a);
    a.buttsEnd = out.some((b) => {
      if (b === a || b.band === a.band || b.laneAxis !== a.laneAxis) return false;
      if (Math.min(a.coverMax, b.coverMax) - Math.max(a.coverMin, b.coverMin) <= 1e-6) return false;
      const [b0, b1] = cov(b);
      return Math.abs(a1 - b0) < 1e-6 || Math.abs(b1 - a0) < 1e-6;
    });
  }
  return out;
}

// ── one item's strips in a direction ─────────────────────────────────────────
// item: { id, name, ring:[{x,y}...], hasDoorAtEdge?:(edgeIndex)=>bool }
// config: { rollWidthFt, seamAllowanceIn, wallOverageIn, doorwayOverageIn }
// A banded ring (ringBands) ignores `direction`: each band runs along its own long side.
export function layoutRingStrips(item, direction, config) {
  const ring = item.ring;
  if (!ring || ring.length < 3) return [];
  const bands = ringBands(ring, item.holes);
  if (bands) return layoutBandStrips(item, bands, config);
  const laneAxis = direction === "ns" ? "x" : "y";
  let lo = Infinity, hi = -Infinity;
  ring.forEach((p) => { lo = Math.min(lo, p[laneAxis]); hi = Math.max(hi, p[laneAxis]); });
  const widthFt = hi - lo;
  if (!(widthFt > 0)) return [];
  const centered = centeredMode(config, widthFt);
  if (centered) return centeredStrips(item, ring, laneAxis, lo, hi, centered, config);
  const rollWidthIn = config.rollWidthFt * 12;
  // one piece to the roll width (see FILL_LANE_UNDER_IN above): n = 1 and the side trim
  // reduces to what the roll leaves. onePiece marks a room the rule actually changed.
  const fitsRoll = !!config.onePieceToRollWidth && widthFt <= config.rollWidthFt + 1e-9;
  const n = fitsRoll ? 1 : computeLaneCount(widthFt * 12, rollWidthIn, config.seamAllowanceIn, config.wallOverageIn);
  const onePiece = fitsRoll && widthFt * 12 > laneCapacityIn(1, 0, rollWidthIn, config.seamAllowanceIn, config.wallOverageIn) + 1e-6;
  // Lane widths reflect the REAL roll-width strips (so cuts draw to scale by
  // width): each lane fills to its usable capacity — roll width minus seam/wall
  // losses — and the LAST lane takes the remainder. (Not an even room/n split,
  // which would make a full 12-ft strip render narrower than the roll.)
  const laneWidthsFt = [];
  let remaining = widthFt;
  for (let i = 0; i < n; i++) {
    const capFt = laneCapacityIn(n, i, rollWidthIn, config.seamAllowanceIn, config.wallOverageIn) / 12;
    const w = i === n - 1 ? Math.max(0, remaining) : Math.min(capFt, remaining);
    laneWidthsFt.push(w); remaining -= w;
  }
  const hasDoor = item.hasDoorAtEdge || (() => false);
  const wallOverageFt = config.wallOverageIn / 12;
  const seamFt = config.seamAllowanceIn / 12;
  const doorwayOverageFt = (config.doorwayOverageIn != null ? config.doorwayOverageIn : config.wallOverageIn) / 12;
  // side trim of a one-piece room: what the roll leaves, split across both walls
  const sideTrimFt = onePiece ? Math.max(0, Math.min(wallOverageFt, (config.rollWidthFt - widthFt) / 2)) : wallOverageFt;
  // Doors on the SIDE walls (parallel to the run — the lane-axis boundaries at lo/hi):
  // a door there means the outermost lane on that side runs THROUGH the opening, so
  // its side edge gets the doorway overage too — this is how doorways matter
  // regardless of run direction, not just on the run-end walls.
  let lowSideDoor = false, highSideDoor = false;
  for (let e = 0; e < ring.length; e++) {
    const A = ring[e], B = ring[(e + 1) % ring.length];
    if (Math.abs(A[laneAxis] - lo) < 1e-6 && Math.abs(B[laneAxis] - lo) < 1e-6 && hasDoor(e)) lowSideDoor = true;
    if (Math.abs(A[laneAxis] - hi) < 1e-6 && Math.abs(B[laneAxis] - hi) < 1e-6 && hasDoor(e)) highSideDoor = true;
  }
  const strips = [];
  let cursor = lo;
  for (let i = 0; i < n; i++) {
    const laneLo = cursor, laneHi = cursor + laneWidthsFt[i]; cursor = laneHi; // COVERAGE slab (room area this lane covers)
    const ext = computeLaneRunExtent(ring, laneAxis, laneLo, laneHi);
    if (!ext) continue;
    // Every run-end gets the wall overage; a run-end landing on a doorway gets the
    // doorway overage ADDED on top (extra material to carry through the opening).
    const minDoor = hasDoor(ext.minEdgeIndex), maxDoor = hasDoor(ext.maxEdgeIndex);
    const minOverageFt = wallOverageFt + (minDoor ? doorwayOverageFt : 0);
    const maxOverageFt = wallOverageFt + (maxDoor ? doorwayOverageFt : 0);
    const runMin = ext.min - minOverageFt, runMax = ext.max + maxOverageFt;
    // PHYSICAL cut piece: expand the coverage slab outward by the real allowances —
    // wall overage on a lane edge that meets a side wall (the outer lanes), seam
    // allowance on an edge shared with the neighbouring lane. So a full lane draws
    // at the true roll width, overlaps its neighbour by the seam, and tucks past the
    // walls; adjacent physical pieces overlapping is exactly the visible seam.
    const laneLowDoor = i === 0 && lowSideDoor;      // this lane's low side runs into a doorway
    const laneHighDoor = i === n - 1 && highSideDoor; // this lane's high side runs into a doorway
    const lowExpand = (i === 0 ? sideTrimFt : seamFt) + (laneLowDoor ? doorwayOverageFt : 0);
    const highExpand = (i === n - 1 ? sideTrimFt : seamFt) + (laneHighDoor ? doorwayOverageFt : 0);
    strips.push({
      // STABLE id (srcId + lane) so manual per-cut overrides can be re-associated
      // across recomputes; unique within a layout since srcId is unique per item.
      id: `${item.id}:${i}`, srcId: item.id, label: item.name || "", laneIndex: i, laneCount: n, laneAxis,
      laneMin: laneLo - lowExpand, laneMax: laneHi + highExpand, // physical piece width (incl. seam/wall/door)
      coverMin: laneLo, coverMax: laneHi,                        // room-coverage slab (no allowances)
      runMin, runMax, autoRunMin: runMin, autoRunMax: runMax,
      minOverageFt, maxOverageFt, minDoor, maxDoor, laneLowDoor, laneHighDoor, doorwayOverageFt, seamFt, rollWidthFt: config.rollWidthFt,
      ...(onePiece ? { onePiece: true, sideTrimIn: Math.round(sideTrimFt * 12 * 100) / 100 } : {}),
    });
  }
  // a fill strip in a room that seams — flagged, never a silent seam
  if (strips.length > 1) for (const st of strips) if ((st.coverMax - st.coverMin) * 12 < FILL_LANE_UNDER_IN - 1e-6) st.fill = true;
  return strips;
}
// One centered run (centeredMode): a FIELD run is one repeat column centered on the run,
// an ACCENT band its own width plus the seam/cut allowance on each long edge. The run ends
// take the wall / doorway overage exactly as a room lane's do.
function centeredStrips(item, ring, laneAxis, lo, hi, mode, config) {
  const ext = computeLaneRunExtent(ring, laneAxis, lo, hi);
  if (!ext) return [];
  const hasDoor = item.hasDoorAtEdge || (() => false);
  const wallOverageFt = config.wallOverageIn / 12, seamFt = config.seamAllowanceIn / 12;
  const doorwayOverageFt = (config.doorwayOverageIn != null ? config.doorwayOverageIn : config.wallOverageIn) / 12;
  const minDoor = hasDoor(ext.minEdgeIndex), maxDoor = hasDoor(ext.maxEdgeIndex);
  const minOverageFt = wallOverageFt + (minDoor ? doorwayOverageFt : 0);
  const maxOverageFt = wallOverageFt + (maxDoor ? doorwayOverageFt : 0);
  const runMin = ext.min - minOverageFt, runMax = ext.max + maxOverageFt;
  const colFt = (Number(config.patternRepeatWidthIn) || 0) / 12, mid = (lo + hi) / 2;
  return [{
    id: `${item.id}:0`, srcId: item.id, label: item.name || "", laneIndex: 0, laneCount: 1, laneAxis,
    laneMin: mode === "field" ? mid - colFt / 2 : lo - seamFt, laneMax: mode === "field" ? mid + colFt / 2 : hi + seamFt,
    coverMin: lo, coverMax: hi,
    runMin, runMax, autoRunMin: runMin, autoRunMax: runMax,
    minOverageFt, maxOverageFt, minDoor, maxDoor, laneLowDoor: false, laneHighDoor: false, doorwayOverageFt, seamFt, rollWidthFt: config.rollWidthFt,
    centered: mode, ...(mode === "field" ? { patternColumnFt: colFt } : {}),
  }];
}
// The length a strip takes OFF THE ROLL: its floor run (overages included) plus
// whatever the pattern repeat added. runMin/runMax stay the floor footprint —
// the plan overlay and seam LF read those — so pattern waste lives only here.
export function stripCutLenFt(st) { return Math.max(0, st.runMax - st.runMin) + (st.patternExtraFt || 0); }
export function sumStripLengthsFt(strips) { return strips.reduce((s, st) => s + stripCutLenFt(st), 0); }

/**
 * PATTERN REPEAT — what a patterned broadloom's cut length really is.
 *
 * Adjacent drops of a patterned carpet only match if each one starts at the same
 * point in the pattern, so a drop is cut to a WHOLE NUMBER of length repeats: the
 * floor run (room + wall/doorway overages, after any manual cut edit) rounds UP
 * to the next multiple of the repeat. A 30-ft room with 3" tucks is a 30.5-ft
 * run; on a 140.6" (11.717-ft) repeat that is 2.6 repeats → cut 3 = 35.15 ft.
 *
 * HALF-DROP: the pattern on one selvage sits half a repeat lower than the other,
 * so every other drop across a room (lanes 1, 3, 5… of that room) must start half
 * a repeat further down the pattern. Those drops need R/2 of offset at the head,
 * added BEFORE rounding: cut = ceil((run + R/2) / R) · R. Rounding the offset
 * drop to whole repeats too keeps EVERY cut starting and ending on a repeat
 * boundary of the roll, so any cut — including one nested beside another in the
 * leftover width (a remnant slot) or packed after it — is pattern-true without
 * the planner tracking roll phase. Where the straight drop already carries R/2
 * of slack the offset costs nothing; otherwise it costs one more repeat. Over a
 * pair of drops that is never less than cutting them back-to-back at the ideal
 * (k+½)·R phase shift, and at most half a repeat more — conservative, never short.
 *
 * Width repeat: seams side-match only when the roll width is a whole multiple of
 * the width repeat. It is not rounded into the quantity — it is FLAGGED (see
 * patternWarnings), because the fix (trim the selvage, confirm the repeat) is
 * the estimator's call.
 */
// offsetDrop: true = half a repeat (the original half-drop), or a number = that fraction of a
// repeat (drop / stagger lanes, patternLaneOffset).
export function patternCutLenFt(runFt, repeatIn, offsetDrop = false) {
  const R = (Number(repeatIn) || 0) / 12;
  if (!(R > 0) || !(runFt > 0)) return Math.max(0, runFt || 0);
  const off = offsetDrop === true ? 0.5 : Number(offsetDrop) > 0 ? Number(offsetDrop) : 0;
  const need = runFt + off * R;
  return Math.ceil(need / R - 1e-9) * R;
}
// Mutates strips (patternExtraFt, patternRepeats, patternOffset); a repeat of 0
// clears them, so a plain spec figures exactly as before.
//
// config.patternMatchScope "seamed": a drop rounds only when its ROOM seams —
// two or more drops of the same srcId in `strips`. A one-lane room's drop meets
// no other drop of the pattern, so it is cut to its run like plain goods. The
// count is over the strips actually figured (a lane the scanline found empty
// leaves no drop to match), and each ×N copy is its own srcId.
//
// "centered" rounds by the same rule, and in a banded shape (ringBands) the "room" is the
// BAND: its lanes seam side by side, while bands meeting at a corner are a butt joint the
// pattern cannot match across. A centered FIELD run is always one drop, so it rounds only
// where it butts another run end to end (buttsEnd) — one line of pattern down the corridor;
// a lone run is cut to its length plus the end overages. Half-drop alternates the lanes of
// each band.
export function applyPatternRepeat(strips, config) {
  const repIn = Number(config.patternRepeatLengthIn) || 0;
  const match = config.patternMatch, frac = config.patternDropFraction;
  const room = (st) => (st.band != null ? `${st.srcId}#${st.band}` : st.srcId);
  let drops = null;
  if (config.patternMatchScope === "seamed" || config.patternMatchScope === "centered") {
    drops = new Map();
    for (const st of strips) drops.set(room(st), (drops.get(room(st)) || 0) + 1);
  }
  for (const st of strips) {
    const run = Math.max(0, st.runMax - st.runMin);
    const unseamed = drops && (drops.get(room(st)) || 0) < 2 && !(st.centered === "field" && st.buttsEnd);
    if (!(repIn > 0) || !(run > 0) || unseamed) { delete st.patternExtraFt; delete st.patternRepeats; delete st.patternOffset; delete st.patternOffsetFrac; continue; }
    const off = patternLaneOffset(match, frac, st.band != null ? st.bandLane : st.laneIndex || 0);
    const cut = patternCutLenFt(run, repIn, off);
    st.patternExtraFt = Math.max(0, cut - run);
    st.patternRepeats = Math.round(cut / (repIn / 12));
    st.patternOffset = off > 0;
    if (off > 0 && (match === "drop" || match === "stagger")) st.patternOffsetFrac = off; else delete st.patternOffsetFrac;
  }
  return strips;
}
// Spec problems the pattern figures can't fix on their own — surfaced in the
// plan (canvas Roll readout, Roll panel), never silently ignored.
export function patternWarnings(config) {
  const out = [];
  const wIn = Number(config.patternRepeatWidthIn) || 0;
  const rollIn = (Number(config.rollWidthFt) || 0) * 12;
  if (wIn > 0 && rollIn > 0) {
    const k = rollIn / wIn;
    if (Math.abs(k - Math.round(k)) > 1e-6 || k < 1) {
      const r = (v) => Math.round(v * 100) / 100;
      out.push({
        code: "width_repeat_mismatch",
        message: `Roll width ${r(rollIn)}″ is not a whole multiple of the ${r(wIn)}″ width repeat (${r(k)} across) — seams will not side-match without trimming the selvage. Confirm the width repeat.`,
      });
    }
  }
  // centered runs cut on repeat columns — without a width repeat that divides the roll
  // there are no columns, so every run keeps its room lanes; say so rather than go quiet
  if (config.patternMatchScope === "centered" && !(wIn > 0)) {
    out.push({ code: "centered_no_width_repeat", message: "Centered runs need the pattern's width repeat — enter it (e.g. 72″) or every run is figured as a room." });
  }
  return out;
}

/**
 * SEAM linear feet in a figured layout — where two cuts meet on the floor.
 *
 * This is the quantity a heat-weld rod (sheet vinyl) or a seam tape (broadloom carpet) is
 * bought by, and it is not a factor off the area: it is a property of the CUT LAYOUT the engine
 * already figured. A 14-ft room off a 12-ft roll seams once down its length; the same area as
 * two 7-ft rooms seams not at all. Estimating it as a percentage of SF is exactly the guess this
 * avoids.
 *
 * Measured on the COVERAGE extent, not the physical piece: `runMin`/`runMax` carry the wall and
 * doorway overage (material that tucks past the room), and a weld does not run up the wall. So
 * each lane's in-room extent is its run minus its own overages, and the seam between two
 * adjacent lanes is where those extents OVERLAP — an L-shaped room whose lanes only partly face
 * each other seams only along the part that does.
 *
 * Lanes are grouped by `srcId` (one shape = one room) and read in lane order; a shape figured as
 * a single lane has no seam. Cross-ROOM seams are deliberately not counted: two rooms are
 * separated by a wall and a threshold, not welded together — the same rule derive_transitions
 * follows.
 *
 * A BANDED shape (ringBands) seams two ways: the lanes of one band side by side, as above, and
 * the butt joint where two bands meet — the length of the edge their coverage rectangles share.
 */
export function seamLfForStrips(strips) {
  const bySrc = new Map(), banded = new Map();
  for (const st of strips || []) {
    const k = st.band != null ? `${st.srcId}#${st.band}` : st.srcId;
    if (!bySrc.has(k)) bySrc.set(k, []);
    bySrc.get(k).push(st);
    if (st.band != null) { if (!banded.has(st.srcId)) banded.set(st.srcId, []); banded.get(st.srcId).push(st); }
  }
  const laneOf = (s) => (s.band != null ? s.bandLane : s.laneIndex || 0);
  let total = 0;
  for (const lanes of bySrc.values()) {
    lanes.sort((a, b) => laneOf(a) - laneOf(b));
    for (let i = 0; i + 1 < lanes.length; i++) {
      const a = lanes[i], b = lanes[i + 1];
      if (laneOf(b) !== laneOf(a) + 1) continue;   // a dropped lane leaves no seam
      const aLo = a.runMin + (a.minOverageFt || 0), aHi = a.runMax - (a.maxOverageFt || 0);
      const bLo = b.runMin + (b.minOverageFt || 0), bHi = b.runMax - (b.maxOverageFt || 0);
      total += Math.max(0, Math.min(aHi, bHi) - Math.max(aLo, bLo));
    }
  }
  // band joints: the edge two bands' coverage rectangles share
  const rectOf = (s) => {
    const r0 = s.runMin + (s.minOverageFt || 0), r1 = s.runMax - (s.maxOverageFt || 0);
    return s.laneAxis === "x" ? [s.coverMin, r0, s.coverMax, r1] : [r0, s.coverMin, r1, s.coverMax];
  };
  const along = (a0, a1, b0, b1) => Math.max(0, Math.min(a1, b1) - Math.max(a0, b0));
  for (const pieces of banded.values()) {
    for (let i = 0; i < pieces.length; i++) {
      for (let j = i + 1; j < pieces.length; j++) {
        if (pieces[i].band === pieces[j].band) continue;
        const [ax0, ay0, ax1, ay1] = rectOf(pieces[i]), [bx0, by0, bx1, by1] = rectOf(pieces[j]);
        if (Math.abs(ax1 - bx0) < 1e-6 || Math.abs(bx1 - ax0) < 1e-6) total += along(ay0, ay1, by0, by1);
        else if (Math.abs(ay1 - by0) < 1e-6 || Math.abs(by1 - ay0) < 1e-6) total += along(ax0, ax1, bx0, bx1);
      }
    }
  }
  return Math.round(total * 100) / 100;
}

// ── skyline bottom-left nesting (default / reset placement) ──────────────────
// seqById (optional): { [stripId]: number } — a MANUAL order the estimator chose.
// Cuts with a seq pack first, in that order; the rest fall back to the default
// widest-then-longest rule. Packing in sequence keeps the layout overlap-free
// (the skyline never double-places), so reordering always yields a clean roll.
// rollLenFt (optional, 0 = unlimited): the MAX usable length of one physical roll.
// When set, cuts pack across multiple rolls — when a roll fills up lengthwise a
// fresh roll opens; rolls are stacked end-to-end along the length axis (roll k
// occupies cutX ∈ [k·rollLenFt, (k+1)·rollLenFt)). A cut longer than a whole roll
// can't be produced from one and is flagged `overRoll`. Each strip gets rollIndex.
export function assignDefaultCutPositions(strips, rollWidthFt, seqById, rollLenFt = 0) {
  const EPS = 1e-6;
  const L = rollLenFt > 0 ? rollLenFt : Infinity; // usable length per roll
  const laneW = (s) => s.laneMax - s.laneMin;
  const lenX = stripCutLenFt;
  const makeRoll = () => ({ sky: [{ y: 0, width: rollWidthFt, x: 0 }] });
  // A centered FIELD run (patternColumnFt) sits ON a repeat column — y = 0, Wr, 2·Wr … —
  // so its pattern lines up with the corridor's centre; it takes the lowest x over the
  // skyline under that column.
  function findColumnSpot(roll, lw, cutLen, col) {
    let best = null;
    for (let k = 0; k * col + lw <= rollWidthFt + EPS; k++) {
      const y = k * col;
      let x = 0;
      for (const seg of roll.sky) if (seg.y < y + lw - EPS && seg.y + seg.width > y + EPS) x = Math.max(x, seg.x);
      if (x + cutLen > L + EPS) continue;
      if (!best || x < best.x - EPS) best = { x, y };
    }
    return best;
  }
  function findSpot(roll, lw, cutLen, col) {
    if (col > 0) return findColumnSpot(roll, lw, cutLen, col);
    const sky = roll.sky; let best = null;
    for (let i = 0; i < sky.length; i++) {
      const y = sky[i].y;
      if (y + lw > rollWidthFt + EPS) continue;
      let spanned = 0, x = 0, j = i;
      while (j < sky.length && spanned < lw - EPS) { x = Math.max(x, sky[j].x); spanned += sky[j].width; j++; }
      if (spanned < lw - EPS) continue;
      if (x + cutLen > L + EPS) continue; // would run past this roll's usable length
      if (!best || x < best.x - EPS || (Math.abs(x - best.x) < EPS && y < best.y)) best = { x, y };
    }
    return best;
  }
  function raise(roll, y, lw, newX) {
    const spanEnd = y + lw, out = []; let placed = false;
    roll.sky.forEach((seg) => {
      const segEnd = seg.y + seg.width;
      if (segEnd <= y + EPS || seg.y >= spanEnd - EPS) { out.push(seg); return; }
      if (seg.y < y - EPS) out.push({ y: seg.y, width: y - seg.y, x: seg.x });
      if (!placed) { out.push({ y, width: lw, x: newX }); placed = true; }
      if (segEnd > spanEnd + EPS) out.push({ y: spanEnd, width: segEnd - spanEnd, x: seg.x });
    });
    if (!placed) out.push({ y, width: lw, x: newX });
    const merged = [];
    out.sort((a, b) => a.y - b.y).forEach((nn) => {
      const last = merged[merged.length - 1];
      if (last && Math.abs(last.x - nn.x) < EPS) last.width += nn.width; else merged.push(nn);
    });
    roll.sky = merged;
  }
  const order = strips.slice().sort((a, b) => {
    if (seqById) {
      const sa = seqById[a.id], sb = seqById[b.id];
      const ha = Number.isFinite(sa), hb = Number.isFinite(sb);
      if (ha && hb && sa !== sb) return sa - sb;   // both manual: chosen order
      if (ha !== hb) return ha ? -1 : 1;           // manual cuts pack before auto
    }
    // centered ACCENT bands pack after every other cut, longest first: a dozen near-equal
    // narrow bands side by side is strip packing, where width order is noise and length is
    // what fills the roll
    const aa = a.centered === "accent", ab = b.centered === "accent";
    if (aa !== ab) return aa ? 1 : -1;
    if (aa) {
      const dl = lenX(b) - lenX(a);
      if (Math.abs(dl) > EPS) return dl;
      return laneW(b) - laneW(a);
    }
    const dw = laneW(b) - laneW(a);
    if (Math.abs(dw) > EPS) return dw;
    return lenX(b) - lenX(a);
  });
  const rolls = [makeRoll()];
  order.forEach((s) => {
    const lw = laneW(s), Lc = lenX(s), col = s.patternColumnFt || 0;
    let idx = -1, spot = null;
    for (let k = 0; k < rolls.length; k++) { const sp = findSpot(rolls[k], lw, Lc, col); if (sp) { idx = k; spot = sp; break; } }
    if (idx < 0) {                       // no room in any open roll → open a fresh one
      idx = rolls.length; rolls.push(makeRoll());
      spot = findSpot(rolls[idx], lw, Lc, col);
      if (!spot) { spot = { x: 0, y: Math.max(0, (rollWidthFt - lw) / 2) }; s.overRoll = Number.isFinite(L) && Lc > L + EPS; }
      else s.overRoll = false;
    } else s.overRoll = false;
    const baseX = Number.isFinite(L) ? idx * rollLenFt : 0; // stack rolls end-to-end
    s.cutX = baseX + spot.x; s.cutY = spot.y; s.autoCutX = s.cutX; s.autoCutY = s.cutY; s.rollIndex = idx;
    raise(rolls[idx], spot.y, lw, spot.x + Lc);
  });
  return strips;
}
// How many physical rolls the current layout spans (from strip.rollIndex).
export function rollLayoutRollCount(strips) {
  return (strips || []).reduce((m, s) => Math.max(m, (s.rollIndex || 0) + 1), 0);
}
export function ensureCutPositions(strips, rollWidthFt) {
  if (!strips.some((s) => s.cutX == null || s.cutY == null)) return strips;
  let cursor = strips.reduce((m, s) => (s.cutX != null ? Math.max(m, s.cutX + stripCutLenFt(s)) : m), 0);
  strips.forEach((s) => {
    if (s.cutX == null || s.cutY == null) {
      const lw = s.laneMax - s.laneMin, y = Math.max(0, (rollWidthFt - lw) / 2);
      s.cutX = cursor; s.cutY = y;
      if (s.autoCutX == null) s.autoCutX = cursor;
      if (s.autoCutY == null) s.autoCutY = y;
      cursor += stripCutLenFt(s);
    }
  });
  return strips;
}

// The footage actually ordered — how far the furthest cut reaches down the roll
// (side-by-side cuts share length, so NOT the sum of every cut's length).
export function rollLayoutOrderLengthFt(strips) {
  return strips.reduce((m, s) => Math.max(m, (s.cutX || 0) + stripCutLenFt(s)), 0);
}
export function roundUpToInch(ft) { return Math.ceil(ft * 12 - 1e-6) / 12; }

// Apply manual per-cut run overrides (keyed by stable strip id) before nesting,
// but only where the lane count still matches (a reshaped room drops its overrides)
// and, when the override names the axis it was edited on, only in that direction —
// a cut dragged while the room ran N/S means nothing to the same room run E/W.
// A ×N copy reads its unit's override (overrideId): the N units are one room.
// A banded shape's cuts run both ways, so its edits record layoutAxis "bands" instead.
const overrideFits = (o, s) => !!o && o.laneCount === s.laneCount && (!o.laneAxis || o.laneAxis === (s.layoutAxis || s.laneAxis));
function applyStripOverrides(strips, overrides) {
  if (!overrides) return;
  strips.forEach((s) => {
    const o = overrides[s.overrideId || s.id];
    if (overrideFits(o, s) && Number.isFinite(o.runMin) && Number.isFinite(o.runMax) && o.runMax > o.runMin) {
      s.runMin = o.runMin; s.runMax = o.runMax;
    }
  });
}
// Pull the manual cut ORDER out of the overrides map into { [stripId]: seq },
// but only where the lane count still matches (a reshaped room drops its order).
// Keyed by the strip's OWN id, so a sequence lands on the unit that was reordered
// and its ×N copies pack automatically after it.
function seqFromOverrides(strips, overrides) {
  if (!overrides) return null;
  const m = {}; let any = false;
  strips.forEach((s) => {
    const o = overrides[s.id];
    if (overrideFits(o, s) && Number.isFinite(o.seq)) { m[s.id] = o.seq; any = true; }
  });
  return any ? m : null;
}

// ── per-room run direction ─────────────────────────────
// "make sure we're aligning the seams to use the least amount of waste as
// possible n/s or e/w". Direction used to be ONE value per layout — auto picked
// N/S or E/W for every room at once. Under "auto" each ROOM now picks its own:
//   1. FEWEST LANES first. A room never runs the way that gives it more seams
//      than the other way — a seam is labor, tape and a visible line, and no
//      footage saving buys it back. Only rooms whose lane count TIES are free.
//   2. A free room starts on the direction that takes less roll AREA (lane width
//      × cut length, pattern rounding included).
//   3. A local search then flips the free rooms one at a time and keeps any flip
//      that lowers the NESTED order footage — the number that is bought, which a
//      room-by-room choice cannot see (a flip opens or closes a remnant slot).
// "ns"/"ew" stay forced overrides. An item can also be pinned (pinDirection):
// a hand-edited cut keeps the axis it was edited on. The search is bounded by
// strip placements, so a very large plan settles for the per-room pick rather
// than stalling the canvas.
const ROLL_SEARCH_PASSES = 4;
const ROLL_SEARCH_BUDGET = 2e6;   // strip placements across every trial nesting

// Combine one or more items onto a roll. items: [{id,name,ring,hasDoorAtEdge?,
// copies?, config?, pinDirection?}] — `copies` (default 1) nests that many
// identical cuttings of the room (a ×N unit is N rooms on the roll, not one
// layout ×N); `config` is the item's own strip spec (allowances, pattern,
// direction) over the layout's, whose roll width/length always win — a family
// of conditions shares one roll.
// overrides: { [stripId]: {runMin,runMax,seq,laneCount,laneAxis?} } — manual per-cut
// edits (runMin/runMax = where the cut sits on the FLOOR; seq = its order ON THE ROLL).
// extraStrips: pre-built strips (e.g. stair-carpet pieces) that aren't derived from
// a floor polygon — already oriented (run along the roll), just nested + numbered.
//
// Pattern repeat (config.patternRepeatLengthIn > 0): every cut's roll length
// rounds up to whole repeats (applyPatternRepeat) BEFORE the direction choice and
// the nesting, so auto picks the direction that wastes less pattern and the
// packer places the true cut lengths. The result then carries `pattern`:
// { repeatLengthIn, repeatWidthIn, match, orderFt, plainOrderFt, extraFt } —
// plainOrderFt is the SAME layout (same directions, overrides and cut order)
// figured as plain goods, so extraFt is exactly the footage the pattern match
// costs. `warnings` (always an array) carries spec problems such as a
// width-repeat mismatch. `direction` is the one direction every room runs, or
// "mixed"; `directions` maps item id → its run.
export function computeRollLayout(items, config, overrides = {}, extraStrips = []) {
  const W = config.rollWidthFt, L = config.rollLengthFt || 0;
  const cfgOf = (it) => (it && it.config ? { ...config, ...it.config, rollWidthFt: W, rollLengthFt: L } : config);
  // Hard invariant: a physical cut can NEVER be wider than the roll. Room lanes are
  // already bounded by the lane math; this guards other inputs (e.g. a stair whose
  // width exceeds the roll) so nothing figures/draws past the roll edge.
  const clampToRoll = (strips) => strips.forEach((s) => {
    if (s.laneMax - s.laneMin > W + 1e-6) s.laneMax = s.laneMin + W;
    if (s.coverMax - s.coverMin > W + 1e-6) s.coverMax = s.coverMin + W;
  });
  // one room's strips in one direction, every copy — built once per (room, direction)
  const cache = new Map();
  const stripsFor = (i, d) => {
    const k = `${i}|${d}`;
    if (cache.has(k)) return cache.get(k);
    const it = items[i], cfg = cfgOf(it);
    const one = layoutRingStrips(it, d, cfg);
    clampToRoll(one);
    applyStripOverrides(one, overrides);
    const copies = Math.max(1, Math.floor(Number(it.copies) || 1));
    const all = one.slice();
    for (let c = 1; c < copies; c++) {
      for (const s of one) all.push({ ...s, id: `${it.id}~${c}:${s.laneIndex}`, srcId: `${it.id}~${c}`, copy: c, overrideId: s.id });
    }
    applyPatternRepeat(all, cfg);          // after overrides: a hand-edited cut rounds too
    cache.set(k, all);
    return all;
  };
  const extra = (extraStrips || []).slice();
  if (extra.length) { clampToRoll(extra); applyStripOverrides(extra, overrides); applyPatternRepeat(extra, config); }

  // 1. which directions each room may take. A banded shape has no room direction — each
  // band runs along its own long side — so it is fixed (reported as "bands"). Under the
  // centered match a run no wider than a repeat column runs along its length: the
  // pattern goes down the corridor, never across it.
  const lanesIn = (i, d) => stripsFor(i, d).reduce((n, s) => n + (s.copy ? 0 : 1), 0);
  const banded = items.map((it) => !!ringBands(it.ring, it.holes));
  const allowed = items.map((it, i) => {
    if (banded[i]) return ["ns"];
    const want = it.pinDirection || cfgOf(it).direction;
    if (want === "ns" || want === "ew") return [want];
    const along = centeredRunDirection(it.ring, cfgOf(it));
    if (along) return [along];
    const a = lanesIn(i, "ns"), b = lanesIn(i, "ew");
    if (!a !== !b) return [a ? "ns" : "ew"];       // degenerate one way: the way that figures
    // a sheet MEMBRANE (lib/membranes.js) laps its seams — a seam costs it almost nothing, so
    // fewest lanes is not its objective: both runs stay free and least roll area decides
    if (cfgOf(it).directionObjective === "area") return ["ns", "ew"];
    return a < b ? ["ns"] : b < a ? ["ew"] : ["ns", "ew"];
  });
  // 2. a free room starts on the direction that uses less roll area
  const rollArea = (st) => st.reduce((n, s) => n + (s.laneMax - s.laneMin) * stripCutLenFt(s), 0);
  const dirs = allowed.map((al, i) => (al.length === 1 ? al[0]
    : (rollArea(stripsFor(i, "ns")) <= rollArea(stripsFor(i, "ew")) + 1e-9 ? "ns" : "ew")));
  // 3. local search on the NESTED order footage
  const assemble = (ds) => {
    const out = [];
    ds.forEach((d, i) => { for (const s of stripsFor(i, d)) out.push(s); });
    return extra.length ? out.concat(extra) : out;
  };
  let placements = 0, evaluations = 0, flips = 0, capped = false;
  const nest = (strips) => {
    placements += strips.length; evaluations++;
    assignDefaultCutPositions(strips, W, seqFromOverrides(strips, overrides), L);
    return rollLayoutOrderLengthFt(strips);
  };
  const free = allowed.map((al, i) => (al.length > 1 ? i : -1)).filter((i) => i >= 0);
  if (free.length) {
    let best = nest(assemble(dirs));
    search: for (let pass = 0; pass < ROLL_SEARCH_PASSES; pass++) {
      let improved = false;
      for (const i of free) {
        if (placements > ROLL_SEARCH_BUDGET) { capped = true; break search; }
        const trial = dirs.slice(); trial[i] = dirs[i] === "ns" ? "ew" : "ns";
        const ft = nest(assemble(trial));
        if (ft < best - 1e-6) { best = ft; dirs[i] = trial[i]; flips++; improved = true; }
      }
      if (!improved) break;
    }
  }
  const strips = assemble(dirs);
  nest(strips);                            // final positions for the chosen runs
  const directions = {};
  const shown = dirs.map((d, i) => (banded[i] ? "bands" : d));
  items.forEach((it, i) => { directions[it.id] = shown[i]; });
  const runs = [...new Set(shown)];
  const dir = runs.length === 1 ? runs[0] : runs.length ? "mixed" : (config.direction === "ew" ? "ew" : "ns");
  const warnings = [];
  for (const c of [config, ...items.map(cfgOf)]) {
    for (const w of patternWarnings(c)) if (!warnings.some((x) => x.code === w.code && x.message === w.message)) warnings.push(w);
  }
  const cfgByStrip = new Map();
  dirs.forEach((d, i) => { const c = cfgOf(items[i]); for (const s of stripsFor(i, d)) cfgByStrip.set(s, c); });
  const out = { direction: dir, directions, strips, totalLinearFt: sumStripLengthsFt(strips), warnings,
    search: { freeRooms: free.length, evaluations, flips, capped },
    offColumnLanes: tagOffColumnLanes(strips, (s) => cfgByStrip.get(s) || config) };
  const patternCfg = [config, ...items.map(cfgOf)].find((c) => (Number(c.patternRepeatLengthIn) || 0) > 0);
  if (patternCfg) {
    // the same rooms, directions, overrides and cut order, figured as plain goods. Centered
    // runs keep their width repeat: the columns are the layout, only the length rounding is
    // the pattern's extra.
    const plainOf = (c) => ({ ...c, patternRepeatLengthIn: 0, ...(c.patternMatchScope === "centered" ? {} : { patternRepeatWidthIn: 0 }) });
    const plain = computeRollLayout(
      items.map((it, i) => ({ ...it, pinDirection: dirs[i], ...(it.config ? { config: plainOf(it.config) } : {}) })),
      plainOf(config), overrides, (extraStrips || []).map((st) => ({ ...st })));
    const orderFt = rollLayoutOrderLengthFt(strips), plainOrderFt = rollLayoutOrderLengthFt(plain.strips);
    out.pattern = {
      repeatLengthIn: Number(patternCfg.patternRepeatLengthIn), repeatWidthIn: Number(patternCfg.patternRepeatWidthIn) || 0,
      match: PATTERN_MATCHES.includes(patternCfg.patternMatch) ? patternCfg.patternMatch : "straight",
      ...(patternCfg.patternMatch === "drop" || patternCfg.patternMatch === "stagger" ? { dropFraction: patternDropFraction(patternCfg.patternDropFraction) } : {}),
      scope: PATTERN_MATCH_SCOPES.includes(patternCfg.patternMatchScope) ? patternCfg.patternMatchScope : "all",
      orderFt, plainOrderFt, extraFt: Math.max(0, orderFt - plainOrderFt),
    };
  }
  return out;
}

// OFF-COLUMN seams (finding F3, 01-roll-engine.md): after nesting, a lane of a seamed room
// (or band) of a patterned spec must have its SEAM edge on a pattern column of the roll — the
// low-side seam at cutY ≡ 0, the high-side seam at cutY + width ≡ 0 (mod the width repeat) —
// or the seam cannot side-match. Only where the roll is a whole number of width repeats (a
// mismatch is its own warning); centered accent bands pack freely by design. Tags `offColumn`
// on every such cut (each ×N copy is a real cut) and returns how many. Flag only.
function tagOffColumnLanes(strips, cfgOf) {
  const room = (s) => (s.band != null ? `${s.srcId}#${s.band}` : s.srcId);
  const laneOf = (s) => (s.band != null ? s.bandLane : s.laneIndex || 0);
  const groups = new Map();
  for (const s of strips) { delete s.offColumn; if (!groups.has(room(s))) groups.set(room(s), []); groups.get(room(s)).push(s); }
  let n = 0;
  for (const lanes of groups.values()) {
    if (lanes.length < 2) continue;
    const c = cfgOf(lanes[0]);
    const wr = (Number(c.patternRepeatWidthIn) || 0) / 12, k = (Number(c.rollWidthFt) || 0) / wr;
    if (!(wr > 0) || k < 1 - 1e-6 || Math.abs(k - Math.round(k)) > 1e-6) continue;
    const onCol = (v) => Math.abs(v / wr - Math.round(v / wr)) < 1e-6;
    const last = Math.max(...lanes.map(laneOf));
    for (const s of lanes) {
      if (s.centered === "accent" || s.cutY == null) continue;
      const li = laneOf(s);
      const lowOk = li === 0 || onCol(s.cutY), hiOk = li === last || onCol(s.cutY + (s.laneMax - s.laneMin));
      if (!(lowOk && hiOk)) { s.offColumn = true; n++; }
    }
  }
  return n;
}

// Plan-level flags (quantities untouched): fill lanes under FILL_LANE_UNDER_IN (one unit — a
// ×N copy's lanes are the same lanes) and off-column seamed lanes (every cut on the roll).
// [{ code, count, message }] — shown under the Roll box and in the Roll panel.
export function rollPlanFlags(strips) {
  const out = [];
  const inch = (v) => Math.round(v * 12 * 10) / 10;
  const fills = strips.filter((s) => s.fill && !s.copy);
  if (fills.length) {
    const list = fills.slice().sort((a, b) => (a.coverMax - a.coverMin) - (b.coverMax - b.coverMin))
      .map((s) => `${s.label || s.srcId} ${inch(s.coverMax - s.coverMin)}″`);
    out.push({ code: "fill_lanes", count: fills.length,
      message: `${fills.length} fill lane${fills.length === 1 ? "" : "s"} under ${FILL_LANE_UNDER_IN}″ seamed into a room: ${list.slice(0, 6).join(" · ")}${list.length > 6 ? ` · +${list.length - 6} more` : ""}` });
  }
  const off = strips.filter((s) => s.offColumn);
  if (off.length) {
    const by = new Map();
    for (const s of off) by.set(s.label || s.srcId, (by.get(s.label || s.srcId) || 0) + 1);
    const list = [...by].map(([l, c]) => (c > 1 ? `${l} ×${c}` : l));
    out.push({ code: "off_column_lanes", count: off.length,
      message: `${off.length} seamed cut${off.length === 1 ? "" : "s"} nested off a pattern column — the seam cannot side-match as placed: ${list.slice(0, 5).join(" · ")}${list.length > 5 ? ` · +${list.length - 5} more` : ""}` });
  }
  return out;
}

// ── interactive drag: axis-separated slide collision ─────────────────────────
export function rectsOverlap(ax, ay, aw, ah, bx, by, bw, bh) {
  const e = OVERLAP_EPS_FT;
  return (ax < bx + bw - e) && (ax + aw > bx + e) && (ay < by + bh - e) && (ay + ah > by + e);
}
export function moveStripWithCollision(strip, others, rollWidthFt, candX, candY) {
  const lengthFt = stripCutLenFt(strip);
  const laneWidthFt = strip.laneMax - strip.laneMin;
  const maxY = Math.max(0, rollWidthFt - laneWidthFt);
  const clampedX = Math.max(0, candX);
  // a centered field run only moves column to column — off a column its pattern is off-centre
  const col = strip.patternColumnFt || 0;
  const clampedY = col > 0 ? Math.min(Math.floor(maxY / col + 1e-9) * col, Math.max(0, Math.round(candY / col) * col))
    : Math.min(maxY, Math.max(0, candY));
  const overlapsAny = (x, y) => others.some((o) => rectsOverlap(x, y, lengthFt, laneWidthFt, o.cutX, o.cutY, stripCutLenFt(o), o.laneMax - o.laneMin));
  let finalX = strip.cutX, finalY = strip.cutY;
  if (!overlapsAny(clampedX, finalY)) finalX = clampedX;
  if (!overlapsAny(finalX, clampedY)) finalY = clampedY;
  strip.cutX = finalX; strip.cutY = finalY;
}

// Deterministic numbering by physical order on the roll (cutX then cutY).
export function rollCutNumbers(strips) {
  const m = new Map();
  strips.slice().sort((a, b) => {
    const ax = a.cutX || 0, bx = b.cutX || 0;
    if (Math.abs(ax - bx) > 1e-6) return ax - bx;
    return (a.cutY || 0) - (b.cutY || 0);
  }).forEach((s, i) => m.set(s.id, i + 1));
  return m;
}

// ── the roll PLAN: one computation for the readout, the reports and the estimate ──
/**
 * Every roll-goods order on the job, figured ONCE. The canvas Roll readout, the Roll
 * layout panel, the report rows and the commit's `roll_plans` (→ Measure.roll_order_*
 * → the estimate's finish line) all read this, so the number on the screen is the
 * number the bid prices. Before it, the readout figured a layout per condition per
 * sheet (×N after the fact) and the estimate priced the NET area — a patterned
 * broadloom's cut plan sat on the canvas while its finish line bid net ÷ 9.
 *
 * Grouping: a condition FAMILY (family_id — the twins "CPT-5 — IL 1BR", "CPT-5 — AL
 * 2BR" …) on one roll (same width, max length and sell unit) is ONE plan, because it
 * is one product on one order and it books onto one scope line. A family-less
 * condition is its own family. A twin's ×N is NOT a multiplier on its footage: its
 * rooms go on the roll N times (roll goods = nest all N units) — N units
 * share remnants that one unit's layout ×N never can. Each room is cut to its OWN
 * condition's spec (allowances, pattern, direction); the roll is the plan's.
 *
 * rooms: [{ id (shape id), condId, name, ring:[{x,y}] in FEET (the caller applies
 * the sheet's units_per_px), areaSf (the shape's computed area — the same number the
 * commit sums), rollLayout (shape.roll_layout — manual cut edits) }].
 *
 * Quantities and units only — the dollar-free roll_setup contract holds here too.
 */
export function figureRollPlans(conditions, rooms) {
  const byId = new Map((conditions || []).map((c) => [c.id, c]));
  const pos = new Map((conditions || []).map((c, i) => [c.id, i]));
  const groups = new Map();
  for (const r of rooms || []) {
    const c = byId.get(r.condId);
    if (!c || !isRollType(c.flooring_type) || !r.ring || r.ring.length < 3) continue;
    const rs = rollSetupOf(c);
    const key = `${c.family_id || `solo:${c.id}`}|${rs.roll_width_ft}|${rs.roll_length_ft || 0}|${rs.price_unit || "sf"}`;
    if (!groups.has(key)) groups.set(key, { key, familyId: c.family_id || null, rooms: [] });
    groups.get(key).rooms.push({ room: r, cond: c, rs });
  }
  const plans = [];
  for (const g of groups.values()) {
    const condIds = [...new Set(g.rooms.map((x) => x.cond.id))].sort((a, b) => pos.get(a) - pos.get(b));
    const anchor = byId.get(condIds[0]);
    const rs0 = rollSetupOf(anchor);
    const overrides = {};
    const items = g.rooms.map(({ room, cond, rs }) => {
      const rl = room.rollLayout;
      let edited = false;
      if (rl && rl.lanes) {
        for (const [li, v] of Object.entries(rl.lanes)) {
          overrides[`${room.id}:${li}`] = { runMin: v.runMin, runMax: v.runMax, seq: v.seq, laneCount: rl.laneCount, laneAxis: rl.laneAxis };
          if (Number.isFinite(v.runMin)) edited = true;
        }
      }
      return {
        id: room.id, name: room.name || "", ring: room.ring, holes: room.holes, hasDoorAtEdge: room.hasDoorAtEdge,
        copies: Math.max(1, Math.round(Number(cond.multiplier) || 1)), config: rollConfigFromSetup(rs),
        // a cut hand-edited on one axis pins its room to that axis under auto
        ...(edited && (rl.laneAxis === "x" || rl.laneAxis === "y") && rs.direction !== "ns" && rs.direction !== "ew" ? { pinDirection: rl.laneAxis === "x" ? "ns" : "ew" } : {}),
      };
    });
    const layout = computeRollLayout(items, rollConfigFromSetup(rs0), overrides);
    const w = rs0.roll_width_ft, unit = rs0.price_unit || "sf";
    const orderFt = rollLayoutOrderLengthFt(layout.strips);
    const orderLf = roundUpToInch(orderFt);
    const plainLf = layout.pattern ? roundUpToInch(layout.pattern.plainOrderFt) : orderLf;
    // net = what the rooms cover, ×N like the commit (the plan's own area check)
    const netSf = g.rooms.reduce((n, { room, cond }) => n + (Number(room.areaSf) || 0) * (Number(cond.multiplier) || 1), 0);
    // seam LF per condition for ONE unit (copy 0): the commit applies ×N to roll_seams
    const condOf = new Map(g.rooms.map(({ room, cond }) => [room.id, cond.id]));
    const unitStrips = layout.strips.filter((s) => !s.copy);
    const seamLfByCond = {};
    for (const cid of condIds) {
      const lf = seamLfForStrips(unitStrips.filter((s) => condOf.get(s.srcId) === cid));
      if (lf > 0) seamLfByCond[cid] = lf;
    }
    const lanesBySrc = new Map();
    for (const s of unitStrips) lanesBySrc.set(s.srcId, (lanesBySrc.get(s.srcId) || 0) + 1);
    const runs = Object.values(layout.directions);
    plans.push({
      key: g.key, familyId: g.familyId, condIds, conditionId: condIds[0],
      finishTag: baseTagOf(anchor.finish_tag || anchor.id), flooringType: anchor.flooring_type || "",
      rollSetup: rs0, rollWidthFt: w, rollWidthSource: rollWidthSource(anchor), rollLengthFt: rs0.roll_length_ft || 0, priceUnit: unit,
      layout, orderFt, orderLf, plainLf,
      orderQty: rollQtyForUnit(orderLf, w, unit),
      netSf, netQty: unit === "lf" ? netSf / (w || 12) : unit === "sf" ? netSf : netSf / 9,
      // units = the ×N counts of the traced conditions; roomCopies = rooms actually on the roll
      rooms: items.length, units: condIds.reduce((n, cid) => n + Math.max(1, Math.round(Number(byId.get(cid).multiplier) || 1)), 0),
      roomCopies: items.reduce((n, it) => n + it.copies, 0), cuts: layout.strips.length,
      seamedRooms: [...lanesBySrc.values()].filter((n) => n > 1).length,
      // bands: shapes laid as straight bands (ringBands) — each band runs its own way
      runs: { ns: runs.filter((d) => d === "ns").length, ew: runs.filter((d) => d === "ew").length,
        ...(runs.includes("bands") ? { bands: runs.filter((d) => d === "bands").length } : {}) },
      seamLfByCond, rolls: rollLayoutRollCount(layout.strips), oversize: layout.strips.some((s) => s.overRoll),
      warnings: layout.warnings || [],
      // P1 flags (quantities untouched): rooms laid one piece at the roll width, fill lanes,
      // seamed cuts off a pattern column
      onePieceRooms: unitStrips.filter((s) => s.onePiece).length,
      fillLanes: unitStrips.filter((s) => s.fill).length,
      offColumnLanes: layout.offColumnLanes || 0,
      flags: rollPlanFlags(layout.strips),
      // the inputs the plan was figured on, so the commit can tell a stale plan
      setups: Object.fromEntries(condIds.map((cid) => [cid, byId.get(cid).roll_setup || null])),
    });
  }
  return plans;
}

// The plan as the canvas SENDS it (top-level `roll_plans`, the roll_seams
// convention): the commit writes Measure.roll_order_* from it and the finish line
// prices the cut plan instead of the net. Snake-case, quantities only.
export function rollPlanPayload(plan) {
  const r = (v, d = 4) => Math.round(v * 10 ** d) / 10 ** d;
  return {
    key: plan.key, cond_ids: plan.condIds, roll_width_ft: plan.rollWidthFt, roll_width_source: plan.rollWidthSource, price_unit: plan.priceUnit,
    order_lf: r(plan.orderLf), order_sf: r(plan.orderLf * plan.rollWidthFt), order_qty: r(plan.orderQty, 2),
    plain_lf: r(plan.plainLf), net_sf: r(plan.netSf, 2), net_qty: r(plan.netQty, 2),
    rooms: plan.rooms, units: plan.units, room_copies: plan.roomCopies, cuts: plan.cuts, seamed_rooms: plan.seamedRooms, rolls: plan.rolls,
    runs: plan.runs, setups: plan.setups,
    ...(plan.oversize ? { oversize: true } : {}),
    ...(plan.offColumnLanes > 0 ? { off_column_lanes: plan.offColumnLanes } : {}),
  };
}

// ── report seam (port of OpenTakeoff #136's) ─────────────────────────────────
// One row per roll PLAN — the ORDER beside the measured quantities, for the
// Summary/CSV/JSON exports. Inputs are figureRollPlans' own output, so the exports
// can never disagree with the panel's "Figured:" readout or the estimate. A family
// plan already nests every ×N unit, so its order is NOT multiplied again; the row
// anchors on the family's first traced condition (condition_id) and names every
// member (condition_ids). Quantities and units only; no dollar may ever ride these
// rows (the roll_setup contract, pinned in scripts/test_rollgoods.mjs).
export function rollReportRows(plans) {
  const out = [];
  const r2 = (v) => Math.round(v * 100) / 100;
  for (const p of plans || []) {
    if (!(p.orderFt > 0)) continue;
    const rs = p.rollSetup || {};
    out.push({
      condition_id: p.conditionId, condition_ids: p.condIds, finish_tag: p.finishTag, flooring_type: p.flooringType,
      roll_width_ft: p.rollWidthFt, roll_width_source: p.rollWidthSource, roll_length_ft: p.rollLengthFt, direction: rs.direction || "auto",
      order_lf: r2(p.orderLf),
      rolls: p.rolls,
      order_qty: r2(p.orderQty),
      order_unit: p.priceUnit,
      net_qty: r2(p.netQty),
      units: p.units,
      oversize: !!p.oversize,
      // patterned goods only (additive — a plain spec's row is unchanged): the
      // repeat it was figured on and what the pattern match added to the order
      ...(p.layout && p.layout.pattern ? (() => {
        const xFt = Math.max(0, p.orderLf - p.plainLf);
        return {
          pattern_repeat_length_in: p.layout.pattern.repeatLengthIn,
          pattern_repeat_width_in: p.layout.pattern.repeatWidthIn,
          pattern_match: p.layout.pattern.match,
          ...(p.layout.pattern.dropFraction != null ? { pattern_drop_fraction: p.layout.pattern.dropFraction } : {}),
          pattern_match_scope: p.layout.pattern.scope,
          pattern_extra_lf: r2(xFt),
          pattern_extra_qty: r2(rollQtyForUnit(xFt, p.rollWidthFt, p.priceUnit)),
        };
      })() : {}),
      ...(p.warnings && p.warnings.length ? { warnings: p.warnings.map((w) => w.message) } : {}),
      // P1 flags — additive, only when present
      ...(p.fillLanes ? { fill_lanes: p.fillLanes } : {}),
      ...(p.offColumnLanes ? { off_column_lanes: p.offColumnLanes } : {}),
      ...(p.onePieceRooms ? { one_piece_rooms: p.onePieceRooms } : {}),
    });
  }
  return out;
}
