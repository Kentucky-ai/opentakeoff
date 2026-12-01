// Node tests for mcp/symbols.js — the MCP half of symbol sweep: assembling a
// WHOLE sheet from capped /canvas/sheet-vectors windows (quadtree split on
// `truncated`, count-once by content, genuine duplicate ink kept, refusal past
// the depth budget), the page-fraction ⇄ canvas-px frame, and the seeded
// cross-sheet sweep with its disclosures (thin seed, scale mismatch, scan).
// The stub backend below keeps a segment in every window it CROSSES — the
// real sheet_image._seg_in_box contract — so the dedupe is tested against the
// behavior that makes it necessary.
// Run: node scripts/test_symbolsweep_mcp.mjs — exits non-zero on any failure.
import { sheetSegsPx, sweepSheets, toNorm, TILE_MAX_DEPTH, matchOptionsFromWire } from "../mcp/symbols.js";
import { AFFINE_WIRE_DEFAULT } from "../frontend/src/lib/symbolsweep.js";

let failed = 0;
const ok = (cond, name, detail = "") => {
  if (cond) console.log(`  ✓ ${name}`);
  else { failed++; console.error(`  ✗ ${name} ${detail}`); }
};
const eq = (a, b) => JSON.stringify(a) === JSON.stringify(b);

const W = 1000, H = 800;                    // page, points → canvas px = ×2
// the same asymmetric test symbol as test_symbolsweep.mjs, in POINTS
const SYMBOL = [[0, 0, 20, 0], [20, 0, 20, 20], [20, 20, 0, 20], [0, 20, 0, 0], [0, 0, 20, 20], [20, 10, 34, 10]];
function sheet(places, extra = []) {
  const segs = [], flags = [];
  for (const [x, y, rot = 0] of places) {
    const th = (rot * Math.PI) / 180, c = Math.cos(th), s = Math.sin(th);
    for (const [ax, ay, bx, by] of SYMBOL) {
      const t = (u, v) => [u * c - v * s + x, u * s + v * c + y];
      const a = t(ax, ay), b = t(bx, by);
      segs.push(a[0] / W, a[1] / H, b[0] / W, b[1] / H); flags.push(0);
    }
  }
  for (const [s4, f] of extra) { segs.push(...s4); flags.push(f); }
  return { segs, flags };
}
// segment/box intersection — sheet_image._seg_in_box, same inclusive semantics
function segInBox(ax, ay, bx, by, x0, y0, x1, y1) {
  const inb = (x, y) => x >= x0 && x <= x1 && y >= y0 && y <= y1;
  if (inb(ax, ay) || inb(bx, by)) return true;
  if ((ax < x0 && bx < x0) || (ax > x1 && bx > x1) || (ay < y0 && by < y0) || (ay > y1 && by > y1)) return false;
  let t0 = 0, t1 = 1; const dx = bx - ax, dy = by - ay;
  for (const [p, q] of [[-dx, ax - x0], [dx, x1 - ax], [-dy, ay - y0], [dy, y1 - ay]]) {
    if (p === 0) { if (q < 0) return false; continue; }
    const r = q / p;
    if (p < 0) { if (r > t1) return false; if (r > t0) t0 = r; } else { if (r < t0) return false; if (r < t1) t1 = r; }
  }
  return true;
}
function backend(sh, cap) {
  const calls = [];
  const fetchWindow = async ([x0, y0, x1, y1]) => {
    calls.push([x0, y0, x1, y1]);
    const segs = [], flags = []; let total = 0;
    for (let i = 0, j = 0; i < sh.segs.length; i += 4, j++) {
      if (!segInBox(sh.segs[i], sh.segs[i + 1], sh.segs[i + 2], sh.segs[i + 3], x0, y0, x1, y1)) continue;
      total++;
      if (flags.length >= cap) continue;
      segs.push(sh.segs[i], sh.segs[i + 1], sh.segs[i + 2], sh.segs[i + 3]); flags.push(sh.flags[j]);
    }
    return { page_pt: [W, H], pages: 3, image_frac: 0, seg_count: flags.length, seg_total: total, truncated: total > cap, segs, flags };
  };
  return { fetchWindow, calls };
}

