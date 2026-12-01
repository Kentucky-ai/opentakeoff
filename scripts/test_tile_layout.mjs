// THE TILE JOB (frontend/src/lib/tile/tileJob.js): Kevin Murphy's OpenTakeoff tile engine, ported,
// plugged into this app's conditions, the #367 wall model and the #365 waste ladder. Kevin's own tests
// run in scripts/test_tile_kevin.mjs; these pin what Premium adds. Hand-built geometry only — no
// client data in the repo (see docs/reviews/tile-layout/).
import assert from "node:assert/strict";
import {
  seedTileSetup, resolveTileSetup, isLayoutOn, figureTileJob, searchOrigin, layoutScore, parseTileSize, laidPieces,
  clearOriginMemo, tileJobSig, measuredSfByCond, tileRoomsFromShapes, TILE_PATTERNS, tileLayout3d, cornerModeOf,
} from "../frontend/src/lib/tile/tileJob.js";
import { optimizeOrigin } from "../frontend/src/lib/tile/tileGeometry/optimize.js";
import { solveTileLayout } from "../frontend/src/lib/tile/tileSolve.js";
import { buildWallModel, wallModelPayload } from "../frontend/src/lib/wallModel.js";
import { wallElevationSvg } from "../frontend/src/lib/wallElevationSvg.js";
import { wasteSourceOf } from "../frontend/src/lib/waste.js";
import { conditionFingerprint } from "../frontend/src/lib/dirty.js";
import { piecePolygon } from "../frontend/src/lib/scene3dTile.js";
import { getPattern, layoutWarning } from "../frontend/src/lib/tile/tilePatterns/index.js";

let n = 0;
const ok = (c, m) => { assert.ok(c, m); n++; };
const eq = (a, b, m) => { assert.deepEqual(a, b, m); n++; };
const near = (a, b, m, tol = 0.011) => { assert.ok(Math.abs(a - b) <= tol, `${m}: ${a} vs ${b}`); n++; };
const P = (x, y) => ({ x, y });
const cond = (id, extra = {}) => ({ id, finish_tag: id.toUpperCase(), flooring_type: "porcelain", multiplier: 1,
  buildup: [{ role: "finish", item: "Porcelain 12x24", unit: "sf", waste_pct: 0.08, waste_src: "company" }], ...extra });
const optIn = (c, over = {}) => ({ ...c, tile_setup: { ...seedTileSetup(c).tile_setup, ...over } });
const rect = (w, h) => [[0, 0], [w, 0], [w, h], [0, h]];

// ── opt-in: nothing lays unless the condition says so (Kevin's P1 seeded CT-1 default-on) ──────
{
  const c = cond("ct1");
  eq(isLayoutOn(c), false, "no tile_setup → off");
  const job = figureTileJob({ conditions: [c], rooms: [{ id: "r", condId: "ct1", ring: rect(10, 10), copies: 1 }] });
  eq([job.regions.length, job.plans.length, Object.keys(job.byCond).length], [0, 0, 0], "an unopted condition is not laid, planned or reported");
  const off = optIn(c, { enabled: false });
  eq(isLayoutOn(off), false, "enabled:false is off (the canvas never clears the setup)");
  eq(figureTileJob({ conditions: [off], rooms: [{ id: "r", condId: "ct1", ring: rect(10, 10), copies: 1 }] }).regions.length, 0, "off lays nothing");
}

