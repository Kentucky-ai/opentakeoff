// Node tests for the symbol-sweep engine (lib/symbolsweep.js) — synthetic-segment
// contracts: exact counts on a grid of identical clusters, rotation/mirror behind
// their options, the withheld band, tolerance behavior, decoy rejection,
// determinism, the reported work cap, and the phase-2 cross-sheet split.
//
// Ported from OpenTakeoff's symbolsweep suite, adapted to this app's bare-node
// convention (ok/eq, exit non-zero). The assertions are deliberately the SAME
// numbers as OT's: both apps run the identical engine, so a divergence here is
// a port defect and should read as one.
// Run: node scripts/test_symbolsweep.mjs   — exits non-zero on any failure.
import { sweepSymbols, fingerprintSymbol, matchSymbol, mergeProposals, sweepAcrossSheets } from "../frontend/src/lib/symbolsweep.js";

let failed = 0;
const ok = (cond, name, detail = "") => {
  if (cond) console.log(`  ✓ ${name}`);
  else { failed++; console.error(`  ✗ ${name} ${detail}`); }
};
const eq = (a, b) => JSON.stringify(a) === JSON.stringify(b);
const throws = (fn, re, name) => {
  try { fn(); failed++; console.error(`  ✗ ${name} (did not throw)`); }
  catch (e) { ok(re.test(e.message), name, e.message); }
};

// The test symbol — deliberately ASYMMETRIC under every rotation and mirror:
// a 20×20 square, ONE diagonal, and a stub off the right side. Local coords,
// y down (image space).
//   sides 4×20 = 80, diagonal ≈ 28.28, stub 14 → total ≈ 122.28
//   square ≈ 65.4% of the score; diagonal ≈ 23.1%; stub ≈ 11.4%
// The weights are load-bearing: square alone (a decoy, or a rotated copy read
// without rotations) scores 0.654 < the 0.75 floor; square + diagonal (a
// mirrored copy aliasing a rotated one through the shared anti-diagonal)
// scores 0.886 < the 0.92 bar; a broken diagonal scores 0.769 — inside the
// withheld band.
const SYMBOL = [
  [0, 0, 20, 0], [20, 0, 20, 20], [20, 20, 0, 20], [0, 20, 0, 0],  // square
  [0, 0, 20, 20],                                                   // diagonal
  [20, 10, 34, 10],                                                 // stub, +x
];

/** Place segment sets into one flat segs array. Each placement transforms the
 * local symbol: translate, optional rotation (deg CW, y-down frame) about the
 * local origin, optional mirror (x → −x) before rotation. */
function place(sets) {
  const out = [];
  for (const s of sets) {
    const th = ((s.rot ?? 0) * Math.PI) / 180;
    const c = Math.cos(th), sn = Math.sin(th);
    const tx = (x, y) => {
      const mx = s.mir ? -x : x;
      return [mx * c - y * sn + s.at[0], mx * sn + y * c + s.at[1]];
    };
    for (const [ax, ay, bx, by] of s.segs ?? SYMBOL) {
      const a = tx(ax, ay), b = tx(bx, by);
      // jitter is PER-ENDPOINT and opposing (+j / −j), never uniform — a
      // uniform shift is a translation and the sweep rightly matches it
      const j = s.jitter ?? 0;
      out.push(a[0] + j, a[1], b[0] - j, b[1]);
    }
  }
  return out;
}

const RECT = [[-5, -5], [39, 25]];   // marquee around the instance at (0,0)

console.log("grid of identical clusters");
{
  const segs = place([
    { at: [0, 0] },                     // the seed instance
    { at: [100, 0] }, { at: [200, 0] },
    { at: [100, 100] }, { at: [200, 100] }, { at: [0, 100] },
  ]);
  const r = sweepSymbols(segs, RECT);
  ok(r.seed.segments === 6, "the seed fingerprint holds all six segments", String(r.seed.segments));
  ok(r.matches.length === 5, "every instance except the seed itself", String(r.matches.length));
  ok(r.withheld.length === 0, "nothing withheld on clean copies");
  ok(r.matches.every((m) => m.score === 1 && m.rotation === 0 && !m.mirrored), "exact copies score 1.0, untransformed");
  const centers = r.matches.map((m) => [m.at[1], m.at[0]]);
  ok(eq(centers, [...centers].sort((a, b) => a[0] - b[0] || a[1] - b[1])), "deterministic reading order (y then x)");
  ok(eq(sweepSymbols(segs, RECT), r), "same input, same result, byte for byte");
}

