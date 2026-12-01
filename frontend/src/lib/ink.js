// Ink classification for the NET room engine (lib/netroom.js) — the slice of
// OpenTakeoff's oneclick.ts that netroom reads, ported verbatim and kept OUT of
// lib/oneclick.js on purpose: the raster flood (the scan path) and its
// `scripts/eval_rooms.mjs` goldens stay byte-identical. Everything here reads
// what the ink IS (path structure, pen, periodicity, figure size, contained
// text) rather than inferring it back from a 1-bit mask. Same contract on
// every classifier: one byte per segment, 1 = soft, pure, total, never throws.
//
// Segment meta byte: low nibble flags (SEG_CURVE / SEG_CLIP / SEG_FILLONLY from
// oneclick.js, plus SEG_POLYARC below), high nibble the device pen width.
import { SEG_CURVE, SEG_CLIP, SEG_FILLONLY } from "./oneclick.js";
export { SEG_CURVE, SEG_CLIP, SEG_FILLONLY };

export const SEG_POLYARC = 8;       // provenance: SEG_CURVE came from markPolylineArcs, not a bezier op

// The flood's calibration: 18 mask px per foot; the thinnest drawable wall is
// 4 cells. Mirrors oneclick.ts (CAL_MPPF / MIN_THICK) — a figure whose whole
// bbox fits inside this cannot BE a wall (classifyFleckSegs).
export const MIN_THICK_FT = 4 / 18;

// ── polyline arc detection ──────────────────────────────────────────────────
// Door swings on many real plans are POLYLINES, not beziers — CAD exports
// tessellate the arc into lineTo chords — so they carry no SEG_CURVE bit. An
// arc is GEOMETRY, not rhythm: consecutive chained chords, turning consistently
// in one direction by similar amounts, whose vertices all sit on one circle.
// The SHAPE thresholds are dimensionless; two are absolute image px (raster-
// honesty floors, not physical thresholds — nothing PHYSICAL may be tested
// here, there is no sheet scale at extraction time).
export const ARC_MIN_CHORDS = 4;       // fewer chords is a corner chamfer, not an arc
export const ARC_MIN_TOTAL_TURN = 30;  // deg — shallower chains are gentle wall sweeps; door swings are ~90°
export const ARC_CHORD_TURN_MIN = 2;   // deg — near-collinear chains are straight runs with drafting jitter
export const ARC_CHORD_TURN_MAX = 45;  // deg — sharper turns are zigzags/symbols, not tessellation
export const ARC_FIT_TOL_FRAC = 0.03;  // circle-fit residual cap as a fraction of the radius (ellipse fixtures fail this)
// non-door curve discrimination: a chain that closes on itself is a column /
// bubble / north arrow; a cusp chain of equal small radii is a revision cloud.
// A mirrored DOUBLE DOOR is two arcs with ONE reversal, so it must stay under
// ARC_CUSP_MIN.
export const ARC_CLOSED_TURN = 300;
export const ARC_CUSP_MIN = 3;
export const ARC_CUSP_R_RATIO = 1.5;
export const ARC_CUSP_SPAN_MULT = 8;

export function markPolylineArcs(segs, meta) {
  const n = segs.length >> 2;
  if (!meta || n < ARC_MIN_CHORDS) return 0;
  let marked = 0;
  const len = (i) => Math.hypot(segs[i * 4 + 2] - segs[i * 4], segs[i * 4 + 3] - segs[i * 4 + 1]);
  // chains hold CHORD indices — segments long enough to carry a direction.
  // Sub-half-px slivers (dash-pattern pen-down artifacts) neither join nor
  // break a chain: they're bridged, and marked with the window they sit in.
  let chain = [];
  const flush = () => {
    if (chain.length >= ARC_MIN_CHORDS) marked += scanChainForArcs(segs, meta, chain);
    chain = [];
  };
  for (let i = 0; i < n; i++) {
    if (meta[i] & (SEG_CURVE | SEG_CLIP)) { flush(); continue; }
    if (len(i) < 0.5) continue;                        // sliver — bridge it
    if (chain.length) {
      const p = chain[chain.length - 1];
      // same path & pen (identical meta), endpoints joined or dash-gapped
      // less than the longer of the two chords
      const gap = Math.hypot(segs[i * 4] - segs[p * 4 + 2], segs[i * 4 + 1] - segs[p * 4 + 3]);
      if (meta[i] !== meta[p] || gap > Math.max(len(i), len(p))) flush();
    }
    chain.push(i);
  }
  flush();
  return marked;
}

