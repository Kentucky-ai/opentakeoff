// trace_room core — seed point in, wall-traced room boundary out.
//
// The SAME flood/trace pipeline the canvas one-click uses (lib/oneclick.js +
// lib/rastermask.js, both pure JS), fed from a rendered sheet-image crop
// instead of the in-browser mask: render a window around the seed, binarize
// (Bradley–Roth adaptive), flood from the seed bounded by the plan's ink,
// Moore-trace the outer contour, RDP-simplify. An agent's coarse "somewhere
// inside the room" seed becomes an exact boundary — the locate/trace gap the
// first live drives kept hitting.
//
// Window discipline: start tight (fidelity), grow on evidence. A flood that
// leaks (>30% of the window) or a ring that touches the crop edge means the
// room continues past the window — expand and retry, up to MAX_TRIES. A room
// that still escapes a near-half-sheet window is genuinely unenclosed on the
// plan (open-plan boundary): report that honestly instead of returning a
// window-shaped rectangle.
import { PNG } from "pngjs";
import { buildRasterMask, RASTER_RDP_EPS, RASTER_MIN_IMG_FRAC, RASTER_MIN_SEGS } from "../frontend/src/lib/rastermask.js";
import {buildSelectedRasterMask} from "../frontend/src/lib/reading/rasterMaskCandidate.mjs";
import {SETTINGS as READING_SETTINGS} from "../frontend/src/lib/reading/settings.mjs";
import { floodRegion, traceRegion, ringArea, buildMask, snapVertices, doorChordOpts, MASK_MAX_DIM, SENS_BALANCED } from "../frontend/src/lib/oneclick.js";



// One attempt on one rendered window. png = Buffer of the crop render,
// crop = [x0,y0,x1,y1] page fractions, seedNorm = [x,y] page fractions.
export function traceOnCrop(png, crop, seedNorm, sensitivity = SENS_BALANCED, readingMode = READING_SETTINGS.modes.rooms) {
  const img = PNG.sync.read(png);
  const [x0, y0, x1, y1] = crop;
  const sx = Math.round(((seedNorm[0] - x0) / (x1 - x0)) * img.width);
  const sy = Math.round(((seedNorm[1] - y0) / (y1 - y0)) * img.height);
  if (sx < 0 || sy < 0 || sx >= img.width || sy >= img.height) return { status: "seed_outside" };
  const maskObj = buildSelectedRasterMask(img.data, img.width, img.height, 1,{mode:readingMode});
  const f = floodRegion(maskObj, sx, sy, sensitivity);
  // source is "raster" here — this function floods PIXELS. The two returns
  // below said "vector", copy-pasted from the vector twin: masked in practice
  // because traceRoomTiered spreads its own source over the result, but a
  // direct traceRoom caller was being told the wrong engine failed.
  if (f.status !== "ok") return { status: f.status, source: "raster" };
  const ring = traceRegion(f, RASTER_RDP_EPS);
  if (ring.length < 3) return { status: "tiny", source: "raster" };
  let escaped = false;
  for (const [x, y] of ring) {
    if (x <= EDGE_PX || y <= EDGE_PX || x >= img.width - EDGE_PX || y >= img.height - EDGE_PX) { escaped = true; break; }
  }
  const verts_norm = ring.map(([x, y]) => [
    +(x0 + (x / img.width) * (x1 - x0)).toFixed(6),
    +(y0 + (y / img.height) * (y1 - y0)).toFixed(6),
  ]);
  // raster_traced rides the RESULT, not just the source string: it is the flag
  // that reaches the committed origin, so a shape traced from pixels stays
  // distinguishable from one traced from CAD coordinates forever after.
  return { status: escaped ? "escaped" : "ok", verts_norm, px: [img.width, img.height], source: "raster", raster_traced: true };
}