console.log("rotation + mirror behind their options");
{
  const segs = place([
    { at: [0, 0] },
    { at: [100, 0], rot: 90 },
    { at: [200, 0], mir: true },
    { at: [300, 0] },
  ]);
  const all = sweepSymbols(segs, RECT);
  ok(all.matches.length === 3, "all three placements found", String(all.matches.length));
  ok(all.matches.filter((m) => m.rotation !== 0 && !m.mirrored).length === 1, "the rotated copy");
  ok(all.matches.filter((m) => m.mirrored).length === 1, "the mirrored copy");
  ok(all.matches.filter((m) => m.rotation === 0 && !m.mirrored).length === 1, "the plain translation");
  ok(all.withheld.length === 0, "symmetry shadows of matched instances are suppressed, never listed as questions");

  const noRot = sweepSymbols(segs, RECT, { rotations: false, mirror: false });
  ok(noRot.matches.length === 1, "translation only when both are off", String(noRot.matches.length));
  // the rotated/mirrored instances share the square + nothing else usable:
  // 80/116.28 ≈ 0.688 < scoreLow, so they are ignored, not withheld
  ok(noRot.withheld.length === 0, "0.688 readings are ignored, not withheld");

  const mirOnly = sweepSymbols(segs, RECT, { rotations: false, mirror: true });
  ok(mirOnly.matches.length === 2, "translation + mirror, no rotation", String(mirOnly.matches.length));
  // the rotated copy seen through the mirror transform shares square +
  // anti-diagonal (0.886): an honest near-match, REPORTED as withheld
  ok(mirOnly.withheld.length === 1, "the 0.886 aliasing reading is reported");
  ok(mirOnly.withheld[0].score < 0.92 && mirOnly.withheld[0].score >= 0.75, "…and sits inside the band");
}

console.log("the withheld band");
{
  const perturbed = SYMBOL.map((s, i) => (i === 4 ? [0, 0, 26, 20] : s));   // diagonal endpoint off by 6px
  const segs = place([
    { at: [0, 0] },
    { at: [100, 0] },                       // clean → match
    { at: [200, 0], segs: perturbed },      // diagonal broken → ≈ 0.757 → withheld
  ]);
  const r = sweepSymbols(segs, RECT);
  ok(r.matches.length === 1, "the clean copy commits");
  ok(r.withheld.length === 1, "the perturbed copy is a question, not a count");
  const w = r.withheld[0];
  ok(w.score >= 0.75 && w.score < 0.92, `withheld band: ${w.score}`);
  ok(/commit bar/.test(w.reason), "the reason states the bar it missed");
  ok(Math.abs(w.at[0] - 200 - 11.95) < 3, "reported where the near-miss sits", String(w.at[0]));
}

console.log("tolerance");
{
  const segs = place([
    { at: [0, 0] },
    { at: [100, 0], jitter: 0.7 },   // endpoints off ±0.7px — inside the 2px ball
    { at: [200, 0], jitter: 5 },     // endpoints off ±5px — outside it
  ]);
  const tight = sweepSymbols(segs, RECT);   // default tol 2
  ok(tight.matches.length === 1, "0.7px jitter matches at tol 2", String(tight.matches.length));
  ok(tight.matches[0].at[0] < 150, "…and it's the near one");
  const wide = sweepSymbols(segs, RECT, { tolPx: 8 });
  ok(wide.matches.length === 2, "5px jitter matches once the tolerance says so", String(wide.matches.length));
}

console.log("decoy rejection");
{
  const squareOnly = SYMBOL.slice(0, 4);
  const segs = place([
    { at: [0, 0] },
    { at: [100, 0] },
    { at: [200, 0], segs: squareOnly },   // the square without diagonal/stub: ≈ 0.688
  ]);
  const r = sweepSymbols(segs, RECT);
  ok(r.matches.length === 1, "the decoy is not counted");
  ok(r.withheld.length === 0, "0.688 is below the withhold floor — not the symbol, not a near-miss");
}

console.log("the work cap is disclosed");
{
  const segs = place(Array.from({ length: 40 }, (_, i) => ({ at: [i * 50, 0] })));
  const r = sweepSymbols(segs, RECT, { maxCandidates: 10 });
  ok(r.candidates.considered === 10, "the cap is honored", String(r.candidates.considered));
  ok(r.candidates.dropped > 0, "overflow is counted, never silent", String(r.candidates.dropped));
  const full = sweepSymbols(segs, RECT);
  ok(full.candidates.dropped === 0, "an uncapped run drops nothing");
  ok(full.matches.length === 39, "and finds every instance but the seed", String(full.matches.length));
}

