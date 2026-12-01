// Node tests for the One-Click Area geometry core (no browser, no pdfjs).
// Run: node scripts/test_oneclick.mjs   — exits non-zero on any failure.
import {
  extractVectorGeometry, buildMask, floodRegion, floodRegionBBox, traceRegion, snapVertices, ringArea,
  classifyHatchSegs, SEG_CURVE, SEG_CLIP, SEG_FILLONLY,
  escalationParams, SENS_STRICT, SENS_BALANCED, SENS_AGGRESSIVE,
  HATCH_BOUND_FRAC, HATCH_ESCALATE_FRAC, HATCH_GROWTH_MAX,
  dilateHard, GAP_BRIDGE_MAX,
} from "../frontend/src/lib/oneclick.js";

let failed = 0;
const ok = (cond, name, detail = "") => {
  if (cond) console.log(`  ✓ ${name}`);
  else { failed++; console.error(`  ✗ ${name} ${detail}`); }
};
const approx = (a, b, tolFrac) => Math.abs(a - b) <= Math.abs(b) * tolFrac;

// segment helpers (image px) ---------------------------------------------------
const rectSegs = (x0, y0, x1, y1) => [x0, y0, x1, y0, x1, y0, x1, y1, x1, y1, x0, y1, x0, y1, x0, y0];
const IMG_W = 1000, IMG_H = 800, MAXDIM = 500; // ws = 0.5
const border = rectSegs(2, 2, 998, 798);
const room = rectSegs(100, 100, 700, 500);     // 600×400 = 240,000 px²

console.log("1. closed room — bounded fill, traced ring, few vertices");
{
  const m = buildMask([...border, ...room], IMG_W, IMG_H, MAXDIM);
  const f = floodRegion(m, 400, 300);
  ok(f.status === "ok", "fill bounded", `got ${f.status}`);
  if (f.status === "ok") {
    const ring = traceRegion(f);
    const area = ringArea(ring);
    ok(approx(area, 240000, 0.03), "ring area ≈ 240k image px²", `got ${Math.round(area)}`);
    ok(ring.length >= 4 && ring.length <= 10, "rectangle simplifies to ~4 corners", `got ${ring.length}`);
    const xs = ring.map((p) => p[0]), ys = ring.map((p) => p[1]);
    ok(Math.min(...xs) > 90 && Math.max(...xs) < 710 && Math.min(...ys) > 90 && Math.max(...ys) < 510,
      "ring hugs the room bounds", `x [${Math.min(...xs)},${Math.max(...xs)}] y [${Math.min(...ys)},${Math.max(...ys)}]`);
  }
}

console.log("2. interior island (column) — outer ring ignores it; island fills separately");
{
  const island = rectSegs(350, 250, 450, 350); // 100×100
  const m = buildMask([...border, ...room, ...island], IMG_W, IMG_H, MAXDIM);
  const f = floodRegion(m, 200, 300);
  ok(f.status === "ok", "room fill bounded with island present", `got ${f.status}`);
  if (f.status === "ok") {
    const area = ringArea(traceRegion(f));
    ok(approx(area, 240000, 0.03), "outer ring still ≈ room area (hole not subtracted)", `got ${Math.round(area)}`);
  }
  const fi = floodRegion(m, 400, 300);
  ok(fi.status === "ok", "island interior fills as its own region", `got ${fi.status}`);
  if (fi.status === "ok") {
    const ia = ringArea(traceRegion(fi));
    ok(approx(ia, 10000, 0.18), "island ring ≈ 100×100", `got ${Math.round(ia)}`);
  }
}

console.log("3. leak guards");
{
  // 40px gap in the top wall; fill escapes into the sheet → cap trips
  const gapped = [
    100, 100, 380, 100, 420, 100, 700, 100,   // top wall with a hole
    700, 100, 700, 500, 700, 500, 100, 500, 100, 500, 100, 100,
  ];
  const m = buildMask([...border, ...gapped], IMG_W, IMG_H, MAXDIM);
  const f = floodRegion(m, 400, 300);
  ok(f.status === "leak", "open doorway with no door → leak", `got ${f.status}`);
  // no linework at all → fill reaches the mask edge
  const m2 = buildMask([], IMG_W, IMG_H, MAXDIM);
  const f2 = floodRegion(m2, 400, 300);
  ok(f2.status === "leak", "blank sheet → edge-touch leak", `got ${f2.status}`);
}