function scanChainForArcs(segs, meta, chain) {
  let marked = 0;
  for (const w of scanChainWindows(segs, chain)) {
    // mark the seg-index RANGE so bridged slivers ride along — but only segs
    // sharing the chain's meta (a foreign path's sliver interleaved in the
    // stream must not be stamped)
    const cm = meta[chain[w.c0]];
    for (let j = chain[w.c0]; j <= chain[w.c1]; j++) if (meta[j] === cm) meta[j] |= SEG_CURVE | SEG_POLYARC;
    marked += w.c1 - w.c0 + 1;
  }
  return marked;
}

// The window scanner both marking and non-door discrimination run on.
function scanChainWindows(segs, chain) {
  const m = chain.length;
  const dirs = [], lens = [];
  for (const i of chain) {
    const dx = segs[i * 4 + 2] - segs[i * 4], dy = segs[i * 4 + 3] - segs[i * 4 + 1];
    dirs.push(Math.atan2(dy, dx) * 180 / Math.PI);
    lens.push(Math.hypot(dx, dy));
  }
  // turn[k] = signed direction change entering chord k (k ≥ 1), in (−180, 180]
  const turn = [0];
  for (let k = 1; k < m; k++) {
    let t = dirs[k] - dirs[k - 1];
    if (t > 180) t -= 360; if (t <= -180) t += 360;
    turn.push(t);
  }
  const ratioOk = (k) => {
    const r = Math.max(lens[k], lens[k - 1]) / Math.max(1e-9, Math.min(lens[k], lens[k - 1]));
    return r <= 3;                     // uniform tessellation (dash phase shortens end dashes)
  };
  const signedTurn = (k) => Math.abs(turn[k]) >= ARC_CHORD_TURN_MIN && Math.abs(turn[k]) <= ARC_CHORD_TURN_MAX && ratioOk(k);
  // a dash pattern can split ONE tessellation chord into two near-collinear
  // pieces, so an ISOLATED sub-threshold turn continues a window; two in a
  // row is a straight run and breaks it
  const neutral = (k) => Math.abs(turn[k]) < ARC_CHORD_TURN_MIN && ratioOk(k);
  const out = [];
  let s = 1;
  while (s < m) {
    if (!signedTurn(s)) { s++; continue; }
    const sgn = Math.sign(turn[s]);
    let e = s, bridged = false;
    for (let k = s + 1; k < m; k++) {
      if (signedTurn(k) && Math.sign(turn[k]) === sgn) { e = k; bridged = false; continue; }
      if (neutral(k) && !bridged) { bridged = true; continue; }
      break;
    }
    // window of turns [s..e] covers chords s-1 .. e. A joined stub meeting the
    // arc at a plausible turn rides in as the window's first or last chord and
    // its off-circle vertex fails the fit — so on failure, retry with the end
    // chords trimmed instead of discarding the whole arc.
    if (e - s + 2 >= ARC_MIN_CHORDS) {
      let total = 0; for (let j = s; j <= e; j++) total += Math.abs(turn[j]);
      if (total >= ARC_MIN_TOTAL_TURN) {
        for (const [c0, c1] of [[s - 1, e], [s, e], [s - 1, e - 1], [s, e - 1]]) {
          if (c1 - c0 + 1 < ARC_MIN_CHORDS) continue;
          let t = 0, signed = 0;
          for (let j = c0 + 1; j <= c1; j++) { t += Math.abs(turn[j]); signed += turn[j]; }
          const fit = t < ARC_MIN_TOTAL_TURN ? null : circleFitOk(segs, chain, c0, c1);
          if (!fit) continue;
          out.push({ c0, c1, turn: signed, r: fit.r });
          break;
        }
      }
    }
    s = e + 1;
  }
  return out;
}