console.log("instructive refusals");
{
  const segs = place([{ at: [0, 0] }]);
  throws(() => sweepSymbols(segs, [[500, 500], [600, 600]]), /fully inside the seed rect/,
    "an empty marquee refuses with instruction, not a crash");
  throws(() => sweepSymbols(segs, [[-5, -5], [10, 10]]), /fully inside the seed rect/,
    "a rect edge slicing the symbol is the same refusal — crossing segments aren't the symbol");
}

console.log("cross-sheet (the fingerprint/match split)");
{
  // the "detail sheet": one instance, plus unrelated linework
  const detail = place([{ at: [400, 300] }]);
  detail.push(0, 0, 700, 0, 700, 0, 700, 500);   // border runs, never the symbol
  const fp = fingerprintSymbol(detail, [[395, 295], [439, 325]]);
  ok(fp.segments === 6, "the detail-sheet fingerprint ignores the border runs", String(fp.segments));
  ok(Math.abs(fp.center[0] - 411.95) < 0.1 && Math.abs(fp.center[1] - 310) < 0.1, "centroid is source-sheet px");

  // the "plan sheet": three instances, one rotated — different array entirely
  const plan = place([{ at: [50, 50] }, { at: [250, 50] }, { at: [100, 200], rot: 90 }]);
  const r = matchSymbol(fp, plan);
  ok(r.matches.length === 3, "no seed on this sheet — every instance counts", String(r.matches.length));
  ok(r.matches.filter((m) => m.rotation !== 0).length === 1, "including the rotated one");
  ok(r.matches.every((m) => m.score === 1), "all exact");
  ok(eq(matchSymbol(fp, plan), r), "same fingerprint, same sheet, same result");
}

console.log("seed suppression + composition");
{
  const segs = place([{ at: [0, 0] }, { at: [100, 0] }]);
  const fp = fingerprintSymbol(segs, RECT);
  ok(matchSymbol(fp, segs).matches.length === 2, "no exclusion: the seed instance matches itself at 1.0");
  ok(matchSymbol(fp, segs, { excludeCenter: fp.center }).matches.length === 1, "excluded: only the other instance");

  const s2 = place([{ at: [0, 0] }, { at: [100, 0] }, { at: [200, 100], rot: 180 }]);
  const f2 = fingerprintSymbol(s2, RECT);
  const composed = matchSymbol(f2, s2, { excludeCenter: f2.center });
  const whole = sweepSymbols(s2, RECT);
  ok(eq(whole.matches, composed.matches) && eq(whole.withheld, composed.withheld) && eq(whole.candidates, composed.candidates),
    "sweepSymbols is exactly fingerprint + match with the seed excluded");
}

console.log("seed diagnostics");
{
  const segs = place([{ at: [0, 0] }, { at: [100, 0] }]);
  const r = sweepSymbols(segs, RECT);
  ok(Math.abs(r.seed.center[0] - 11.95) < 0.1, `length-weighted centroid x: ${r.seed.center[0]}`);
  ok(Math.abs(r.seed.center[1] - 10.0) < 0.1, "…and y");
  ok(Math.abs(r.seed.length_px - 122.3) < 0.2, `total seed length: ${r.seed.length_px}`);
  ok(Math.abs(r.matches[0].at[0] - 111.95) < 0.1, "a match center is the same construction, translated");
}

