// detect_rooms core — the label side of batch room detection (trace.js owns
// the flood side). Pure and node-testable, like the roombinder module it
// mirrors.
//
// Parity contract with frontend/src/lib/roombinder.js (the canvas room
// binder): label text normalizes through the SAME canonRoomNo, the
// title-block/schedule exclusion region is the SAME rule findRoomLabels
// applies (x > W*0.55 && y > H*0.5 — finish schedules and keynote tables
// repeat room numbers there), and region dedupe IS dedupeBindings (imported,
// not copied). The one seam that cannot be shared: the canvas binder matches
// labels against the parsed-room index (a label counts only if the parse
// knows the number), but an MCP drive routinely runs on sheets that were
// never parsed — so index membership stands in as a canonical room-number
// shape, whole labels or any token of a name+number label ("OFFICE 101").
import { canonRoomNo, dedupeBindings, ringCentroid } from "../frontend/src/lib/roombinder.js";
import { ringArea, MIN_ROOM_SF } from "../frontend/src/lib/oneclick.js";
import { ringQuantities } from "./tracevec.js";

// Canonical room-number shape: 2–3 digits with an optional letter suffix
// ("04" is a detail bubble, "1047" a keynote — both out; "101"/"139A" in).
export const ROOM_LABEL_RE = /^\d{2,3}[A-Z]?$/;

// sheet-lines rows ({text, bbox:[x0,y0,x1,y1] page fractions}) → room-number
// labels [{room, seed_norm, bbox}]. The seed is the label's bbox CENTER —
// room-number text sits inside its room on plan sheets (a leader-line label
// is the exception detect_rooms' precision stance absorbs: its trace escapes
// or goes tiny and is withheld, never wrong).
export function roomLabels(lines) {
  const out = [];
  for (const ln of lines || []) {
    const bbox = ln && ln.bbox;
    if (!Array.isArray(bbox) || bbox.length !== 4) continue;
    const cx = (bbox[0] + bbox[2]) / 2, cy = (bbox[1] + bbox[3]) / 2;
    if (cx > 0.55 && cy > 0.5) continue;   // title block / schedules (findRoomLabels parity)
    const canon = canonRoomNo(ln.text);
    if (!canon) continue;
    const room = ROOM_LABEL_RE.test(canon)
      ? canon
      : canon.split(" ").find((t) => ROOM_LABEL_RE.test(t));   // "OFFICE 101" → "101"
    if (!room) continue;
    out.push({ room, seed_norm: [+cx.toFixed(6), +cy.toFixed(6)], bbox });
  }
  return out;
}

// ── the bubble problem (found live on I.C.B.B, 2026-07-24) ───────────────────
// Plans draw room numbers inside a small box or ellipse — the label BUBBLE.
// Seeding at the label's bbox center lands INSIDE that bubble, the flood is
// legitimately enclosed by it, and the trace comes back clean at ~2–5 SF: on
// the real sheet, 25 of 26 "rooms" were bubbles. Clean is not the same as
// right. Two pure guards fix it:
//
//   seedLadder    probe seeds in order — center first (bubble-less plans stay
//                 one-trace fast), then just below / above / farther below the
//                 label, offsets scaled by the label's own height (the one
//                 size that's knowable without a scale).
//   isLabelBubble scale-free rejection: a ring whose bbox barely exceeds the
//                 label's own bbox IS the label. No SF needed, so it works on
//                 uncalibrated sheets too.
//
// The SF floor (MIN_ROOM_SF, OT-parity default) is the calibrated-only safety
// net behind both: enclosed, clean, non-bubble, and still smaller than any
// finished space ⇒ withheld as implausible, counted, never silent.

export const BUBBLE_RATIO = 2.5;   // ring bbox ≤ this × label bbox ⇒ the label's own bubble
export { MIN_ROOM_SF };            // shared floor — lib/oneclick.js owns it (sub-room escalation reads the same number)

// ── the legend-box problem (found live on a church plan set) ───────
// CMW finish plans stamp a per-room finish LEGEND BOX above/below the plan —
// "TREATMENT 002" over FLOOR/CEILING/WALL/BASE/SPECIAL rows, in a closed
// frame the size of a small room. The box carries the room's own number, its
// frame traces clean at ~40 SF, and neither the bubble guard (ring ≫ label)
// nor the SF floor (40 > 5) fires: three of them shipped as confident wrong
// rooms on one sheet. The tell is the box's own contents — several finish-row
// keywords INSIDE the traced ring. Room interiors never contain that
// vocabulary as standalone lines.
export const LEGEND_ROW_RE = /^(FLOOR|CEILING|WALL|BASE|SPECIAL|WAINSCOT|REMARKS?)$/i;
export const LEGEND_MIN_ROWS = 3;