// Per-chord verdict: this curve chord is NOT door-swing linework. Runs over
// every SEG_CURVE chord — bezier tessellation included, since CAD emits
// circles as beziers.
export function flagNonDoorArcs(segs, meta) {
  const n = segs.length >> 2;
  const veto = new Uint8Array(n);
  if (!meta || n < ARC_MIN_CHORDS) return veto;
  const len = (i) => Math.hypot(segs[i * 4 + 2] - segs[i * 4], segs[i * 4 + 3] - segs[i * 4 + 1]);
  let chain = [];
  const flush = () => {
    if (chain.length >= ARC_MIN_CHORDS) judgeChain(segs, chain, veto);
    chain = [];
  };
  for (let i = 0; i < n; i++) {
    // Slivers are bridged BEFORE the membership test, unlike markPolylineArcs:
    // pdf.js emits a ZERO-LENGTH lineTo between the two half-circle beziers of
    // a CAD circle, and letting that break the chain split every bezier circle
    // into two 180° halves — neither of which closes.
    if (len(i) < 0.5) continue;
    if (!(meta[i] & SEG_CURVE) || (meta[i] & SEG_CLIP)) { flush(); continue; }
    if (chain.length) {
      const p = chain[chain.length - 1];
      const gap = Math.hypot(segs[i * 4] - segs[p * 4 + 2], segs[i * 4 + 1] - segs[p * 4 + 3]);
      if (meta[i] !== meta[p] || gap > Math.max(len(i), len(p))) flush();
    }
    chain.push(i);
  }
  flush();
  return veto;
}

function judgeChain(segs, chain, veto) {
  const wins = scanChainWindows(segs, chain);
  if (!wins.length) return;
  const stamp = (w) => { for (let j = chain[w.c0]; j <= chain[w.c1]; j++) veto[j] = 1; };
  // 1. closed circles
  let closed = false;
  for (const w of wins) if (Math.abs(w.turn) >= ARC_CLOSED_TURN) { stamp(w); closed = true; }
  if (closed) return;
  // 2. cusp chains (revision clouds). Windows separated by at most one chord
  // are joined at a cusp — the sharp reversal that broke the turn window.
  if (wins.length <= ARC_CUSP_MIN) return;
  let run = 1, best = 1;
  for (let k = 1; k < wins.length; k++) {
    if (wins[k].c0 - wins[k - 1].c1 <= 2 && Math.sign(wins[k].turn) === Math.sign(wins[k - 1].turn)) run++;
    else run = 1;
    if (run > best) best = run;
  }
  if (best <= ARC_CUSP_MIN) return;                    // ≤ 3 arcs in a row ⇒ ≤ 2 reversals
  let rmin = Infinity, rmax = 0, span = 0;
  for (const w of wins) { if (w.r < rmin) rmin = w.r; if (w.r > rmax) rmax = w.r; }
  for (const i of chain) span += Math.hypot(segs[i * 4 + 2] - segs[i * 4], segs[i * 4 + 3] - segs[i * 4 + 1]);
  if (!(rmin > 0) || rmax > rmin * ARC_CUSP_R_RATIO) return;       // radii must match
  if (rmax * ARC_CUSP_SPAN_MULT > span) return;                    // ...and be small next to the run
  for (const w of wins) stamp(w);
}

