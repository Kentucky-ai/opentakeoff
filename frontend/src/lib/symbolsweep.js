// Symbol Sweep — deterministic repeated-symbol matching (pure, no DOM;
// node-testable, the sheets.js/oneclick.js precedent).
//
// Ported from OpenTakeoff's symbolsweep.ts (their #177 phase 1 + #182 phase 2),
// converted to this app's plain-JS lib convention. The base engine is
// logic-identical — extractVectorGeometry already returns the same
// flat [x1,y1,x2,y2,…] image-px segment array OT's engine expects, so no shim.
// Where OT exposed this through its MCP server only, this app wires the canvas:
// the marquee is where an estimator already works.
//
// THIS APP NOW LEADS OT on three extensions (2026-08-27, from the field: grilles
// vs vents vs registers mislabeled and missed) — the OT port is OWED:
//   · SWEEP_EXTRA_MAX precision term in matchSymbol (richer-variant demotion)
//   · clusterFromPoint (click → seed, no marquee needed)
//   · formAt / sweepStamped (exact counts by CAD-block identity, riding
//     extractVectorGeometry's `forms` output)
//
// Plan symbols — drains, thresholds, fixtures, transition markers — are
// repeated vector blocks: the same little cluster of segments stamped across
// the sheet. Given ONE example instance (a marquee around it), find every
// other placement of that same cluster from the linework alone. No ML, no
// vision, no guessing: a placement either reproduces the seed's segments
// within a pixel tolerance or it doesn't, and the score says exactly how much
// of the seed it reproduced.
//
// The pipeline:
//   1. FINGERPRINT — the segments fully inside the seed rect, expressed
//      relative to their length-weighted centroid. Fully-inside, not
//      intersecting: a marquee around a drain must not drag in the wall run
//      passing behind it.
//   2. CANDIDATES — constellation anchoring. Sheets run 100k+ segments, so a
//      naive O(n·m) scan of every position is out. Instead, up to
//      ANCHOR_COUNT seed segments of DISTINCT quantized length (rarest
//      sheet-wide first — a rare length prunes hardest) each vote: every
//      sheet segment of matching length proposes the centroid the symbol
//      would have if that segment were this anchor, per symmetry transform.
//      Several anchors, deliberately: a placement stays discoverable even
//      when one of its segments is drawn perturbed (the near-miss case whose
//      whole point is to be REPORTED).
//   3. SCORE — for each candidate placement, each transformed seed segment
//      looks up a sheet segment whose endpoints both sit within tolPx (either
//      orientation) via an endpoint grid. Score = length-weighted fraction of
//      seed segments matched — a long wall-side matching counts more than a
//      tick mark.
//   4. CLASSIFY — score ≥ scoreHigh is a match; [scoreLow, scoreHigh) is a
//      WITHHELD near-match with a reason (a question the estimator answers
//      with a look, never a silent commit or a silent drop); below is not the
//      symbol. The seed's own location is reported separately and never
//      returned as a match.
//
// Symmetry: symbols rotate and flip on plans, so placements are searched
// under the square's symmetry group — 0/90/180/270 rotation × optional
// mirror — with both options ON by default and independently switchable.
//
// Work is CAPPED and the cap is REPORTED: candidates.dropped > 0 means some
// placements were never scored, and the caller is told rather than handed a
// silently truncated count (the sheet-vector truncation doctrine).
//
// The pipeline splits at its natural seam: fingerprintSymbol (step 1) builds
// the centroid-relative fingerprint from ONE sheet's segments, and matchSymbol
// (steps 2–4) searches ANY sheet's segments for it — so a symbol marqueed on a
// detail or legend sheet can be counted across the plan sheets. The
// fingerprint is size-true (translation + the square symmetry group, no
// scaling): a detail drawn at an enlarged scale will not match plan-size
// instances, deliberately — a scale-searching match would trade exactness for
// guesses. sweepSymbols composes the two on one sheet.

import * as v2 from "./symbolsweep.v2.js";

// ENGINE SELECT. This module's own matcher (below) is the default everywhere
// and its outputs are exactly what they have always been. OpenTakeoff's newer
// engine (symbolsweep.ts: bounded stretch/shear refinement, counter-examples,
// text-layer masking, the nested rigid baseline) ships alongside as an opt-in:
// pass `engine: "v2"` to fingerprintSymbol / matchSymbol / sweepSymbols (a v2
// fingerprint then carries engine:"v2", so matchSymbol and sweepAcrossSheets
// follow it with no further option). Nothing changes unless a caller asks.
export { assertDistinctiveSymbolSeed, affineOptionsFromWire, AFFINE_WIRE_DEFAULT, buildNegative } from "./symbolsweep.v2.js";

/** @typedef {[number, number]} Point */