/** Does this traced ring enclose a finish-legend/schedule box? `lines` =
 *  sheet-lines rows ({text, bbox} page fractions); cheap bbox containment. */
export function isLegendBox(vertsNorm, lines) {
  if (!lines || !lines.length) return false;
  let x0 = 1, y0 = 1, x1 = 0, y1 = 0;
  for (const [x, y] of vertsNorm || []) {
    if (x < x0) x0 = x; if (y < y0) y0 = y;
    if (x > x1) x1 = x; if (y > y1) y1 = y;
  }
  let rows = 0;
  for (const ln of lines) {
    const b = ln && ln.bbox;
    if (!Array.isArray(b) || b.length !== 4) continue;
    const cx = (b[0] + b[2]) / 2, cy = (b[1] + b[3]) / 2;
    if (cx < x0 || cx > x1 || cy < y0 || cy > y1) continue;
    if (LEGEND_ROW_RE.test(String(ln.text || "").trim()) && ++rows >= LEGEND_MIN_ROWS) return true;
  }
  return false;
}

/** Probe seeds for one label, best-first. All offsets are multiples of the
 * label's text height — bubble diameters track text size, room sizes don't. */
export function seedLadder(bbox) {
  const cx = (bbox[0] + bbox[2]) / 2, cy = (bbox[1] + bbox[3]) / 2;
  const h = Math.max(bbox[3] - bbox[1], 1e-4);
  return [[cx, cy], [cx, cy + 2 * h], [cx, cy - 2 * h], [cx, cy + 3.5 * h]]
    .map(([x, y]) => [+x.toFixed(6), +y.toFixed(6)]);
}

/** Is this traced ring just the label's own bubble? Compares bboxes in the
 * same normalized frame both already live in. */
export function isLabelBubble(vertsNorm, labelBbox, nameBbox) {
  let x0 = 1, y0 = 1, x1 = 0, y1 = 0;
  for (const [x, y] of vertsNorm || []) {
    if (x < x0) x0 = x; if (y < y0) y0 = y;
    if (x > x1) x1 = x; if (y > y1) y1 = y;
  }
  const lw = Math.max(labelBbox[2] - labelBbox[0], 1e-6);
  const lh = Math.max(labelBbox[3] - labelBbox[1], 1e-6);
  if (nameBbox) {
    const nx=(nameBbox[0]+nameBbox[2])/2,ny=(nameBbox[1]+nameBbox[3])/2;
    // The name immediately above the number corroborates the room. A tiny
    // enclosure around just the number, excluding its name, is not that room.
    if(nx<x0||nx>x1||ny<y0||ny>y1)return true;
  }
  return (x1 - x0) <= BUBBLE_RATIO * lw && (y1 - y0) <= BUBBLE_RATIO * lh;
}

// Traced rings → one region per room number. Two passes, both deterministic:
//   1. dedupeBindings (roombinder) in page-POINT space — a re-found region is
//      a duplicate (same number seeded twice traces the same flood), and a
//      region claimed by TWO numbers is a conflict the closest label wins;
//   2. a number that traced two DIFFERENT regions (a keynote/detail repeat of
//      the number elsewhere on the sheet) keeps its largest region only.
// traced = [{room, seed_norm, verts_norm, …}], pagePt = [W, H] in points.
// Returns {kept, duplicates} — duplicates counts everything dropped.
export function dedupeRooms(traced, pagePt) {
  const [W, H] = pagePt;
  const bindings = (traced || []).map((t) => {
    const pts = t.verts_norm.map(([x, y]) => [x * W, y * H]);
    const [cx, cy] = ringCentroid(pts);
    return { ...t, num: t.room, areaPx: ringArea(pts), cx, cy,
             x: t.seed_norm[0] * W, y: t.seed_norm[1] * H };
  });
  const { kept: sameRegion, dropped } = dedupeBindings(bindings);
  const byNum = new Map();
  let repeats = 0;
  for (const b of sameRegion) {
    const prev = byNum.get(b.num);
    if (!prev) { byNum.set(b.num, b); continue; }
    repeats++;
    if (Math.abs(b.areaPx) > Math.abs(prev.areaPx)) byNum.set(b.num, b);
  }
  // Enlarged-detail hazard (seen on a church plan set): a room drawn AGAIN as a 2×
  // detail traces at 4× the plan-scale area, and keep-the-largest hands back
  // the detail's ring with a confident wrong quantity. When one number's
  // regions differ by ≥ SCALE_AMBIG_RATIO the sheet is speaking two scales for
  // that room — WITHHOLD it (withheld-is-the-answer) instead of picking a size.
  const areasByNum = new Map();
  for (const b of sameRegion) {
    if (!areasByNum.has(b.num)) areasByNum.set(b.num, []);
    areasByNum.get(b.num).push(Math.abs(b.areaPx));
  }
  const ambiguous = [];
  for (const [num, areas] of areasByNum) {
    if (areas.length < 2) continue;
    const lo = Math.min(...areas), hi = Math.max(...areas);
    if (lo > 0 && hi / lo >= SCALE_AMBIG_RATIO) {
      byNum.delete(num);
      ambiguous.push({ room: num, regions: areas.length,
        reason: `the sheet draws ${num} at two sizes (${(hi / lo).toFixed(1)}x apart — an ` +
                "enlarged detail?) — trace it yourself at the PLAN scale, never off the detail" });
    }
  }
  return { kept: [...byNum.values()], duplicates: dropped.length + repeats, ambiguous };
}