// Kasa least-squares circle through the chords' vertices, centroid-centered
// for conditioning; accept when every vertex sits on the circle to within
// ARC_FIT_TOL_FRAC of the radius (a hair of absolute slack for PDF rounding).
function circleFitOk(segs, chain, c0, c1) {
  const xs = [], ys = [];
  xs.push(segs[chain[c0] * 4]); ys.push(segs[chain[c0] * 4 + 1]);
  for (let k = c0; k <= c1; k++) { const i = chain[k]; xs.push(segs[i * 4 + 2]); ys.push(segs[i * 4 + 3]); }
  const m = xs.length;
  let mx = 0, my = 0;
  for (let i = 0; i < m; i++) { mx += xs[i]; my += ys[i]; }
  mx /= m; my /= m;
  let sxx = 0, sxy = 0, syy = 0, sxz = 0, syz = 0;
  for (let i = 0; i < m; i++) {
    const x = xs[i] - mx, y = ys[i] - my, z = x * x + y * y;
    sxx += x * x; sxy += x * y; syy += y * y; sxz += x * z; syz += y * z;
  }
  const det = sxx * syy - sxy * sxy;
  if (Math.abs(det) < 1e-9) return null;               // collinear — no circle
  const cx = (sxz * syy - syz * sxy) / (2 * det);
  const cy = (syz * sxx - sxz * sxy) / (2 * det);
  let r = 0;
  for (let i = 0; i < m; i++) r += Math.hypot(xs[i] - mx - cx, ys[i] - my - cy);
  r /= m;
  if (!(r > 0)) return null;
  const tol = Math.max(0.75, r * ARC_FIT_TOL_FRAC);
  for (let i = 0; i < m; i++) {
    if (Math.abs(Math.hypot(xs[i] - mx - cx, ys[i] - my - cy) - r) > tol) return null;
  }
  return { cx: cx + mx, cy: cy + my, r };
}

// ── hatch classification: PERIODICITY evidence, decided per stroke ──────────
// A stroke is hatch iff it sits INSIDE a local periodic lattice of its own
// family: same-angle, SAME-PEN neighbors at ±p on both sides — and the lattice
// extending to ±2p on at least one side — every gap equal to within half a mask
// cell, for some pitch p at fill scale (≤ pitchCapPx, feet-true when the scale
// is known). The outermost rows of a fill have no ±p neighbor outside it, so
// they fail the lattice and stay hard for free (tile/hatch edges coincide with
// walls). Curve chords are exempt, clip-only paths are soft outright, filled
// outlines bound SOLID ink and are exempt.
export const HATCH_ANGLE_TOL = 2;      // deg — CAD hatch angle jitter is ≪ 1°
export const HATCH_MAX_PITCH = 24;     // mask px — scale-unknown fallback for the pitch cap
export const HATCH_MAX_PITCH_FT = HATCH_MAX_PITCH / 18;  // = 4/3 ft at the 18 px/ft calibration