// ── coalesce (OT #293/#294): one physical placement, one row ────────────────
// The proposal dedupe keeps walking semantics (an entry follows the best
// proposal of its neighborhood), and the walk could end with two entries on
// the same peak — measured on a real plumbing sheet as one floor drain
// committed twice, 0.2 px apart. The failure is a property of proposal ORDER,
// which drawn-ink fixtures cannot pin deterministically — so the mechanism
// test drives mergeProposals directly with the choreographed chain, then the
// sweep-level tests lock the invariant on ink, including the adjacency case
// the first OT fix attempt got wrong (abutting tiles closer than half a
// symbol diagonal must all count).
console.log("coalesce: mergeProposals invariant (OT #293)");
{
  const P = (x, y, score, xf = 0) => ({ at: [x, y], score, xf, rotation: 0, mirrored: false });

  // The choreography that reproduces the measured pair. mergeR = 4:
  //   A (0,0) 0.930 seeds K1 · D (7.6,0) 0.926 seeds K2 (7.6 from K1)
  //   B (3.8,0) 0.940 walks K1 to 3.8 · C (7.4,0) 0.950 walks K1 to 7.4
  // Old behavior: K1 at (7.4, 0.950), K2 at (7.6, 0.926) — one drain, twice.
  const out = mergeProposals([P(0, 0, 0.93), P(7.6, 0, 0.926), P(3.8, 0, 0.94), P(7.4, 0, 0.95)], 4);
  ok(out.length === 1, `a migration chain leaves one entry on one peak (got ${out.length})`);
  ok(out[0]?.score === 0.95, "and the entry is the peak's best reading");

  const two = mergeProposals([P(0, 0, 0.95), P(30, 0, 0.93)], 4);
  ok(two.length === 2, "distinct placements beyond the radius are never collapsed");

  const tie = mergeProposals([P(0, 0, 0.95, 3), P(1, 0, 0.95, 1)], 4);
  ok(tie[0].xf === 1, "score tie breaks to the earliest transform");

  // A plateau chain along a line — the worst case for walkers.
  const chain = Array.from({ length: 20 }, (_, i) => P(i * 3, 0, 0.9 + i * 0.001));
  for (const mergeR of [4, 6, 8]) {
    const o = mergeProposals(chain, mergeR);
    let bad = null;
    for (let i = 0; i < o.length; i++) for (let j = i + 1; j < o.length; j++) {
      const d = Math.hypot(o[i].at[0] - o[j].at[0], o[i].at[1] - o[j].at[1]);
      if (d <= mergeR) bad = `${i},${j} at ${d.toFixed(1)}px`;
    }
    ok(!bad, `every output pair separated by more than mergeR ${mergeR}`, bad || "");
  }
}

console.log("coalesce: the invariant holds on ink, and adjacency survives");
{
  const lcg = (seed) => { let s = seed >>> 0; return () => ((s = (s * 1664525 + 1013904223) >>> 0) / 2 ** 32); };
  // A drain the way real plumbing sheets draw one: a 24-gon "circle" (radius
  // 12) plus a cross — 26 short segments, dozens of usable anchor pairs.
  const DRAIN = [];
  for (let i = 0; i < 24; i++) {
    const a = (i / 24) * 2 * Math.PI, b = ((i + 1) / 24) * 2 * Math.PI;
    DRAIN.push([12 * Math.cos(a), 12 * Math.sin(a), 12 * Math.cos(b), 12 * Math.sin(b)]);
  }
  DRAIN.push([-8, 0, 8, 0], [0, -8, 0, 8]);

  const rnd = lcg(293);
  const segs = [];
  const place = (ox, oy, jitter = 0) => {
    for (const [ax, ay, bx, by] of DRAIN) {
      const j = () => (rnd() - 0.5) * 2 * jitter;
      segs.push(ax + ox + j(), ay + oy + j(), bx + ox + j(), by + oy + j());
    }
  };
  place(100, 100);                          // the seed — clean
  const instances = [[300, 100], [500, 100], [100, 300], [300, 300], [500, 300]];
  for (const [x, y] of instances) place(x, y, 0.8);   // drafting jitter inside tol 2

  const res = sweepSymbols(segs, [[86, 86], [114, 114]]);
  for (const [x, y] of instances) {
    ok(res.matches.some((m) => Math.hypot(m.at[0] - x, m.at[1] - y) < 8), `the instance at ${x},${y} is counted`);
  }
  ok(res.matches.length === instances.length, `one row per drawn instance (got ${res.matches.length})`);
  {
    let bad = null;
    for (let i = 0; i < res.matches.length; i++) for (let j = i + 1; j < res.matches.length; j++) {
      const d = Math.hypot(res.matches[i].at[0] - res.matches[j].at[0], res.matches[i].at[1] - res.matches[j].at[1]);
      if (d <= 4) bad = `rows ${i},${j} at ${d.toFixed(1)}px`;
    }
    ok(!bad, "matches pairwise separated by more than mergeR", bad || "");
  }

  // A 2×4-visible tile lattice: neighbors sit one tile-height apart — CLOSER
  // than half the symbol diagonal (~28), which is why the coalesce radius must
  // be mergeR and never suppressR. Orientation pinned: on a lattice,
  // rotation/mirror freedom mints extra legitimate readings off shared edges.
  // The seed's own orthogonal neighbors sit inside the seed-shadow radius and
  // may be suppressed (pre-existing excludeCenter behavior, not this fix) —
  // the assertion is on the SIX far tiles, incl. vertical pairs 25 px apart.
  const TW = 50, TH = 25;
  const tiles = [];
  for (let r = 0; r < 3; r++) for (let c = 0; c < 3; c++) {
    const x = c * TW, y = r * TH;
    tiles.push(x, y, x + TW, y, x + TW, y, x + TW, y + TH, x + TW, y + TH, x, y + TH, x, y + TH, x, y);
    tiles.push(x, y, x + TW, y + TH);       // a diagonal so the tile isn't a bare rect
  }
  const lat = sweepSymbols(tiles, [[-2, -2], [TW + 2, TH + 2]], { rotations: false, mirror: false });
  for (const [c, r] of [[2, 0], [1, 1], [2, 1], [0, 2], [1, 2], [2, 2]]) {
    const cx = c * TW + TW / 2, cy = r * TH + TH / 2;
    ok(lat.matches.some((m) => Math.hypot(m.at[0] - cx, m.at[1] - cy) < 8),
      `the tile at column ${c}, row ${r} is counted — adjacency survives the coalesce`);
  }
}