export const SWEEP_TOL_PX = 2;
export const SWEEP_SCORE_HIGH = 0.92;
export const SWEEP_SCORE_LOW = 0.75;
export const SWEEP_MAX_CANDIDATES = 250000;
/** The mislabel guard. Recall alone cannot tell a symbol from a RICHER
 * variant: a supply register is a grille plus louver lines, so against a
 * grille seed it reproduces 100% of the seed's linework and used to commit as
 * a match — the grilles/vents/registers confusion seen in the field. A
 * high-recall placement whose footprint carries more than this fraction of
 * UNMATCHED extra linework (fully inside the footprint, so a wall run passing
 * behind an instance never counts against it — and coincident duplicate ink,
 * the fill-and-stroke-drawn-separately case, matches the seed and never
 * counts either) is therefore a QUESTION, not a match: withheld with the
 * variant reason, never silently committed and never silently dropped. */
export const SWEEP_EXTRA_MAX = 0.30;
/** Click-to-seed: a click must land within this of ink to seed a cluster. */
export const CLICK_SNAP_PX = 8;
/** Cluster growth joins segments whose endpoints sit within this. */
export const CLUSTER_JOIN_PX = 2.5;
/** A cluster (or a single segment) larger than this is region-scale linework,
 * not a symbol — growth refuses rather than absorbing the wall network. */
export const CLUSTER_MAX_DIAG = 280;
/** A cluster thinner than BOTH of these is a hatch tick or a text stroke the
 * click grazed, not a symbol — clusterFromPoint returns null (the click falls
 * through to the marquee) rather than seeding a sweep that "finds" the tick
 * thousands of times. Measured on a real finish plan: a 1-segment seed
 * returned 2,143 matches. Same bars as the marquee path's thin-seed warning —
 * but a marquee is deliberate, a graze is not, so the click path refuses
 * where the marquee path warns. */
export const CLUSTER_MIN_SEGS = 5;
export const CLUSTER_MIN_LEN = 60;
/** Distinct-length anchors used for candidate generation. Three means a
 * placement survives discovery even with one perturbed segment — the
 * near-miss band exists to be populated, and a single anchor would hide
 * exactly the placements it is supposed to report. */
export const ANCHOR_COUNT = 3;
/** Seed segments shorter than this (px) are dropped from the fingerprint —
 * sub-pixel specks can't be matched at any honest tolerance. */
const MIN_SEG_LEN = 0.5;
/** A marquee holding more segments than this is not one symbol instance. */
const MAX_SEED_SEGS = 2000;

/** The symmetry transforms to search, deterministic order: unmirrored
 * rotations first, 0° first — ties in dedupe resolve toward the plainest
 * reading. Matrices act on centroid-relative coords in image space (y down);
 * rotation is CW degrees in that frame. */
function transformsFor(rotations, mirror) {
  const rots = [
    [0, [1, 0, 0, 1]], [90, [0, -1, 1, 0]], [180, [-1, 0, 0, -1]], [270, [0, 1, -1, 0]],
  ];
  const use = rotations ? rots : rots.slice(0, 1);
  const out = use.map(([rotation, m]) => ({ rotation, mirrored: false, m }));
  if (mirror) {
    // reflect x, then rotate: m' = R · diag(-1, 1)
    for (const [rotation, m] of use) out.push({ rotation, mirrored: true, m: [-m[0], m[1], -m[2], m[3]] });
  }
  return out;
}

const apply = (m, x, y) => [m[0] * x + m[1] * y, m[2] * x + m[3] * y];

/** Endpoint spatial hash over the sheet's segments: cell → segment indices
 * with an endpoint in that cell. Cell size ≥ 2×tol so a tolerance ball around
 * any query point is covered by the 3×3 cell neighborhood. */
class EndpointGrid {
  constructor(segs, tol) {
    this.segs = segs;
    this.cells = new Map();
    this.cell = Math.max(2 * tol, 4);
    const n = segs.length >> 2;
    for (let i = 0; i < n; i++) {
      this.add(segs[i * 4], segs[i * 4 + 1], i);
      this.add(segs[i * 4 + 2], segs[i * 4 + 3], i);
    }
  }
  key(cx, cy) { return cx * 73856093 ^ cy * 19349663; }
  add(x, y, i) {
    const k = this.key(Math.floor(x / this.cell), Math.floor(y / this.cell));
    const a = this.cells.get(k);
    if (a) { if (a[a.length - 1] !== i) a.push(i); } else this.cells.set(k, [i]);
  }
  /** Indices of segments with an endpoint within one cell of (x, y). */
  near(x, y, out) {
    out.length = 0;
    const cx = Math.floor(x / this.cell), cy = Math.floor(y / this.cell);
    for (let dy = -1; dy <= 1; dy++) for (let dx = -1; dx <= 1; dx++) {
      const a = this.cells.get(this.key(cx + dx, cy + dy));
      if (a) for (const i of a) out.push(i);
    }
    return out;
  }
}