export function classifyHatchSegs(segs, meta, ws, pitchCapPx = HATCH_MAX_PITCH) {
  const n = segs.length >> 2;
  const soft = new Uint8Array(n);
  if (!meta || !n) return soft;
  const HALF_CELL = 0.5;                         // mask px — raster resolution floor
  const cand = [];
  for (let i = 0; i < n; i++) {
    const mt = meta[i];
    if (mt & SEG_CURVE) continue;
    if (mt & SEG_CLIP) { soft[i] = 1; continue; }
    if (mt & SEG_FILLONLY) continue;
    const x1 = segs[i * 4] * ws, y1 = segs[i * 4 + 1] * ws, x2 = segs[i * 4 + 2] * ws, y2 = segs[i * 4 + 3] * ws;
    const dx = x2 - x1, dy = y2 - y1;
    const len = Math.hypot(dx, dy);
    if (len < 0.75) continue;                    // sub-cell specks can't form rows
    let ang = Math.atan2(dy, dx) * 180 / Math.PI; // fold to [0,180): direction-free
    if (ang < 0) ang += 180; if (ang >= 180) ang -= 180;
    cand.push({ i, ang, x1, y1, x2, y2, w: meta[i] >> 4 });
  }
  if (cand.length < 5) return soft;              // a lattice is 5 rows minimum
  cand.sort((a, b) => a.ang - b.ang);
  // sweep into angle clusters; a near-0° cluster merges with a near-180° one
  const clusters = [];
  let cl = [cand[0]];
  for (let k = 1; k < cand.length; k++) {
    if (cand[k].ang - cand[k - 1].ang <= HATCH_ANGLE_TOL) cl.push(cand[k]);
    else { clusters.push(cl); cl = [cand[k]]; }
  }
  clusters.push(cl);
  if (clusters.length > 1) {
    const first = clusters[0], last = clusters[clusters.length - 1];
    if (first[0].ang < HATCH_ANGLE_TOL && last[last.length - 1].ang > 180 - HATCH_ANGLE_TOL) {
      for (const s of last) s.ang -= 180;        // fold across the seam for the mean
      clusters[0] = last.concat(first);
      clusters.pop();
    }
  }
  for (const members of clusters) {
    if (members.length < 5) continue;
    let sum = 0; for (const s of members) sum += s.ang;
    const th = (sum / members.length) * Math.PI / 180;
    const dxu = Math.cos(th), dyu = Math.sin(th);      // along the family
    const nxu = -dyu, nyu = dxu;                        // across it
    const pieces = members.map((s) => ({
      i: s.i,
      d: ((s.x1 + s.x2) / 2) * nxu + ((s.y1 + s.y2) / 2) * nyu,
      t0: Math.min(s.x1 * dxu + s.y1 * dyu, s.x2 * dxu + s.y2 * dyu),
      t1: Math.max(s.x1 * dxu + s.y1 * dyu, s.x2 * dxu + s.y2 * dyu),
      w: s.w,
    })).sort((a, b) => a.d - b.d);
    // group into ROWS at raster resolution (anchor-based)
    const rowOf = new Int32Array(pieces.length);
    const rowD = [];
    const rowPieces = [];
    for (let k = 0; k < pieces.length; k++) {
      if (rowD.length && pieces[k].d - rowD[rowD.length - 1] <= HALF_CELL) {
        rowOf[k] = rowD.length - 1; rowPieces[rowPieces.length - 1].push(pieces[k]);
      } else {
        rowOf[k] = rowD.length; rowD.push(pieces[k].d); rowPieces.push([pieces[k]]);
      }
    }
    // per-row t0-sorted pieces + a prefix-max of t1: queries bisect to the
    // last piece starting before the window and walk left only while an
    // overlap is still possible — keeps dense same-angle linework linear
    for (const rp of rowPieces) rp.sort((a, b) => a.t0 - b.t0);
    const rowMaxT1 = rowPieces.map((rp) => {
      const mm = new Array(rp.length);
      let mx = -Infinity;
      for (let i = 0; i < rp.length; i++) { mx = Math.max(mx, rp[i].t1); mm[i] = mx; }
      return mm;
    });
    // does row j hold a piece of pen width w overlapping [t0, t1]?
    const rowHas = (j, w, t0, t1) => {
      const P = rowPieces[j], M = rowMaxT1[j];
      let lo = 0, hi = P.length - 1, last = -1;
      while (lo <= hi) { const mid = (lo + hi) >> 1; if (P[mid].t0 <= t1 - HALF_CELL) { last = mid; lo = mid + 1; } else hi = mid - 1; }
      for (let i = last; i >= 0; i--) {
        if (M[i] < t0 + HALF_CELL) break;              // nothing further left can overlap
        const p = P[i];
        if (p.w === w && Math.min(p.t1, t1) - Math.max(p.t0, t0) >= HALF_CELL) return true;
      }
      return false;
    };
    // nearest row from j (exclusive) in direction dir with a matching piece,
    // within the pitch cap; −1 when none
    const nearestRow = (j, dir, w, t0, t1) => {
      for (let r = j + dir; r >= 0 && r < rowD.length; r += dir) {
        if (Math.abs(rowD[r] - rowD[j]) > pitchCapPx + HALF_CELL) break;
        if (rowHas(r, w, t0, t1)) return r;
      }
      return -1;
    };
    // any row at offset ≈ target (± half cell) with a matching piece?
    const rowAt = (target, w, t0, t1) => {
      let lo = 0, hi = rowD.length - 1;
      while (lo < hi) { const mid = (lo + hi) >> 1; if (rowD[mid] < target - HALF_CELL) lo = mid + 1; else hi = mid; }
      for (let r = lo; r < rowD.length && rowD[r] <= target + HALF_CELL; r++) {
        if (rowD[r] >= target - HALF_CELL && rowHas(r, w, t0, t1)) return true;
      }
      return false;
    };
    for (let k = 0; k < pieces.length; k++) {
      const c = pieces[k];
      const j = rowOf[k];
      const up = nearestRow(j, 1, c.w, c.t0, c.t1);
      const dn = nearestRow(j, -1, c.w, c.t0, c.t1);
      // a true pattern edge (nothing of the family beyond it within a pitch)
      // stays hard — tile/hatch edges coincide with walls
      if (up < 0 || dn < 0) continue;
      const pUp = rowD[up] - rowD[j], pDn = rowD[j] - rowD[dn];
      const at = (mult, p) => rowAt(rowD[j] + mult * p, c.w, c.t0, c.t1);
      for (const p of pUp === pDn ? [pUp] : [pUp, pDn]) {
        if (p < HALF_CELL || p > pitchCapPx + HALF_CELL) continue;
        // interior: ±p both sides, lattice extending to ±2p at least one way
        const interior = at(1, p) && at(-1, p) && (at(2, p) || at(-2, p));
        // clipped edge: a fill's LAST row before its bounding wall has a
        // remainder gap (< pitch) to the wall — accept a deeper three-step
        // lattice on one side when the OPPOSITE side is bounded within a pitch
        const clipped =
          (at(1, p) && at(2, p) && at(3, p) && pDn <= p + HALF_CELL) ||
          (at(-1, p) && at(-2, p) && at(-3, p) && pUp <= p + HALF_CELL);
        if (interior || clipped) { soft[c.i] = 1; break; }
      }
    }
  }
  return soft;
}

