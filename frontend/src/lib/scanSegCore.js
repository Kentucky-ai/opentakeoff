// Pure-JS core for browser-based scanned sheet wall & room segmentation.
// Zero DOM / browser-API dependencies so Node unit tests (scripts/test_scan_seg.mjs)
// can test readability gating, tiled blending, opening detection, wall snapping,
// and straight-edge room polygonization directly.

export const SCAN_SEG_TILE = 512;
export const SCAN_SEG_OVERLAP = 64;
export const SCAN_SEG_MIN_DIM = 400;
export const SCAN_SEG_MAX_SKEW_DEG = 5.0;

/**
 * Check whether a rendered raster sheet is readable for segmentation.
 * Rejects too-low resolution, blank/low-contrast images, severe blur, and
 * angled/skewed photos instead of returning a bad mask.
 *
 * @param {Uint8Array|Uint8ClampedArray} rgba
 * @param {number} w
 * @param {number} h
 * @param {{ upp?: number }} [opts]
 * @returns {{ readable: boolean, reason?: string, message?: string, skewDeg?: number, edgeDensity?: number }}
 */
export function checkSheetReadability(rgba, w, h, opts = {}) {
  if (!rgba || w < SCAN_SEG_MIN_DIM || h < SCAN_SEG_MIN_DIM) {
    return {
      readable: false,
      reason: "low_resolution",
      message: "Sheet resolution is too low to segment walls reliably. Render or scan at a higher resolution.",
    };
  }
  if (opts.upp && opts.upp > 0 && (1 / opts.upp) < 4) {
    return {
      readable: false,
      reason: "low_resolution",
      message: "Sheet scale is too coarse (< 4 px/ft) to resolve walls and openings.",
    };
  }

  // Downsample stride for fast quality check (~256px max dimension)
  const stride = Math.max(1, Math.floor(Math.max(w, h) / 256));
  const sw = Math.floor(w / stride);
  const sh = Math.floor(h / stride);
  const gray = new Float32Array(sw * sh);
  let sum = 0;
  for (let y = 0; y < sh; y++) {
    const sy = y * stride;
    for (let x = 0; x < sw; x++) {
      const idx = (sy * w + x * stride) * 4;
      const g = (77 * rgba[idx] + 151 * rgba[idx + 1] + 28 * rgba[idx + 2]) / 255.0;
      gray[y * sw + x] = g;
      sum += g;
    }
  }
  const mean = sum / (sw * sh);
  let varSum = 0;
  for (let i = 0; i < gray.length; i++) {
    const d = gray[i] - mean;
    varSum += d * d;
  }
  const std = Math.sqrt(varSum / gray.length);
  if (std < 6.0) {
    return {
      readable: false,
      reason: "low_contrast",
      message: "Sheet appears blank or has too little contrast to detect walls.",
    };
  }

  // Gradient magnitude & orientation histogram (0..90 deg folded for orthogonal plan lines)
  const bins = new Float32Array(90);
  let edgeCount = 0;
  let strongSum = 0;
  let gradEnergy = 0;
  for (let y = 1; y < sh - 1; y++) {
    for (let x = 1; x < sw - 1; x++) {
      const i = y * sw + x;
      const gx =
        (gray[i - sw + 1] + 2 * gray[i + 1] + gray[i + sw + 1]) -
        (gray[i - sw - 1] + 2 * gray[i - 1] + gray[i + sw - 1]);
      const gy =
        (gray[i + sw - 1] + 2 * gray[i + sw] + gray[i + sw + 1]) -
        (gray[i - sw - 1] + 2 * gray[i - sw] + gray[i - sw + 1]);
      const mag = Math.hypot(gx, gy) * 0.25;
      gradEnergy += mag;
      if (mag > 0.12) {
        edgeCount++;
        strongSum += mag;
        let deg = (Math.atan2(gy, gx) * 180) / Math.PI;
        if (deg < 0) deg += 180;
        const mod90 = ((deg % 90) + 90) % 90;
        const b = Math.min(89, Math.floor(mod90));
        bins[b] += mag;
      }
    }
  }

  const edgeDensity = edgeCount / (sw * sh);
  if (edgeDensity < 0.005 || gradEnergy / (sw * sh) < 0.005) {
    return {
      readable: false,
      reason: "blurry",
      message: "Sheet is too blurry or lacks crisp linework to segment walls.",
    };
  }

  // Find dominant orientation mod 90 (0 deg = axis-aligned horizontal/vertical)
  let bestBin = 0;
  let bestWeight = -1;
  for (let b = 0; b < 90; b++) {
    // 3-bin smoothed weight
    const w3 = bins[(b + 89) % 90] + bins[b] + bins[(b + 1) % 90];
    if (w3 > bestWeight) {
      bestWeight = w3;
      bestBin = b;
    }
  }
  const skewDeg = bestBin > 45 ? bestBin - 90 : bestBin;
  const absSkew = Math.abs(skewDeg);

  // Also check how concentrated the energy is around 0/90 vs angled/perspective spread
  const orthoWeight =
    bins[88] + bins[89] + bins[0] + bins[1] + bins[2] +
    bins[87] + bins[3];
  const orthoShare = strongSum > 0 ? orthoWeight / strongSum : 0;

  if (absSkew > SCAN_SEG_MAX_SKEW_DEG || (absSkew > 2.5 && orthoShare < 0.25)) {
    return {
      readable: false,
      reason: "angled_photo",
      skewDeg: Number(skewDeg.toFixed(1)),
      edgeDensity: Number(edgeDensity.toFixed(4)),
      message: `Sheet appears skewed or photographed at an angle (~${Math.abs(skewDeg).toFixed(1)}°). Straighten or re-scan flat before segmenting.`,
    };
  }

  return {
    readable: true,
    skewDeg: Number(skewDeg.toFixed(1)),
    edgeDensity: Number(edgeDensity.toFixed(4)),
  };
}