// ── inputs from the documents: size / joint / pattern with sources; the rest carried + a Decision ──
{
  eq(parseTileSize("Porcelain 12x24 rectified"), { w_in: 12, h_in: 24, quote: "12x24" }, "row text size");
  eq(parseTileSize('17 11/16" x 35 13/32"').w_in, 17.6875, "fractional calibrated size");
  ok(parseTileSize('7 9/8" x 24"').refused, "an impossible fraction is refused, not read as 8 1/8");
  eq(parseTileSize("60 x 60 cm").w_in, 23.622, "metric");
  eq(parseTileSize("600x600mm").w_in, 23.622, "a stated mm is honoured");
  eq(parseTileSize("600x600"), { refused: true, reason: "unit", quote: "600x600" }, "a bare 600x600 is asked about, not read as a 50 ft tile");
  ok(parseTileSize("300 x 600").refused && parseTileSize("24x120").refused, "a bare side over 8 ft is not a tile in inches");
  eq(parseTileSize("24x48").h_in, 48, "24x48 inches is a real size");
  eq(parseTileSize("3/8 x 12 x 24"), { w_in: 12, h_in: 24, quote: "3/8 x 12 x 24" }, "a leading thickness is dropped");
  eq(parseTileSize("12x24x3/8").h_in, 24, "a trailing thickness never mattered");
  {
    const c = cond("m", { buildup: [{ role: "finish", item: "Porcelain 600x600 rectified", unit: "sf" }] });
    const seeded = seedTileSetup(c);
    eq([seeded.missing, seeded.tile_setup.skus.length, seeded.tile_setup.sources.size.status, seeded.tile_setup.sources.size.reason], [["size"], 0, "refused", "unit"], "the setup asks for a size instead of laying a 50 ft tile");
    ok(resolveTileSetup({ ...c, tile_setup: seeded.tile_setup }).chips.some((x) => /no unit stated/.test(x.text)), "the chip says why");
  }
  const fromSpec = seedTileSetup(cond("t", { tile_spec: {
    nominal: { value: { w_in: 12, h_in: 24 }, status: "stated", cite: { ref: "A801 · T-1", quote: '12" x 24"' } },
    joint_in: { value: 0.0625, status: "stated", cite: { ref: "09 30 00 3.3", quote: '1/16" joint' } },
    pattern: { value: "brick_33", status: "stated", cite: { ref: "A801 · T-1", quote: "1/3 offset" } } } })).tile_setup;
  eq([fromSpec.joint.width_in, fromSpec.pattern, fromSpec.sources.joint.status, fromSpec.sources.size.cite.ref], [0.0625, "brick_33", "stated", "A801 · T-1"], "tile_spec seeds with its cites");
  eq([fromSpec.skus[0].w_in, fromSpec.skus[0].h_in], [24, 12], "w is the long side, laid along x / U");
  const vert = seedTileSetup(cond("v", { buildup: [{ role: "finish", item: "City Walk 12x24 vertical offset", unit: "sf" }] })).tile_setup;
  eq([vert.pattern, vert.orientation, vert.sources.pattern.kind], ["brick_50", "vertical", "offset_fraction"], "'vertical offset' on the row → 1/2 offset CARRIED (no fraction stated), long side up the wall");
  const vj = figureTileJob({ conditions: [{ ...cond("v"), tile_setup: vert }], rooms: [{ id: "r", condId: "v", sheet: "s", ring: rect(6, 6), copies: 1, vertsNorm: [[0.1, 0.1], [0.2, 0.2]] }] });
  const off = vj.decisions.find((d) => d.kind === "offset");
  ok(off && /ANSI A108\.02/.test(off.body.context) && off.body.options[0].label === "1/2 offset (carried)", "an unstated offset fraction on a 24\" tile raises the offset Decision (ANSI large-format note)");
  const half = seedTileSetup(cond("h", { buildup: [{ role: "finish", item: "12x24 1/3 offset", unit: "sf" }] })).tile_setup;
  eq([half.pattern, half.sources.pattern.status], ["brick_33", "stated"], "a stated fraction is stated");
  const bare = seedTileSetup(cond("b")).tile_setup;
  eq([bare.joint.width_in, bare.sources.joint.status, bare.sources.pattern.status], [0.125, "assumed", "assumed"], "no joint, no pattern → 1/8\" + straight, CARRIED");
  const job = figureTileJob({ conditions: [optIn(cond("b"))], rooms: [{ id: "r", condId: "b", sheet: "s", ring: rect(10, 10), copies: 1, vertsNorm: [[0.1, 0.1], [0.2, 0.1], [0.2, 0.2]] }] });
  const kinds = job.decisions.map((d) => d.kind).sort();
  eq(kinds, ["joint", "pattern"], "an assumed joint and an assumed pattern each raise a Decision");
  const jd = job.decisions.find((d) => d.kind === "joint").body;
  eq([jd.recommended, jd.carried, jd.options[0].label], ["A", "A", "1/8\" joint (carried)"], "joint Decision: A = 1/8\" carried");
  ok(jd.citations.length && jd.citations[0].bbox_norm.length === 4, "the Decision cites the traced room (#357 refuses an uncited question)");
  eq(figureTileJob({ conditions: [optIn(cond("s"), { sources: { joint: { status: "stated" }, pattern: { status: "stated" } } })], rooms: [{ id: "r", condId: "s", ring: rect(10, 10), copies: 1 }] }).decisions.length, 0,
    "stated joint + pattern → no Decision");
  const nosize = seedTileSetup(cond("n", { buildup: [{ role: "finish", item: "Porcelain tile", unit: "sf" }] }));
  eq([nosize.missing, nosize.tile_setup.skus.length], [["size"], 0], "no size anywhere → none invented; the panel asks");
  const r = resolveTileSetup({ tile_setup: nosize.tile_setup });
  eq([r.setup, r.errors[0].code], [null, "size"], "a setup without a size is an error chip, not a layout");
}