// ── annotation rings: strokes that are an inset offset of a heavier parallel ─
// Finish sheets tag each wall with a hairline offset run inside every wall.
// A ring is a wall's shadow with OPEN FLOOR inboard of it: heavier partner on
// exactly one side, nothing running alongside on the other.
export const ANNOT_OFFSET_MAX_FT = 2;      // ft — how far off a wall an annotation ring is drawn
export const ANNOT_OFFSET_MIN_FT = 0.25;   // ft — below this the pair is one drawn wall's two faces, not a ring
export const ANNOT_MIN_LEN_FT = 4;         // ft — a ring run spans a wall; poché ticks and symbol edges don't
export const ANNOT_OVERLAP_FRAC = 0.6;     // the heavier neighbour must run ALONGSIDE, not merely cross nearby
export const ANNOT_MIN_PEN_STEP = 1;       // nibbles the neighbour must exceed this stroke by
const ANNOT_MAX_SCAN = 64;                 // neighbours probed per direction — dense linework stays linear

export function classifyOffsetAnnotationSegs(segs, meta, ws, maxOffsetPx, minOffsetPx, minLenPx) {
  const n = segs.length >> 2;
  const soft = new Uint8Array(n);
  if (!meta || !n || !(maxOffsetPx > 0) || !(minLenPx > 0)) return soft;
  const cand = [];
  for (let i = 0; i < n; i++) {
    const mt = meta[i];
    if (mt & (SEG_CURVE | SEG_CLIP | SEG_FILLONLY)) continue;
    const x1 = segs[i * 4] * ws, y1 = segs[i * 4 + 1] * ws, x2 = segs[i * 4 + 2] * ws, y2 = segs[i * 4 + 3] * ws;
    const dx = x2 - x1, dy = y2 - y1;
    if (Math.hypot(dx, dy) < minLenPx) continue;
    let ang = Math.atan2(dy, dx) * 180 / Math.PI;
    if (ang < 0) ang += 180; if (ang >= 180) ang -= 180;
    cand.push({ i, ang, x1, y1, x2, y2, w: meta[i] >> 4 });
  }
  if (cand.length < 2) return soft;
  // Fixed interleaved angle bins — a stroke's family must be a property of its
  // own angle, not of what else the sheet happens to contain. Two grids offset
  // by half a bin, so a pair straddling one grid's boundary is intact in the other.
  const BIN = HATCH_ANGLE_TOL, NBINS = Math.max(1, Math.round(180 / BIN));
  for (const shift of [0, BIN / 2]) {
    const bins = new Map();
    for (const c of cand) {
      let b = Math.floor((c.ang + shift) / BIN);
      if (b >= NBINS) b -= NBINS;              // the 0°/180° seam is one family
      const th = c.ang * Math.PI / 180;
      const dxu = Math.cos(th), dyu = Math.sin(th);
      const nxu = -dyu, nyu = dxu;
      const r = {
        i: c.i, ang: c.ang,
        d: ((c.x1 + c.x2) / 2) * nxu + ((c.y1 + c.y2) / 2) * nyu,
        t0: Math.min(c.x1 * dxu + c.y1 * dyu, c.x2 * dxu + c.y2 * dyu),
        t1: Math.max(c.x1 * dxu + c.y1 * dyu, c.x2 * dxu + c.y2 * dyu),
        w: c.w,
      };
      const arr = bins.get(b);
      if (arr) arr.push(r); else bins.set(b, [r]);
    }
    for (const runs of bins.values()) {
      if (runs.length < 2) continue;
      runs.sort((a, b) => a.d - b.d);
      for (let k = 0; k < runs.length; k++) {
        const c = runs[k];
        if (soft[c.i]) continue;
        const need = ANNOT_OVERLAP_FRAC * (c.t1 - c.t0);
        // The FIRST neighbour that runs alongside, each way — a ring is the
        // innermost line of its pair
        const alongside = (dir) => {
          for (let step = 1, j = k + dir; step <= ANNOT_MAX_SCAN && j >= 0 && j < runs.length; step++, j += dir) {
            const o = runs[j];
            const gap = Math.abs(o.d - c.d);
            if (gap > maxOffsetPx) break;
            if (gap < minOffsetPx) continue;                                    // the same wall's two faces
            if (Math.min(o.t1, c.t1) - Math.max(o.t0, c.t0) < need) continue;   // crosses nearby, doesn't run alongside
            return o;
          }
          return null;
        };
        const up = alongside(1), dn = alongside(-1);
        const heavier = (o, other) => !!o && !other && o.w >= c.w + ANNOT_MIN_PEN_STEP;
        if (heavier(up, dn) || heavier(dn, up)) soft[c.i] = 1;
      }
    }
  }
  return soft;
}