console.log("4. door-swing bezier closes the opening");
{
  // same 40px gap, spanned by a quarter-arc-ish cubic (the door swing)
  const gapped = [
    100, 100, 380, 100, 420, 100, 700, 100,
    700, 100, 700, 500, 700, 500, 100, 500, 100, 500, 100, 100,
  ];
  const OPS = { save: 1, restore: 2, transform: 3, constructPath: 4, moveTo: 10, lineTo: 11, curveTo: 12, curveTo2: 13, curveTo3: 14, closePath: 15, rectangle: 16 };
  const opList = {
    fnArray: [OPS.constructPath],
    argsArray: [[[OPS.moveTo, OPS.curveTo], [380, 100, 380, 140, 400, 145, 420, 100]]],
  };
  const { segs: arc } = extractVectorGeometry(opList, [1, 0, 0, 1, 0, 0], OPS);
  ok(arc.length / 4 === 8, "bezier sampled as 8 chords", `got ${arc.length / 4}`);
  const m = buildMask([...border, ...gapped, ...arc], IMG_W, IMG_H, MAXDIM);
  const f = floodRegion(m, 400, 300);
  ok(f.status === "ok", "fill bounded once the swing arc spans the gap", `got ${f.status}`);
}

console.log("4b. a path whose op stream OPENS with a curve op never throws (Everett A-1.1)");
{
  // spec-invalid but real: CAD exporters emit constructPath streams that start
  // with curveTo2 — no current point exists, so the chord origin is null. This
  // crashed extractVectorGeometry and (because the canvas swallows the error)
  // wedged One-Click into "Still reading this sheet's linework" FOREVER on the
  // whole sheet. The guard treats the curve's endpoint as an implicit moveTo:
  // no chords for the degenerate curve, everything after it extracts normally.
  const OPS = { save: 1, restore: 2, transform: 3, constructPath: 4, moveTo: 10, lineTo: 11, curveTo: 12, curveTo2: 13, curveTo3: 14, closePath: 15, rectangle: 16 };
  const opList = {
    fnArray: [OPS.constructPath, OPS.constructPath],
    argsArray: [
      [[OPS.curveTo2, OPS.lineTo], [50, 60, 80, 90, 200, 90]],   // opens with a curve — endpoint (80,90) becomes the implicit start
      [[OPS.moveTo, OPS.lineTo], [0, 0, 4, 4]],                   // the REST of the sheet must still extract
    ],
  };
  let r = null, threw = false;
  try { r = extractVectorGeometry(opList, [1, 0, 0, 1, 0, 0], OPS); } catch { threw = true; }
  ok(!threw, "no throw on a curve-first path");
  ok(r && r.segs.length >= 8, "later linework still extracted", `segs ${r?.segs.length / 4}`);
  // the lineTo after the degenerate curve chains from its endpoint (80,90)
  const hasChain = (() => { for (let i = 0; i + 3 < r.segs.length; i += 4) if (r.segs[i] === 80 && r.segs[i + 1] === 90 && r.segs[i + 2] === 200) return true; return false; })();
  ok(hasChain, "curve endpoint acts as the implicit current point for what follows");
}

// stroked-hairline meta for hand-built seg arrays (what extractVectorGeometry
// would emit for plain stroked lines: flags 0, width nibble 0)
const zeroMeta = (segs) => new Uint8Array(segs.length >> 2);

console.log("5. hatched room — strict path without meta preserved; meta fills to the walls");
{
  const hatch = [];
  for (let x = 100; x <= 700; x += 4) hatch.push(x, 100, x, 500); // 4px-pitch hatch = 2 mask px
  const all = [...border, ...room, ...hatch];
  // no meta → the original strict behavior (trapped between hatch lines)
  const m0 = buildMask(all, IMG_W, IMG_H, MAXDIM);
  const f0 = floodRegion(m0, 400, 300);
  ok(f0.status === "tiny" || f0.status === "boundary", "no meta: hatched room still rejects tiny/boundary", `got ${f0.status}`);
  // with meta → hatch classified soft, escalated fill reaches the real walls
  const m = buildMask(all, IMG_W, IMG_H, MAXDIM, zeroMeta(all));
  ok(m.softCount > 100, "hatch family classified soft", `softCount ${m.softCount}`);
  const f = floodRegion(m, 400, 300);
  ok(f.status === "ok" && f.hatchFiltered === true, "meta: hatched room fills, flagged hatchFiltered", `got ${f.status}`);
  if (f.status === "ok") {
    const area = ringArea(traceRegion(f));
    ok(approx(area, 240000, 0.03), "escalated ring ≈ full room area", `got ${Math.round(area)}`);
  }
}