/**
 * Plan overlapping tiles covering w x h so full-size sheets fit in browser memory.
 * @param {number} w
 * @param {number} h
 * @param {number} [tileSize=512]
 * @param {number} [overlap=64]
 * @returns {Array<{ x0: number, y0: number, cw: number, ch: number }>}
 */
export function planTiles(w, h, tileSize = SCAN_SEG_TILE, overlap = SCAN_SEG_OVERLAP) {
  const step = Math.max(1, tileSize - overlap);
  const xs = [];
  for (let x = 0; x < w; x += step) {
    const x0 = Math.min(x, Math.max(0, w - tileSize));
    if (!xs.length || xs[xs.length - 1] !== x0) xs.push(x0);
    if (x0 + tileSize >= w) break;
  }
  const ys = [];
  for (let y = 0; y < h; y += step) {
    const y0 = Math.min(y, Math.max(0, h - tileSize));
    if (!ys.length || ys[ys.length - 1] !== y0) ys.push(y0);
    if (y0 + tileSize >= h) break;
  }
  const tiles = [];
  for (const y0 of ys) {
    for (const x0 of xs) {
      tiles.push({
        x0,
        y0,
        cw: Math.min(tileSize, w - x0),
        ch: Math.min(tileSize, h - y0),
      });
    }
  }
  return tiles;
}

/** 2D Hann feathering weights for smooth tile blending. */
export function makeTileWindow(tileSize = SCAN_SEG_TILE) {
  const w1 = new Float32Array(tileSize);
  for (let i = 0; i < tileSize; i++) {
    w1[i] = Math.max(1e-3, 0.5 * (1 - Math.cos((2 * Math.PI * i) / (tileSize - 1))));
  }
  const win = new Float32Array(tileSize * tileSize);
  for (let y = 0; y < tileSize; y++) {
    for (let x = 0; x < tileSize; x++) {
      win[y * tileSize + x] = Math.max(1e-3, w1[y] * w1[x]);
    }
  }
  return win;
}

/** Extract NCHW float32 [0..1] RGB tensor for one tile, white-padded if smaller than tileSize. */
export function extractTileNCHW(rgba, fullW, fullH, x0, y0, tileSize = SCAN_SEG_TILE) {
  const plane = tileSize * tileSize;
  const out = new Float32Array(3 * plane);
  out.fill(248 / 255);
  const cw = Math.min(tileSize, fullW - x0);
  const ch = Math.min(tileSize, fullH - y0);
  for (let y = 0; y < ch; y++) {
    const sy = y0 + y;
    for (let x = 0; x < cw; x++) {
      const si = (sy * fullW + (x0 + x)) * 4;
      const di = y * tileSize + x;
      out[di] = rgba[si] / 255;
      out[plane + di] = rgba[si + 1] / 255;
      out[2 * plane + di] = rgba[si + 2] / 255;
    }
  }
  return out;
}

