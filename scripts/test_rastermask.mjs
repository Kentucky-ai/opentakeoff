// Node tests for the raster boundary mask — One-Click on scanned plans.
// Run: node scripts/test_rastermask.mjs   — exits non-zero on any failure.
// Synthetic RGBA images through buildRasterMask, then the SAME floodRegion/
// traceRegion machinery the vector path uses (the mask shape is the contract).
import { buildRasterMask, toGray, adaptiveThreshold, closeMask, RASTER_RDP_EPS } from "../frontend/src/lib/rastermask.js";
import { floodRegion, traceRegion, ringArea } from "../frontend/src/lib/oneclick.js";

let failed = 0;
const ok = (cond, name, detail = "") => {
  if (cond) console.log(`  ✓ ${name}`);
  else { failed++; console.error(`  ✗ ${name} ${detail}`); }
};

// deterministic PRNG (mulberry32) — noise tests never flake
function rng(seed) {
  let a = seed >>> 0;
  return () => {
    a |= 0; a = (a + 0x6d2b79f5) | 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

// white W×H RGBA image; draw(set) paints gray values (0=black ink, 255=paper)
function makeImage(w, h, draw) {
  const rgba = new Uint8Array(w * h * 4).fill(255);
  const set = (x, y, v) => {
    if (x < 0 || y < 0 || x >= w || y >= h) return;
    const i = (y * w + x) * 4;
    rgba[i] = rgba[i + 1] = rgba[i + 2] = v; rgba[i + 3] = 255;
  };
  draw(set);
  return rgba;
}

// rectangle outline of the given stroke width and ink value
function rectOutline(set, x0, y0, x1, y1, stroke = 2, v = 0, skip) {
  for (let s = 0; s < stroke; s++) {
    for (let x = x0; x <= x1; x++) {
      if (!skip?.(x, y0 + s)) set(x, y0 + s, v);
      if (!skip?.(x, y1 - s)) set(x, y1 - s, v);
    }
    for (let y = y0; y <= y1; y++) {
      if (!skip?.(x0 + s, y)) set(x0 + s, y, v);
      if (!skip?.(x1 - s, y)) set(x1 - s, y, v);
    }
  }
}

const W = 300, H = 300;
// the standard room: 100..200 square, interior ~96×96 after a 2px stroke
const room = (extra, skip) =>
  makeImage(W, H, (set) => { rectOutline(set, 100, 100, 200, 200, 2, 0, skip); extra?.(set); });

console.log("1. clean scanned room floods and traces at the right area");
{
  const mo = buildRasterMask(room(), W, H, 1);
  ok(mo.softCount === 0, "single tier — softCount 0", `got ${mo.softCount}`);
  const f = floodRegion(mo, 150, 150);
  ok(f.status === "ok", "fill bounded", `got ${f.status}`);
  ok(!f.hatchFiltered, "escalation structurally disabled on raster", `got ${f.hatchFiltered}`);
  if (f.status === "ok") {
    const ring = traceRegion(f, RASTER_RDP_EPS);
    const area = ringArea(ring);
    // interior ≈ 96² = 9216; contour rides just inside the ink
    ok(area > 8500 && area < 9800, "area ≈ interior 96²", `got ${Math.round(area)}`);
  }
}

console.log("2. broken scan lines: flood's own gap bridging rescues an unclosed mask (flagged); closing stays clean");
{
  // 1px slits through the full stroke thickness of the TOP wall — a faded-ink dropout.
  // Historically this leaked outright with bridge:false; floodRegion's leak
  // recovery (gap bridging, oneclick.js) now seals pinhole dropouts even on an
  // unclosed mask — but must say so on provenance, not pass as a clean fill.
  const gaps = (x, y) => y <= 101 && x % 40 === 0 && x > 100 && x < 200;
  const img = room(undefined, gaps);
  const noBridge = buildRasterMask(img, W, H, 1, { bridge: false });
  const fNo = floodRegion(noBridge, 150, 150);
  ok(fNo.status === "ok", "1px dropouts rescued by gap bridging", `got ${fNo.status}`);
  ok(fNo.status === "ok" && (fNo.gapBridged || 0) >= 1, "the rescue is flagged", `gapBridged ${fNo.gapBridged}`);
  const bridged = buildRasterMask(img, W, H, 1);
  const fYes = floodRegion(bridged, 150, 150);
  ok(fYes.status === "ok", "default closing seals the dropouts", `got ${fYes.status}`);
  ok(fYes.status === "ok" && fYes.gapBridged === undefined, "closing keeps the fill clean — no rescue needed", `gapBridged ${fYes.gapBridged}`);
  if (fYes.status === "ok") {
    const area = ringArea(traceRegion(fYes, RASTER_RDP_EPS));
    ok(area > 8300 && area < 9800, "closing must not shrink the room", `got ${Math.round(area)}`);
  }
}

console.log("3. scanner noise never becomes barrier");
{
  const r = rng(7);
  const img = makeImage(W, H, (set) => {
    for (let y = 0; y < H; y++) for (let x = 0; x < W; x++) set(x, y, 200 + Math.floor(r() * 56)); // speckled paper
    rectOutline(set, 100, 100, 200, 200, 2, 0);
  });
  const mo = buildRasterMask(img, W, H, 1);
  // off-line ink fraction stays tiny
  let ink = 0;
  for (let y = 0; y < H; y++) for (let x = 0; x < W; x++) {
    if (x >= 96 && x <= 204 && y >= 96 && y <= 204) continue; // skip the room band
    ink += mo.mask[y * mo.mw + x];
  }
  ok(ink / (W * H) < 0.02, "noise ink fraction < 2%", `got ${(ink / (W * H)).toFixed(4)}`);
  const f = floodRegion(mo, 150, 150);
  ok(f.status === "ok", "room still floods on noisy paper", `got ${f.status}`);
}

console.log("4. text islands inside the room don't block or shrink the fill");
{
  const img = room((set) => {
    // a few word-blob islands
    for (const [bx, by] of [[130, 140], [155, 160], [140, 175]]) {
      for (let y = 0; y < 6; y++) for (let x = 0; x < 18; x++) set(bx + x, by + y, 0);
    }
  });
  const mo = buildRasterMask(img, W, H, 1);
  const f = floodRegion(mo, 110, 110);   // seed in open floor, not on a blob
  ok(f.status === "ok", "fill bounded with text islands", `got ${f.status}`);
  if (f.status === "ok") {
    const area = ringArea(traceRegion(f, RASTER_RDP_EPS));
    // outer contour ignores islands — full room, same semantics as vector columns
    ok(area > 8500 && area < 9800, "outer ring ignores the islands", `got ${Math.round(area)}`);
  }
}

console.log("5. gray-shaded room floods to its boundary (adaptive beats global)");
{
  const img = makeImage(W, H, (set) => {
    for (let y = 102; y <= 198; y++) for (let x = 102; x <= 198; x++) set(x, y, 190); // light-gray fill
    rectOutline(set, 100, 100, 200, 200, 2, 0);
  });
  const mo = buildRasterMask(img, W, H, 1);
  const f = floodRegion(mo, 150, 150);
  ok(f.status === "ok", "a shaded interior reads as paper, not barrier", `got ${f.status}`);
  if (f.status === "ok") {
    const area = ringArea(traceRegion(f, RASTER_RDP_EPS));
    ok(area > 8000 && area < 9800, "shaded room ≈ full room", `got ${Math.round(area)}`);
  }
}

console.log("6. a real doorway gap leaks (closing can't bridge 12px)");
{
  const img = room(undefined, (x, y) => y <= 103 && x >= 144 && x <= 156);  // 13px opening in the top wall
  const mo = buildRasterMask(img, W, H, 1);
  const f = floodRegion(mo, 150, 150);
  ok(f.status === "leak", "doorway-sized gap still leaks", `got ${f.status}`);
}

console.log("7. a tiny enclosed speck reports tiny");
{
  const img = room((set) => rectOutline(set, 148, 148, 153, 153, 1, 0));  // 4×4 interior < TINY_PX
  const mo = buildRasterMask(img, W, H, 1);
  const f = floodRegion(mo, 150, 150);
  ok(f.status === "tiny", "speck interior reports tiny", `got ${f.status}`);
}

console.log("8. negative scan (blueprint) inverts and floods");
{
  const img = makeImage(W, H, (set) => {
    for (let y = 0; y < H; y++) for (let x = 0; x < W; x++) set(x, y, 30);  // dark paper
    rectOutline(set, 100, 100, 200, 200, 2, 220);                          // light ink
  });
  const mo = buildRasterMask(img, W, H, 1);
  const f = floodRegion(mo, 150, 150);
  ok(f.status === "ok", "polarity check flips the blueprint", `got ${f.status}`);
  if (f.status === "ok") {
    const area = ringArea(traceRegion(f, RASTER_RDP_EPS));
    ok(area > 8000 && area < 9800, "inverted room ≈ full room", `got ${Math.round(area)}`);
  }
}

console.log("9. thick solid walls stay solid (absolute dark floor)");
{
  const img = makeImage(W, H, (set) => rectOutline(set, 96, 96, 204, 204, 8, 0));  // 8px band
  const mo = buildRasterMask(img, W, H, 1);
  // the wall core must be barrier — without the dark floor the adaptive rule
  // hollows a thick band into a paper corridor
  let core = 0;
  for (let x = 120; x <= 180; x++) core += mo.mask[99 * mo.mw + x];
  ok(core > 55, "wall core mostly ink", `got ${core}/61`);
  const f = floodRegion(mo, 150, 150);
  ok(f.status === "ok", "interior still floods", `got ${f.status}`);
}

console.log("10. illumination gradient alone produces no ink");
{
  const img = makeImage(W, H, (set) => {
    for (let y = 0; y < H; y++) for (let x = 0; x < W; x++) set(x, y, 255 - Math.round((x / W) * 85)); // 255→170 sweep
  });
  const { gray } = toGray(img, W * H);
  const mask = adaptiveThreshold(gray, W, H);
  let ink = 0;
  for (let i = 0; i < mask.length; i++) ink += mask[i];
  ok(ink === 0, "a smooth gradient is illumination, not ink", `got ${ink}`);
}

console.log("11. closeMask is width-preserving where there is no gap");
{
  const img = room();
  const { gray } = toGray(img, W * H);
  const before = adaptiveThreshold(gray, W, H);
  const after = closeMask(before, W, H);
  let nBefore = 0, nAfter = 0;
  for (let i = 0; i < before.length; i++) { nBefore += before[i]; nAfter += after[i]; }
  // closing may add a handful of corner px but must not thicken lines wholesale
  ok(nAfter <= nBefore * 1.05, "ink count grows ≤5% under closing", `${nBefore} → ${nAfter}`);
}

console.log(failed ? `\n${failed} FAILED` : "\nall green");
process.exit(failed ? 1 : 0);