console.log("6. vertex snap pulls corners onto endpoints");
{
  const corners = [[100, 100], [700, 100], [700, 500], [100, 500]];
  const nearest = (x, y, maxDist) => {
    let best = null, bd = maxDist * maxDist;
    for (const c of corners) { const d = (c[0] - x) ** 2 + (c[1] - y) ** 2; if (d < bd) { bd = d; best = c; } }
    return best;
  };
  const m = buildMask([...border, ...room], IMG_W, IMG_H, MAXDIM);
  const f = floodRegion(m, 400, 300);
  const ring = snapVertices(traceRegion(f), nearest, 8);
  const hits = ring.filter(([x, y]) => corners.some((c) => c[0] === x && c[1] === y)).length;
  ok(hits >= 3, "≥3 ring corners landed exactly on true endpoints", `got ${hits} of ${ring.length}`);
  ok(approx(ringArea(ring), 240000, 0.02), "snapped ring area ≈ exact room", `got ${Math.round(ringArea(ring))}`);
}

console.log("7. op-list transform composition");
{
  const OPS = { save: 1, restore: 2, transform: 3, constructPath: 4, moveTo: 10, lineTo: 11, curveTo: 12, curveTo2: 13, curveTo3: 14, closePath: 15, rectangle: 16 };
  const opList = {
    fnArray: [OPS.save, OPS.transform, OPS.constructPath, OPS.restore, OPS.constructPath],
    argsArray: [
      null, [2, 0, 0, 2, 10, 10],
      [[OPS.moveTo, OPS.lineTo, OPS.closePath, OPS.rectangle], [0, 0, 5, 0, /* rect */ 1, 1, 2, 3]],
      null,
      [[OPS.moveTo, OPS.lineTo], [0, 0, 4, 4]],
    ],
  };
  const { segs, points } = extractVectorGeometry(opList, [1, 0, 0, 1, 0, 0], OPS);
  // scaled line: (0,0)->(5,0) under [2,0,0,2,10,10] = (10,10)->(20,10)
  ok(segs[0] === 10 && segs[1] === 10 && segs[2] === 20 && segs[3] === 10, "transform applies to segments", `got ${segs.slice(0, 4)}`);
  // closePath emits the return seg back to (10,10)
  const hasClose = (() => { for (let i = 0; i + 3 < segs.length; i += 4) if (segs[i + 2] === 10 && segs[i + 3] === 10 && segs[i] === 20) return true; return false; })();
  ok(hasClose, "closePath seals the subpath");
  // rectangle (1,1,2x3) scaled → corners (12,12),(16,12),(16,18),(12,18): 4 segs
  const rectSegCount = (() => { let n = 0; for (let i = 0; i + 3 < segs.length; i += 4) if (segs[i] >= 12 && segs[i] <= 16 && segs[i + 1] >= 12 && segs[i + 1] <= 18) n++; return n; })();
  ok(rectSegCount >= 4, "rectangle contributes 4 segments", `got ${rectSegCount}`);
  // post-restore line uses the base transform
  ok(segs[segs.length - 4] === 0 && segs[segs.length - 2] === 4, "restore pops the matrix", `got ${segs.slice(-4)}`);
  ok(points.length > 0, "snap endpoints emitted");
}

console.log("8. L-shaped room traces correctly (concave corner)");
{
  // L: big rect minus the top-right quadrant; drawn as a 6-corner outline
  const L = [
    100, 100, 400, 100, 400, 100, 400, 300, 400, 300, 700, 300,
    700, 300, 700, 500, 700, 500, 100, 500, 100, 500, 100, 100,
  ];
  const m = buildMask([...border, ...L], IMG_W, IMG_H, MAXDIM);
  const f = floodRegion(m, 200, 400);
  ok(f.status === "ok", "L-room fill bounded", `got ${f.status}`);
  if (f.status === "ok") {
    const ring = traceRegion(f);
    const want = 300 * 400 + 300 * 200; // 180k
    ok(approx(ringArea(ring), want, 0.04), "L area ≈ 180k", `got ${Math.round(ringArea(ring))}`);
    ok(ring.length >= 6 && ring.length <= 12, "L simplifies to ~6 corners", `got ${ring.length}`);
  }
}

console.log("9. 45° hatch and crosshatch fill to the walls");
{
  const diag = [];
  for (let c = -560; c <= 360; c += 8) {           // y = x + c clipped to the room
    const x0 = Math.max(100, 100 - c), x1 = Math.min(700, 500 - c);
    if (x1 > x0 + 2) diag.push(x0, x0 + c, x1, x1 + c);
  }
  const one = [...border, ...room, ...diag];
  const f1 = floodRegion(buildMask(one, IMG_W, IMG_H, MAXDIM, zeroMeta(one)), 400, 300);
  ok(f1.status === "ok" && f1.hatchFiltered === true, "45° hatch: fills, flagged", `got ${f1.status}`);
  if (f1.status === "ok") ok(approx(ringArea(traceRegion(f1)), 240000, 0.04), "45° ring ≈ room", `got ${Math.round(ringArea(traceRegion(f1)))}`);
  const diag2 = [];
  for (let c = 200; c <= 1200; c += 8) {           // y = -x + c → the other 45° family
    const x0 = Math.max(100, c - 500), x1 = Math.min(700, c - 100);
    if (x1 > x0 + 2) diag2.push(x0, c - x0, x1, c - x1);
  }
  const both = [...one, ...diag2];
  const f2 = floodRegion(buildMask(both, IMG_W, IMG_H, MAXDIM, zeroMeta(both)), 400, 300);
  ok(f2.status === "ok" && f2.hatchFiltered === true, "crosshatch: fills, flagged", `got ${f2.status}`);
  if (f2.status === "ok") ok(approx(ringArea(traceRegion(f2)), 240000, 0.04), "crosshatch ring ≈ room", `got ${Math.round(ringArea(traceRegion(f2)))}`);
}