console.log("cross-sheet sweep (sweepAcrossSheets — count on all sheets)");
{
  // Sheet A carries the seed + 2 copies; sheet B carries 4 (one rotated, one
  // mirrored) INCLUDING one at the seed's own coordinates — on another sheet
  // that is a real instance, not the seed; sheet C is a scan (no linework);
  // sheet D draws the same symbol at twice the size (an enlarged detail).
  const A = place([{ at: [0, 0] }, { at: [100, 0] }, { at: [200, 40] }]);
  const B = place([{ at: [0, 0] }, { at: [300, 0] }, { at: [300, 200], rot: 90 }, { at: [500, 500], mir: true }]);
  const big = SYMBOL.map((sg) => sg.map((v) => v * 2));
  const D = place([{ at: [50, 50], segs: big }, { at: [400, 50], segs: big }]);
  const fp = fingerprintSymbol(A, RECT);
  const r = sweepAcrossSheets(fp, [
    { key: "A", segs: A }, { key: "B", segs: B }, { key: "C", segs: [] }, { key: "D", segs: D },
  ], { sourceKey: "A" });
  const by = Object.fromEntries(r.sheets.map((s) => [s.key, s]));
  ok(by.A.matches.length === 2 && by.A.source, "the seed's sheet: its two copies, never the seed itself", String(by.A.matches.length));
  ok(by.B.matches.length === 4 && !by.B.source, "another sheet: all four, incl. one at the seed's coordinates", String(by.B.matches.length));
  ok(by.B.matches.some((m) => m.rotation === 90) && by.B.matches.some((m) => m.mirrored), "rotation and mirror carry across sheets");
  ok(!!by.C.error && by.C.matches.length === 0, "a scan says it was NOT searched — not 'zero found'");
  ok(by.D.matches.length === 0 && by.D.withheld.length === 0, "size-true: an enlarged drawing is not guessed into the count");
  ok(eq(r.totals, { matches: 6, withheld: 0, sheets: 3, sheets_with_matches: 2, dropped: 0 }), "totals add up over searched sheets", JSON.stringify(r.totals));
  ok(eq(r.sheets.map((s) => s.key), ["A", "B", "C", "D"]), "rows come back in target order");
  // the one-sheet path and the cross-sheet path agree on the seed's own sheet
  const one = sweepSymbols(A, RECT);
  ok(eq(one.matches, by.A.matches), "source-sheet row == sweepSymbols on that sheet, byte for byte");
  ok(eq(sweepAcrossSheets(fp, [{ key: "A", segs: A }, { key: "B", segs: B }], { sourceKey: "A" }).sheets[1], by.B),
    "deterministic per sheet, independent of which other sheets ride along");
  // no sourceKey (the seed came from a legend/detail sheet not in the target set): nothing is excluded
  const noSrc = sweepAcrossSheets(fp, [{ key: "A", segs: A }]);
  ok(noSrc.sheets[0].matches.length === 3, "without a source sheet the seed's own instance counts like any other", String(noSrc.sheets[0].matches.length));
}

console.log(failed ? `\n${failed} FAILED` : "\nall passed");
process.exit(failed ? 1 : 0);