// ── no crash path: an unknown pattern is an error on that condition; the job goes on ────────────
{
  const bad = optIn(cond("x"), { pattern: "versailles" });
  const good = optIn(cond("g"));
  let job;
  assert.doesNotThrow(() => { job = figureTileJob({ conditions: [bad, good], rooms: [{ id: "a", condId: "x", ring: rect(8, 8), copies: 1 }, { id: "b", condId: "g", ring: rect(8, 8), copies: 1 }] }); });
  n++;
  eq(job.byCond.x.errors[0].code, "unknown_pattern", "unknown pattern → error chip");
  eq(job.plans.find((p) => p.cond_ids[0] === "x").state, "error", "…and its plan says error (the line prices the net + its %)");
  eq(job.plans.find((p) => p.cond_ids[0] === "g").state, "figured", "the other condition still lays");
  ok(!TILE_PATTERNS.versailles && TILE_PATTERNS.herringbone, "the pattern list is the engine's generators");
  const ring = [[0, 0], [5, 0], [0, 5], [5, 5]];   // a bowtie
  const bj = figureTileJob({ conditions: [good], rooms: [{ id: "bow", condId: "g", ring, copies: 1 }] });
  ok(bj.regions.length === 1, "a self-intersecting room does not throw (Kevin's makeValid + the job guard)");
}

// ── the layout is the waste: whole tiles, no ×1.15 × 1.05 margin stack ──────────────────────────
{
  clearOriginMemo();
  // 8' × 6' at 12×24 with 0 joint, start full: exactly 24 tiles, 0 cuts, 0% waste
  const c = optIn(cond("f"), { joint: { width_in: 0 }, edge_strategy: "start_full" });
  const job = figureTileJob({ conditions: [c], rooms: [{ id: "r", condId: "f", ring: rect(8, 6), copies: 3, areaSf: 48 }], measuredByCond: { f: 144 } });
  const p = job.byCond.f.primary;
  eq([p.full, p.cut, p.whole, p.wastePct], [72, 0, 72, 0], "an exact fit orders exactly (Kevin's order would buy 24×3 ×1.15 ×1.05 = 87)");
  eq(job.plans[0].measured_sf, 144, "the plan carries the SF the commit books (×N)");
  eq(p.cutWastePct, 0, "cut waste 0 on an exact fit (joints netted out)");
  const j8 = figureTileJob({ conditions: [optIn(cond("f"), { edge_strategy: "start_full" })], rooms: [{ id: "r", condId: "f", ring: rect(8, 6), copies: 1 }] }).byCond.f.primary;
  ok(j8.wastePct < j8.cutWastePct, `with a 1/8" joint the order-over-net (${(j8.wastePct * 100).toFixed(1)}%) understates the cut waste (${(j8.cutWastePct * 100).toFixed(1)}%) — both are shown`);
  // a cut row: 8' × 6'-4.8" → a 4.8" top course of cuts; each tile yields two (12 − 4.8 − ⅛ kerf ≥ 4.8)
  const job2 = figureTileJob({ conditions: [c], rooms: [{ id: "r", condId: "f", ring: rect(8, 6.4), copies: 1 }] });
  const p2 = job2.byCond.f.primary;
  eq([p2.full, p2.cut, p2.whole], [24, 4, 26], "4 cuts of 4.8\": offcut reuse cuts two from each of 2 tiles");
  near(p2.wastePct, 26 * 2 / 51.2 - 1, "waste = tiles bought ÷ laid net − 1", 1e-4);
  // …but a 6" course cannot: 12 − 6 − ⅛ kerf < 6 — the kerf is honored, the reuse is never claimed
  const p3 = figureTileJob({ conditions: [c], rooms: [{ id: "r", condId: "f", ring: rect(8, 6.5), copies: 1 }] }).byCond.f.primary;
  eq([p3.cut, p3.whole], [4, 28], "half-tile cuts cannot share a tile once the saw kerf is taken");
}

// ── NO cartons until the vendor quote : tiles + SF only, and nothing asks ──
{
  const c = optIn(cond("k", { buildup: [{ role: "finish", item: "Porcelain 12x24", unit: "carton", coverage: 15.5 }] }));
  const job = figureTileJob({ conditions: [c], rooms: [{ id: "r", condId: "k", ring: rect(20, 10), copies: 1 }] });
  const prod = Object.values(job.products)[0];
  eq([prod.cartons, prod.carton, prod.cartonNote], [undefined, undefined, undefined], "a carton row's coverage is not turned into a carton count");
  ok(prod.whole > 0 && prod.orderSf > 0, "the order is tiles and SF");
  ok(!/carton/i.test(JSON.stringify(job)), "no carton count and no 'carton size needed' anywhere in the job");
  ok(!/carton/i.test(JSON.stringify(job.plans)), "…nor in the plan the commit books");
}

