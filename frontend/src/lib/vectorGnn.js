/**
 * Relational Graph Neural Network over vector linework (#628).
 *
 * Pure JS inference (no external runtime deps, runs in Web Worker & Node CLI).
 * Classifies each drawing primitive (segment) into 9 classes:
 *   0: wall_face
 *   1: door_swing
 *   2: window
 *   3: hatch
 *   4: dimension_leader
 *   5: text_outline
 *   6: furniture_casework
 *   7: grid_line
 *   8: other
 *
 * Low-confidence predictions (< CONF_THRESHOLD) are left to existing rules.
 * O(N) graph construction via spatial hash grid; scales to 30k+ primitives on CPU.
 */
import WEIGHTS from "./vectorGnnWeights.json" with { type: "json" };

export const GNN_CLASSES = [
  "wall_face",
  "door_swing",
  "window",
  "hatch",
  "dimension_leader",
  "text_outline",
  "furniture_casework",
  "grid_line",
  "other",
];

export const CLS_WALL = 0;
export const CLS_DOOR = 1;
export const CLS_WINDOW = 2;
export const CLS_HATCH = 3;
export const CLS_DIM = 4;
export const CLS_TEXT = 5;
export const CLS_FURN = 6;
export const CLS_GRID = 7;
export const CLS_OTHER = 8;

export const DEFAULT_CONF_THRESHOLD = 0.55;

const SEG_CURVE = 1;
const SEG_CLIP = 2;
const SEG_FILLONLY = 4;
const SEG_POLYARC = 8;

// Pre-pack Float32Arrays from JSON weights once at module load
function packWeights(payload) {
  const w = {};
  for (const [k, arr] of Object.entries(payload.weights)) {
    w[k] = Float32Array.from(arr);
  }
  return {
    dIn: payload.d_in,
    hidden: payload.hidden,
    numRelations: payload.num_relations,
    numLayers: payload.num_layers,
    numClasses: payload.num_classes,
    w,
  };
}

const MODEL = packWeights(WEIGHTS);

function layerFlags(name) {
  if (!name || typeof name !== "string") return [0, 0, 0, 0];
  const u = name.toUpperCase();
  if (/^(0|LAYER\d*|DEFPOINTS|G-ANNO-FLAT)$/.test(u)) return [0, 0, 0, 0];
  return [
    /WALL|PART|STRUC/.test(u) ? 1 : 0,
    /DOOR|GLAZ|WIND/.test(u) ? 1 : 0,
    /ANNO|DIM|TEXT|GRID|TTLB/.test(u) ? 1 : 0,
    /FURN|MILL|CASE|PATT|HATCH|EQPM/.test(u) ? 1 : 0,
  ];
}

function linear(x, n, dIn, dOut, W, b, out) {
  for (let i = 0; i < n; i++) {
    const xOff = i * dIn;
    const oOff = i * dOut;
    for (let o = 0; o < dOut; o++) {
      let sum = b ? b[o] : 0;
      const wOff = o * dIn;
      for (let k = 0; k < dIn; k++) {
        sum += x[xOff + k] * W[wOff + k];
      }
      out[oOff + o] = sum;
    }
  }
}

function addLinear(x, n, dIn, dOut, W, out) {
  for (let i = 0; i < n; i++) {
    const xOff = i * dIn;
    const oOff = i * dOut;
    for (let o = 0; o < dOut; o++) {
      let sum = 0;
      const wOff = o * dIn;
      for (let k = 0; k < dIn; k++) {
        sum += x[xOff + k] * W[wOff + k];
      }
      out[oOff + o] += sum;
    }
  }
}

function layerNormRelu(x, n, dim, gamma, beta) {
  const eps = 1e-5;
  for (let i = 0; i < n; i++) {
    const off = i * dim;
    let mean = 0;
    for (let k = 0; k < dim; k++) mean += x[off + k];
    mean /= dim;
    let v = 0;
    for (let k = 0; k < dim; k++) {
      const d = x[off + k] - mean;
      v += d * d;
    }
    const invStd = 1 / Math.sqrt(v / dim + eps);
    for (let k = 0; k < dim; k++) {
      const norm = (x[off + k] - mean) * invStd * gamma[k] + beta[k];
      x[off + k] = norm > 0 ? norm : 0;
    }
  }
}

/**
 * Build O(N) spatial-hash graph + 28-dim node features, then run 3-layer GNN.
 * Returns { classes: Uint8Array, confidences: Float32Array, counts: Int32Array }.
 */