// ── finish texture: figures smaller than a wall ────────────────────────────
// A closed figure whose entire bounding box fits inside the thinnest drawable
// wall cannot be one. FIELD, not fleck: a lone tiny mark is a fixture detail;
// what chops a room is a POPULATION (stipple, terrazzo speckle), so a fleck
// softens only where it has company, counted on a coarse grid.
export const FLECK_FIELD_FT = 2;        // grid cell for the population count
export const FLECK_FIELD_MIN = 6;       // flecks in a cell (with its neighbours) before any of them is texture

export function classifyFleckSegs(segs, meta, subpaths, ws, ftPx) {
  const n = segs.length >> 2;
  const soft = new Uint8Array(n);
  if (!meta || !n || !subpaths || !subpaths.length || !(ftPx > 0)) return soft;
  const lim = MIN_THICK_FT * ftPx;
  const flecks = [];
  for (const s of subpaths) {
    if (s.flags & (SEG_CLIP | SEG_FILLONLY)) continue;
    if (s.i1 <= s.i0) continue;
    if (Math.max(s.x1 - s.x0, s.y1 - s.y0) * ws >= lim) continue;
    flecks.push({ sp: s, cx: ((s.x0 + s.x1) / 2) * ws, cy: ((s.y0 + s.y1) / 2) * ws });
  }
  if (flecks.length < FLECK_FIELD_MIN) return soft;
  const cell = FLECK_FIELD_FT * ftPx;
  const bins = new Map();
  const key = (gx, gy) => `${gx},${gy}`;
  for (const f of flecks) {
    const k = key(Math.floor(f.cx / cell), Math.floor(f.cy / cell));
    bins.set(k, (bins.get(k) || 0) + 1);
  }
  for (const f of flecks) {
    const gx = Math.floor(f.cx / cell), gy = Math.floor(f.cy / cell);
    let pop = 0;
    for (let dx = -1; dx <= 1 && pop < FLECK_FIELD_MIN; dx++) {
      for (let dy = -1; dy <= 1; dy++) {
        pop += bins.get(key(gx + dx, gy + dy)) || 0;
        if (pop >= FLECK_FIELD_MIN) break;
      }
    }
    if (pop < FLECK_FIELD_MIN) continue;      // alone: a detail mark, not texture
    for (let i = f.sp.i0; i < f.sp.i1; i++) soft[i] = 1;
  }
  return soft;
}