const segLen = (segs, i) =>
  Math.hypot(segs[i * 4 + 2] - segs[i * 4], segs[i * 4 + 3] - segs[i * 4 + 1]);

/** One physical placement, one entry (OT #293/#294). A dense symbol proposes
 * the same instance from many anchor pairs at centers spread wider than the
 * merge radius, so clustering keeps the old walking semantics — an entry
 * follows the best-scoring proposal of its neighborhood — but that walk could
 * END with two entries on the same peak: each walker absorbed its own chain,
 * and nothing re-checked the pairwise invariant after a move. Measured on a
 * real plumbing sheet as one floor drain committed twice, 0.2 px apart (0.921
 * and 0.925), the two markers stacked into what renders as a single ×. The
 * final pass restores the invariant greedily by score — greedy never moves a
 * position, so it cannot re-break what it enforces. Deliberately mergeR, not
 * suppressR: coalescing at the shadow radius swallows ADJACENT real instances
 * (abutting tiles sit closer than half a symbol diagonal). Exported for the
 * tests: the failure is a property of proposal ORDER, which drawn-ink
 * fixtures cannot pin down deterministically. */
export function mergeProposals(scored, mergeR) {
  const kept = [];
  for (const s of scored) {
    const twin = kept.find((k) => Math.hypot(k.at[0] - s.at[0], k.at[1] - s.at[1]) <= mergeR);
    if (!twin) { kept.push({ ...s }); continue; }
    if (s.score > twin.score || (s.score === twin.score && s.xf < twin.xf)) {
      twin.at = s.at; twin.score = s.score; twin.rotation = s.rotation; twin.mirrored = s.mirrored; twin.xf = s.xf;
    }
  }
  const byBest = [...kept].sort((a, b) =>
    b.score - a.score || a.xf - b.xf || a.at[1] - b.at[1] || a.at[0] - b.at[0]);
  const out = [];
  for (const s of byBest) {
    if (out.some((k) => Math.hypot(k.at[0] - s.at[0], k.at[1] - s.at[1]) <= mergeR)) continue;
    out.push(s);
  }
  return out;
}

/** Step 1 alone: the segments fully inside the seed rect, expressed relative
 * to their length-weighted centroid. Throws the same instructive refusals
 * sweepSymbols always has (empty marquee, region-sized marquee).
 *
 * Returns a fingerprint detached from the sheet it was marqueed on:
 *   rel        centroid-relative seed segments, [ax, ay, bx, by, len] each
 *   totalLen   total seed linework length, px
 *   segments   seed segment count
 *   center     the seed instance's own length-weighted centroid, SOURCE-sheet
 *              image px — meaningful only on the sheet it was built from
 *   footprint  diagonal of the seed's tight bbox, px. Half of it is the
 *              shadow-suppression radius: two REAL instances can never sit
 *              closer without physically overlapping.
 *
 * @param {number[]} segs flat [x1,y1,x2,y2,…] image px
 * @param {[Point, Point]} seedRect
 * @param {{engine?: "v2", lum?: Uint8Array, textBoxes?: number[][]}} [opts] engine:"v2" = the opt-in engine
 *   (opts.lum / opts.textBoxes are its pen gate and text-layer mask); omitted = this module's matcher
 */