/** Accumulate one tile's 3-channel logits (converted via sigmoid) into full-sheet buffers. */
export function accumulateTileLogits(acc, weightAcc, logits, tile, fullW, tileSize = SCAN_SEG_TILE, win = null) {
  const w2d = win || makeTileWindow(tileSize);
  const plane = tileSize * tileSize;
  const fullPlane = fullW * (weightAcc.length);
  void fullPlane;
  const sheetN = weightAcc.length;
  for (let y = 0; y < tile.ch; y++) {
    const gy = tile.y0 + y;
    for (let x = 0; x < tile.cw; x++) {
      const gx = tile.x0 + x;
      const ti = y * tileSize + x;
      const gi = gy * fullW + gx;
      const wt = w2d[ti];
      weightAcc[gi] += wt;
      for (let c = 0; c < 3; c++) {
        const z = Math.max(-20, Math.min(20, logits[c * plane + ti]));
        const p = 1 / (1 + Math.exp(-z));
        acc[c * sheetN + gi] += p * wt;
      }
    }
  }
}

export function finalizeAccumulatedProbs(acc, weightAcc, w, h) {
  const n = w * h;
  const wall = new Float32Array(n);
  const opening = new Float32Array(n);
  const room = new Float32Array(n);
  for (let i = 0; i < n; i++) {
    const wt = weightAcc[i] > 1e-6 ? weightAcc[i] : 1;
    wall[i] = acc[i] / wt;
    opening[i] = acc[n + i] / wt;
    room[i] = acc[2 * n + i] / wt;
  }
  return { wall, opening, room };
}

/** Douglas-Peucker polygon simplification. */
export function rdpSimplify(pts, eps = 2.5) {
  if (pts.length <= 3) return pts;
  const dmax = (arr, a, b) => {
    let best = 0, idx = -1;
    const dx = b[0] - a[0], dy = b[1] - a[1];
    const len2 = dx * dx + dy * dy;
    for (let i = 1; i < arr.length - 1; i++) {
      const p = arr[i];
      const d = len2 > 1e-9
        ? Math.abs(dy * p[0] - dx * p[1] + b[0] * a[1] - b[1] * a[0]) / Math.sqrt(len2)
        : Math.hypot(p[0] - a[0], p[1] - a[1]);
      if (d > best) { best = d; idx = i; }
    }
    return { best, idx };
  };
  // Closed ring: split at farthest point from pts[0]
  let farIdx = 1, farD = 0;
  for (let i = 1; i < pts.length; i++) {
    const d = Math.hypot(pts[i][0] - pts[0][0], pts[i][1] - pts[0][1]);
    if (d > farD) { farD = d; farIdx = i; }
  }
  const rec = (arr) => {
    if (arr.length <= 2) return arr;
    const { best, idx } = dmax(arr, arr[0], arr[arr.length - 1]);
    if (best <= eps || idx <= 0) return [arr[0], arr[arr.length - 1]];
    const l = rec(arr.slice(0, idx + 1));
    const r = rec(arr.slice(idx));
    return [...l.slice(0, -1), ...r];
  };
  const a = rec(pts.slice(0, farIdx + 1));
  const b = rec([...pts.slice(farIdx), pts[0]]);
  return [...a.slice(0, -1), ...b.slice(0, -1)];
}