console.log("whole-sheet assembly from capped windows");
{
  // 12 instances: one straddling the page center (crosses all four quadrants'
  // seams), one straddling a second-level seam, a long wall crossing everything,
  // one DUPLICATED segment (fill + stroke drawn separately), one clip chord.
  const places = [[100, 100], [700, 120], [120, 600], [800, 650], [490, 390], [240, 190],
    [300, 500], [600, 300], [650, 520], [880, 90], [60, 740], [400, 700]];
  const dup = [[0.9, 0.9, 0.95, 0.9], 0];
  const sh = sheet(places, [[[0.01, 0.5, 0.99, 0.5], 0], dup, dup, [[0.2, 0.2, 0.3, 0.2], 2]]);
  const whole = (await sheetSegsPx(backend(sh, 1e9).fetchWindow));
  const b = backend(sh, 20);
  const tiled = await sheetSegsPx(b.fetchWindow);
  ok(whole.windows === 1, "an uncapped sheet reads in one window");
  ok(tiled.windows > 4 && b.calls.length > tiled.windows, "a capped sheet splits (and re-splits) truncated windows", `${tiled.windows}/${b.calls.length}`);
  const inkSegs = places.length * SYMBOL.length + 1 + 2;          // symbols + wall + the doubled ink
  ok(tiled.seg_count === inkSegs, "every ink segment exactly once — crossing segments deduped, clip chords dropped", `${tiled.seg_count} vs ${inkSegs}`);
  ok(eq([...tiled.segs].sort(), [...whole.segs].sort()), "tiled read == whole read, as a multiset");
  const dupPx = [0.9 * W * 2, 0.9 * H * 2, 0.95 * W * 2, 0.9 * H * 2].join();
  let n = 0; for (let i = 0; i < tiled.segs.length; i += 4) if (tiled.segs.slice(i, i + 4).join() === dupPx) n++;
  ok(n === 2, "genuine duplicate ink (fill + stroke) survives the dedupe", String(n));
  ok(eq(tiled.page_pt, [W, H]) && tiled.pages === 3, "page size and page count ride along");
  let threw = "";
  try { await sheetSegsPx(backend(sh, 1).fetchWindow, { maxDepth: 2 }); } catch (e) { threw = e.message; }
  ok(/too dense to read whole/.test(threw) && /Nothing was counted/.test(threw), "past the depth budget it REFUSES — never a partial count");
  ok(TILE_MAX_DEPTH === 4, "default depth budget is 4 (≤256 windows)");
}

console.log("seeded cross-sheet sweep, page fractions in and out");
{
  const A = sheet([[100, 100], [400, 100], [700, 500, 90]]);
  const B = sheet([[100, 100], [300, 300], [600, 200, 180], [800, 700]]);
  const bigSym = sheet([]);                          // C: a scan — nothing to read
  const sheets = new Map();
  sheets.set("A.pdf", await sheetSegsPx(backend(A, 25).fetchWindow));
  sheets.set("B.pdf", await sheetSegsPx(backend(B, 1e9).fetchWindow));
  sheets.set("C.pdf", await sheetSegsPx(backend(bigSym, 1e9).fetchWindow));
  const rect = [95 / W, 95 / H, 140 / W, 125 / H];   // tight around A's first instance
  const r = sweepSheets(sheets, "A.pdf", { rect }, ["A.pdf", "B.pdf", "C.pdf"], { scales: { "A.pdf": 0.0104, "B.pdf": 0.0104 } });
  const by = Object.fromEntries(r.sheets.map((s) => [s.sheet_id, s]));
  ok(by["A.pdf"].matches.length === 2 && by["A.pdf"].source, "seed sheet: the two other instances, seed excluded", String(by["A.pdf"].matches.length));
  ok(by["B.pdf"].matches.length === 4, "second sheet: all four, incl. the one at the seed's coordinates", String(by["B.pdf"].matches.length));
  ok(/not searched|no vector linework/.test(by["C.pdf"].note || ""), "a scan says it was not searched");
  ok(r.totals.with_seed === 7 && r.totals.matches === 6, "hand tally = matches + the seed", JSON.stringify(r.totals));
  // centroid of the asymmetric symbol, in points, from its own segments
  const m = by["B.pdf"].matches.find((q) => Math.abs(q.at_norm[0] * W - 300) < 30 && Math.abs(q.at_norm[1] * H - 300) < 30);
  const seedC = r.seed.center_norm;
  ok(!!m && Math.abs((m.at_norm[0] - 300 / W) - (seedC[0] - 100 / W)) < 1e-4 && Math.abs((m.at_norm[1] - 300 / H) - (seedC[1] - 100 / H)) < 1e-4,
    "placements come back in page fractions, offset exactly like the seed's centroid");
  ok(r.seed.segments === 6 && !r.seed.thin, "the seed is the whole symbol");
  ok(eq(toNorm([2000, 1600], [W, H]), [1, 1]), "canvas px ⇄ page fractions at 2 px/pt");
  // click-to-seed on the same instance finds the same thing
  const rp = sweepSheets(sheets, "A.pdf", { point: [110 / W, 100 / H] }, ["A.pdf", "B.pdf"]);
  ok(rp.totals.matches === 6, "seed.point (click-to-seed) == seed.rect", String(rp.totals.matches));
  // scale disclosure: B calibrated differently from A
  const rs = sweepSheets(sheets, "A.pdf", { rect }, ["A.pdf", "B.pdf"], { scales: { "A.pdf": 0.0104, "B.pdf": 0.0208 } });
  ok(/different scale/.test(rs.sheets[1].note || ""), "a sheet at another drawing scale carries the size-true caveat");
  // a tick is not a symbol
  const T = sheet([], [[[0.5, 0.5, 0.505, 0.5], 0]]);
  sheets.set("T.pdf", await sheetSegsPx(backend(T, 1e9).fetchWindow));
  const rt = sweepSheets(sheets, "T.pdf", { rect: [0.49, 0.49, 0.51, 0.51] }, ["T.pdf"]);
  ok(rt.seed.thin === true, "a one-tick seed is flagged thin");
  let e = "";
  try { sweepSheets(sheets, "A.pdf", { point: [0.99, 0.99] }, ["A.pdf"]); } catch (x) { e = x.message; }
  ok(/no symbol ink/.test(e), "a click on open paper is an instructive refusal");
}

