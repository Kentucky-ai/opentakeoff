// ROLL LANES IN 3D — the figured cut plan (lib/rollgoods.js figureRollPlans) laid on its slabs.
//
// Kevin Murphy's view (OpenTakeoff feat/3d-takeoff-view, rollTakeoff.js buildRollBands) striped
// every other lane of a roll-goods room and drew its seams, clipped to the room, off the plan the
// engine already figured — no second engine call. That rule is kept: this module DRAWS the plan,
// it never figures one. This app's plan carries more than OpenTakeoff's, so more is drawn:
//   * every lane, two alternating tones per room (or per BAND of a banded border, ringBands), clipped
//     to the room AND its holes (the claimed same-condition deducts, #354 — Kevin's "bands stripe
//     across holes" caveat no longer applies);
//   * seams where adjacent lanes of one room/band meet, and the butt joints between bands — the same
//     pairs seamLfForStrips prices, so the drawn seam LF is checked against the priced seam LF;
//   * PATTERN phase: a tick across each drop at every length repeat, phased by the drop's own offset
//     (half-drop ½ R, a drop / stagger fraction f — patternLaneOffset, applyPatternRepeat's
//     patternOffset / patternOffsetFrac), so a seam either lines up or visibly does not;
//   * one-piece rooms (laid in one width to the roll, the P1 rule), fill lanes and off-column seams
//     flagged in their own tone;
//   * sheet MEMBRANE drops on floors (lib/membranes.js), with their end splices.
// Pure; world feet out ([x, up, +y], lib/scene3d.js's frame).
import { rollColorForType, rollCutNumbers, stripCutLenFt, patternMatchLabel } from "./rollgoods.js";
import { ftIn } from "../../../lib/scene3d.js";
import { tx } from "../../../i18n/index.js";

export const ROLL_EPS_FT = 1 / 96;          // lanes sit this far above their slab
export const SEAM_HALF_FT = 1 / 24;         // a seam drawn 1" wide
export const MEMBRANE_FLOOR_COLOR = "#f28c28";
export const FLAG_COLORS = { fill: "#c0392b", offColumn: "#d4a017", onePiece: "#3f8f5a" };
const r2 = (v) => Math.round(v * 100) / 100;

// ── clipping in the sheet frame ([x, y] arrays; axis 0 = x, 1 = y) ─────────────────────────────
function clipHalf(poly, ax, bound, keepGE) {
  const n = poly.length, out = [];
  if (!n) return out;
  const keep = (p) => (keepGE ? p[ax] >= bound - 1e-9 : p[ax] <= bound + 1e-9);
  const cut = (a, b) => {
    const t = Math.abs(b[ax] - a[ax]) < 1e-12 ? 0 : Math.max(0, Math.min(1, (bound - a[ax]) / (b[ax] - a[ax])));
    const p = [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t]; p[ax] = bound; return p;
  };
  for (let i = 0; i < n; i++) {
    const cur = poly[i], prev = poly[(i - 1 + n) % n];
    if (keep(cur)) { if (!keep(prev)) out.push(cut(prev, cur)); out.push(cur); }
    else if (keep(prev)) out.push(cut(prev, cur));
  }
  return out;
}
export function clipBox(poly, ax, lo, hi) { return clipHalf(clipHalf(poly, ax, lo, true), ax, hi, false); }
const area = (r) => { let a = 0; for (let i = 0; i < r.length; i++) { const p = r[i], q = r[(i + 1) % r.length]; a += p[0] * q[1] - q[0] * p[1]; } return Math.abs(a) / 2; };

// The intervals of the line {axis = value} inside ring and outside every hole, along the other axis,
// clamped to [lo, hi].
export function lineInside(ring, holes, fixAx, value, lo, hi) {
  const other = 1 - fixAx;
  const crossings = (r) => {
    const xs = [];
    for (let i = 0; i < r.length; i++) {
      const a = r[i], b = r[(i + 1) % r.length];
      if ((a[fixAx] > value) !== (b[fixAx] > value)) xs.push(a[other] + ((value - a[fixAx]) / (b[fixAx] - a[fixAx])) * (b[other] - a[other]));
    }
    return xs.sort((p, q) => p - q);
  };
  const pairs = (xs) => { const out = []; for (let i = 0; i + 1 < xs.length; i += 2) out.push([xs[i], xs[i + 1]]); return out; };
  let spans = pairs(crossings(ring)).map(([a, b]) => [Math.max(a, lo), Math.min(b, hi)]).filter(([a, b]) => b - a > 1e-6);
  for (const h of holes || []) {
    for (const [ha, hb] of pairs(crossings(h))) {
      spans = spans.flatMap(([a, b]) => (hb <= a || ha >= b ? [[a, b]] : [[a, ha], [hb, b]].filter(([p, q]) => q - p > 1e-6)));
    }
  }
  return spans;
}