export function fingerprintSymbol(segs, seedRect, opts) {
  if (opts && opts.engine === "v2") return v2.fingerprintSymbol(segs, seedRect, opts.lum, opts);
  const n = segs.length >> 2;
  const rx0 = Math.min(seedRect[0][0], seedRect[1][0]), rx1 = Math.max(seedRect[0][0], seedRect[1][0]);
  const ry0 = Math.min(seedRect[0][1], seedRect[1][1]), ry1 = Math.max(seedRect[0][1], seedRect[1][1]);

  const inside = (x, y) => x >= rx0 && x <= rx1 && y >= ry0 && y <= ry1;
  const seedIdx = [];
  for (let i = 0; i < n; i++) {
    if (inside(segs[i * 4], segs[i * 4 + 1]) && inside(segs[i * 4 + 2], segs[i * 4 + 3]) && segLen(segs, i) >= MIN_SEG_LEN) {
      seedIdx.push(i);
    }
  }
  if (!seedIdx.length) {
    throw new Error("No vector segments sit fully inside the seed rect — marquee tightly around one whole symbol instance (segments crossing the rect edge don't count as the symbol).");
  }
  if (seedIdx.length > MAX_SEED_SEGS) {
    throw new Error(`The seed rect holds ${seedIdx.length} segments — that is a region, not one symbol instance. Marquee a single symbol.`);
  }

  let totalLen = 0, cxw = 0, cyw = 0;
  for (const i of seedIdx) {
    const L = segLen(segs, i);
    totalLen += L;
    cxw += ((segs[i * 4] + segs[i * 4 + 2]) / 2) * L;
    cyw += ((segs[i * 4 + 1] + segs[i * 4 + 3]) / 2) * L;
  }
  const seedCx = cxw / totalLen, seedCy = cyw / totalLen;
  const rel = seedIdx.map((i) => [
    segs[i * 4] - seedCx, segs[i * 4 + 1] - seedCy,
    segs[i * 4 + 2] - seedCx, segs[i * 4 + 3] - seedCy,
    segLen(segs, i),
  ]);
  // the symbol's own footprint (tight bbox over the seed segments) — the
  // shadow-suppression radius in matchSymbol is half its diagonal
  let sbx0 = Infinity, sby0 = Infinity, sbx1 = -Infinity, sby1 = -Infinity;
  for (const i of seedIdx) {
    sbx0 = Math.min(sbx0, segs[i * 4], segs[i * 4 + 2]); sby0 = Math.min(sby0, segs[i * 4 + 1], segs[i * 4 + 3]);
    sbx1 = Math.max(sbx1, segs[i * 4], segs[i * 4 + 2]); sby1 = Math.max(sby1, segs[i * 4 + 1], segs[i * 4 + 3]);
  }
  return {
    rel,
    totalLen,
    segments: seedIdx.length,
    center: [seedCx, seedCy],
    footprint: Math.hypot(sbx1 - sbx0, sby1 - sby0),
  };
}

/** Steps 2–4 against ANY sheet's segments: constellation candidates, scoring,
 * classification. Anchor rarity is judged per TARGET sheet — the same seed
 * prunes differently on sheets with different length histograms, which is the
 * point of rarity-first anchors.
 *
 * opts.excludeCenter suppresses placements within half a footprint of that
 * point — the seed's own location when matching the sheet it was marqueed on.
 * Omit it when the fingerprint came from a DIFFERENT sheet: there is no seed
 * there to shadow.
 */