// The vector tier lives in tracevec.js (pngjs-free, engine-CLI-shareable);
// re-exported here so trace.js stays the one import surface for consumers.
import { START_SPAN_PT, GROW, MAX_TRIES, EDGE_PX, PX_PER_PT, SNAP_TOL_PX,
         endpointIndex, traceOnVectors, droppableLayers, traceRoomVector, ringQuantities } from "./tracevec.js";
export { START_SPAN_PT, GROW, MAX_TRIES, EDGE_PX, PX_PER_PT, SNAP_TOL_PX,
         endpointIndex, traceOnVectors, droppableLayers, traceRoomVector, ringQuantities };

// The tiered entry point the tool calls: vector when the sheet has linework,
// raster otherwise — the same tiering the canvas one-click already does.
// A vector attempt that comes back no_vectors/truncated falls through; a vector
// attempt that comes back with a real geometric verdict (escaped/tiny/leak) is
// the answer, because the raster of the same window would say the same thing
// less precisely.
export async function traceRoomTiered(fetchVectors, renderCrop, pagePt, seedNorm, unitsPerPx = 0, sensitivity = SENS_BALANCED, readingMode = READING_SETTINGS.modes.rooms) {
  let v = null;
  try {
    v = await traceRoomVector(fetchVectors, pagePt, seedNorm, unitsPerPx, sensitivity, readingMode);
  } catch (e) {
    // A backend that predates the sheet-vectors endpoint 404s, and a tracer
    // that dies on that is worse than one that traces a little less exactly.
    // Any failure to READ the vectors degrades to raster; only a vector
    // verdict about the GEOMETRY is allowed to be the final answer.
    v = { status: `unavailable: ${String(e?.message || e).slice(0, 120)}` };
  }
  // Scan-wrapper policy, the canvas's rule verbatim (rastermask.js owns both
  // thresholds): a sheet that is mostly placed image with almost no linework
  // is a picture of a plan. Its few vectors are a title block or a stamped
  // grid, and a flood bounded by those returns a confident WRONG room —
  // "escaped" or a corridor-sized ring — which the tiering below would then
  // treat as a final geometric verdict and never look at the pixels. On such a
  // sheet the pixels are primary and a vector verdict is only a hint.
  const sheet = v && v.sheet;
  const scanDominant = !!sheet && sheet.image_frac >= RASTER_MIN_IMG_FRAC && sheet.seg_total < RASTER_MIN_SEGS;
  const vectorAnswered = v && v.status !== "no_vectors" && v.status !== "truncated" && !String(v.status).startsWith("unavailable");
  if (vectorAnswered && !scanDominant) return v;
  const r = await traceRoom(renderCrop, pagePt, seedNorm, sensitivity, readingMode);
  return {
    ...r, source: "raster", raster_traced: true,
    vector_fallback: v ? v.status : "unavailable",
    ...(scanDominant ? { raster_primary: "scan wrapper — mostly placed image, almost no linework; pixels are the boundary here, not the vectors" } : {}),
  };
}

// The retry ladder. renderCrop(crop) must resolve to the PNG Buffer of that
// window (the tool wires it to the sheet-image endpoint). pagePt = [W,H].
export async function traceRoom(renderCrop, pagePt, seedNorm, sensitivity = SENS_BALANCED, readingMode = READING_SETTINGS.modes.rooms) {
  const [W, H] = pagePt;
  let span = START_SPAN_PT;
  let last = null;
  for (let i = 0; i < MAX_TRIES; i++) {
    const crop = [
      Math.max(0, seedNorm[0] - span / 2 / W), Math.max(0, seedNorm[1] - span / 2 / H),
      Math.min(1, seedNorm[0] + span / 2 / W), Math.min(1, seedNorm[1] + span / 2 / H),
    ];
    const png = await renderCrop(crop);
    last = traceOnCrop(png, crop, seedNorm, sensitivity, readingMode);
    last.window = crop;
    if (last.status === "ok") return last;
    if (last.status !== "escaped" && last.status !== "leak") return last;   // tiny/unreadable: growing never helps
    span *= GROW;
    if (span > Math.max(W, H)) break;
  }
  return last;
}