console.log("10. tile grid wall-to-wall — strict pass silently returns one tile; meta returns the room");
{
  const grid = [];
  for (let x = 100; x <= 700; x += 24) grid.push(x, 100, x, 500);
  for (let y = 100; y <= 500; y += 24) grid.push(100, y, 700, y);
  const all = [...border, ...room, ...grid];
  const m0 = buildMask(all, IMG_W, IMG_H, MAXDIM);              // no meta: the old silent bug
  const f0 = floodRegion(m0, 410, 310);
  ok(f0.status === "ok" && f0.count < 1000, "no meta: click lands ONE tile cell (documented old behavior)", `got ${f0.status} count ${f0.count}`);
  const m = buildMask(all, IMG_W, IMG_H, MAXDIM, zeroMeta(all));
  const f = floodRegion(m, 410, 310);
  ok(f.status === "ok" && f.hatchFiltered === true, "meta: tile-grid room fills to the walls", `got ${f.status}`);
  if (f.status === "ok") ok(approx(ringArea(traceRegion(f)), 240000, 0.03), "tile-grid ring ≈ room", `got ${Math.round(ringArea(traceRegion(f)))}`);
}

console.log("11. room-scale rhythm is NOT hatch — parallel walls above the pitch cap stay hard");
{
  const units = [];
  for (let x = 100; x <= 760; x += 60) units.push(x, 100, x, 500);  // 60 img = 30 mask px > cap
  units.push(100, 100, 760, 100, 100, 500, 760, 500);               // top/bottom walls
  const all = [...border, ...units];
  const m = buildMask(all, IMG_W, IMG_H, MAXDIM, zeroMeta(all));
  ok(m.softCount === 0, "no segment classified soft", `softCount ${m.softCount}`);
  const f = floodRegion(m, 130, 300);
  ok(f.status === "ok" && !f.hatchFiltered, "one unit fills as itself, no escalation", `got ${f.status}`);
  if (f.status === "ok") ok(approx(ringArea(traceRegion(f)), 60 * 400, 0.08), "unit ring ≈ 60×400", `got ${Math.round(ringArea(traceRegion(f)))}`);
}

console.log("12. hatched room with a REAL door gap still refuses (escalation never fakes a region)");
{
  const gapped = [
    100, 100, 380, 100, 420, 100, 700, 100,
    700, 100, 700, 500, 700, 500, 100, 500, 100, 500, 100, 100,
  ];
  const hatch = [];
  for (let x = 104; x <= 696; x += 4) hatch.push(x, 100, x, 500);
  const all = [...border, ...gapped, ...hatch];
  const f = floodRegion(buildMask(all, IMG_W, IMG_H, MAXDIM, zeroMeta(all)), 400, 300);
  ok(f.status !== "ok", "escalated fill leaks through the gap → strict result stands", `got ${f.status}`);
}

console.log("12b. fill-only (poché) walls riding the tile rhythm stay hard — the room traces");
{
  // Real-plan failure mode (VA sample, tiled toilets): walls drawn as SOLID
  // FILLED shapes whose short 0°/90° outline edges sit exactly on the tile
  // grid's pitch. If they classify as hatch, the escalated fill crosses solid
  // ink and leaks — the click came back as a guard instead of the room.
  const grid = [];
  for (let x = 20; x <= 980; x += 8) grid.push(x, 20, x, 780);   // sheet-wide rhythm
  for (let y = 20; y <= 780; y += 8) grid.push(20, y, 980, y);   // room walls sit on multiples of 8
  const all = [...border, ...room, ...grid];
  const meta = zeroMeta(all);
  const roomStart = border.length >> 2;
  for (let k = 0; k < 4; k++) meta[roomStart + k] = SEG_FILLONLY; // the room is a filled poché band
  const m = buildMask(all, IMG_W, IMG_H, MAXDIM, meta);
  ok(m.softCount > 100, "grid classifies soft", `softCount ${m.softCount}`);
  const f = floodRegion(m, 400, 300);
  ok(f.status === "ok" && f.hatchFiltered === true, "poché-walled tiled room fills to the walls", `got ${f.status}`);
  if (f.status === "ok") ok(approx(ringArea(traceRegion(f)), 240000, 0.03), "ring ≈ room", `got ${Math.round(ringArea(traceRegion(f)))}`);
}

