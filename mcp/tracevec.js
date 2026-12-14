// tracevec — the pngjs-FREE half of the trace core: the vector tier.
//
// Split out of trace.js so the zero-dependency engine CLI
// (scripts/engine_cli.mjs, which the BACKEND spawns — the deployed tree has no
// mcp/node_modules) can run the vector tracer without dragging in pngjs. The
// raster tier (PNG decode) stays in trace.js, which re-exports everything here
// so every existing consumer keeps one import surface.
import { floodRegion, traceRegion, ringArea, buildMask, snapVertices, doorChordOpts, MASK_MAX_DIM, SENS_BALANCED, minRoomCells, straightenDoorRuns as _straightenDoorRuns } from "../frontend/src/lib/oneclick.js";
import { ringSelfIntersects } from "../frontend/src/lib/geometry.js";
import { classifyLayerName, layerRoleCodes, segRoles } from "../frontend/src/lib/layers.js";
import { floodRoomProposal } from "../frontend/src/lib/reading/roomsRecovery.mjs";
import { SETTINGS as READING_SETTINGS } from "../frontend/src/lib/reading/settings.mjs";

// Vector path (#97). The canvas renders at 2 px per PDF point, and matching it
// exactly is the point: same px-per-point ⇒ same mask cell size ⇒ the same
// hatch classification decisions the estimator sees, not merely similar ones.
export const PX_PER_PT = 2;
export const SNAP_TOL_PX = 6;       // lib/oneclick snapVertices default — CAD corners sit well inside this

export const START_SPAN_PT = 460;   // first window ≈ ±25 ft at 1/8" scale
export const GROW = 1.7;            // window growth per retry
export const MAX_TRIES = 3;
export const EDGE_PX = 3;           // ring this close to the crop edge = escaped

// ── vector path (#97) ───────────────────────────────────────────────────────
// The raster path above traces a PICTURE of the linework, so its corners land
// on pixel centers and its precision moves with render resolution. This one
// traces the linework itself: the PDF's segments → the SAME buildMask the
// canvas uses (hatch classification and all) → flood → trace → snap the corners
// onto real segment endpoints. Vertices land on CAD coordinates, and the
// result stops depending on how big a picture we drew.
//
// One px-per-point (PX_PER_PT) is shared with the canvas so the mask cells are
// the same size on both sides — classifyHatchSegs is calibrated in mask px, and
// a different cell size would quietly re-tune every hatch constant.

/** Segment endpoints → a nearest() lookup for snapVertices, on a spatial hash. */
export function endpointIndex(segsPx, cell = SNAP_TOL_PX) {
  const buckets = new Map();
  const key = (x, y) => `${Math.floor(x / cell)},${Math.floor(y / cell)}`;
  for (let i = 0; i + 3 < segsPx.length; i += 4) {
    for (const p of [[segsPx[i], segsPx[i + 1]], [segsPx[i + 2], segsPx[i + 3]]]) {
      const k = key(p[0], p[1]);
      let b = buckets.get(k);
      if (!b) buckets.set(k, (b = []));
      b.push(p);
    }
  }
  return (x, y, maxDist) => {
    let best = null, bestD = maxDist;
    const cx = Math.floor(x / cell), cy = Math.floor(y / cell);
    const r = Math.max(1, Math.ceil(maxDist / cell));
    for (let dx = -r; dx <= r; dx++) for (let dy = -r; dy <= r; dy++) {
      for (const p of buckets.get(`${cx + dx},${cy + dy}`) || []) {
        const d = Math.hypot(p[0] - x, p[1] - y);
        if (d <= bestD) { bestD = d; best = p; }
      }
    }
    return best;
  };
}

// straightenDoorRuns moved to lib/oneclick.js (#229 canvas parity) — the
// canvas traceRing and this vector tier apply the SAME threshold rule.
export { straightenDoorRuns } from "../frontend/src/lib/oneclick.js";