// area ratio at which two same-number regions read as two SCALES, not one room
// re-found: a 2x enlarged detail is 4x by area; real double-hits of one room
// trace within a few percent of each other.
const SCALE_AMBIG_RATIO = 2.5;

// ── the drive: labels → seed ladder → trace → guards → dedupe ───────────────
// ONE composition, two tracers: mcp/server.js runs it with the TIERED tracer
// (vector + raster fallback), the backend's engine CLI runs it with the
// vector-only tracer (no pngjs on the deployed tree). Extracted so the two
// surfaces can never drift on the guards — the bubble ladder, the SF floor,
// and the dedupe are the tool's honesty, not decoration.
// tracer(seed_norm) → a trace result ({status, verts_norm?, source?, raster_traced?}).
// opts.lines: the sheet-lines rows, for the legend-box guard — absent, the
// guard is a no-op (pre-guard behavior, bit for bit).
export async function detectRoomsDrive(tracer, labels, pagePt, unitsPerPx, opts = {}) {
  const minSf = opts.min_area_sf ?? MIN_ROOM_SF;
  const traced = [];
  let withheld = 0, bubbles = 0, implausible = 0, legends = 0;
  let completed = 0;
  for (const lb of labels) {   // sequential — each trace re-fetches windows; parallel would stampede the backend
    let best = null, sawBubble = false, sawImplausible = false, sawLegend = false;
    for (const seed of seedLadder(lb.bbox)) {
      const res = await tracer(seed);
      if (!res || res.status !== "ok") continue;
      if (isLabelBubble(res.verts_norm, lb.bbox, lb.name_bbox)) { sawBubble = true; continue; }
      if (isLegendBox(res.verts_norm, opts.lines)) { sawLegend = true; continue; }
      if (unitsPerPx) {
        const q = ringQuantities(res.verts_norm, pagePt, unitsPerPx);
        if ((q.area_sf ?? 0) < minSf) { sawImplausible = true; continue; }
      }
      best = { room: lb.room, seed_norm: seed, verts_norm: res.verts_norm,
               source: res.source, raster_traced: !!res.raster_traced,
               ...(res.precision_note ? {note:res.precision_note} : {}) };
      break;
    }
    if (best) traced.push(best);
    else if (sawImplausible) implausible++;   // clean but sub-floor — a closet-sized cavity, not a room
    else if (sawLegend) legends++;            // traced its own finish-legend box, never the room
    else if (sawBubble) bubbles++;            // only its own bubble ever traced
    else withheld++;                          // nothing clean at any probe
    completed++;
    if (opts.on_progress) {
      const partial=dedupeRooms(traced,pagePt);
      opts.on_progress({rooms:partial.kept.map(r=>({room:r.room,seed_norm:r.seed_norm,verts_norm:r.verts_norm,
        ...(r.note?{note:r.note}:{}),vertex_count:r.verts_norm.length,...ringQuantities(r.verts_norm,pagePt,unitsPerPx),
        ...(r.raster_traced?{raster_traced:true}:{})})),completed,total:labels.length,
        skipped:{label_count:labels.length,traced:traced.length,withheld,duplicates:partial.duplicates,bubbles,implausible}});
    }
  }
  const { kept, duplicates, ambiguous } = dedupeRooms(traced, pagePt);
  const rooms = kept.map((r) => ({
    room: r.room, seed_norm: r.seed_norm, verts_norm: r.verts_norm,
    ...(r.note ? {note:r.note} : {}),
    vertex_count: r.verts_norm.length,
    ...ringQuantities(r.verts_norm, pagePt, unitsPerPx),
    // per-room disclosure: a sheet can mix, so the flag rides the ROOM and not
    // the reply — one room traced off pixels among vector neighbours must not
    // be laundered by the batch
    ...(r.raster_traced ? { raster_traced: true } : {}),
  }));
  return { rooms, skipped: { label_count: labels.length, traced: traced.length,
                             withheld, duplicates, bubbles, implausible,
                             ...(ambiguous && ambiguous.length ? { scale_ambiguous: ambiguous } : {}),
                             ...(legends ? { legend_boxes: legends } : {}),
                             ...(unitsPerPx ? { min_area_sf: minSf } : {}) } };
}
