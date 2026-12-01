// sam.js — the SAM2 click-to-room tier (VIS-E-014 sam2-room-v1), server side.
//
// Perception proposes, vector geometry refines: the model answers "which
// pixels are this room" for a click; the ring still comes from the SAME
// pipeline as the vector tier — traceRegion → snapVertices onto real CAD
// endpoints → straightenDoorRuns. The mask never ships as geometry; its
// TRACE does, snapped to the linework. Zero-dependency (engine_cli runs it
// from the deployed tree, no mcp/node_modules).
//
// The window/component/ring math lives in frontend/src/lib/samcore.js —
// shared with the canvas path (lib/samclick.js) so the agent's click and the
// estimator's click can never trace differently.
import { snapVertices } from "../frontend/src/lib/oneclick.js";
import {
  samStartLevel, samWindow, seedComponent, maskToWindowRing,
  SAM_BASE_SPAN_PT, SAM_GROW, SAM_MAX_TRIES, SAM_MODEL_PX,
} from "../frontend/src/lib/samcore.js";
import { vecToSegs, endpointIndex, PX_PER_PT, SNAP_TOL_PX, straightenDoorRuns } from "./tracevec.js";

export { samStartLevel, samWindow, seedComponent };   // engine-side test surface

const b64ToBytes = (s) => {
  if (typeof Buffer !== "undefined") return Buffer.from(s, "base64");
  const bin = atob(s), out = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
  return out;
};

// One attempt on one window. fetchSam({crop, points, labels}) resolves to the
// backend's {mask_b64, iou, size} (or {error}).
async function sampleWindow(fetchSam, crop, seedNorm, pagePt) {
  const [W, H] = pagePt;
  const [x0, y0, x1, y1] = crop;
  // model space: the SQUARE window rendered to 1024² (page-edge remainder is
  // white padding on the bottom/right — sam_room.py pads, never distorts)
  const spanPt = Math.max((x1 - x0) * W, (y1 - y0) * H);
  const toModel = (nx, ny) => [((nx - x0) * W / spanPt) * SAM_MODEL_PX, ((ny - y0) * H / spanPt) * SAM_MODEL_PX];
  const seedM = toModel(seedNorm[0], seedNorm[1]);
  const res = await fetchSam({ crop, points: [[+seedM[0].toFixed(2), +seedM[1].toFixed(2)]], labels: [1] });
  if (!res || res.error) return { status: "sam_error", error: res?.error || "no reply" };
  const size = res.size || 256;
  const mask = b64ToBytes(res.mask_b64);
  const cell = SAM_MODEL_PX / size;
  const comp = seedComponent(mask, size, Math.min(size - 1, (seedM[0] / cell) | 0),
                             Math.min(size - 1, (seedM[1] / cell) | 0));
  if (!comp) return { status: "empty_mask", iou: res.iou };
  const winImgPx = spanPt * PX_PER_PT;
  const { ring, escaped } = maskToWindowRing(comp, size, winImgPx);
  if (!ring) return { status: "tiny", iou: res.iou };
  return { status: escaped ? "escaped" : "ok", ring, iou: res.iou, spanPt };
}

/** The SAM retry ladder. fetchVectors is the standard sheet-vectors bridge —
 * used only to SNAP the mask's ring onto CAD endpoints and straighten door
 * crossings; a truncated/absent payload degrades to the unsnapped ring
 * (snapped:false) instead of failing: the mask, unlike the flood, needs no
 * linework to bound the room. */
export async function traceRoomSam(fetchSam, fetchVectors, pagePt, seedNorm, unitsPerPx = 0) {
  const [W, H] = pagePt;
  let level = samStartLevel(unitsPerPx);
  let last = null;
  for (let t = 0; t < SAM_MAX_TRIES; t++, level++) {
    const span = Math.min(SAM_BASE_SPAN_PT * SAM_GROW ** level, Math.max(W, H));
    const crop = samWindow(seedNorm, span, pagePt);
    last = await sampleWindow(fetchSam, crop, seedNorm, pagePt);
    last.window = crop;
    if (last.status === "ok") {
      const [x0, y0] = crop;
      let ring = last.ring, snapped = false, straightened = 0;
      const vec = await fetchVectors(crop).catch(() => null);
      if (vec && vec.seg_count && !vec.truncated) {
        const { segsPx, meta, roles } = vecToSegs(vec, crop, pagePt);
        const snappedRaw = snapVertices(ring, endpointIndex(segsPx), SNAP_TOL_PX);
        const s = straightenDoorRuns(snappedRaw, segsPx, roles, meta);
        ring = s.ring; straightened = s.straightened; snapped = true;
      }
      return {
        status: "ok", engine: "sam2", window: crop, sam_iou: +(+last.iou).toFixed(4),
        snapped, ...(straightened ? { door_straightened: straightened } : {}),
        verts_norm: ring.map(([x, y]) => [
          +(x0 + (x / PX_PER_PT) / W).toFixed(6),
          +(y0 + (y / PX_PER_PT) / H).toFixed(6),
        ]),
      };
    }
    if (last.status !== "escaped") break;   // sam_error/empty/tiny: growing never helps
  }
  return { ...last, engine: "sam2", ring: undefined };
}