console.log("wire options: the standard search by default, the newer engine only when asked");
{
  const d = matchOptionsFromWire({});
  ok(d.engine === "v2" && d.affine?.enabled === true && d.affine.maxStretch === AFFINE_WIRE_DEFAULT.max_stretch,
    "a bare call is Precise with the canvas's affine setting — what the Symbol tool sweeps with", JSON.stringify(d));
  ok(eq(matchOptionsFromWire({ engine: "v1" }), {}), "engine:v1 carries no engine, no affine, no variant override — exactly the standard search");
  ok(eq(matchOptionsFromWire({ engine: "v1", affine: false, variant_guard: true }), {}), "affine:false / variant_guard:true change nothing on the standard engine");
  ok(matchOptionsFromWire({ affine: false }).engine === "v2" && !("affine" in matchOptionsFromWire({ affine: false })), "affine:false: Precise without stretch/shear fitting");
  const t = matchOptionsFromWire({ affine: true });
  ok(t.engine === "v2" && t.affine.enabled === true && t.affine.maxStretch === AFFINE_WIRE_DEFAULT.max_stretch, "affine:true selects v2 with the canvas's bounds");
  ok(matchOptionsFromWire({ affine: { max_stretch: 1.2 } }).affine.maxStretch === 1.2, "a stated bound overrides the default");
  ok(matchOptionsFromWire({ exclude: [[0, 0, 1, 1]] }).engine === "v2", "exclude selects v2");
  const w = matchOptionsFromWire({ rotations: false, mirror: false, tol_px: 3, variant_guard: false });
  ok(w.engine === "v2" && w.rotations === false && w.mirror === false && w.tolPx === 3 && w.variantGuard === false, "variant_guard:false selects v2; the rest pass through");
  let e = "";
  try { matchOptionsFromWire({ engine: "v1", affine: true }); } catch (x) { e = x.message; }
  ok(/Precise engine/.test(e), "engine:v1 with a v2-only argument refuses", e);
}