// ── label boxes ─────────────────────────────────────────────────────────────
// A room tag, a finish tag, a keynote bubble — each a CLOSED box drawn inside
// the room it labels. What identifies a label box is that THE BOX EXISTS TO
// FRAME THE TEXT: a tag hugs its label; a room dwarfs its label. The size cap
// allows larger code-plan masks only when text nearly fills the enclosure.
export const TAGBOX_MAX_SF = 16;        // code-plan room-number masks can exceed 8 SF
export const TAGBOX_TEXT_FRAC = 0.25;   // the text must FILL the box — rooms sit far below this

export function classifyTagBoxSegs(segs, meta, subpaths, texts, ws, ftPx) {
  const n = segs.length >> 2;
  const soft = new Uint8Array(n);
  if (!meta || !n || !subpaths?.length || !texts?.length || !(ftPx > 0)) return soft;
  const maxArea = TAGBOX_MAX_SF * ftPx * ftPx;
  // text lookup on a coarse grid — a sheet carries thousands of items
  const cell = Math.max(1, 4 * ftPx);
  const grid = new Map();
  for (const t of texts) {
    const k = `${Math.floor(t.x * ws / cell)},${Math.floor(t.y * ws / cell)}`;
    const a = grid.get(k); if (a) a.push(t); else grid.set(k, [t]);
  }
  for (const sp of subpaths) {
    if (!sp.closed || sp.i1 <= sp.i0) continue;
    if (sp.flags & SEG_CLIP) continue;          // invisible ink is soft already
    const x0 = sp.x0 * ws, y0 = sp.y0 * ws, x1 = sp.x1 * ws, y1 = sp.y1 * ws;
    const w = x1 - x0, h = y1 - y0;
    if (!(w > 0) || !(h > 0) || w * h > maxArea) continue;
    let tx0 = Infinity, ty0 = Infinity, tx1 = -Infinity, ty1 = -Infinity, found = 0, numericTag = false;
    const pad = Math.max(0.5, ws);
    const gx = Math.floor((x0 - pad) / cell), gy = Math.floor((y0 - pad) / cell);
    const gx1 = Math.floor((x1 + pad) / cell), gy1 = Math.floor((y1 + pad) / cell);
    for (let a = gx; a <= gx1; a++) for (let b = gy; b <= gy1; b++) {
      for (const t of grid.get(`${a},${b}`) || []) {
        const px = t.x * ws, py = t.y * ws, pw = t.w * ws, ph = (t.h || 0) * ws;
        // PDF text origins and mask rectangles can differ by fractions of a
        // pixel after transformation. Requiring an exact left-edge match
        // misclassified the filled mask behind OFFICE as wall material.
        const eps = Math.max(0.5, ws);
        if (pw > w + 2 * eps || px + pw / 2 < x0 - eps || px + pw / 2 > x1 + eps || py < y0 - ph - eps || py > y1 + ph + eps) continue;
        if(w*h>6*ftPx*ftPx){
          const margin=Math.max(eps,.2*ph);
          if(!(sp.flags&SEG_FILLONLY)||!/^\d{3}[A-Z]?$/.test(t.str||'')||px<x0-margin||px+pw>x1+margin||py-ph<y0-margin||py>y1+margin||w>1.4*pw||h>1.5*ph)continue;
          numericTag=true;
        }
        found++;
        if (px < tx0) tx0 = px; if (px + pw > tx1) tx1 = px + pw;
        if (py - ph < ty0) ty0 = py - ph; if (py > ty1) ty1 = py;
      }
    }
    if (!found || (w*h>6*ftPx*ftPx&&!numericTag)) continue;                       // an empty small box is a fixture, not a label
    const ta = Math.max(0, tx1 - tx0) * Math.max(0, ty1 - ty0);
    if (ta < (w*h>6*ftPx*ftPx ? 0.60 : TAGBOX_TEXT_FRAC) * w * h) continue;  // the text does not fill it: not a frame
    for (let i = sp.i0; i < sp.i1; i++) soft[i] = 1;
  }
  return soft;
}