export function matchSymbol(fp, segs, opts = {}) {
  if (fp.engine === "v2" || opts.engine === "v2") {
    if (fp.engine !== "v2") throw new Error('engine "v2" needs a fingerprint taken with { engine: "v2" }');
    return v2.matchSymbol(fp, segs, opts);
  }
  const tol = opts.tolPx ?? SWEEP_TOL_PX;
  const scoreHigh = opts.scoreHigh ?? SWEEP_SCORE_HIGH;
  const scoreLow = opts.scoreLow ?? SWEEP_SCORE_LOW;
  const maxCandidates = opts.maxCandidates ?? SWEEP_MAX_CANDIDATES;
  const xforms = transformsFor(opts.rotations ?? true, opts.mirror ?? true);
  const n = segs.length >> 2;
  const { rel, totalLen } = fp;

  // ── 2. candidates ──────────────────────────────────────────────────────────
  // Sheet-wide length histogram (bucket = round(len)) for anchor rarity and
  // the per-anchor candidate walk. Deterministic: plain arrays, sorted scans.
  const lenBucket = new Map();
  for (let i = 0; i < n; i++) {
    const b = Math.round(segLen(segs, i));
    const a = lenBucket.get(b);
    if (a) a.push(i); else lenBucket.set(b, [i]);
  }
  const bucketBand = (L) => {
    // every sheet segment with |len − L| ≤ 2·tol (both endpoints off by tol
    // can stretch/shrink the drawn length by up to 2·tol)
    const out = [];
    for (let b = Math.floor(L - 2 * tol); b <= Math.ceil(L + 2 * tol); b++) {
      const a = lenBucket.get(b);
      if (a) for (const i of a) if (Math.abs(segLen(segs, i) - L) <= 2 * tol) out.push(i);
    }
    return out;
  };

  // anchor selection: rarest DISTINCT quantized lengths first (rarity prunes
  // hardest), longest first on ties so structure beats tick marks
  const byLenQ = new Map();
  for (let k = 0; k < rel.length; k++) {
    const L = rel[k][4];
    const q = Math.round(L);
    if (!byLenQ.has(q)) byLenQ.set(q, { relIdx: k, len: L, rarity: bucketBand(L).length });
  }
  const anchors = [...byLenQ.values()]
    .sort((a, b) => a.rarity - b.rarity || b.len - a.len || a.relIdx - b.relIdx)
    .slice(0, ANCHOR_COUNT);

  // Each (anchor, transform, matching sheet segment, endpoint pairing)
  // proposes ONE candidate centroid. Both endpoint mappings must agree on the
  // centroid within tolerance, or the sheet segment merely shares a length.
  const proposals = [];
  const seen = new Set();
  const quant = Math.max(tol, 1);
  for (let xi = 0; xi < xforms.length; xi++) {
    const { m } = xforms[xi];
    for (const anc of anchors) {
      const r = rel[anc.relIdx];
      const A = apply(m, r[0], r[1]);
      const B = apply(m, r[2], r[3]);
      for (const j of bucketBand(anc.len)) {
        const px = segs[j * 4], py = segs[j * 4 + 1], qx = segs[j * 4 + 2], qy = segs[j * 4 + 3];
        // pairing 1: (p, q) = (A, B); pairing 2: reversed
        for (const [ax, ay, bx, by] of [[A[0], A[1], B[0], B[1]], [B[0], B[1], A[0], A[1]]]) {
          const c1x = px - ax, c1y = py - ay;
          const c2x = qx - bx, c2y = qy - by;
          if (Math.abs(c1x - c2x) > 2 * tol || Math.abs(c1y - c2y) > 2 * tol) continue;
          const tx = (c1x + c2x) / 2, ty = (c1y + c2y) / 2;
          const key = `${xi}:${Math.round(tx / quant)}:${Math.round(ty / quant)}`;
          if (seen.has(key)) continue;
          seen.add(key);
          proposals.push({ tx, ty, xf: xi });
        }
      }
    }
  }

  // Deterministic scoring order (reading order, then transform preference),
  // so the cap — when it bites — always drops the same placements and the
  // dropped count means the same thing run to run.
  proposals.sort((a, b) => a.ty - b.ty || a.tx - b.tx || a.xf - b.xf);
  const considered = Math.min(proposals.length, maxCandidates);
  const dropped = proposals.length - considered;

  // ── 3. score ───────────────────────────────────────────────────────────────
  const grid = new EndpointGrid(segs, tol);
  const scratch = [];
  const tol2 = tol * tol;
  const near = (x1, y1, x2, y2) => (x1 - x2) * (x1 - x2) + (y1 - y2) * (y1 - y2) <= tol2;
  const scoreAt = (m, tx, ty) => {
    let matched = 0;
    for (const r of rel) {
      const a = apply(m, r[0], r[1]);
      const b = apply(m, r[2], r[3]);
      const ax = a[0] + tx, ay = a[1] + ty, bx = b[0] + tx, by = b[1] + ty;
      let hit = false;
      for (const j of grid.near(ax, ay, scratch)) {
        const px = segs[j * 4], py = segs[j * 4 + 1], qx = segs[j * 4 + 2], qy = segs[j * 4 + 3];
        if ((near(px, py, ax, ay) && near(qx, qy, bx, by)) || (near(qx, qy, ax, ay) && near(px, py, bx, by))) { hit = true; break; }
      }
      if (hit) matched += r[4];
    }
    return matched / totalLen;
  };

  // ── 4. classify + dedupe ───────────────────────────────────────────────────
  // One physical placement can be proposed by several anchors and — for a
  // symmetric symbol — several transforms; centers agree within ~tol, so a
  // small merge radius collapses them to the best score (earliest transform
  // on ties: the plainest reading wins deterministically).
  const scored = [];
  for (let k = 0; k < considered; k++) {
    const c = proposals[k];
    const score = scoreAt(xforms[c.xf].m, c.tx, c.ty);
    if (score < scoreLow) continue;
    scored.push({ at: [c.tx, c.ty], score, rotation: xforms[c.xf].rotation, mirrored: xforms[c.xf].mirrored, xf: c.xf });
  }
  const mergeR = Math.max(2 * tol, 4);
  const kept = mergeProposals(scored, mergeR);

  // Shadow suppression. A partially-symmetric symbol reads ALMOST as itself
  // under the wrong transform — square + diagonal without the stub — at a
  // center offset by up to the centroid's eccentricity. Those readings are
  // not questions: the instance is already counted (or is the seed itself).
  // Two REAL instances can never sit within half a symbol diagonal of each
  // other without physically overlapping, so anything that close to the seed
  // or to an accepted match is the same ink read sideways, and listing it as
  // withheld would bury the real near-misses in symmetry noise.
  const suppressR = Math.max(mergeR, fp.footprint / 2);
  const ex = opts.excludeCenter;
  const away = ex ? kept.filter((s) => Math.hypot(s.at[0] - ex[0], s.at[1] - ex[1]) > suppressR) : kept;

  // ── precision (SWEEP_EXTRA_MAX): extra ink the seed lacks ──────────────────
  // Only high-recall placements need the check (it decides match vs withheld,
  // never resurrects a low scorer), and `away` is post-merge — a handful of
  // candidates, so the per-candidate cost is trivial. A sheet segment counts
  // as EXTRA only if it sits FULLY inside the placement's transformed seed
  // bbox (pad tol) AND matches no transformed seed segment: fully-inside
  // excludes background runs crossing the symbol, no-seed-match excludes
  // coincident duplicate ink.
  const extraMax = opts.extraMax ?? SWEEP_EXTRA_MAX;
  const relBBoxByXf = new Map();
  const relBBoxFor = (xi) => {
    let bb = relBBoxByXf.get(xi);
    if (bb) return bb;
    const { m } = xforms[xi];
    bb = [Infinity, Infinity, -Infinity, -Infinity];
    for (const r of rel) {
      const a = apply(m, r[0], r[1]), b = apply(m, r[2], r[3]);
      bb[0] = Math.min(bb[0], a[0], b[0]); bb[1] = Math.min(bb[1], a[1], b[1]);
      bb[2] = Math.max(bb[2], a[0], b[0]); bb[3] = Math.max(bb[3], a[1], b[1]);
    }
    relBBoxByXf.set(xi, bb);
    return bb;
  };
  const extraFor = (s) => {
    const bb = relBBoxFor(s.xf);
    const bx0 = bb[0] + s.at[0] - tol, by0 = bb[1] + s.at[1] - tol;
    const bx1 = bb[2] + s.at[0] + tol, by1 = bb[3] + s.at[1] + tol;
    // candidate sheet segments: every grid cell the bbox covers
    const cand = new Set();
    const c0x = Math.floor(bx0 / grid.cell), c1x = Math.floor(bx1 / grid.cell);
    const c0y = Math.floor(by0 / grid.cell), c1y = Math.floor(by1 / grid.cell);
    for (let cy = c0y; cy <= c1y; cy++) for (let cx = c0x; cx <= c1x; cx++) {
      const a = grid.cells.get(grid.key(cx, cy));
      if (a) for (const i of a) cand.add(i);
    }
    // transformed seed endpoints at this placement, for the coverage test
    const { m } = xforms[s.xf];
    const placed = rel.map((r) => {
      const a = apply(m, r[0], r[1]), b = apply(m, r[2], r[3]);
      return [a[0] + s.at[0], a[1] + s.at[1], b[0] + s.at[0], b[1] + s.at[1]];
    });
    let extraLen = 0;
    for (const j of cand) {
      const px = segs[j * 4], py = segs[j * 4 + 1], qx = segs[j * 4 + 2], qy = segs[j * 4 + 3];
      if (px < bx0 || px > bx1 || py < by0 || py > by1 || qx < bx0 || qx > bx1 || qy < by0 || qy > by1) continue;
      let covered = false;
      for (const t of placed) {
        if ((near(px, py, t[0], t[1]) && near(qx, qy, t[2], t[3]))
          || (near(qx, qy, t[0], t[1]) && near(px, py, t[2], t[3]))) { covered = true; break; }
      }
      if (!covered) extraLen += segLen(segs, j);
    }
    return extraLen / totalLen;
  };
  for (const s of away) if (s.score >= scoreHigh) s.extra = extraFor(s);

  const matches = [];
  const withheld = [];
  const pct = (v) => Math.round(v * 1000) / 1000;
  const row = (s) => ({
    at: [Math.round(s.at[0] * 10) / 10, Math.round(s.at[1] * 10) / 10],
    score: pct(s.score),
    rotation: s.rotation,
    mirrored: s.mirrored,
  });
  for (const s of away) if (s.score >= scoreHigh && s.extra <= extraMax) matches.push(row(s));
  for (const s of away) {
    if (s.score >= scoreHigh && s.extra <= extraMax) continue;
    if (matches.some((m) => Math.hypot(m.at[0] - s.at[0], m.at[1] - s.at[1]) <= suppressR)) continue;
    if (s.score >= scoreHigh) {
      // the richer-variant demotion: full recall, too much unexplained ink
      withheld.push({
        ...row(s), extra: pct(s.extra),
        reason: `reproduces ${Math.round(s.score * 100)}% of the seed but carries ~${Math.round(s.extra * 100)}% extra linework the seed lacks (bar ${Math.round(extraMax * 100)}%) — likely a richer variant (a different grille/register/fixture type); look before counting it`,
      });
      continue;
    }
    withheld.push({ ...row(s), reason: `matched ${Math.round(s.score * 100)}% of the seed's linework (commit bar ${Math.round(scoreHigh * 100)}%) — likely a variant or an overlapped instance; look before counting it` });
  }
  const order = (a, b) =>
    a.at[1] - b.at[1] || a.at[0] - b.at[0] || a.rotation - b.rotation || Number(a.mirrored) - Number(b.mirrored);
  matches.sort(order);
  withheld.sort(order);

  return { matches, withheld, candidates: { considered, dropped } };
}