// ── offcut reuse: per room by default, across the job on request, never below the pieces laid ────
{
  const base = optIn(cond("r1"), { edge_strategy: "start_full", origin: [0, 0], joint: { width_in: 0 } });
  const rooms = [{ id: "a", condId: "r1", ring: rect(7.5, 5), copies: 1 }, { id: "b", condId: "r1", ring: rect(6.4, 5), copies: 1 }];
  const room = figureTileJob({ conditions: [base], rooms }).byCond.r1.primary;
  const job = figureTileJob({ conditions: [{ ...base, tile_setup: { ...base.tile_setup, reuse: { scope: "job" } } }], rooms }).byCond.r1.primary;
  const none = figureTileJob({ conditions: [{ ...base, tile_setup: { ...base.tile_setup, reuse: { scope: "none" } } }], rooms }).byCond.r1.primary;
  ok(none.whole >= room.whole && room.whole >= job.whole, `no reuse ${none.whole} ≥ room ${room.whole} ≥ job ${job.whole}`);
  ok(job.whole < room.whole, "room a's 18\" cuts leave 5⅞\" offcuts that serve room b's 4.8\" cuts only with job-wide reuse");
  const area = 7.5 * 5 + 6.4 * 5;
  ok(job.whole * 2 >= area - 1e-6, "never fewer tiles than the laid area needs");
}

// ── perf: the balanced origin search stays under ~200 ms on a real-sized room, memo on repeat ───
{
  clearOriginMemo();
  const ring = [[0, 0], [40, 0], [40, 12], [46, 12], [46, 30], [30, 30], [30, 36], [12, 36], [12, 28], [4, 28], [4, 20], [0, 20], [0, 10]];
  const holes = [[[20, 15], [21.5, 15], [21.5, 16.5], [20, 16.5]]];
  const ts = optIn(cond("p")).tile_setup;
  searchOrigin(ts, [[0, 0], [3, 0], [3, 3], [0, 3]], []);                  // JIT warm-up
  // The bound is wall-clock, and a shared CI runner (or a backend suite running beside this one) is several times slower than
  // an idle laptop. So each run is timed beside a calibration loop measured in the same process at the same moment, and judged
  // against the budget scaled by how much slower the machine is right then; the verdict is the MEDIAN of N runs, so one noisy
  // moment cannot fail it. A layout that really got slower moves the search time and not the calibration, and still fails.
  const calibrate = () => { let x = 0; const t = performance.now(); for (let i = 1; i < 1e6; i++) x += Math.sqrt(i) * Math.sin(i); if (x === 42) console.log(); return performance.now() - t; };
  const CALIBRATION_IDLE_MS = 62;   // the loop on an idle machine (measured: 59–68 ms)
  const RUNS = 7;
  const runs = [];
  let mine = null;
  for (let r = 0; r < RUNS; r++) {
    clearOriginMemo();
    const c0 = calibrate();
    const t0 = performance.now(); mine = searchOrigin(ts, ring, holes); const ms = performance.now() - t0;
    const c1 = calibrate();
    const slow = Math.max(1, Math.max(c0, c1) / CALIBRATION_IDLE_MS);
    runs.push({ ms, slow, budgetHit: !!mine.budgetHit, scaled: ms / slow });
  }
  const med = (a) => [...a].sort((x, y) => x - y)[Math.floor(a.length / 2)];
  const ms = med(runs.map((x) => x.scaled)), rawMs = med(runs.map((x) => x.ms));
  const hit = runs.filter((x) => x.budgetHit).length > RUNS / 2;
  clearOriginMemo(); mine = searchOrigin(ts, ring, holes);               // the memo test below needs a fresh, cached search
  const t1 = performance.now(); const kev = optimizeOrigin({ tile_setup: ts, ring_ft: ring, holes_ft: holes }); const kms = performance.now() - t1;
  const box = { minX: 0, minY: 0, maxX: 46, maxY: 36 };
  const sc = (o) => layoutScore(solveTileLayout({ tile_setup: { ...ts, origin: o }, ring_ft: ring, holes_ft: holes }).classified, box);
  // wall-clock: the search stops BEFORE a solve that would run past its 180 ms budget (a CI runner is
  // ~3× slower than a laptop, so the absolute bound is the budget contract, and the speed-up is a ratio)
  ok(ms < 200 + 1e-9 || (hit && ms < 230), `13-vertex 1,358 SF room, 12×24 grid: median ${Math.round(ms)} ms machine-adjusted (${Math.round(rawMs)} ms raw, runs ${runs.map((x) => Math.round(x.ms) + "@" + x.slow.toFixed(1) + "×").join(" ")}; budget 180 ms); Kevin's full grid ${Math.round(kms)} ms`);
  ok(rawMs * 3 < kms * Math.max(1, med(runs.map((x) => x.slow))), `at least 3× faster than Kevin's exhaustive search (${Math.round(rawMs)} vs ${Math.round(kms)} ms)`);
  ok(sc(mine.origin).slivers <= sc(kev.origin).slivers, "no more slivers than Kevin's exhaustive search");
  ok(sc(mine.origin).score <= sc(kev.origin).score + 1e-6, `score ${sc(mine.origin).score.toFixed(1)} ≤ Kevin's ${sc(kev.origin).score.toFixed(1)}`);
  const again = searchOrigin(ts, ring, holes);
  eq([again.memo, again.solves], [true, 0], "a repeat (reload, unrelated edit) never searches again");
}