console.log("13. classifyHatchSegs unit — extremal/wide/curve/clip rules");
{
  const segs = [];
  for (let x = 100; x <= 700; x += 4) segs.push(x, 100, x, 500);
  const n = segs.length >> 2;
  const meta = new Uint8Array(n + 3);
  segs.push(400.5, 100, 400.5, 500); meta[n] = 4 << 4;            // heavy-pen member (width 4 vs hairline family)
  segs.push(300.5, 100, 300.5, 500); meta[n + 1] = SEG_CURVE;     // curve chord — exempt
  segs.push(200.5, 100, 200.5, 500); meta[n + 2] = SEG_CLIP;      // clip-only — soft outright
  const soft = classifyHatchSegs(segs, meta, 0.5);
  ok(soft[0] === 0 && soft[n - 1] === 0, "extremal rows stay hard (wall-coincident)", `got ${soft[0]},${soft[n - 1]}`);
  ok(soft[1] === 1 && soft[(n >> 1)] === 1, "interior hatch rows go soft", `got ${soft[1]},${soft[n >> 1]}`);
  ok(soft[n] === 0, "heavy-pen member protected (wall overprint)", `got ${soft[n]}`);
  ok(soft[n + 1] === 0, "curve chord exempt", `got ${soft[n + 1]}`);
  ok(soft[n + 2] === 1, "clip-only path soft", `got ${soft[n + 2]}`);
}

console.log("14. meta emission — paint ops, line width, setGState, form XObject matrix");
{
  const OPS = {
    save: 1, restore: 2, transform: 3, constructPath: 4, setLineWidth: 5, setGState: 6,
    moveTo: 10, lineTo: 11, curveTo: 12, curveTo2: 13, curveTo3: 14, closePath: 15, rectangle: 16,
    stroke: 20, closeStroke: 21, fill: 22, eoFill: 23, endPath: 28, clip: 29, eoClip: 30,
    paintFormXObjectBegin: 40, paintFormXObjectEnd: 41,
  };
  const line = (a, b, c, d) => [[OPS.moveTo, OPS.lineTo], [a, b, c, d]];
  const opList = {
    fnArray: [
      OPS.setLineWidth, OPS.constructPath, OPS.stroke,          // stroked, width 2
      OPS.constructPath, OPS.fill,                              // fill-only
      OPS.constructPath, OPS.clip, OPS.endPath,                 // clip-only
      OPS.setGState, OPS.constructPath, OPS.stroke,             // gState LW → 3
      OPS.constructPath,                                        // curveTo → chords
      OPS.paintFormXObjectBegin, OPS.constructPath, OPS.stroke, OPS.paintFormXObjectEnd,
      OPS.constructPath, OPS.stroke,                            // after form: base CTM, base lw
    ],
    argsArray: [
      [2], line(0, 0, 5, 0), null,
      line(0, 0, 5, 1), null,
      line(0, 0, 5, 2), null, null,
      [[["LW", 3]]], line(0, 0, 5, 3), null,
      [[OPS.moveTo, OPS.curveTo], [0, 10, 2, 14, 4, 14, 6, 10]],
      [[2, 0, 0, 2, 10, 10]], line(0, 0, 5, 0), null, null,
      line(0, 0, 4, 4), null,
    ],
  };
  const { segs, meta } = extractVectorGeometry(opList, [1, 0, 0, 1, 0, 0], OPS);
  ok(meta.length === segs.length >> 2, "one meta byte per segment", `${meta.length} vs ${segs.length >> 2}`);
  ok(meta[0] === (2 << 4), "stroked line carries width nibble 2", `got ${meta[0]}`);
  ok(meta[1] === (SEG_FILLONLY | (2 << 4)), "fill-only flagged", `got ${meta[1]}`);
  ok(meta[2] === (SEG_CLIP | (2 << 4)), "clip-only flagged", `got ${meta[2]}`);
  ok(meta[3] === (3 << 4), "setGState LW updates the width", `got ${meta[3]}`);
  ok((meta[4] & SEG_CURVE) === 1, "bezier chords carry SEG_CURVE", `got ${meta[4]}`);
  // form XObject: line (0,0)->(5,0) under [2,0,0,2,10,10] lands at (10,10)->(20,10), width scales ×2
  const fi = 4 + 8;                                            // 4 prior + 8 chords
  ok(segs[fi * 4] === 10 && segs[fi * 4 + 1] === 10 && segs[fi * 4 + 2] === 20 && segs[fi * 4 + 3] === 10,
    "form XObject matrix places its geometry", `got ${segs.slice(fi * 4, fi * 4 + 4)}`);
  ok(meta[fi] === (6 << 4), "device width inside the form = ceil(3×2)", `got ${meta[fi]}`);
  ok(segs[(fi + 1) * 4] === 0 && segs[(fi + 1) * 4 + 2] === 4, "paintFormXObjectEnd pops the matrix", `got ${segs.slice((fi + 1) * 4, (fi + 1) * 4 + 4)}`);
  ok(meta[fi + 1] === (3 << 4), "line width restored after the form", `got ${meta[fi + 1]}`);
}