// a flat strip {axis = value ± half} over [a, b] of the other axis → an [x, y] rectangle
function stripRect(fixAx, value, a, b, half) {
  return fixAx === 0 ? [[value - half, a], [value + half, a], [value + half, b], [value - half, b]] : [[a, value - half], [b, value - half], [b, value + half], [a, value + half]];
}
const toW = (p, y) => [p[0], y, p[1]];

/**
 * Lanes, seams and repeat ticks for one sheet.
 *   plans        rollPlan.plans (figureRollPlans) — or membrane plans with membrane: true
 *   sheetId, sheetOf  the plan memo's { srcId → sheet } map
 *   slabBySrc    Map shapeId → the built slab ({ verts_ft, holes_ft, z1, condId }) — a strip with no
 *                slab on this sheet draws nothing (a room on another sheet)
 *   condById     Map condition id → condition (the room's own roll_setup gives its repeat)
 *   membrane     true for membrane plans: one colour, splices, no pattern
 * Returns { flats, lines, info: Map, seamLfBySrc: Map, stats }.
 */
export function buildLaneLayer({ plans, sheetId, sheetOf, slabBySrc, condById, membrane = false }) {
  const flats = [], lines = [], info = new Map(), seamLfBySrc = new Map();
  const stats = { lanes: 0, seams: 0, ticks: 0, splices: 0, onePiece: 0, flagged: 0 };
  for (const plan of plans || []) {
    const strips = (plan.layout?.strips || []).filter((st) => !st.copy);
    const nums = membrane ? new Map() : rollCutNumbers(plan.layout?.strips || []);
    const tone0 = membrane ? (/DITRA/i.test(plan.rowItem || "") ? "#e3a21a" : MEMBRANE_FLOOR_COLOR) : rollColorForType(plan.flooringType);
    const tone1 = shadeHex(tone0, -0.2);
    const room = (st) => (st.band != null ? `${st.srcId}#${st.band}` : String(st.srcId));
    const laneOf = (st) => (st.band != null ? st.bandLane : st.laneIndex || 0);
    const bySrc = new Map();
    for (const st of strips) {
      const src = String(st.srcId).split("~")[0];
      if (sheetOf?.[src] !== sheetId) continue;
      const slab = slabBySrc.get(src);
      if (!slab) continue;
      (bySrc.get(room(st)) || bySrc.set(room(st), []).get(room(st))).push(st);
      const ring = slab.verts_ft, holes = slab.holes_ft || [];
      const lax = st.laneAxis === "x" ? 0 : 1, rax = 1 - lax;
      const runLo = st.runMin + (st.minOverageFt || 0), runHi = st.runMax - (st.maxOverageFt || 0);
      if (!(runHi > runLo) || !(st.coverMax > st.coverMin)) continue;
      const poly = clipBox(clipBox(ring, lax, st.coverMin, st.coverMax), rax, runLo, runHi);
      if (poly.length < 3 || area(poly) < 1e-4) continue;
      const hs = holes.map((h) => clipBox(clipBox(h, lax, st.coverMin, st.coverMax), rax, runLo, runHi)).filter((h) => h.length >= 3 && area(h) > 1e-4);
      const y = slab.z1 + ROLL_EPS_FT * (membrane ? 2 : 1);
      const flag = st.fill ? "fill" : st.offColumn ? "offColumn" : st.onePiece ? "onePiece" : null;
      const color = flag && !membrane ? mix(laneOf(st) % 2 ? tone1 : tone0, FLAG_COLORS[flag], flag === "onePiece" ? 0.35 : 0.55) : laneOf(st) % 2 ? tone1 : tone0;
      const pickId = `${membrane ? "mem" : "lane"}:${plan.key}:${st.id}`;
      flats.push({ pickId, shapeId: src, condId: slab.condId, layer: membrane ? "membrane" : "roll", color, opacity: membrane ? 0.5 : 0.62, ring: poly, holes: hs, y });
      stats.lanes++;
      if (st.onePiece) stats.onePiece++;
      if (st.fill || st.offColumn) stats.flagged++;
      const cond = condById.get(slab.condId) || {};
      const rs = cond.roll_setup || plan.rollSetup || {};
      const R = (Number(rs.pattern_repeat_length_in) || 0) / 12;
      // pattern ticks: the drop's head is runMin (its cut starts on a repeat boundary of the roll);
      // an offset drop starts `off` of a repeat further down the pattern, so its repeat lines cross
      // the floor at runMin + (k − off)·R
      const off = st.patternOffsetFrac > 0 ? st.patternOffsetFrac : st.patternOffset ? 0.5 : 0;
      if (!membrane && R > 0 && st.patternRepeats > 0) {
        for (let k = 1; ; k++) {
          const p = st.runMin + (k - off) * R;
          if (p >= runHi - 1e-6) break;
          if (p <= runLo + 1e-6) continue;
          for (const [a, b] of lineInside(poly, hs, rax, p, st.coverMin, st.coverMax)) {
            lines.push({ shapeId: src, condId: slab.condId, layer: "roll", kind: "tick", color: off > 0 ? "#6b2d5c" : "#3b3b3b", a: toW(rax === 0 ? [p, a] : [a, p], y + 1e-3), b: toW(rax === 0 ? [p, b] : [b, p], y + 1e-3) });
            stats.ticks++;
          }
        }
      }
      for (const sp of st.splices || []) {
        const p = st.runMin + sp.atFt;
        if (p <= runLo || p >= runHi) continue;
        for (const [a, b] of lineInside(poly, hs, rax, p, st.coverMin, st.coverMax)) {
          lines.push({ shapeId: src, condId: slab.condId, layer: membrane ? "membrane" : "roll", kind: "splice", color: "#7a2e00", a: toW(rax === 0 ? [p, a] : [a, p], y + 1e-3), b: toW(rax === 0 ? [p, b] : [b, p], y + 1e-3) });
          stats.splices++;
        }
      }
      const cut = stripCutLenFt(st);
      const rows = [
        ["Lane", `${laneOf(st) + 1} of ${st.band != null ? st.bandLanes : st.laneCount}${st.band != null ? ` · band ${st.band + 1}` : ""} · runs ${st.laneAxis === "x" ? "N/S" : "E/W"}`],
        ["Covers", `${ftIn(st.coverMax - st.coverMin)} × ${ftIn(runHi - runLo)} (in the room)`],
        ["Cut piece", `${ftIn(Math.max(0, st.laneMax - st.laneMin))} × ${ftIn(cut)}${st.patternExtraFt ? ` (+${ftIn(st.patternExtraFt)} for the repeat)` : ""}`],
      ];
      if (!membrane && R > 0) rows.push(["Pattern", st.patternRepeats > 0
        ? `${r2(R * 12)}″ repeat · ${st.patternRepeats} repeats · ${off > 0 ? `drop starts +${r2(off)} R (${patternMatchLabel(rs.pattern_match, rs.pattern_drop_fraction)})` : "straight"}`
        : `${r2(R * 12)}″ repeat — not matched here (${rs.pattern_match_scope === "seamed" ? "the room does not seam" : "unmatched"})`]);
      if (st.centered) rows.push(["Centered", st.centered === "field" ? `field run on a ${ftIn(st.patternColumnFt || 0)} repeat column` : "accent band"]);
      if (st.onePiece) rows.push(["One piece", `laid in one width to the roll (side trim ${st.sideTrimIn}″ a side)`]);
      if (st.fill) rows.push(["Flag", `fill lane under 12″ — a seam the estimator should see`]);
      if (st.offColumn) rows.push(["Flag", "seam off a pattern column — cannot side-match"]);
      if ((st.splices || []).length) rows.push(["Splices", st.splices.map((s) => `at ${ftIn(s.atFt)}`).join(", ")]);
      info.set(pickId, { title: membrane ? tx("{{v1}} — drop {{v2}}/{{laneCount}}", { v1: plan.rowItem || "Membrane", v2: st.laneIndex + 1, laneCount: st.laneCount }) : tx("{{finishTag}} — cut #{{v1}}{{v2}}", { finishTag: plan.finishTag, v1: nums.get(st.id) ?? "?", v2: st.label ? ` · ${st.label}` : "" }),
        rows, source: `${membrane ? "membrane" : "roll"} plan ${plan.key} · strip ${st.id}`, shapeId: src });
    }
    // seams: adjacent lanes of one room / band (seamLfForStrips's pairs), then band butt joints
    for (const [, lanes] of bySrc) {
      lanes.sort((a, b) => laneOf(a) - laneOf(b));
      for (let i = 0; i + 1 < lanes.length; i++) {
        const a = lanes[i], b = lanes[i + 1];
        if (laneOf(b) !== laneOf(a) + 1) continue;
        const src = String(a.srcId).split("~")[0], slab = slabBySrc.get(src);
        const lax = a.laneAxis === "x" ? 0 : 1;
        const lo = Math.max(a.runMin + (a.minOverageFt || 0), b.runMin + (b.minOverageFt || 0));
        const hi = Math.min(a.runMax - (a.maxOverageFt || 0), b.runMax - (b.maxOverageFt || 0));
        if (!(hi > lo)) continue;
        pushSeam(lines, flats, seamLfBySrc, slab, src, lax, a.coverMax, lo, hi, membrane, stats);
      }
    }
    const banded = new Map();
    for (const st of strips) if (st.band != null && slabBySrc.has(String(st.srcId)) && sheetOf?.[String(st.srcId)] === sheetId) (banded.get(st.srcId) || banded.set(st.srcId, []).get(st.srcId)).push(st);
    const rectOf = (s) => { const r0 = s.runMin + (s.minOverageFt || 0), r1 = s.runMax - (s.maxOverageFt || 0); return s.laneAxis === "x" ? [s.coverMin, r0, s.coverMax, r1] : [r0, s.coverMin, r1, s.coverMax]; };
    for (const [src, pieces] of banded) {
      const slab = slabBySrc.get(String(src));
      for (let i = 0; i < pieces.length; i++) for (let j = i + 1; j < pieces.length; j++) {
        if (pieces[i].band === pieces[j].band) continue;
        const [ax0, ay0, ax1, ay1] = rectOf(pieces[i]), [bx0, by0, bx1, by1] = rectOf(pieces[j]);
        if (Math.abs(ax1 - bx0) < 1e-6 || Math.abs(bx1 - ax0) < 1e-6) {
          const x = Math.abs(ax1 - bx0) < 1e-6 ? ax1 : ax0, lo = Math.max(ay0, by0), hi = Math.min(ay1, by1);
          if (hi > lo) pushSeam(lines, flats, seamLfBySrc, slab, String(src), 0, x, lo, hi, membrane, stats);
        } else if (Math.abs(ay1 - by0) < 1e-6 || Math.abs(by1 - ay0) < 1e-6) {
          const y = Math.abs(ay1 - by0) < 1e-6 ? ay1 : ay0, lo = Math.max(ax0, bx0), hi = Math.min(ax1, bx1);
          if (hi > lo) pushSeam(lines, flats, seamLfBySrc, slab, String(src), 1, y, lo, hi, membrane, stats);
        }
      }
    }
  }
  return { flats, lines, info, seamLfBySrc, stats };
}