// ── walls: the #367 wall model's faces → strips; wrap cuts a tile at each corner ─────────────────
const tub = (extra = {}) => {
  const c = { id: "wt", finish_tag: "WT-TUB", flooring_type: "porcelain", labor_class: "wall", multiplier: 2, wall_top: "exposed",
    buildup: [{ role: "finish", item: "Porcelain 12x24 vertical offset", unit: "sf" }], ...extra };
  return { ...c, tile_setup: seedTileSetup(c).tile_setup };
};
const alcove = (wall = {}) => {
  const pts = [P(32 / 12, 0), P(0, 0), P(0, 5), P(32 / 12, 5)];
  return { id: "run1", condId: "wt", sheet: "s", pts, heightFt: 70 / 12, wall: { bottom: "tub", ...wall }, label: "tub surround", areaSf: 0, vertsNorm: pts.map((p) => [p.x / 50, p.y / 50]) };
};
{
  const c = tub();
  const pay = wallModelPayload(buildWallModel({ runs: [alcove()], conditions: [c] }));
  eq(pay.walls[0].joints.map((j) => j.kind), ["inside", "inside"], "the surround's two corners read inside (tiled inside its U)");
  const job = figureTileJob({ conditions: [c], wall: pay });
  const r = job.regions[0];
  eq([r.kind, r.mode, r.strip.faceIds.length, r.copies], ["wall", "wrap", 3, 2], "one strip across the three faces, ×2 units");
  ok(r.foldCuts > 0 && r.counts.corner >= r.foldCuts, "tiles straddling a fold are cut there (one tile, both pieces)");
  near(r.netSf, (32 / 12 * 2 + 5) * 70 / 12, "laid net = strip area", 0.01);
  const vPieces = r.pieces.filter((p) => Math.abs(Math.sin(p.rot)) > 0.9).length;
  eq(vPieces, r.pieces.length, "vertical orientation: every tile's long side runs up the wall");
  ok(r.pieces.some((p) => p.cls === "cut" && p.cut_in && Math.max(...p.cut_in) > 21.5 && Math.max(...p.cut_in) < 21.76), "full columns end in a ~21¾\" top cut (70\" − 2 × 24⅛\" pitch)");
  const resetJob = figureTileJob({ conditions: [{ ...c, tile_setup: { ...c.tile_setup, wall_corner_mode: "reset" } }], wall: pay });
  const reset = resetJob.regions[0];
  eq([reset.mode, reset.foldCuts], ["reset", 0], "reset lays each face on its own (no fold cuts)");
  // CORNERS ARE AN OPTION: wrap carried, each wall on its own a select away,
  // BOTH wastes on the condition, and a run's own option overrides its condition's
  eq([c.tile_setup.wall_corner_mode, c.tile_setup.sources.corners.status], ["wrap", "carried"], "seeded: wrap the pattern around corners, carried");
  eq(seedTileSetup({ ...cond("hb"), buildup: [{ role: "finish", item: "Porcelain 3x12 herringbone", unit: "sf" }] }).tile_setup.wall_corner_mode, "wrap", "wrap is carried for every pattern (the option is the estimator's)");
  const cw = job.byCond.wt.corners, cr = resetJob.byCond.wt.corners;
  eq([cw.mode, cr.mode, cw.folded], ["wrap", "reset", 1], "the condition's option, and one folded strip");
  eq([cw.wrap.pieces, cw.reset.pieces], [job.byCond.wt.primary.whole, resetJob.byCond.wt.primary.whole], "both ways figured: wrap = the laid job, reset = the reset job");
  eq([cr.wrap.pieces, cr.reset.pieces], [cw.wrap.pieces, cw.reset.pieces], "…the same two numbers whichever is carried");
  near(cw.reset.wastePct, resetJob.byCond.wt.primary.wastePct, "each wall on its own: the waste the reset layout books", 1e-4);
  ok(cw.wrap.wastePct !== cw.reset.wastePct, `the two options differ (${(cw.wrap.wastePct * 100).toFixed(1)}% vs ${(cw.reset.wastePct * 100).toFixed(1)}%)`);
  const payRun = wallModelPayload(buildWallModel({ runs: [alcove({ tile_corners: "reset" })], conditions: [c] }));
  eq(payRun.walls[0].faces.map((f) => f.tile_corners), ["reset", "reset", "reset"], "the run's option rides the wall model payload");
  const runJob = figureTileJob({ conditions: [c], wall: payRun });
  eq([runJob.regions[0].mode, runJob.regions[0].strip.cornerMode, runJob.byCond.wt.corners.overrides], ["reset", "reset", 1], "a run's own option overrides its condition's (wrap)");
  eq(runJob.byCond.wt.primary.whole, resetJob.byCond.wt.primary.whole, "…and books what the reset layout needs");
  eq([cornerModeOf({ cornerMode: null }, {}), cornerModeOf({}, { wall_corner_mode: "reset" }), cornerModeOf({ cornerMode: "wrap" }, { wall_corner_mode: "reset" })], ["wrap", "reset", "wrap"], "run → condition → wrap");
  ok(tileJobSig({ conditions: [c], rooms: [], wall: payRun }) !== tileJobSig({ conditions: [c], rooms: [], wall: pay }), "a run's corner option re-figures the job (it rides the signature)");
  // a niche: a hole in the face + its back and four returns as their own strips
  const pn = wallModelPayload(buildWallModel({ runs: [alcove({ niches: [{ id: "n1", u_ft: 3.5, sill_ft: 2.5, width_ft: 1, height_ft: 2, depth_ft: 0.3 }] })], conditions: [c] }));
  const jn = figureTileJob({ conditions: [c], wall: pn });
  const parts = jn.regions.filter((x) => x.strip?.kind === "return").map((x) => x.strip.label).sort();
  eq(parts, ["niche back", "niche jambs", "niche sill + head"], "a niche lays its back and returns");
  ok(jn.regions[0].strip.holes.some((h) => h.kind === "niche"), "the niche is a hole in the field");
  ok(jn.byCond.wt.primary.whole > job.byCond.wt.primary.whole, "a niche costs tiles (its returns are all cuts)");
  // bench + curb
  const pb = wallModelPayload(buildWallModel({ runs: [alcove({ benches: [{ id: "b1", u_ft: 0, width_ft: 2.667, depth_ft: 1.25, height_ft: 1.5 }], curbs: [{ id: "c1", height_ft: 0.33, depth_ft: 0.375, length_ft: 5 }] })], conditions: [c] }));
  const jb = figureTileJob({ conditions: [c], wall: pb });
  const lbl = jb.regions.filter((x) => x.strip?.kind === "return").map((x) => x.strip.label).sort();
  ok(lbl.includes("bench top") && lbl.includes("bench front") && lbl.includes("curb top") && lbl.includes("curb faces"), `bench + curb faces are laid: ${lbl.join(", ")}`);
  // laid pieces for the 3D view
  const lp = laidPieces(job);
  eq([lp[0].kind, lp[0].frame, lp[0].faces.length, typeof lp[0].faces[0].plan.a.x], ["wall", "wall_ft", 3, "number"], "3D contract: wall pieces in (u,v) + each face's plan segment");
  ok(lp[0].pieces.every((p) => p.parts.length && p.parts.every((q) => q.poly.every(([u, v]) => u >= -1e-3 && u <= lp[0].length_ft + 1e-3 && v >= -1e-3 && v <= lp[0].height_ft + 1e-3))), "wall pieces are cut to the strip (parts), the whole tile kept beside them");
  // the 3D view's contract (feat/3d-view scene3dTile.js, spline.tile_layout.v1): per wall-model FACE,
  // face-local s / v, the TILE (nominal, not the inset face), clipped to the face
  const t3 = tileLayout3d(job, [c]);
  eq([t3.schema, Object.keys(t3.faces).length], ["spline.tile_layout.v1", 3], "one entry per face of the surround");
  const back = t3.faces[pay.walls[0].faces[1].id];
  const bw = pay.walls[0].faces[1].width_ft, sRange = (p) => { const q = piecePolygon(p).map(([x]) => x); return [Math.min(...q), Math.max(...q)]; };
  ok(back.pieces.every((p) => { const [a, b] = sRange(p); return b > 1e-4 && a < bw - 1e-4; }), "face pieces reach into the face's own s range (whole — the 3D view cuts them to the face)");
  ok(back.pieces.some((p) => { const q = piecePolygon(p), xs = q.map(([x]) => x), ys = q.map(([, y]) => y);
    return Math.abs(Math.max(...xs) - Math.min(...xs) - 1) < 1e-3 && Math.abs(Math.max(...ys) - Math.min(...ys) - 2) < 1e-3; }), "a full vertical 12×24 stands 1' wide × 2' tall (the tile, grout is the gap)");
  eq(back.joint_in, 0.125, "joint rides along for the grout lines");
  // the developed elevation draws the pieces
  const model = buildWallModel({ runs: [alcove()], conditions: [c] });
  const svg = wallElevationSvg(model.walls[0], { tiles: [{ U0: 0, pieces: r.pieces }] });
  ok(/data-tiles="\d+"/.test(svg) && (svg.match(/data-piece="corner"/g) || []).length === r.counts.corner, "the ▥ elevation draws every laid piece, corner pieces marked");
}