const ptSegDist = (pt, segs, i) => {
  const ax = segs[i * 4], ay = segs[i * 4 + 1], bx = segs[i * 4 + 2], by = segs[i * 4 + 3];
  const dx = bx - ax, dy = by - ay;
  const L2 = dx * dx + dy * dy;
  const t = L2 ? Math.max(0, Math.min(1, ((pt[0] - ax) * dx + (pt[1] - ay) * dy) / L2)) : 0;
  return Math.hypot(pt[0] - (ax + t * dx), pt[1] - (ay + t * dy));
};

/** Click → seed rect. Grows a connected segment cluster from the segment
 * nearest the click (endpoint adjacency within CLUSTER_JOIN_PX), and returns
 * the tight bbox as a marquee-equivalent seed rect for fingerprintSymbol —
 * whose fully-inside rule then also picks up unconnected ink INSIDE the
 * symbol (hatch, ticks), exactly as a hand marquee would.
 *
 * Region-scale linework refuses rather than truncates: a segment longer than
 * maxDiag never seeds and never joins (a drain touching a wall must not grow
 * down the corridor), and a cluster whose bbox outgrows maxDiag throws the
 * instructive error — that click is on the room fabric, not a symbol.
 *
 * Returns { rect, segCount } or null when no ink sits within snapPx. */