// Window payload → mask-space segments. Shared by the flood tier below and the
// SAM tier (mcp/sam.js), so both build the ring from IDENTICAL segments, meta
// nibbles and stated-layer roles — one conversion, never two.
export function vecToSegs(vec, crop, pagePt) {
  const [W, H] = pagePt;
  const [x0, y0, x1, y1] = crop;
  const imgW = Math.max(2, Math.round((x1 - x0) * W * PX_PER_PT));
  const imgH = Math.max(2, Math.round((y1 - y0) * H * PX_PER_PT));
  const toPx = (nx, ny) => [(nx - x0) * W * PX_PER_PT, (ny - y0) * H * PX_PER_PT];

  const segsPx = new Array(vec.segs.length);
  const meta = new Uint8Array(vec.flags.length);
  for (let i = 0, si = 0; i + 3 < vec.segs.length; i += 4, si++) {
    const a = toPx(vec.segs[i], vec.segs[i + 1]);
    const b = toPx(vec.segs[i + 2], vec.segs[i + 3]);
    segsPx[i] = a[0]; segsPx[i + 1] = a[1]; segsPx[i + 2] = b[0]; segsPx[i + 3] = b[1];
    // the width nibble is device width — the server sends POINTS precisely so
    // this scaling happens here, at the resolution the mask is actually built at
    const devW = Math.min(15, Math.max(0, Math.ceil((vec.widths[si] || 0) * PX_PER_PT)));
    meta[si] = (vec.flags[si] & 0x0f) | (devW << 4);
  }

  // #180's follow-up, discharged: stated PDF-layer roles feed the mask ahead
  // of the pitch heuristics — the SAME lib/layers.js classification the canvas
  // one-click runs, fed from the endpoint's layer facts (`layers` +
  // `seg_layers` ride the reply only when the sheet actually has OCGs; their
  // absence short-circuits to the exact pre-layer mask). The server already
  // excludes ink on layers hidden in the default config (fitz honors OCG
  // visibility when interpreting the file), so ROLE_HIDDEN largely never
  // fires here — kept anyway for defense.
  let roles = null;
  if (vec.layers && vec.layers.length && vec.seg_layers) {
    const infoById = new Map(vec.layers.map((L, k) =>
      [k, { role: classifyLayerName(String(L?.name ?? "")).role, visible: L?.on !== false }]));
    roles = segRoles(vec.seg_layers, layerRoleCodes(vec.layers.map((_, k) => k), infoById));
  }
  return { segsPx, meta, roles, imgW, imgH, toPx };
}