// ── the waste ladder's LAYOUT rung; the fingerprint only moves when a setup exists ──────────────
{
  const c = optIn(cond("w"));
  const ws = wasteSourceOf(c, "", null, { wastePct: 0.1234 });
  eq([ws.level, ws.label, ws.pct], ["layout", "tile layout 12.34%", 12.34], "tile layout rung on the chip");
  ok(/net \+ this row's 8%/.test(ws.title), "…and says what prices if the layout goes stale");
  eq(wasteSourceOf(cond("w")).level, "company", "off → the stamped company 8% as before");
  const plain = cond("z");
  ok(!conditionFingerprint(plain, []).includes("ts="), "no setup → the fingerprint is byte-identical to before");
  ok(conditionFingerprint(optIn(plain), []).includes("ts="), "a setup is owed to the estimate when it changes");
}

// ── inputs off the canvas document ─────────────────────────────────────────────────────────────
{
  const c = optIn(cond("d"), {});
  const shapes = [
    { id: "s1", condition_id: "d", sheet_id: "A", measure_role: "floor_area", verts_norm: [[0, 0], [0.5, 0], [0.5, 0.5], [0, 0.5]], computed: { area_sf: 100 } },
    { id: "s2", condition_id: "d", sheet_id: "A", measure_role: "deduct", verts_norm: [[0.2, 0.2], [0.3, 0.2], [0.3, 0.3], [0.2, 0.3]], computed: { area_sf: 4 } },
    { id: "s3", condition_id: "d", sheet_id: "B", measure_role: "floor_area", verts_norm: [[0, 0], [0.5, 0], [0.5, 0.5]], computed: { area_sf: 10 } },
  ];
  const { rooms, waiting } = tileRoomsFromShapes(shapes, [c], { A: { upp: 1, w: 20, h: 20 } });
  eq([rooms.length, rooms[0].holes.length, rooms[0].areaSf, waiting], [1, 1, 96, ["B"]], "a free deduct inside is a hole; an unsized sheet waits, never guessed");
  eq(measuredSfByCond(shapes, [c]).d, 106, "measured = floors − deducts (what the commit books)");
  const sig1 = tileJobSig({ conditions: [c], rooms, wall: null });
  eq(tileJobSig({ conditions: [c, cond("other")], rooms, wall: null }), sig1, "an unrelated condition does not re-figure");
  ok(tileJobSig({ conditions: [{ ...c, tile_setup: { ...c.tile_setup, pattern: "brick_50" } }], rooms, wall: null }) !== sig1, "a setup change does");
}

// ── herringbone / basketweave lay a gap-free field for any plank, and the 3D contract keeps the laid
//    rotation (the demo sheet's 3×12 herringbone drew "a broken lattice with gaps"; fix/herringbone-3d) ──
{
  // how many generated planks cover each sample point of an inner window: a partition is exactly 1
  // everywhere (joint 0), and with a joint no point is covered twice
  const cover = (quads, [x0, y0, x1, y1], step = 0.05) => {
    const polys = quads.map(piecePolygon), cnt = { 0: 0, 1: 0, many: 0 };
    const pip = (x, y, r) => { let c = false; for (let i = 0, j = r.length - 1; i < r.length; j = i++) { const [xi, yi] = r[i], [xj, yj] = r[j]; if ((yi > y) !== (yj > y) && x < ((xj - xi) * (y - yi)) / (yj - yi) + xi) c = !c; } return c; };
    for (let x = x0 + step * 0.37; x < x1; x += step) for (let y = y0 + step * 0.61; y < y1; y += step) {
      const k = polys.filter((q) => pip(x, y, q)).length;
      cnt[k === 0 ? 0 : k === 1 ? 1 : "many"]++;
    }
    return cnt;
  };
  const gen = (pattern, w_in, h_in, joint_in = 0, rotation_deg = 0) => getPattern(pattern).generate({ bounds: { minX: 0, minY: 0, maxX: 8, maxY: 8 }, w_ft: w_in / 12, h_ft: h_in / 12, joint_ft: joint_in / 12, origin: [0.3, 0.2], rotation_deg, skuId: "s" });
  for (const [w, h] of [[12, 3], [3, 12], [9, 3], [24, 12], [18, 12]]) {
    const c = cover(gen("herringbone", w, h), [1, 1, 7, 7]);
    eq([c[0], c.many], [0, 0], `herringbone ${w}×${h}: every point of the field under exactly one plank (was: a 2:1-only lattice — gaps at 4:1)`);
  }
  for (const [w, h] of [[12, 3], [9, 3], [24, 12], [4, 1]]) {
    const c = cover(gen("basketweave", w, h), [1, 1, 7, 7]);
    eq([c[0], c.many], [0, 0], `basketweave ${w}×${h}: N planks per block, no gap, no overlap`);
  }
  eq(cover(gen("herringbone", 12, 3, 0.125), [1, 1, 7, 7]).many, 0, "herringbone with a joint: no plank overlaps another");
  eq(cover(gen("basketweave", 12, 3, 0.125), [1, 1, 7, 7]).many, 0, "basketweave with a joint: no plank overlaps another");
  eq(cover(gen("herringbone", 12, 3, 0, 45), [1, 1, 7, 7])[0], 0, "a herringbone turned 45° still covers the field");
  // a herringbone is not a basketweave: no two parallel planks lie flush along their full long side
  const hb = gen("herringbone", 24, 12);
  const flush = hb.some((a) => hb.some((b) => a !== b && Math.abs(a.rot - b.rot) < 1e-9 && (Math.abs(a.rot) < 1e-9
    ? Math.abs(a.cx - b.cx) < 1e-9 && Math.abs(Math.abs(a.cy - b.cy) - 1) < 1e-9 : Math.abs(a.cy - b.cy) < 1e-9 && Math.abs(Math.abs(a.cx - b.cx) - 1) < 1e-9)));
  eq(flush, false, "2:1 herringbone is a zigzag, not flush pairs (the old lattice laid a basketweave checkerboard)");
  eq([layoutWarning({ pattern: "herringbone", skus: [{ w_in: 12, h_in: 3 }] }), layoutWarning({ pattern: "basketweave", skus: [{ w_in: 12, h_in: 3 }] })], [null, null], "a 3×12 plank lays herringbone and basketweave without a gap warning");
  ok(/2\.67:1/.test(layoutWarning({ pattern: "basketweave", skus: [{ w_in: 8, h_in: 3 }] }) || ""), "a basketweave plank off a whole ratio says the remainder is joint");

  // the job: a 3×12 herringbone floor can never order LESS tile than the floor it covers
  const hc = { ...cond("hb", { buildup: [{ role: "finish", item: "Porcelain 3x12 herringbone", unit: "sf" }] }) };
  const hbc = { ...hc, tile_setup: { ...seedTileSetup(hc).tile_setup, joint: { width_in: 0.125 } } };
  eq(hbc.tile_setup.pattern, "herringbone", "the row's pattern word seeds herringbone");
  const hj = figureTileJob({ conditions: [hbc], rooms: [{ id: "r", condId: "hb", sheet: "s", ring: [[0, 0], [10, 0], [10, 6], [4, 6], [4, 9], [0, 9]], copies: 1, vertsNorm: [[0.1, 0.1], [0.2, 0.1], [0.2, 0.2]] }] });
  const hp = hj.byCond.hb.primary;
  ok(hp.orderSf >= hp.netSf, `a 3×12 herringbone orders at least its net area: ${hp.orderSf} SF for ${hp.netSf} SF (the gapped lattice ordered ~17-31% under net on the demo sheet)`);
  // the 3D contract: wall pieces keep their laid rotation and whole size (the view clips them)
  const dc = tub(); dc.tile_setup = { ...dc.tile_setup, pattern: "diagonal", orientation: null };
  const dpay = wallModelPayload(buildWallModel({ runs: [alcove()], conditions: [dc] }));
  const d3 = tileLayout3d(figureTileJob({ conditions: [dc], wall: dpay }), [dc]);
  const dp = Object.values(d3.faces).flatMap((f) => f.pieces);
  ok(dp.length && dp.every((p) => Math.abs(Math.abs(Math.sin(2 * (p.rot || 0))) - 1) < 1e-3), "diagonal wall pieces reach the 3D view turned 45° (were upright bounding boxes)");
  ok(dp.every((p) => Math.abs(Math.max(p.w, p.h) - 2) < 1e-3 && Math.abs(Math.min(p.w, p.h) - 1) < 1e-3), "…each the whole 12×24 tile, not a box around it");
}

console.log(`test_tile_layout: ${n} passed`);