export function clusterFromPoint(segs, pt, opts = {}) {
  const snap = opts.snapPx ?? CLICK_SNAP_PX;
  const join = opts.joinPx ?? CLUSTER_JOIN_PX;
  const maxDiag = opts.maxDiag ?? CLUSTER_MAX_DIAG;
  const n = segs.length >> 2;
  let seed = -1, bestD = snap;
  for (let i = 0; i < n; i++) {
    if (segLen(segs, i) > maxDiag || segLen(segs, i) < MIN_SEG_LEN) continue;
    const d = ptSegDist(pt, segs, i);
    if (d < bestD) { bestD = d; seed = i; }
  }
  if (seed < 0) return null;
  const grid = new EndpointGrid(segs, join);
  const visited = new Set([seed]);
  const queue = [seed];
  const scratch = [];
  let bx0 = Infinity, by0 = Infinity, bx1 = -Infinity, by1 = -Infinity;
  let inkLen = segLen(segs, seed);
  const jt2 = join * join;
  while (queue.length) {
    const i = queue.pop();
    for (let e = 0; e < 2; e++) {
      const x = segs[i * 4 + e * 2], y = segs[i * 4 + e * 2 + 1];
      if (x < bx0) bx0 = x; if (x > bx1) bx1 = x;
      if (y < by0) by0 = y; if (y > by1) by1 = y;
      for (const j of grid.near(x, y, scratch)) {
        if (visited.has(j)) continue;
        const L = segLen(segs, j);
        if (L > maxDiag || L < MIN_SEG_LEN) continue;
        let touches = false;
        for (let f = 0; f < 2 && !touches; f++) {
          const qx = segs[j * 4 + f * 2] - x, qy = segs[j * 4 + f * 2 + 1] - y;
          touches = qx * qx + qy * qy <= jt2;
        }
        if (!touches) continue;
        visited.add(j);
        inkLen += L;
        queue.push(j);
      }
    }
    if (Math.hypot(bx1 - bx0, by1 - by0) > maxDiag) {
      throw new Error("That click grows into the surrounding linework — the ink there connects to the room fabric, not one symbol. Marquee the symbol instead.");
    }
  }
  if (visited.size < (opts.minSegs ?? CLUSTER_MIN_SEGS) && inkLen < (opts.minLen ?? CLUSTER_MIN_LEN)) return null;
  return { rect: [[bx0 - 1, by0 - 1], [bx1 + 1, by1 + 1]], segCount: visited.size };
}

/** The smallest symbol-sized form (extractVectorGeometry `forms`) whose bbox
 * contains the point — smallest area wins so a grille nested inside a larger
 * detail block resolves to the grille; diag > maxDiag is region-scale (title
 * borders, whole-legend blocks) and never resolves. */
export function formAt(forms, pt, opts = {}) {
  const maxDiag = opts.maxDiag ?? 400;
  let best = null, bestArea = Infinity;
  for (const f of forms || []) {
    if (pt[0] < f.x0 - 2 || pt[0] > f.x1 + 2 || pt[1] < f.y0 - 2 || pt[1] > f.y1 + 2) continue;
    if (Math.hypot(f.x1 - f.x0, f.y1 - f.y0) > maxDiag) continue;
    const area = Math.max(1, (f.x1 - f.x0) * (f.y1 - f.y0));
    if (area < bestArea || (area === bestArea && f.depth > (best ? best.depth : -1))) { best = f; bestArea = area; }
  }
  return best;
}