export function classifyVectorGraph(g, ftPx, texts = []) {
  const n = (g?.segs?.length || 0) >> 2;
  const classes = new Uint8Array(n);
  const confidences = new Float32Array(n);
  const counts = new Int32Array(MODEL.numClasses);
  if (n === 0) return { classes, confidences, counts };

  const ft = Math.max(ftPx || 16, 1);
  const segs = g.segs;
  const meta = g.meta;
  const subpaths = g.subpaths || [];

  const lens = new Float32Array(n);
  const lensFt = new Float32Array(n);
  const ux = new Float32Array(n);
  const uy = new Float32Array(n);
  const mx = new Float32Array(n);
  const my = new Float32Array(n);
  const pens = new Uint8Array(n);

  const penCounts = new Int32Array(16);
  let longCount = 0;
  let maxPen = 1;

  for (let i = 0; i < n; i++) {
    const x1 = segs[i * 4], y1 = segs[i * 4 + 1], x2 = segs[i * 4 + 2], y2 = segs[i * 4 + 3];
    const dx = x2 - x1, dy = y2 - y1;
    const L = Math.hypot(dx, dy);
    const lFt = L / ft;
    lens[i] = L;
    lensFt[i] = lFt;
    const safeL = L > 1e-6 ? L : 1e-6;
    ux[i] = dx / safeL;
    uy[i] = dy / safeL;
    mx[i] = 0.5 * (x1 + x2);
    my[i] = 0.5 * (y1 + y2);
    const p = (meta[i] >> 4) & 0x0f;
    pens[i] = p;
    if (p > maxPen) maxPen = p;
    if (lFt >= 1.5) {
      penCounts[p]++;
      longCount++;
    }
  }

  let modalPen = 1;
  if (longCount > 0) {
    let bestC = -1;
    for (let p = 0; p < 16; p++) {
      if (penCounts[p] > bestC) {
        bestC = penCounts[p];
        modalPen = p;
      }
    }
  } else {
    let bestC = -1;
    const allC = new Int32Array(16);
    for (let i = 0; i < n; i++) allC[pens[i]]++;
    for (let p = 0; p < 16; p++) {
      if (allC[p] > bestC) {
        bestC = allC[p];
        modalPen = p;
      }
    }
  }

  // Subpath stats
  const spClosed = new Float32Array(n);
  const spCntLog = new Float32Array(n);
  const spAspect = new Float32Array(n);
  const spAreaLog = new Float32Array(n);
  const closedBoxes = [];

  for (let sIdx = 0; sIdx < subpaths.length; sIdx++) {
    const sp = subpaths[sIdx];
    const i0 = Math.max(0, sp.i0 || 0);
    const i1 = Math.min(n, sp.i1 || 0);
    const wFt = Math.max(((sp.x1 || 0) - (sp.x0 || 0)) / ft, 0);
    const hFt = Math.max(((sp.y1 || 0) - (sp.y0 || 0)) / ft, 0);
    const cnt = Math.max(i1 - i0, 1);
    const asp = Math.min(wFt, hFt) / Math.max(wFt, hFt, 1e-3);
    const areaL = Math.log1p(wFt * hFt) / 6.0;
    const cl = sp.closed ? 1.0 : 0.0;
    const cntL = Math.log1p(cnt) / 4.0;
    for (let i = i0; i < i1; i++) {
      spClosed[i] = cl;
      spCntLog[i] = cntL;
      spAspect[i] = asp;
      spAreaLog[i] = areaL;
    }
    if (cl && wFt > 0.2 && hFt > 0.2 && wFt < 30.0 && hFt < 30.0) {
      closedBoxes.push([i0, i1, sp.x0, sp.y0, sp.x1, sp.y1]);
    }
  }

  // Near text boxes
  const nearText = new Float32Array(n);
  if (texts && texts.length) {
    const pad = 0.25 * ft;
    // Spatial hash for text boxes to keep O(N + T)
    const tCell = 4.0 * ft;
    const tGrid = new Map();
    for (let ti = 0; ti < texts.length; ti++) {
      const t = texts[ti];
      const cx0 = Math.floor((t.x - pad) / tCell);
      const cx1 = Math.floor((t.x + t.w + pad) / tCell);
      const cy0 = Math.floor((t.y - pad) / tCell);
      const cy1 = Math.floor((t.y + t.h + pad) / tCell);
      for (let cx = cx0; cx <= cx1; cx++) {
        for (let cy = cy0; cy <= cy1; cy++) {
          const k = (cx << 16) ^ cy;
          let arr = tGrid.get(k);
          if (!arr) { arr = []; tGrid.set(k, arr); }
          arr.push(ti);
        }
      }
    }
    for (let i = 0; i < n; i++) {
      const cx = Math.floor(mx[i] / tCell);
      const cy = Math.floor(my[i] / tCell);
      const arr = tGrid.get((cx << 16) ^ cy);
      if (!arr) continue;
      for (let k = 0; k < arr.length; k++) {
        const t = texts[arr[k]];
        if (mx[i] >= t.x - pad && mx[i] <= t.x + t.w + pad && my[i] >= t.y - pad && my[i] <= t.y + t.h + pad) {
          nearText[i] = 1.0;
          break;
        }
      }
    }
  }

  // Spatial hash grid for O(N) edge construction
  const cell = 2.0 * ft;
  const grid = new Map();
  for (let i = 0; i < n; i++) {
    const x1 = segs[i * 4], y1 = segs[i * 4 + 1], x2 = segs[i * 4 + 2], y2 = segs[i * 4 + 3];
    let cx0 = Math.floor(Math.min(x1, x2) / cell);
    let cx1 = Math.floor(Math.max(x1, x2) / cell);
    let cy0 = Math.floor(Math.min(y1, y2) / cell);
    let cy1 = Math.floor(Math.max(y1, y2) / cell);
    if ((cx1 - cx0 + 1) * (cy1 - cy0 + 1) > 64) {
      cx0 = cx1 = Math.floor(mx[i] / cell);
      cy0 = cy1 = Math.floor(my[i] / cell);
    }
    for (let cx = cx0; cx <= cx1; cx++) {
      for (let cy = cy0; cy <= cy1; cy++) {
        const k = cx * 73856093 ^ cy * 19349663;
        let arr = grid.get(k);
        if (!arr) { arr = []; grid.set(k, arr); }
        arr.push(i);
      }
    }
  }

  const adjSrc = [], adjDst = [];
  const colSrc = [], colDst = [];
  const parSrc = [], parDst = [];
  const contSrc = [], contDst = [];

  const adjTol = 0.18 * ft;
  const colLat = 0.12 * ft;
  const colGap = 1.5 * ft;
  const parMin = 0.10 * ft;
  const parMax = 1.8 * ft;

  const localDensity = new Float32Array(n);
  const hasWallPair = new Float32Array(n);
  const hasRegularPitch = new Float32Array(n);
  const adjDeg = new Int32Array(n);
  const colDeg = new Int32Array(n);
  const parDeg = new Int32Array(n);

  const seenStamp = new Int32Array(n);
  let stamp = 0;

  for (let i = 0; i < n; i++) {
    if (meta[i] & SEG_CLIP) continue;
    stamp++;
    const cx = Math.floor(mx[i] / cell);
    const cy = Math.floor(my[i] / cell);
    const cands = [];
    for (let dxC = -1; dxC <= 1; dxC++) {
      for (let dyC = -1; dyC <= 1; dyC++) {
        const arr = grid.get((cx + dxC) * 73856093 ^ (cy + dyC) * 19349663);
        if (!arr) continue;
        for (let k = 0; k < arr.length; k++) {
          const j = arr[k];
          if (j !== i && seenStamp[j] !== stamp) {
            seenStamp[j] = stamp;
            cands.push(j);
            if (cands.length >= 64) break; // cap dense local clutter to keep O(N)
          }
        }
        if (cands.length >= 64) break;
      }
      if (cands.length >= 64) break;
    }

    localDensity[i] = Math.log1p(cands.length) / 5.0;
    const ax1 = segs[i * 4], ay1 = segs[i * 4 + 1], ax2 = segs[i * 4 + 2], ay2 = segs[i * 4 + 3];
    const uxi = ux[i], uyi = uy[i], Li = lens[i];
    const parOffsets = [];

    for (let c = 0; c < cands.length; c++) {
      const j = cands[c];
      if (meta[j] & SEG_CLIP) continue;
      const bx1 = segs[j * 4], by1 = segs[j * 4 + 1], bx2 = segs[j * 4 + 2], by2 = segs[j * 4 + 3];

      const dEe = Math.min(
        Math.hypot(ax1 - bx1, ay1 - by1),
        Math.hypot(ax1 - bx2, ay1 - by2),
        Math.hypot(ax2 - bx1, ay2 - by1),
        Math.hypot(ax2 - bx2, ay2 - by2)
      );
      if (dEe <= adjTol) {
        adjSrc.push(j); adjDst.push(i); adjDeg[i]++;
      } else {
        let t = (bx1 - ax1) * uxi + (by1 - ay1) * uyi;
        let hit = t >= 0 && t <= Li && Math.abs((bx1 - ax1) * uyi - (by1 - ay1) * uxi) <= adjTol;
        if (!hit) {
          t = (bx2 - ax1) * uxi + (by2 - ay1) * uyi;
          hit = t >= 0 && t <= Li && Math.abs((bx2 - ax1) * uyi - (by2 - ay1) * uxi) <= adjTol;
        }
        if (hit) {
          adjSrc.push(j); adjDst.push(i); adjDeg[i]++;
        }
      }

      const dot = Math.abs(uxi * ux[j] + uyi * uy[j]);
      if (dot >= 0.985) {
        const lat = Math.abs((mx[j] - ax1) * uyi - (my[j] - ay1) * uxi);
        const t0 = (bx1 - ax1) * uxi + (by1 - ay1) * uyi;
        const t1 = (bx2 - ax1) * uxi + (by2 - ay1) * uyi;
        const loT = Math.min(t0, t1), hiT = Math.max(t0, t1);
        const overlap = Math.min(Li, hiT) - Math.max(0, loT);
        const gap = Math.max(0, -hiT, loT - Li);
        if (lat <= colLat && gap <= colGap) {
          colSrc.push(j); colDst.push(i); colDeg[i]++;
        } else if (lat >= parMin && lat <= parMax && overlap > 0.25 * ft && overlap >= 0.12 * Math.max(Li, lens[j])) {
          parSrc.push(j); parDst.push(i); parDeg[i]++;
          parOffsets.push(lat);
          if (lat >= 0.25 * ft && lat <= 1.1 * ft && lensFt[i] >= 1.5 && lensFt[j] >= 1.5) {
            hasWallPair[i] = 1.0;
          }
        }
      }
    }

    if (parOffsets.length >= 3) {
      parOffsets.sort((a, b) => a - b);
      const diffs = [];
      for (let k = 0; k < parOffsets.length - 1; k++) {
        const d = parOffsets[k + 1] - parOffsets[k];
        if (d > 0.1 * ft) diffs.push(d);
      }
      if (diffs.length >= 2) {
        const sd = diffs.slice().sort((a, b) => a - b);
        const med = sd[sd.length >> 1];
        if (med > 0) {
          let reg = 0;
          for (let k = 0; k < diffs.length; k++) {
            if (Math.abs(diffs[k] - med) <= 0.25 * med) reg++;
          }
          if (reg >= 0.65 * diffs.length) hasRegularPitch[i] = 1.0;
        }
      }
    }
  }

  // Containment edges via spatial hash of closed boxes
  for (let b = 0; b < closedBoxes.length; b++) {
    const [i0, i1, bx0, by0, bx1, by1] = closedBoxes[b];
    const cx0 = Math.floor(bx0 / cell), cx1 = Math.floor(bx1 / cell);
    const cy0 = Math.floor(by0 / cell), cy1 = Math.floor(by1 / cell);
    if ((cx1 - cx0 + 1) * (cy1 - cy0 + 1) > 100) continue;
    let added = 0;
    stamp++;
    for (let cx = cx0; cx <= cx1 && added < 64; cx++) {
      for (let cy = cy0; cy <= cy1 && added < 64; cy++) {
        const arr = grid.get(cx * 73856093 ^ cy * 19349663);
        if (!arr) continue;
        for (let k = 0; k < arr.length && added < 64; k++) {
          const j = arr[k];
          if (j >= i0 && j < i1) continue;
          if (seenStamp[j] === stamp) continue;
          seenStamp[j] = stamp;
          if (mx[j] >= bx0 && mx[j] <= bx1 && my[j] >= by0 && my[j] <= by1) {
            contSrc.push(i0); contDst.push(j);
            contSrc.push(j); contDst.push(i0);
            added++;
          }
        }
      }
    }
  }

  // Assemble 28-dim node features
  const dIn = MODEL.dIn;
  const X = new Float32Array(n * dIn);
  const hasLayers = !!(g.layerOf && g.layerIds);
  for (let i = 0; i < n; i++) {
    const off = i * dIn;
    const lFt = lensFt[i];
    const aux = Math.abs(ux[i]), auy = Math.abs(uy[i]);
    const mt = meta[i];
    X[off + 0] = Math.log1p(lFt) / 4.0;
    X[off + 1] = Math.min(lFt / 20.0, 1.0);
    X[off + 2] = aux;
    X[off + 3] = auy;
    X[off + 4] = (aux > 0.995 || auy > 0.995) ? 1.0 : 0.0;
    X[off + 5] = (aux > 0.2 && auy > 0.2) ? 1.0 : 0.0;
    X[off + 6] = (mt & SEG_CURVE) ? 1.0 : 0.0;
    X[off + 7] = (mt & SEG_POLYARC) ? 1.0 : 0.0;
    X[off + 8] = spClosed[i];
    X[off + 9] = spCntLog[i];
    X[off + 10] = spAspect[i];
    X[off + 11] = spAreaLog[i];
    X[off + 12] = nearText[i];
    X[off + 13] = pens[i] / maxPen;
    X[off + 14] = pens[i] > modalPen ? 1.0 : 0.0;
    X[off + 15] = (pens[i] - modalPen) / 4.0;
    X[off + 16] = (mt & SEG_FILLONLY) ? 1.0 : 0.0;
    X[off + 17] = lFt < 0.35 ? 1.0 : 0.0;
    X[off + 18] = Math.log1p(adjDeg[i]) / 3.0;
    X[off + 19] = Math.log1p(colDeg[i]) / 3.0;
    X[off + 20] = Math.log1p(parDeg[i]) / 3.0;
    X[off + 21] = localDensity[i];
    X[off + 22] = hasRegularPitch[i];
    X[off + 23] = hasWallPair[i];
    if (hasLayers) {
      const li = g.layerOf[i];
      const lname = li >= 0 ? g.layerIds[li] : null;
      const [lw, lo, la, lf] = layerFlags(lname);
      X[off + 24] = lw;
      X[off + 25] = lo;
      X[off + 26] = la;
      X[off + 27] = lf;
    }
  }

  // Forward pass
  const H = MODEL.hidden;
  const W = MODEL.w;
  const h = new Float32Array(n * H);
  linear(X, n, dIn, H, W["in_proj.weight"], W["in_proj.bias"], h);
  layerNormRelu(h, n, H, W["in_norm.weight"], W["in_norm.bias"]);

  const relEdges = [
    [adjSrc, adjDst],
    [colSrc, colDst],
    [parSrc, parDst],
    [contSrc, contDst],
  ];
  const outBuf = new Float32Array(n * H);
  const aggBuf = new Float32Array(n * H);
  const degBuf = new Float32Array(n);

  for (let l = 0; l < MODEL.numLayers; l++) {
    linear(h, n, H, H, W[`layers.${l}.self_lin.weight`], W[`layers.${l}.self_lin.bias`], outBuf);
    for (let r = 0; r < MODEL.numRelations; r++) {
      const [src, dst] = relEdges[r];
      if (!src.length) continue;
      aggBuf.fill(0);
      degBuf.fill(0);
      for (let e = 0; e < src.length; e++) {
        const s = src[e] * H;
        const d = dst[e] * H;
        degBuf[dst[e]] += 1;
        for (let k = 0; k < H; k++) {
          aggBuf[d + k] += h[s + k];
        }
      }
      for (let i = 0; i < n; i++) {
        const dg = degBuf[i];
        if (dg > 1) {
          const inv = 1 / dg;
          const off = i * H;
          for (let k = 0; k < H; k++) aggBuf[off + k] *= inv;
        }
      }
      addLinear(aggBuf, n, H, H, W[`layers.${l}.rel_lins.${r}.weight`], outBuf);
    }
    layerNormRelu(outBuf, n, H, W[`layers.${l}.norm.weight`], W[`layers.${l}.norm.bias`]);
    for (let i = 0; i < h.length; i++) {
      h[i] += outBuf[i];
    }
  }

  const C = MODEL.numClasses;
  const logits = new Float32Array(n * C);
  linear(h, n, H, C, W["head.weight"], W["head.bias"], logits);

  for (let i = 0; i < n; i++) {
    const off = i * C;
    let maxL = -Infinity;
    let bestC = 0;
    for (let c = 0; c < C; c++) {
      const v = logits[off + c];
      if (v > maxL) { maxL = v; bestC = c; }
    }
    let sumExp = 0;
    for (let c = 0; c < C; c++) {
      sumExp += Math.exp(logits[off + c] - maxL);
    }
    classes[i] = bestC;
    confidences[i] = 1.0 / sumExp;
    counts[bestC]++;
  }

  return { classes, confidences, counts };
}