console.log("15. imageArea emission — |det CTM| summed at image paint ops");
{
  const OPS = {
    save: 1, restore: 2, transform: 3, constructPath: 4, setLineWidth: 5, setGState: 6,
    moveTo: 10, lineTo: 11, curveTo: 12, curveTo2: 13, curveTo3: 14, closePath: 15, rectangle: 16,
    stroke: 20, fill: 22, eoFill: 23, endPath: 28, clip: 29, eoClip: 30,
    paintFormXObjectBegin: 40, paintFormXObjectEnd: 41,
    paintImageXObject: 85, paintInlineImageXObject: 86, paintImageMaskXObject: 87,
  };
  const identity = [1, 0, 0, 1, 0, 0];
  // image placed by a 100×50 CTM → 5000 px²; a second one inside a form XObject
  // whose matrix scales each axis → 0.4×0.8 → |det|=0.32 px²; form pops cleanly after.
  const opList = {
    fnArray: [
      OPS.transform, OPS.paintImageXObject,
      OPS.paintFormXObjectBegin, OPS.paintImageMaskXObject, OPS.paintFormXObjectEnd,
      OPS.paintInlineImageXObject,
    ],
    argsArray: [
      [100, 0, 0, 50, 0, 0], null,
      [[0.004, 0, 0, 0.016, 0, 0]], null, null,   // (100·0.004)×(50·0.016) = 0.4×0.8 → |det|=0.32 px²
      null,                                        // back at the 100×50 CTM → +5000
    ],
  };
  const g = extractVectorGeometry(opList, identity, OPS);
  ok(Math.abs(g.imageArea - (5000 + 0.32 + 5000)) < 1e-9, "imageArea sums the three placements", `got ${g.imageArea}`);
  ok(g.segs.length === 0, "image ops emit no segments", `got ${g.segs.length}`);
  // no image ops at all → imageArea 0
  const opList2 = {
    fnArray: [OPS.constructPath, OPS.stroke],
    argsArray: [[[OPS.moveTo, OPS.lineTo], [0, 0, 5, 0]], null],
  };
  const g2 = extractVectorGeometry(opList2, identity, OPS);
  ok(g2.imageArea === 0, "no image ops → imageArea 0", `got ${g2.imageArea}`);
}

console.log("16. escalationParams — anchors, interpolation, clamping");
{
  const eq = (got, ef, gm, name) => ok(
    Math.abs(got.escalateFrac - ef) < 1e-9 && Math.abs(got.growthMax - gm) < 1e-9,
    name, `got (${got.escalateFrac}, ${got.growthMax}) want (${ef}, ${gm})`);
  eq(escalationParams(SENS_STRICT), HATCH_BOUND_FRAC, 1.5, "Strict anchor: moderate band empties (escalateFrac == HATCH_BOUND_FRAC)");
  eq(escalationParams(SENS_BALANCED), HATCH_ESCALATE_FRAC, HATCH_GROWTH_MAX, "Balanced anchor = the calibrated pair");
  eq(escalationParams(SENS_AGGRESSIVE), 0.20, 4.0, "Aggressive anchor");
  eq(escalationParams(0.25), (HATCH_BOUND_FRAC + HATCH_ESCALATE_FRAC) / 2, (1.5 + HATCH_GROWTH_MAX) / 2, "midpoint Strict↔Balanced interpolates linearly");
  eq(escalationParams(0.75), (HATCH_ESCALATE_FRAC + 0.20) / 2, (HATCH_GROWTH_MAX + 4.0) / 2, "midpoint Balanced↔Aggressive interpolates linearly");
  eq(escalationParams(-3), HATCH_BOUND_FRAC, 1.5, "below 0 clamps to Strict");
  eq(escalationParams(7), 0.20, 4.0, "above 1 clamps to Aggressive");
  eq(escalationParams(NaN), HATCH_ESCALATE_FRAC, HATCH_GROWTH_MAX, "NaN falls back to Balanced");
  eq(escalationParams(undefined), HATCH_ESCALATE_FRAC, HATCH_GROWTH_MAX, "undefined falls back to Balanced");
}