/** The EXACT count path. When the click lands on a stamped CAD block (a form
 * XObject), identity is the block's content hash, not geometry: every
 * placement of the same block is an instance — occluded, curve-flattened or
 * rotated to any angle alike — and a lookalike drawn as a DIFFERENT block can
 * never join the count. That is the answer to grilles counted as registers:
 * different block, different id, zero confusion. Score is 1 by construction.
 *
 * Returns the sweepSymbols result shape (+ exact/form) or null when no
 * symbol-sized form sits under the click, or the block appears only once
 * (a flattened export or a one-off — the constellation path's job). */
export function sweepStamped(forms, segs, pt, opts = {}) {
  const f = formAt(forms, pt, opts);
  if (!f) return null;
  const same = (forms || []).filter((g) => g.id === f.id);
  if (same.length < 2) return null;
  let len = 0;
  for (let k = f.i0; k < f.i1; k++) len += segLen(segs, k);
  const center = (g) => [
    Math.round(((g.x0 + g.x1) / 2) * 10) / 10,
    Math.round(((g.y0 + g.y1) / 2) * 10) / 10,
  ];
  const matches = same.filter((g) => g !== f)
    .map((g) => ({ at: center(g), score: 1, rotation: 0, mirrored: false, exact: true }));
  matches.sort((a, b) => a.at[1] - b.at[1] || a.at[0] - b.at[0]);
  return {
    exact: true,
    form: { id: f.id, count: same.length },
    seed: { segments: f.i1 - f.i0, center: center(f), length_px: Math.round(len * 10) / 10 },
    matches,
    withheld: [],
    candidates: { considered: same.length, dropped: 0 },
  };
}

/** The one-sheet sweep: fingerprint the marquee, match the same sheet,
 * suppress the seed's own location. */
export function sweepSymbols(segs, seedRect, opts = {}) {
  if (opts.engine === "v2") return v2.sweepSymbols(segs, seedRect, opts);
  const fp = fingerprintSymbol(segs, seedRect);
  const m = matchSymbol(fp, segs, { ...opts, excludeCenter: fp.center });
  return {
    seed: {
      segments: fp.segments,
      center: [Math.round(fp.center[0] * 10) / 10, Math.round(fp.center[1] * 10) / 10],
      length_px: Math.round(fp.totalLen * 10) / 10,
    },
    matches: m.matches,
    withheld: m.withheld,
    candidates: m.candidates,
  };
}

/** The cross-sheet sweep (2026-09-27): ONE fingerprint, taken where the
 * estimator (or agent) seeded it, matched on every target sheet — the
 * capability the phase-2 split above was built for and nothing drove until
 * now. Pure: the caller hands in each sheet's segments in ITS OWN image px
 * (the same frame the seed's sheet was fingerprinted in: canvas px at
 * RENDER_SCALE, or page-pt × 2 on the MCP side — the two agree by
 * construction).
 *
 *   targets  [{ key, segs }] — the seed's own sheet may be among them; it is
 *            matched with excludeCenter at the seed so the seed is never a
 *            match of itself (sourceKey names it)
 *
 * Size-true, like matchSymbol: a sheet drawn at a different scale than the
 * seed's reads as "no instance", never as a guessed resize — so a caller
 * that KNOWS the sheets' scales should say which ones differ (sheetNote).
 *
 * Returns per-sheet rows in target order plus totals:
 *   { sheets: [{ key, matches, withheld, candidates, source, error? }],
 *     totals: { matches, withheld, sheets, sheets_with_matches, dropped } }
 * A sheet with no vector linework (a scan) reports error, not zero matches —
 * "we couldn't look" and "we looked and found none" are different answers. */
export function sweepAcrossSheets(fp, targets, opts = {}) {
  const { sourceKey, ...matchOpts } = opts;
  const sheets = [];
  const totals = { matches: 0, withheld: 0, sheets: 0, sheets_with_matches: 0, dropped: 0 };
  for (const t of targets || []) {
    const source = sourceKey != null && t.key === sourceKey;
    if (!t.segs || t.segs.length < 4) {
      sheets.push({ key: t.key, matches: [], withheld: [], candidates: { considered: 0, dropped: 0 }, source,
        error: "no vector linework on this sheet (a scan, or nothing drawn) — it was not searched" });
      continue;
    }
    const m = matchSymbol(fp, t.segs, { ...matchOpts, ...(source ? { excludeCenter: fp.center } : {}) });
    // v2 only: complete:false = the work cap bit (a floor); rejected = placements a counter-example turned away
    sheets.push({ key: t.key, matches: m.matches, withheld: m.withheld, candidates: m.candidates, source,
      ...(m.complete === false ? { complete: false } : {}),
      ...(m.rejected && m.rejected.length ? { rejected: m.rejected } : {}) });
    totals.sheets++;
    totals.matches += m.matches.length;
    totals.withheld += m.withheld.length;
    totals.dropped += m.candidates.dropped;
    if (m.matches.length) totals.sheets_with_matches++;
  }
  return { sheets, totals };
}