// One attempt on one window's vector payload. `vec` = the sheet-vectors reply
// (normalized segs + flags + widths), crop = [x0,y0,x1,y1] page fractions.
// recoveryMode: the staged gap-seal recovery for a refused flood. Off unless the caller asks, so a window
// attempt is always the plain mask flood; traceRoomVector asks only after its whole window ladder has failed.
export function traceOnVectors(vec, crop, seedNorm, pagePt, unitsPerPx = 0, sensitivity = SENS_BALANCED, recoveryMode = "off") {
  if (!vec || !vec.seg_count) return { status: "no_vectors" };
  // A truncated payload is a mask with holes in it, and a mask with holes leaks
  // into the corridor and returns a confident wrong room. Refuse and let the
  // caller fall back to the raster path, which at least sees every pixel.
  if (vec.truncated) return { status: "truncated" };
  const [x0, y0] = crop;
  const [W, H] = pagePt;
  const { segsPx, meta, roles, imgW, imgH, toPx } = vecToSegs(vec, crop, pagePt);
  // #98: same door-chord range the canvas uses. At PX_PER_PT one image px is
  // exactly units_per_px feet — the identical relationship the canvas mask has,
  // which is why one helper can serve both.
  const doors = doorChordOpts(unitsPerPx);
  const maskObj = buildMask(segsPx, imgW, imgH, MASK_MAX_DIM, meta,
    { ...(doors ? { doorChords: doors } : {}), ...(roles ? { roles } : {}), ...(unitsPerPx > 0 ? { ftPerPx: unitsPerPx } : {}) });
  const seed = toPx(seedNorm[0], seedNorm[1]);
  if (seed[0] < 0 || seed[1] < 0 || seed[0] >= imgW || seed[1] >= imgH) return { status: "seed_outside", source: "vector" };
  // Calibrated sub-room tier: a strict fill smaller than any real finished
  // space is a pattern cell, not a room — escalate as trapped (whole-floor
  // tile hatch).
  const f = floodRoomProposal(maskObj, seed[0], seed[1], sensitivity, minRoomCells(unitsPerPx, maskObj.ws),
    {mode:recoveryMode, unitsPerPx});
  if (f.status !== "ok") return { status: f.status, source: "vector" };
  const ring = traceRegion(f);
  if (ring.length < 3) return { status: "tiny", source: "vector" };
  let escaped = false;
  for (const [x, y] of ring) {
    if (x <= EDGE_PX || y <= EDGE_PX || x >= imgW - EDGE_PX || y >= imgH - EDGE_PX) { escaped = true; break; }
  }
  const snappedRaw = snapVertices(ring, endpointIndex(segsPx), SNAP_TOL_PX);
  const { ring: snapped, straightened } = _straightenDoorRuns(snappedRaw, segsPx, roles, meta);
  const normalize = points => points.map(([x, y]) => [
    +(x0 + (x / PX_PER_PT) / W).toFixed(6),
    +(y0 + (y / PX_PER_PT) / H).toFixed(6),
  ]);
  // Snapping must never turn a valid flood contour into a crossing or a
  // touching loop. Keep the original contour when CAD refinement is unsafe.
  const simple = points => points.length >= 3 &&
    new Set(points.map(p => p.join(","))).size === points.length &&
    !ringSelfIntersects(points) && Math.abs(ringArea(points)) > 0;
  let verts_norm = normalize(snapped);
  const refinementRejected = !simple(verts_norm);
  if (refinementRejected) verts_norm = normalize(ring);
  if (!simple(verts_norm)) return {status:"invalid_geometry", source:"vector"};
  return {
    ...(refinementRejected ? {precision_note:"Unsafe CAD snapping withheld; original flood contour retained"} : {}),
    status: escaped ? "escaped" : "ok", verts_norm, px: [imgW, imgH],
    source: "vector", hatch_filtered: !!f.hatchFiltered, door_chords: maskObj.chordCount || 0,
    // stated PDF layers fed this mask (vs. pure heuristics) — drives report it
    layered: !!roles,
    ...(f.readingEngine ? {reading_engine:f.readingEngine, proposal:true, review:f.review} : {}),
    // door-hugging vertices dropped so the crossing lands at the threshold
    ...(!refinementRejected && straightened ? { door_straightened: straightened } : {}),
    snapped: !refinementRejected && (snappedRaw.length !== ring.length || snappedRaw.some((p, i) => p[0] !== ring[i][0] || p[1] !== ring[i][1])),
  };
}

/** Layer names whose stated role means their ink never bounds a room —
 * the droppable set for a truncation retry. Classification stays HERE (the
 * lib/layers.js rulebook); the server filters by name only. */
export function droppableLayers(layers) {
  const out = [];
  for (const L of layers || []) {
    if (L?.on === false) { out.push(L.name); continue; }
    const { role } = classifyLayerName(String(L?.name ?? ""));
    if (role === "annotation" || role === "finish-pattern" || role === "demolition") out.push(L.name);
  }
  return out;
}