/** Snap nearly-horizontal / nearly-vertical edges to straight orthogonal edges. */
export function orthogonalizePoly(poly, angleTolDeg = 6, minEdgePx = 4) {
  if (poly.length < 3) return poly;
  const out = poly.map(([x, y]) => [x, y]);
  const tanTol = Math.tan((angleTolDeg * Math.PI) / 180);
  for (let i = 0; i < out.length; i++) {
    const a = out[i];
    const b = out[(i + 1) % out.length];
    const dx = b[0] - a[0];
    const dy = b[1] - a[1];
    if (Math.abs(dy) <= Math.abs(dx) * tanTol && Math.abs(dx) >= minEdgePx) {
      const avgY = Math.round((a[1] + b[1]) / 2);
      a[1] = avgY;
      b[1] = avgY;
    } else if (Math.abs(dx) <= Math.abs(dy) * tanTol && Math.abs(dy) >= minEdgePx) {
      const avgX = Math.round((a[0] + b[0]) / 2);
      a[0] = avgX;
      b[0] = avgX;
    }
  }
  // Remove duplicate/collinear vertices
  const clean = [];
  for (let i = 0; i < out.length; i++) {
    const prev = clean[clean.length - 1];
    if (!prev || Math.hypot(out[i][0] - prev[0], out[i][1] - prev[1]) >= 2) {
      clean.push(out[i]);
    }
  }
  if (clean.length > 2 && Math.hypot(clean[0][0] - clean[clean.length - 1][0], clean[0][1] - clean[clean.length - 1][1]) < 2) {
    clean.pop();
  }
  return clean;
}

/** Trace outer contour of a 4-connected binary component starting at (sx, sy). */
function traceOuterContour(compMask, w, h, sx, sy) {
  const dirs = [[1, 0], [1, 1], [0, 1], [-1, 1], [-1, 0], [-1, -1], [0, -1], [1, -1]];
  const isSet = (x, y) => x >= 0 && y >= 0 && x < w && y < h && compMask[y * w + x] === 1;
  const pts = [[sx, sy]];
  let cx = sx, cy = sy;
  let dir = 0;
  const maxSteps = w * h;
  for (let step = 0; step < maxSteps; step++) {
    let found = false;
    const startD = (dir + 5) % 8;
    for (let k = 0; k < 8; k++) {
      const nd = (startD + k) % 8;
      const nx = cx + dirs[nd][0];
      const ny = cy + dirs[nd][1];
      if (isSet(nx, ny)) {
        cx = nx;
        cy = ny;
        dir = nd;
        found = true;
        break;
      }
    }
    if (!found || (cx === sx && cy === sy && pts.length > 2)) break;
    pts.push([cx, cy]);
  }
  return pts;
}

/** Connected components (4-connected) over a binary Uint8Array mask. */
function connectedComponents(bin, w, h, minArea) {
  const visited = new Uint8Array(w * h);
  const comps = [];
  const queue = new Int32Array(w * h);
  for (let y = 0; y < h; y++) {
    for (let x = 0; x < w; x++) {
      const idx = y * w + x;
      if (!bin[idx] || visited[idx]) continue;
      let head = 0, tail = 0;
      queue[tail++] = idx;
      visited[idx] = 1;
      let minX = x, maxX = x, minY = y, maxY = y;
      let sumX = 0, sumY = 0;
      const pixels = [];
      while (head < tail) {
        const cur = queue[head++];
        const cx = cur % w;
        const cy = (cur - cx) / w;
        pixels.push(cur);
        if (cx < minX) minX = cx;
        if (cx > maxX) maxX = cx;
        if (cy < minY) minY = cy;
        if (cy > maxY) maxY = cy;
        sumX += cx;
        sumY += cy;
        if (cx > 0 && bin[cur - 1] && !visited[cur - 1]) { visited[cur - 1] = 1; queue[tail++] = cur - 1; }
        if (cx + 1 < w && bin[cur + 1] && !visited[cur + 1]) { visited[cur + 1] = 1; queue[tail++] = cur + 1; }
        if (cy > 0 && bin[cur - w] && !visited[cur - w]) { visited[cur - w] = 1; queue[tail++] = cur - w; }
        if (cy + 1 < h && bin[cur + w] && !visited[cur + w]) { visited[cur + w] = 1; queue[tail++] = cur + w; }
      }
      if (pixels.length >= minArea) {
        comps.push({
          pixels,
          area: pixels.length,
          bbox: [minX, minY, maxX + 1, maxY + 1],
          center: [sumX / pixels.length, sumY / pixels.length],
          start: [x, y],
        });
      }
    }
  }
  return comps;
}

/**
 * Extract wall mask, boundary mask (for One-Click flood), snap points/segments,
 * opening locations, and simplified model-proposed room polygons from 3-channel probs.
 */