console.log("counter-examples (exclude): what tells a look-alike apart, carried to every sheet");
{
  // the symbol, and a VARIANT of it: the same symbol plus a short bar under it
  // (the flush-floor version of a device). With the variant guard off it
  // reproduces 100% of the seed and counts; boxing one variant as NOT the
  // symbol turns every variant away, on every sheet, by name.
  const bar = (x, y) => [[[(x + 2) / W, (y + 26) / H, (x + 18) / W, (y + 26) / H], 0], [[(x + 2) / W, (y + 29) / H, (x + 18) / W, (y + 29) / H], 0]];
  const A = sheet([[100, 100], [400, 100], [700, 100]], [...bar(400, 100)]);
  const B = sheet([[100, 300], [300, 300], [500, 300]], [...bar(300, 300), ...bar(500, 300)]);
  const sheets = new Map();
  sheets.set("A.pdf", await sheetSegsPx(backend(A, 1e9).fetchWindow));
  sheets.set("B.pdf", await sheetSegsPx(backend(B, 1e9).fetchWindow));
  const rect = [95 / W, 95 / H, 140 / W, 125 / H];
  const match = matchOptionsFromWire({ variant_guard: false });
  const open = sweepSheets(sheets, "A.pdf", { rect }, ["A.pdf", "B.pdf"], { match });
  ok(open.totals.matches === 5, "guard off, no counter-example: every placement counts, variants included", String(open.totals.matches));
  const ex = [395 / W, 95 / H, 440 / W, 135 / H];   // around A's variant
  const r = sweepSheets(sheets, "A.pdf", { rect }, ["A.pdf", "B.pdf"], { match, exclude: [ex] });
  const by = Object.fromEntries(r.sheets.map((x) => [x.sheet_id, x]));
  ok(by["A.pdf"].matches.length === 1 && by["B.pdf"].matches.length === 1, "every variant turned away, on both sheets",
    `${by["A.pdf"].matches.length}/${by["B.pdf"].matches.length}`);
  ok((by["A.pdf"].rejected || []).length === 1 && (by["B.pdf"].rejected || []).length === 2, "…and listed in rejected, not dropped silently");
  ok(by["B.pdf"].rejected.every((x) => x.by === 0 && x.mode === "shape" && x.reason.length > 0), "each names the box that did it and what it saw");
  ok(eq(r.seed.negatives, [{ mode: "shape", segments: r.seed.negatives[0].segments }]), "the box was read as a SHAPE counter-example", JSON.stringify(r.seed.negatives));
  ok(r.seed.engine === "v2" && !("engine" in sweepSheets(sheets, "A.pdf", { rect }, ["A.pdf"], {}).seed), "the result says v2 ran, only when it did");
  let e = "";
  try { sweepSheets(sheets, "A.pdf", { rect }, ["A.pdf"], { match: {}, exclude: [ex] }); } catch (x) { e = x.message; }
  ok(/needs the opt-in engine/.test(e), "exclude on the standard engine is refused, not ignored", e);
  e = "";
  try { sweepSheets(sheets, "A.pdf", { rect }, ["A.pdf"], { match, exclude: [[0.9, 0.9, 0.95, 0.95]] }); } catch (x) { e = x.message; }
  ok(/exclude\[0\] holds no recognisable instance/.test(e), "a box around empty paper is refused, not guessed at", e);
}

// A bounded search keeps page coordinates, names the unsearched remainder,
// and never admits an out-of-region match even for crossing linework.
{
  const region=[0,0,.5,.5],calls=[];
  const sh=await sheetSegsPx(async crop=>{calls.push(crop);return {segs:[],page_pt:[100,100],truncated:false};},{region});
  ok(JSON.stringify(calls)==JSON.stringify([region]),"region bounds the first vector read");
  ok(sh.region===region&&sh.page_pt[0]===100,"region retains original page coordinates");
  let error="";
  try {await sheetSegsPx(async()=>({}),{region:[.8,0,.2,1]});}catch(e){error=e.message;}
  ok(/ordered/.test(error),"invalid region is refused before reading");
}

{
  const region=[.05,.05,.5,.3],data=sheet([[100,100],[400,100],[700,500,90]]);
  const sh=await sheetSegsPx(backend(data,1e9).fetchWindow,{region});
  const rect=[95/W,95/H,140/W,125/H];
  const out=sweepSheets(new Map([["A",sh]]),"A",{rect},["A"],{legendMode:'off'});
  ok(out.totals.with_seed===2,"regional sweep counts only the two known in-region symbols");
  ok(out.partial&&out.coverage.complete===false&&out.coverage.absence_claimed===false,"regional count explicitly leaves the remainder unsearched");
  ok(out.sheets[0].matches.every(m=>m.at_norm[0]<=region[2]&&m.at_norm[1]<=region[3]),"returned regional markers retain page coordinates inside the region");
  let error="";
  try{sweepSheets(new Map([["A",sh]]),"A",{rect:[.7,.7,.8,.8]},["A"]);}catch(e){error=e.message;}
  ok(/contain the entire seed/.test(error),"a seed outside the region cannot be counted as an installed instance");
}

console.log("Precise luminance survives tiled assembly without merging different pens");
{
  const out = await sheetSegsPx(async crop => crop[2] - crop[0] === 1
    ? {truncated: true, page_pt: [100,100]}
    : {truncated: false, page_pt: [100,100], segs: [.1,.1,.2,.1,.1,.1,.2,.1],
       flags: [0,0], widths: [.2,.2], lum: [0,183]});
  ok(out.segs.length === 8, "overlapping windows count each different-pen segment once");
  ok(eq([...out.lum], [0,183]), "black leader and grey background stay separate and aligned");
  const legacy = await sheetSegsPx(async () => ({page_pt:[100,100], segs:[.1,.1,.2,.1], flags:[0]}));
  ok(!('lum' in legacy), "missing source colours do not become invented black leaders");
}

console.log(failed ? `\n${failed} FAILED` : "\nall passed");
process.exit(failed ? 1 : 0);
