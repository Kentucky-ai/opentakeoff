import assert from "node:assert/strict";
import {
  SCAN_SEG_TILE,
  accumulateTileLogits,
  checkSheetReadability,
  extractScanGeometry,
  extractTileNCHW,
  finalizeAccumulatedProbs,
  makeTileWindow,
  orthogonalizePoly,
  planTiles,
  rdpSimplify,
} from "../frontend/src/lib/scanSegCore.js";

function makeRgba(w, h, fill = 248) {
  const buf = new Uint8ClampedArray(w * h * 4);
  for (let i = 0; i < w * h; i++) {
    buf[i * 4] = fill;
    buf[i * 4 + 1] = fill;
    buf[i * 4 + 2] = fill;
    buf[i * 4 + 3] = 255;
  }
  return buf;
}

function drawRectStroke(rgba, w, h, x0, y0, x1, y1, thick = 4, val = 20) {
  const setPx = (x, y) => {
    if (x < 0 || y < 0 || x >= w || y >= h) return;
    const i = (y * w + x) * 4;
    rgba[i] = rgba[i + 1] = rgba[i + 2] = val;
  };
  for (let t = -thick; t <= thick; t++) {
    for (let x = x0; x <= x1; x++) { setPx(x, y0 + t); setPx(x, y1 + t); }
    for (let y = y0; y <= y1; y++) { setPx(x0 + t, y); setPx(x1 + t, y); }
  }
}

function drawLine(rgba, w, h, x0, y0, x1, y1, thick = 3, val = 20) {
  const steps = Math.max(Math.abs(x1 - x0), Math.abs(y1 - y0), 1);
  for (let s = 0; s <= steps; s++) {
    const cx = Math.round(x0 + ((x1 - x0) * s) / steps);
    const cy = Math.round(y0 + ((y1 - y0) * s) / steps);
    for (let dy = -thick; dy <= thick; dy++) {
      for (let dx = -thick; dx <= thick; dx++) {
        const x = cx + dx, y = cy + dy;
        if (x >= 0 && y >= 0 && x < w && y < h) {
          const i = (y * w + x) * 4;
          rgba[i] = rgba[i + 1] = rgba[i + 2] = val;
        }
      }
    }
  }
}

// 1. Readability gate
{
  const tiny = makeRgba(200, 200);
  const g1 = checkSheetReadability(tiny, 200, 200);
  assert.equal(g1.readable, false);
  assert.equal(g1.reason, "low_resolution");

  const blank = makeRgba(600, 600);
  const g2 = checkSheetReadability(blank, 600, 600);
  assert.equal(g2.readable, false);
  assert.equal(g2.reason, "low_contrast");

  // Angled/skewed lines (~20 deg)
  const skewed = makeRgba(600, 600);
  for (let k = 80; k <= 480; k += 80) {
    drawLine(skewed, 600, 600, 60, k, 520, k + 170, 3, 15);
    drawLine(skewed, 600, 600, k, 60, k - 140, 520, 3, 15);
  }
  const g3 = checkSheetReadability(skewed, 600, 600);
  assert.equal(g3.readable, false);
  assert.equal(g3.reason, "angled_photo");

  // Clean orthogonal plan
  const clean = makeRgba(600, 600);
  drawRectStroke(clean, 600, 600, 60, 60, 540, 540, 4, 15);
  drawLine(clean, 600, 600, 300, 60, 300, 540, 4, 15);
  drawLine(clean, 600, 600, 60, 300, 540, 300, 4, 15);
  const g4 = checkSheetReadability(clean, 600, 600);
  assert.equal(g4.readable, true);
  assert.ok(Math.abs(g4.skewDeg) <= 2);
}

// 2. Tiled planning & Hann blending
{
  const tiles = planTiles(900, 700, 512, 64);
  assert.equal(tiles.length, 4);
  const acc = new Float32Array(3 * 900 * 700);
  const wAcc = new Float32Array(900 * 700);
  const win = makeTileWindow(SCAN_SEG_TILE);
  const rgba = makeRgba(900, 700, 240);
  for (const t of tiles) {
    const inp = extractTileNCHW(rgba, 900, 700, t.x0, t.y0, SCAN_SEG_TILE);
    assert.equal(inp.length, 3 * SCAN_SEG_TILE * SCAN_SEG_TILE);
    const logits = new Float32Array(3 * SCAN_SEG_TILE * SCAN_SEG_TILE);
    logits.fill(2.0); // sigmoid(2) ~= 0.8808
    accumulateTileLogits(acc, wAcc, logits, t, 900, SCAN_SEG_TILE, win);
  }
  const probs = finalizeAccumulatedProbs(acc, wAcc, 900, 700);
  assert.ok(Math.abs(probs.wall[450 * 900 + 450] - 0.8808) < 0.01);
  assert.ok(Math.abs(probs.room[699 * 900 + 899] - 0.8808) < 0.01);
}

// 3. Geometry extraction: wall snap, openings, straight-edge model-proposed rooms
{
  const w = 240, h = 240, n = w * h;
  const wall = new Float32Array(n);
  const opening = new Float32Array(n);
  const room = new Float32Array(n);

  // Outer wall box [20..220, 20..220] thickness 6, interior divider at x=120
  for (let y = 20; y <= 220; y++) {
    for (let x = 20; x <= 220; x++) {
      const onOuter = x < 26 || x > 214 || y < 26 || y > 214;
      const onMid = x >= 117 && x <= 123;
      const inDoor = onMid && y >= 100 && y <= 130;
      const idx = y * w + x;
      if (inDoor) {
        opening[idx] = 0.92;
      } else if (onOuter || onMid) {
        wall[idx] = 0.95;
      } else {
        room[idx] = 0.90;
      }
    }
  }

  const geom = extractScanGeometry({ wall, opening, room }, w, h, { minRoomPx: 400 });
  assert.equal(geom.openings.length, 1);
  assert.equal(geom.openings[0].orientation, "v");
  assert.ok(geom.snapPoints.length >= 4);
  assert.ok(geom.wallSegments.length >= 2);
  assert.equal(geom.rooms.length, 2);
  for (const r of geom.rooms) {
    assert.equal(r.source, "model-proposed");
    assert.ok(r.poly.length >= 4 && r.poly.length <= 8);
  }
}

// 4. RDP + orthogonalizePoly keeps straight edges
{
  const noisy = [[10, 10], [50, 11], [100, 10], [101, 60], [100, 110], [11, 111]];
  const simp = orthogonalizePoly(rdpSimplify(noisy, 2.5));
  assert.equal(simp.length, 4);
}

console.log("all scan_seg tests green");
