// samcore — the pure math of the SAM2 click-to-room tier, shared by the
// browser canvas (lib/samclick.js) and the server engine (mcp/sam.js). One
// window law, one component rule, one mask→ring conversion — the agent path
// and the canvas path must never disagree about what a click means.
//
// Window discipline mirrors training (blueprint-vision RUNBOOK-sam2): square
// windows on a geometric size ladder (×1.5 from 256 pt), grid-snapped so
// nearby clicks share an encoder embedding, SHIFTED inside the page rather
// than clamped (a clamped crop distorts the 1024 model space; the encoder
// pads page-edge remainders with white instead).
import { traceRegion } from "./oneclick.js";

export const SAM_BASE_SPAN_PT = 256;   // training grid base
export const SAM_GROW = 1.5;           // training level ratio (not the flood's 1.7)
export const SAM_MIN_SPAN_FT = 30;     // ≥2.5× a typical ~12 ft room; escapes grow it
export const SAM_MIN_SPAN_PT = 512;    // floor keeps 1/8" sheets at the MEASURED 576-pt level (17:1 A/B config) — only enlarged scales change
export const SAM_MAX_TRIES = 3;
export const SAM_MODEL_PX = 1024;
export const SAM_EDGE_CELLS = 2;       // ring this close to the window edge = outgrew it

/** Smallest ladder level covering SAM_MIN_SPAN_FT (calibrated) with the
 * SAM_MIN_SPAN_PT sharpness floor, or level 2 (576 pt ≈ the flood ladder's
 * start) with no scale. Training sized windows ~2.5× the ROOM in drawing
 * units, so the start level must track the sheet's scale — a hard feet law
 * ballooned to 1296 pt on 1/4" enlarged unit plans and squeezed the room
 * into a coarse corner of the 256-cell mask (a 1/4" enlarged unit plan).
 * Undershooting is cheap (the escape ladder grows); overshooting is not. */
export function samStartLevel(unitsPerPx) {
  if (!unitsPerPx) return 2;
  const ftPerPt = 2 * unitsPerPx;
  let k = 0;
  while (k < 6) {
    const span = SAM_BASE_SPAN_PT * SAM_GROW ** k;
    if (span * ftPerPt >= SAM_MIN_SPAN_FT && span >= SAM_MIN_SPAN_PT) break;
    k++;
  }
  return k;
}

/** Square window (page fractions) of `span` pt centered on the seed, snapped
 * to a span/2 grid and shifted — never shrunk — to stay on the page. */
export function samWindow(seedNorm, span, pagePt) {
  const [W, H] = pagePt;
  const g = span / 2;
  let cx = Math.round((seedNorm[0] * W) / g) * g;
  let cy = Math.round((seedNorm[1] * H) / g) * g;
  cx = Math.min(Math.max(cx, span / 2), Math.max(span / 2, W - span / 2));
  cy = Math.min(Math.max(cy, span / 2), Math.max(span / 2, H - span / 2));
  return [
    Math.max(0, (cx - span / 2) / W), Math.max(0, (cy - span / 2) / H),
    Math.min(1, (cx + span / 2) / W), Math.min(1, (cy + span / 2) / H),
  ];
}

/** Keep only the mask component containing the seed cell — the decoder can
 * answer with satellite blobs and a room is one region by definition. */
export function seedComponent(mask, size, sx, sy) {
  const idx = (x, y) => y * size + x;
  if (!mask[idx(sx, sy)]) {
    // pole clicks land on open floor, but a snapped window can put the seed a
    // cell off the mask — take the nearest lit cell within a small radius
    let found = null;
    for (let r = 1; r <= 4 && !found; r++) {
      for (let dy = -r; dy <= r && !found; dy++) for (let dx = -r; dx <= r; dx++) {
        const x = sx + dx, y = sy + dy;
        if (x >= 0 && y >= 0 && x < size && y < size && mask[idx(x, y)]) { found = [x, y]; break; }
      }
    }
    if (!found) return null;
    [sx, sy] = found;
  }
  const out = new Uint8Array(size * size);
  const stack = [idx(sx, sy)];
  out[stack[0]] = 1;
  while (stack.length) {
    const i = stack.pop();
    const x = i % size, y = (i / size) | 0;
    for (const [dx, dy] of [[1, 0], [-1, 0], [0, 1], [0, -1]]) {
      const nx = x + dx, ny = y + dy;
      if (nx < 0 || ny < 0 || nx >= size || ny >= size) continue;
      const j = idx(nx, ny);
      if (mask[j] && !out[j]) { out[j] = 1; stack.push(j); }
    }
  }
  return out;
}

/** Mask component → ring in WINDOW image px (canvas scale), plus whether the
 * ring hugs the window edge (the grow-and-retry signal). */
export function maskToWindowRing(comp, size, winImgPx) {
  const ring = traceRegion({ region: comp, mw: size, mh: size, ws: size / winImgPx });
  if (ring.length < 3) return { ring: null, escaped: false };
  const edgePx = SAM_EDGE_CELLS * (winImgPx / size);
  let escaped = false;
  for (const [x, y] of ring) {
    if (x <= edgePx || y <= edgePx || x >= winImgPx - edgePx || y >= winImgPx - edgePx) { escaped = true; break; }
  }
  return { ring, escaped };
}