// one seam: the part of the line inside the room drawn as a 1"-wide dark strip; its length counted
function pushSeam(lines, flats, seamLfBySrc, slab, src, fixAx, value, lo, hi, membrane, stats) {
  if (!slab) return;
  const y = slab.z1 + ROLL_EPS_FT * (membrane ? 2 : 1) + 2e-3;
  for (const [a, b] of lineInside(slab.verts_ft, slab.holes_ft || [], fixAx, value, lo, hi)) {
    flats.push({ pickId: null, shapeId: src, condId: slab.condId, layer: membrane ? "membrane" : "roll", kind: "seam", color: membrane ? "#9a4a10" : "#262626", opacity: 0.9,
      ring: stripRect(fixAx, value, a, b, SEAM_HALF_FT), holes: [], y });
    seamLfBySrc.set(src, (seamLfBySrc.get(src) || 0) + (b - a));
    stats.seams++;
  }
}

function hexRgb(hex) { const n = parseInt(String(hex || "#888888").slice(1), 16); return [(n >> 16) & 255, (n >> 8) & 255, n & 255]; }
function rgbHex([r, g, b]) { return `#${((Math.round(r) << 16) | (Math.round(g) << 8) | Math.round(b)).toString(16).padStart(6, "0")}`; }
export function shadeHex(hex, k) { return rgbHex(hexRgb(hex).map((v) => (k >= 0 ? v + (255 - v) * k : v * (1 + k)))); }
export function mix(a, b, t) { const A = hexRgb(a), B = hexRgb(b); return rgbHex(A.map((v, i) => v + (B[i] - v) * t)); }