console.log("17. sensitivity presets — the moderate grow-but-verify band");
{
  // The moderate band — a strict "ok" fill bounded ~40% by hatch — is where real
  // hatch-lined rooms sit (OT #32 measured max soft-bounded fraction ~0.63; the
  // old gate only escalated at ≥0.70, so it never fired there). These masks are
  // hand-built so softFrac and the walls-only growth are exact, pinning the
  // DECISION gate: two rooms split by a SOFT (hatch) divider, differing only in
  // the neighbor's size, so removing the divider grows the fill modestly vs.
  // balloons it. Cell bits: 1 = hard (wall), 2 = soft (hatch); ws = 1 so seed
  // px == mask px. lw / rw are the interior widths of the left / right rooms.
  const twoRoomMask = (lw, rw, H) => {
    const MW = 140, MH = 90, OX = 4, OY = 4;             // block floats in a large canvas
    const mask = new Uint8Array(MW * MH);                //   so the 30% leak cap isn't what's under test
    const set = (x, y, v) => { mask[y * MW + x] |= v; };
    const bw = lw + rw + 2;                              // span: |wall| lw |divider| rw |wall|
    for (let x = 0; x <= bw; x++) { set(OX + x, OY, 1); set(OX + x, OY + H + 1, 1); }
    for (let y = 0; y <= H + 1; y++) { set(OX, OY + y, 1); set(OX + bw, OY + y, 1); }
    const divX = OX + 1 + lw;                            // SOFT vertical divider between the rooms
    for (let y = 1; y <= H; y++) set(divX, OY + y, 2);
    let softCount = 0; for (const c of mask) if (c & 2) softCount++;
    return { mo: { mask, mw: MW, mh: MH, ws: 1, softCount }, seed: [OX + 1 + (lw >> 1), OY + 1 + (H >> 1)] };
  };
  // a) moderately hatch-bounded room (softFrac ≈ 0.43 — below the old 0.70 gate,
  //    so the pre-moderate-tier code left it short) recovers past the divider at
  //    the default; walls-only growth ≈ 1.9× stays under HATCH_GROWTH_MAX.
  {
    const { mo, seed } = twoRoomMask(8, 6, 48);
    const strict = floodRegion({ ...mo, softCount: 0 }, seed[0], seed[1]); // softCount 0 disables escalation
    const f = floodRegion(mo, seed[0], seed[1]);                           // 3-arg default
    ok(strict.status === "ok" && f.status === "ok", "both passes land", `got ${strict.status}/${f.status}`);
    ok(f.hatchFiltered === true, "moderate band escalates at the default", `hatchFiltered ${f.hatchFiltered}`);
    ok(f.count > strict.count, "escalated fill larger than strict", `${strict.count} → ${f.count}`);
    const fb = floodRegion(mo, seed[0], seed[1], SENS_BALANCED);
    ok(fb.status === f.status && fb.count === f.count && fb.hatchFiltered === f.hatchFiltered,
      "3-arg call ≡ explicit SENS_BALANCED (default regression)", `${f.count} vs ${fb.count}`);
  }
  // b) growth cap: same left room and softFrac, but the divider opens into a far
  //    larger neighbor (≈6× growth, over the cap) — the escalation is discarded.
  {
    const { mo, seed } = twoRoomMask(8, 40, 48);
    const strict = floodRegion({ ...mo, softCount: 0 }, seed[0], seed[1]);
    const f = floodRegion(mo, seed[0], seed[1]);
    ok(strict.status === "ok" && f.status === "ok", "both passes land", `got ${strict.status}/${f.status}`);
    ok(!f.hatchFiltered, "ballooning walls-only escalation rejected", `hatchFiltered ${f.hatchFiltered}`);
    ok(f.count === strict.count, "the strict fill is preserved unchanged", `${f.count} vs ${strict.count}`);
  }
  // c) Strict empties the moderate band — the room Balanced recovers stays strict
  {
    const { mo, seed } = twoRoomMask(8, 6, 48);
    const balanced = floodRegion(mo, seed[0], seed[1], SENS_BALANCED);
    const strict = floodRegion(mo, seed[0], seed[1], SENS_STRICT);
    ok(balanced.status === "ok" && strict.status === "ok", "both land", `got ${balanced.status}/${strict.status}`);
    ok(balanced.hatchFiltered === true && !strict.hatchFiltered, "Balanced escalates; Strict leaves the strict fill", `hf ${balanced.hatchFiltered}/${strict.hatchFiltered}`);
    ok(strict.count < balanced.count, "Strict returns the smaller pre-escalation region", `${strict.count} vs ${balanced.count}`);
  }
  // d) Aggressive accepts a growth Balanced rejects (≈2.8× — over 2.5, under 4.0)
  {
    const { mo, seed } = twoRoomMask(6, 10, 48);
    const balanced = floodRegion(mo, seed[0], seed[1], SENS_BALANCED);
    const aggressive = floodRegion(mo, seed[0], seed[1], SENS_AGGRESSIVE);
    ok(balanced.status === "ok" && aggressive.status === "ok", "both land", `got ${balanced.status}/${aggressive.status}`);
    ok(!balanced.hatchFiltered, "Balanced rejects the ~2.8× growth", `hatchFiltered ${balanced.hatchFiltered}`);
    ok(aggressive.hatchFiltered === true, "Aggressive accepts it", `hatchFiltered ${aggressive.hatchFiltered}`);
    ok(aggressive.count > balanced.count, "Aggressive recovers the larger region", `${balanced.count} → ${aggressive.count}`);
  }
}

