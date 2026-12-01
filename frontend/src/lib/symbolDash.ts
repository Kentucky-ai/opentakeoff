// Dashed linework for the symbol sweep (2026-10-22).
//
// A dashed symbol (a demolished light fixture, an existing-to-remove device, a dashed equipment outline) is drawn
// with its dash pattern starting wherever the CAD line starts, so two instances of the same block put their dashes
// at different phases: the seed's dash falls in the other instance's gap. Reid Hall E1.0's dashed 2x4 fixtures all
// came back as questions "missing the 19 px horizontal…". This module finds dash chains — collinear short strokes
// separated by small gaps, three or more in a row — and the GAP BRIDGES between them, so the matcher can let a dashed
// seed stroke be covered across another instance's gaps. Solid strokes never use the bridges: a dashed instance does
// not answer for a solid seed, and the extra-ink guard still tells a solid instance from a dashed seed.

export const DASH_MAX_LEN = 32;     // px: a dash is at most this long
export const DASH_GAP_MAX = 10;     // px: and the gap to the next dash at most this
const DASH_ANGLE_COS = Math.cos((6 * Math.PI) / 180);
const DASH_OFFSET = 1.0;            // px: the next dash sits on the same line within this
const DASH_MIN_CHAIN = 3;

export interface DashChains {
  /** 1 for a stroke that belongs to a dash chain of DASH_MIN_CHAIN or more. */
  isDash: Uint8Array;
  /** Flat [x1,y1,x2,y2,…] gap bridges between consecutive dashes of those chains. */
  bridges: number[];
}

/** Dash chains of a flat segment array. Pure; O(n · local density). */
export function dashChains(segs: ArrayLike<number>): DashChains {
  const n = segs.length >> 2;
  const isDash = new Uint8Array(n);
  const cell = DASH_GAP_MAX;
  const grid = new Map<number, number[]>();
  const key = (cx: number, cy: number): number => cx * 73856093 ^ cy * 19349663;
  const len = new Float64Array(n);
  for (let i = 0; i < n; i++) {
    const L = Math.hypot(segs[i * 4 + 2] - segs[i * 4], segs[i * 4 + 3] - segs[i * 4 + 1]);
    len[i] = L;
    if (L < 0.5 || L > DASH_MAX_LEN) continue;
    for (let e = 0; e < 2; e++) {
      const k = key(Math.floor(segs[i * 4 + 2 * e] / cell), Math.floor(segs[i * 4 + 2 * e + 1] / cell));
      const a = grid.get(k);
      if (a) a.push(i * 2 + e); else grid.set(k, [i * 2 + e]);
    }
  }
  const parent = new Int32Array(n);
  for (let i = 0; i < n; i++) parent[i] = i;
  const find = (i: number): number => { while (parent[i] !== i) { parent[i] = parent[parent[i]]; i = parent[i]; } return i; };
  const links: Array<[number, number, number, number, number, number]> = [];   // [i, j, px, py, qx, qy]
  for (let i = 0; i < n; i++) {
    const L = len[i];
    if (L < 0.5 || L > DASH_MAX_LEN) continue;
    const ux = (segs[i * 4 + 2] - segs[i * 4]) / L, uy = (segs[i * 4 + 3] - segs[i * 4 + 1]) / L;
    // the end at e, looking outward along the stroke
    for (let e = 0; e < 2; e++) {
      const px = segs[i * 4 + 2 * e], py = segs[i * 4 + 2 * e + 1];
      const dx = e ? ux : -ux, dy = e ? uy : -uy;
      let best = -1, bestD = Infinity, bx = 0, by = 0;
      const cx = Math.floor(px / cell), cy = Math.floor(py / cell);
      for (let gy = cy - 1; gy <= cy + 1; gy++) for (let gx = cx - 1; gx <= cx + 1; gx++) {
        const a = grid.get(key(gx, gy));
        if (!a) continue;
        for (const code of a) {
          const j = code >> 1;
          if (j === i) continue;
          const qx = segs[j * 4 + 2 * (code & 1)], qy = segs[j * 4 + 2 * (code & 1) + 1];
          const vx = qx - px, vy = qy - py;
          const along = vx * dx + vy * dy;
          if (along < 0.5 || along > DASH_GAP_MAX) continue;            // a real gap, ahead of this end
          if (Math.abs(vx * dy - vy * dx) > DASH_OFFSET) continue;      // on the same line
          const Lj = len[j];
          const jx = (segs[j * 4 + 2] - segs[j * 4]) / Lj, jy = (segs[j * 4 + 3] - segs[j * 4 + 1]) / Lj;
          if (Math.abs(jx * ux + jy * uy) < DASH_ANGLE_COS) continue;   // running the same way
          // the near end of j, not its far end
          const ox = segs[j * 4 + 2 * (1 - (code & 1))], oy = segs[j * 4 + 2 * (1 - (code & 1)) + 1];
          if ((ox - px) * dx + (oy - py) * dy <= along) continue;
          if (along < bestD) { bestD = along; best = j; bx = qx; by = qy; }
        }
      }
      if (best >= 0 && i < best) links.push([i, best, px, py, bx, by]);
      if (best >= 0) { const ri = find(i), rj = find(best); if (ri !== rj) parent[ri] = rj; }
    }
  }
  const size = new Map<number, number>();
  for (let i = 0; i < n; i++) if (len[i] >= 0.5 && len[i] <= DASH_MAX_LEN) size.set(find(i), (size.get(find(i)) || 0) + 1);
  for (let i = 0; i < n; i++) if (len[i] >= 0.5 && len[i] <= DASH_MAX_LEN && (size.get(find(i)) || 0) >= DASH_MIN_CHAIN) isDash[i] = 1;
  const bridges: number[] = [];
  for (const [i, , px, py, qx, qy] of links) if (isDash[i]) bridges.push(px, py, qx, qy);
  return { isDash, bridges };
}

const SHEET_DASHES = new WeakMap<object, DashChains>();
/** dashChains of a sheet's segment array, once per array. */
export function sheetDashChains(segs: number[]): DashChains {
  let hit = SHEET_DASHES.get(segs);
  if (!hit) { hit = dashChains(segs); SHEET_DASHES.set(segs, hit); }
  return hit;
}