export function extractScanGeometry(probs, w, h, opts = {}) {
  const wallThr = opts.wallThr ?? 0.45;
  const openingThr = opts.openingThr ?? 0.40;
  const roomThr = opts.roomThr ?? 0.45;
  const minRoomPx = opts.minRoomPx ?? 400;
  const minOpeningPx = opts.minOpeningPx ?? 24;
  const rdpEps = opts.rdpEps ?? 2.5;
  const n = w * h;

  const wallMask = new Uint8Array(n);
  const openingMask = new Uint8Array(n);
  const boundaryMask = new Uint8Array(n);
  const roomBin = new Uint8Array(n);

  for (let i = 0; i < n; i++) {
    const isW = probs.wall[i] >= wallThr ? 1 : 0;
    const isO = probs.opening[i] >= openingThr ? 1 : 0;
    wallMask[i] = isW;
    openingMask[i] = isO;
    boundaryMask[i] = isW | isO;
    if (probs.room[i] >= roomThr && !isW && !isO) {
      roomBin[i] = 1;
    }
  }

  // 1. Opening locations
  const openingComps = connectedComponents(openingMask, w, h, minOpeningPx);
  const openings = openingComps.map((c, idx) => {
    const [x0, y0, x1, y1] = c.bbox;
    const bw = x1 - x0, bh = y1 - y0;
    let scoreSum = 0;
    for (const p of c.pixels) scoreSum += probs.opening[p];
    return {
      id: `op_${idx + 1}`,
      bbox: c.bbox,
      center: [Math.round(c.center[0]), Math.round(c.center[1])],
      spanPx: Math.max(bw, bh),
      orientation: bw >= bh ? "h" : "v",
      score: Number((scoreSum / c.area).toFixed(3)),
    };
  });

  // 2. Wall snap segments & endpoints (axis-aligned run extraction on wallMask)
  const snapPoints = [];
  const wallSegments = [];
  const minWallRun = opts.minWallRun ?? 16;
  const rowStep = 4;
  // Horizontal wall runs
  for (let y = 2; y < h - 2; y += rowStep) {
    let runStart = -1;
    for (let x = 0; x <= w; x++) {
      const hit = x < w && wallMask[y * w + x] === 1;
      if (hit && runStart < 0) runStart = x;
      else if (!hit && runStart >= 0) {
        if (x - runStart >= minWallRun) {
          wallSegments.push([[runStart, y], [x - 1, y]]);
          snapPoints.push([runStart, y], [x - 1, y]);
        }
        runStart = -1;
      }
    }
  }
  // Vertical wall runs
  for (let x = 2; x < w - 2; x += rowStep) {
    let runStart = -1;
    for (let y = 0; y <= h; y++) {
      const hit = y < h && wallMask[y * w + x] === 1;
      if (hit && runStart < 0) runStart = y;
      else if (!hit && runStart >= 0) {
        if (y - runStart >= minWallRun) {
          wallSegments.push([[x, runStart], [x, y - 1]]);
          snapPoints.push([x, runStart], [x, y - 1]);
        }
        runStart = -1;
      }
    }
  }

  // 3. Candidate room polygons simplified to straight edges
  const roomComps = connectedComponents(roomBin, w, h, minRoomPx);
  const compMask = new Uint8Array(n);
  const rooms = [];
  for (let i = 0; i < roomComps.length; i++) {
    const c = roomComps[i];
    for (const p of c.pixels) compMask[p] = 1;
    const rawContour = traceOuterContour(compMask, w, h, c.start[0], c.start[1]);
    for (const p of c.pixels) compMask[p] = 0;
    const simplified = orthogonalizePoly(rdpSimplify(rawContour, rdpEps));
    if (simplified.length < 3) continue;
    let scoreSum = 0;
    for (const p of c.pixels) scoreSum += probs.room[p];
    rooms.push({
      id: `room_${rooms.length + 1}`,
      poly: simplified,
      bbox: c.bbox,
      center: [Math.round(c.center[0]), Math.round(c.center[1])],
      areaPx: c.area,
      score: Number((scoreSum / c.area).toFixed(3)),
      source: "model-proposed",
    });
  }

  return {
    wallMask,
    openingMask,
    boundaryMask,
    openings,
    wallSegments,
    snapPoints,
    rooms,
  };
}
