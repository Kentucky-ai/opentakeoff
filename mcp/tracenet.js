// tracenet — the NET room engine for the agent path (OT #330/#334 port).
//
// The canvas builds a sheet's wall network in a worker and asks it for rooms
// by click; the agent must trace THE SAME way (the who-aimed-it rule), so this
// runs the identical lib/netroom.js engine over the backend's whole-sheet ink
// (sheet_image.extract_sheet_ink). One conversion from the backend's
// device-independent payload (normalized segs, split flags/widths in POINTS,
// subpaths with normalized bboxes, word rectangles) into the engine's frame —
// the canvas's baseline frame, PX_PER_PT (2 px per PDF point), meta byte with
// the pen nibble — so a click here and a click on the canvas read the same
// walls at the same feet-true thresholds.
//
// pngjs-free and jsts-only (through lib/polyarr.ts), so the zero-dependency
// engine CLI can run it: jsts resolves from frontend/node_modules, which the
// deployed tree has (the frontend builds there).
import { buildNet, netRoomAt, netRoomAtSealed, netFieldAt } from "../frontend/src/lib/netroom.js";
import { PX_PER_PT } from "./tracevec.js";

const PEN_MAX = 15;

/** Backend ink payload → the engine's VectorGeometry-shaped input, in baseline
 *  image px. `widths` are PDF points; the canvas's pen nibble is the device
 *  width at the baseline render (ceil, capped at 15), so ×PX_PER_PT here. */
export function inkToGeometry(ink, pagePt) {
  const [W, H] = pagePt;
  const sx = W * PX_PER_PT, sy = H * PX_PER_PT;
  const n = ink.flags.length;
  const segs = new Array(n * 4);
  const meta = new Uint8Array(n);
  for (let i = 0; i < n; i++) {
    segs[i * 4] = ink.segs[i * 4] * sx; segs[i * 4 + 1] = ink.segs[i * 4 + 1] * sy;
    segs[i * 4 + 2] = ink.segs[i * 4 + 2] * sx; segs[i * 4 + 3] = ink.segs[i * 4 + 3] * sy;
    const devW = Math.min(PEN_MAX, Math.max(0, Math.ceil((ink.widths[i] || 0) * PX_PER_PT)));
    meta[i] = (ink.flags[i] & 0x0f) | (devW << 4);
  }
  const subpaths = (ink.subpaths || []).map((s) => ({
    i0: s.i0, i1: s.i1, x0: s.x0 * sx, y0: s.y0 * sy, x1: s.x1 * sx, y1: s.y1 * sy,
    closed: !!s.closed, flags: (s.flags & 0x0f) | ((meta[s.i0] >> 4) << 4), fillLum: 0,
  }));
  const texts = (ink.texts || []).map((t) => ({ x: t.x * sx, y: t.y * sy, w: t.w * sx, h: t.h * sy }));
  return { segs, meta, subpaths, texts, sx, sy };
}

/** Trace the room (or, with mode "field", the finish field) under a seed on a
 *  whole-sheet ink payload. `unitsPerPx` is feet per BASELINE px (the canvas
 *  sheet scale); the engine's thresholds are feet-true, so it is required.
 *  Returns the agent contract: {status:"ok", verts_norm, area_sf,
 *  perimeter_lf, faces, net:true, ...} or a refusal with a reason. */
export function netTraceRoom(ink, pagePt, seedNorm, unitsPerPx, mode = "room") {
  if (!(unitsPerPx > 0)) return { status: "no_scale", reason: "the net engine's thresholds are feet-true — set_scale first" };
  if (!ink || !ink.flags || !ink.flags.length) return { status: "no_vectors", reason: "no linework on this sheet — a scan, or an empty page" };
  if (!ink.subpaths || !ink.subpaths.length) return { status: "no_vectors", reason: "no drawn figures on this sheet" };
  const g = inkToGeometry(ink, pagePt);
  const ftPx = 1 / unitsPerPx;
  const t0 = Date.now();
  const geometry = { segs: g.segs, meta: g.meta, subpaths: g.subpaths };
  const net = buildNet(geometry, ftPx, g.texts);
  const ms = Date.now() - t0;
  const x = seedNorm[0] * g.sx, y = seedNorm[1] * g.sy;
  let r = mode === "field" ? netFieldAt(net, x, y, ftPx) : netRoomAt(net, x, y, ftPx);
  // no room: the second try bridges door/window-scale gaps (netRoomAtSealed) and says so in the answer
  if (!r && mode !== "field") r = netRoomAtSealed(geometry, ftPx, g.texts, net, x, y);
  const faces = net && net.arr ? net.arr.faces.length : 0;
  if (!r || !r.ring || r.ring.length < 3) {
    return { status: "open", reason: faces
      ? "the seed isn't inside an enclosed space of the wall network — open plan, an unenclosed seed, or a boundary the walls don't close"
      : "the wall network found no enclosed faces on this sheet (uniform-pen or hatch-claimed linework)",
      faces, net: true, net_starved: !!net?.starved, ms };
  }
  const verts_norm = r.ring.map(([px, py]) => [+(px / g.sx).toFixed(6), +(py / g.sy).toFixed(6)]);
  const area_sf = +(r.areaPx * unitsPerPx * unitsPerPx).toFixed(2);
  let perim = 0;
  for (let i = 0; i < r.ring.length; i++) { const a = r.ring[i], b = r.ring[(i + 1) % r.ring.length]; perim += Math.hypot(b[0] - a[0], b[1] - a[1]); }
  return {
    status: "ok", verts_norm, area_sf, perimeter_lf: +(perim * unitsPerPx).toFixed(2),
    faces: r.faces, holes: (r.holes || []).length, net: true, net_mode: mode,
    net_starved: !!r.starved, ms,
    ...(r.sealed_gaps !== undefined ? { sealed_gaps: r.sealed_gaps, sealed_lf: r.sealed_lf,
      sealed_note: `the wall network left this room open; it closed with ${r.sealed_gaps} bridged gap(s), ${r.sealed_lf} LF in all (door/window-scale, ≤4.5 ft each). Check each bridged opening on the overlay before pricing.` } : {}),
  };
}