console.log("9. gap bridging — pinholes seal (flagged), doorways never do, watertight untouched");
{
  // top wall stops short: open cells (gx0..gx1, y0) — the hairline drafting gap
  const gappedRoom = (x0, y0, x1, y1, gx0, gx1) =>
    [x0, y0, gx0 - 1, y0, gx1 + 1, y0, x1, y0, x1, y0, x1, y1, x1, y1, x0, y1, x0, y1, x0, y0];
  // a) watertight room: identical result, no rescue flag
  {
    const m = buildMask([...border, ...room], IMG_W, IMG_H, MAXDIM);
    const f = floodRegion(m, 400, 300);
    ok(f.status === "ok" && f.gapBridged === undefined, "clean fill carries no gapBridged", `got ${f.status}/${f.gapBridged}`);
  }
  // b) 4-image-px pinhole (2 mask px at ws 0.5): leaks strict, seals at r=1
  {
    const m = buildMask([...border, ...gappedRoom(100, 100, 700, 500, 398, 402)], IMG_W, IMG_H, MAXDIM);
    const f = floodRegion(m, 400, 300);
    ok(f.status === "ok", "pinhole room rescued", `got ${f.status}`);
    ok(f.status === "ok" && f.gapBridged >= 1, "rescue is flagged with the radius", `gapBridged ${f.gapBridged}`);
    if (f.status === "ok") {
      const area = ringArea(traceRegion(f));
      ok(approx(area, 240000, 0.06), "rescued ring is still the room, not room+outside", `got ${Math.round(area)}`);
    }
  }
  // c) a real doorway (60 image px ≈ 3 ft at 1/4") never seals — the leak stands
  {
    const m = buildMask([...border, ...gappedRoom(100, 100, 700, 500, 370, 430)], IMG_W, IMG_H, MAXDIM);
    const f = floodRegion(m, 400, 300);
    ok(f.status === "leak", "doorway-sized opening keeps leaking", `got ${f.status}`);
  }
  // d) dilateHard: hard bit grows by Chebyshev r; soft bits and fields ride through
  {
    const mw = 9, mh = 9, raw = new Uint8Array(mw * mh);
    raw[4 * mw + 4] = 1; raw[0] = 2;
    const d = dilateHard({ mask: raw, mw, mh, ws: 0.5, softCount: 1 }, 1);
    let hard3x3 = true;
    for (let y = 3; y <= 5; y++) for (let x = 3; x <= 5; x++) if (!(d.mask[y * mw + x] & 1)) hard3x3 = false;
    ok(hard3x3, "3×3 neighborhood is hard");
    ok(!(d.mask[2 * mw + 4] & 1), "radius respected");
    ok(d.mask[0] === 2 && d.ws === 0.5 && d.softCount === 1, "soft bit + fields untouched");
  }
}

console.log("N. floodRegionBBox — enclosure bounds in image px (the sam box seed)");
{
  const m = buildMask([...border, ...room], IMG_W, IMG_H, MAXDIM);
  const f = floodRegion(m, 400, 300);
  ok(f.status === "ok", "fill bounded", `got ${f.status}`);
  if (f.status === "ok") {
    const b = floodRegionBBox(f);
    ok(!!b, "bbox returned");
    // the fill stops at the wall line; allow the mask-cell quantization (1/ws px)
    ok(b && approx(b[0], 100, 0.05) && approx(b[1], 100, 0.05)
         && approx(b[2], 700, 0.05) && approx(b[3], 500, 0.05),
       "bbox ≈ room extent", b ? b.map((v) => v.toFixed(1)).join(",") : "null");
  }
  ok(floodRegionBBox({ region: new Uint8Array(9), mw: 3, mh: 3, ws: 0.5 }) === null,
     "empty region → null");
}

console.log(failed ? `\n${failed} FAILED` : "\nall green");
process.exit(failed ? 1 : 0);