// The vector retry ladder — same window discipline as the raster one.
// fetchVectors(crop, dropLayers?) resolves to the sheet-vectors reply for that
// window; dropLayers (layer names) asks the server to leave those layers'
// ink out of the payload entirely.
export async function traceRoomVector(fetchVectors, pagePt, seedNorm, unitsPerPx = 0, sensitivity = SENS_BALANCED, readingMode = READING_SETTINGS.modes.rooms) {
  const [W, H] = pagePt;
  let span = START_SPAN_PT;
  let last = null;
  let sheet = null;   // sheet-level scan signal, carried out for the tiering
  let lastVec = null, lastCrop = null;
  for (let i = 0; i < MAX_TRIES; i++) {
    const crop = [
      Math.max(0, seedNorm[0] - span / 2 / W), Math.max(0, seedNorm[1] - span / 2 / H),
      Math.min(1, seedNorm[0] + span / 2 / W), Math.min(1, seedNorm[1] + span / 2 / H),
    ];
    let vec = await fetchVectors(crop);
    // image_frac / seg_total are SHEET-level (the endpoint computes them over
    // the whole page, not the crop), so the first fetch already tells us
    // whether this is a scan wrapper — no extra round trip to find out.
    if (vec && sheet === null) sheet = { image_frac: +vec.image_frac || 0, seg_total: +vec.seg_total || 0 };
    // Truncated + the sheet STATES its layers → one retry with the stated
    // annotation/pattern/demolition ink left out server-side, so the whole
    // segment budget goes to ink that can actually bound a room. This is
    // where layer-aware masking pays on DENSE sheets: the pre-layer answer
    // here was "refuse and go raster", losing CAD precision exactly where
    // the drawing is busiest. Backends that predate drop_layer ignore the
    // extra params and return the same truncated payload — harmless.
    if (vec && vec.truncated && vec.layers && vec.layers.length) {
      const drop = droppableLayers(vec.layers);
      if (drop.length) {
        const filtered = await fetchVectors(crop, drop);
        if (filtered && !filtered.truncated) vec = filtered;
      }
    }
    last = traceOnVectors(vec, crop, seedNorm, pagePt, unitsPerPx, sensitivity, "off");
    last.window = crop;
    if (sheet) last.sheet = sheet;
    lastVec = vec; lastCrop = crop;
    if (last.status === "ok") return last;
    // no vectors / truncated: the raster fallback is the answer, and growing
    // the window only makes truncation worse
    if (last.status === "no_vectors" || last.status === "truncated") return last;
    if (last.status !== "escaped" && last.status !== "leak") return last;   // tiny/boundary: growing never helps
    span *= GROW;
    if (span > Math.max(W, H)) break;
  }
  return recoverAfterLadder(last, lastVec, lastCrop, seedNorm, pagePt, unitsPerPx, sensitivity, sheet, readingMode);
}

// Gap-seal recovery runs ONLY after the plain flood has failed in every window of the ladder: a ring the
// ladder would have found (in a larger window) is never replaced by a recovered proposal.
const NOT_RECOVERABLE = new Set(["ok", "no_vectors", "truncated", "seed_outside"]);
function recoverAfterLadder(last, vec, crop, seedNorm, pagePt, unitsPerPx, sensitivity, sheet, mode) {
  if (!last || !vec || mode === "off" || NOT_RECOVERABLE.has(last.status)) return last;
  const recovered = traceOnVectors(vec, crop, seedNorm, pagePt, unitsPerPx, sensitivity, mode);
  if (recovered.status !== "ok" || !recovered.reading_engine) return last;
  recovered.window = crop;
  if (sheet) recovered.sheet = sheet;
  return recovered;
}


// Quantities from a normalized ring: page fractions → PDF points → feet via
// the sheet's canvas calibration (units_per_px is ft per CANVAS px; the canvas
// renders at 2 px per point, so ft/pt = 2 × units_per_px).
export function ringQuantities(verts_norm, pagePt, unitsPerPx) {
  if (!unitsPerPx) return {};
  const [W, H] = pagePt;
  const ftPerPt = 2 * unitsPerPx;
  const pts = verts_norm.map(([x, y]) => [x * W * ftPerPt, y * H * ftPerPt]);
  let perim = 0;
  for (let i = 0; i < pts.length; i++) {
    const [ax, ay] = pts[i], [bx, by] = pts[(i + 1) % pts.length];
    perim += Math.hypot(bx - ax, by - ay);
  }
  return { area_sf: +ringArea(pts).toFixed(1), perimeter_lf: +perim.toFixed(1) };
}
