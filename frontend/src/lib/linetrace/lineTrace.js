// Line trace — click one drawn line, get the whole run it belongs to. Pure:
// no React, no DOM, no pdf.js, so the canvas Trace tool and the MCP's
// trace_line read the SAME walk off the same segments (the sheets.js /
// oneclick.js precedent).
//
// The engine is OpenTakeoff's linear trace walker, brought in whole:
//   index.ts  packed Hilbert R-tree over segment boxes (flatbush) + a k-d tree
//             over endpoints (kdbush): nearest-segment hit and endpoint
//             queries in microseconds on a 150k-segment sheet
//   graph.ts  what ONE node looks like when the walk arrives: local, lazy
//             welding (never a whole-sheet noding pass), collinear / elbow /
//             tee / crossing / ambiguous, with exact orientation predicates
//   walk.ts   the bidirectional walker: same-pen continuity (pen ±1 nibble,
//             same layer when layered), straight through crossings, along
//             the main at a tee, across print-style dash gaps, and a NAMED
//             reason wherever it stops — a dead end, a pen change, a branch
//             it will not guess at (with the fan of ways on), a loop
// This module is the trade-neutral front end Premium needs: which strokes
// are drawn lines at all, which pen the click landed on, and the receipt a
// traced run carries. Walls are NOT excluded — a wall line is exactly what a
// base or edge run follows — only ink that is never a drawn line is: clip
// paths, fill-only poché, hatch rows, and annotation / finish-pattern /
// hidden layers when the PDF states them.
import { buildSegmentIndex, nearestSegment, hitTolerancePx, endpointsNear } from "./index.ts";
import { walkBothDirections } from "./walk.ts";
import { SEG_CLIP, SEG_FILLONLY, classifyHatchSegs } from "../oneclick.js";
import {classifyTagBoxSegs} from '../ink.js';

/** layers.js role codes that are never a traced line (annotation, finish
 * pattern, hidden) — the same codes the One-Click mask drops. */
const NEVER_LINE_ROLES = new Set([2, 3, 6]);

/** Confidence values for the named factors a trace can carry; the run's
 * confidence is the MINIMUM over its factors, never a product. */
export const TRACE_FACTOR_CONFIDENCE = {
  ambiguous_stop: 0.5,      // the run stopped at a branch it would not guess at — shorter than the line may be
  cap: 0.5,                 // hit the hop/length ceiling — the run is a floor
  bridged_dash_gap: 0.8,    // jumped a print-style dash gap: geometric inference, not drawn ink
  scale_unconfirmed: 0.7,   // the sheet's scale was guessed, not set — every LF inherits that
  possible_continuation: 0.5, // nearby aligned ink was NOT measured; this may be a fragment
};

export const REFUSAL_NO_LINE = "No drawn line under the cursor — click ON a line (zoom in if it's thin), or draw the run by hand with Linear.";
export const REFUSAL_NO_LINEWORK = "This sheet has no vector linework to trace (a scan, or still loading) — draw the run by hand with Linear.";

/** Which segments can be part of a traced line: 1 per candidate. `roles` is
 * the optional per-segment layer role code array (layers.js segRoles). */
export function lineCandidates(segs, meta, roles = null) {
  const n = segs.length >> 2;
  const cand = new Uint8Array(n);
  if (!n) return cand;
  const hatch = meta ? classifyHatchSegs(segs, meta, 1) : null;
  for (let i = 0; i < n; i++) {
    const m = meta ? meta[i] : 0;
    if (m & (SEG_CLIP | SEG_FILLONLY)) continue;
    if (hatch && hatch[i]) continue;
    if (roles && NEVER_LINE_ROLES.has(roles[i])) continue;
    cand[i] = 1;
  }
  return cand;
}

/** Build the trace index for one sheet. meta may be absent (hand-built
 * geometry, the MCP's assembled sheets): every segment is then one pen. */
export function buildLineIndex(segs, meta, roles = null, context = {}) {
  const m = meta && meta.length === segs.length >> 2 ? meta : new Uint8Array(segs.length >> 2);
  const candidate=lineCandidates(segs,m,roles);
  if(context.texts?.length&&context.subpaths?.length&&context.ppf>0){
    const labels=classifyTagBoxSegs(segs,m,context.subpaths,context.texts,1,context.ppf);
    for(let i=0;i<candidate.length;i++)if(labels[i])candidate[i]=0;
  }
  const ink=Uint8Array.from(m,(flags,i)=>(flags&(SEG_CLIP|SEG_FILLONLY))||NEVER_LINE_ROLES.has(roles?.[i])?0:1);
  return {...buildSegmentIndex(segs,m,{candidate}),inkIndex:buildSegmentIndex(segs,m,{candidate:ink})};
}

const r2 = (v) => Math.round(v * 100) / 100;

// Detect evidence of a missed continuation without extending accepted geometry.
// Physical breaks, dashed strokes and ambiguous CAD gaps all need human review.
function possibleContinuation(index, walk, ppf) {
  const visited = new Set(walk.segs), points = walk.points;
  if (points.length < 2) return false;
  const radius = Math.min(80, Math.max(12, (ppf || 0) * 2));
  for (const [stop, tip, behind] of [
    [walk.stops.backward, points[0], points[1]],
    [walk.stops.forward, points.at(-1), points.at(-2)],
  ]) {
    if (stop.reason !== 'dead_end') continue;
    const dx = tip[0] - behind[0], dy = tip[1] - behind[1], length = Math.hypot(dx, dy);
    if (!length) continue;
    const ux = dx / length, uy = dy / length;
    const terminal = walk.segs.find(seg => {
      const i = seg * 4;
      return Math.min(Math.hypot(index.segs[i] - tip[0], index.segs[i + 1] - tip[1]), Math.hypot(index.segs[i + 2] - tip[0], index.segs[i + 3] - tip[1])) < 1;
    });
    if (terminal == null) continue;
    for (const hit of endpointsNear(index, ...tip, radius, seg => !visited.has(seg)).slice(0, 256)) {
      const i = hit.seg * 4, offset = hit.end * 2;
      if ((index.meta[hit.seg] >> 4) !== (index.meta[terminal] >> 4)) continue;
      if (index.family && index.family[hit.seg] !== index.family[terminal]) continue;
      const gapX = index.segs[i + offset] - tip[0], gapY = index.segs[i + offset + 1] - tip[1];
      const along = gapX * ux + gapY * uy, across = Math.abs(gapX * uy - gapY * ux);
      if (along <= 0.5 || across > Math.max(1, along * 0.09)) continue;
      const sx = index.segs[i + 2] - index.segs[i], sy = index.segs[i + 3] - index.segs[i + 1], span = Math.hypot(sx, sy);
      if (span > 0 && Math.abs((sx * ux + sy * uy) / span) >= 0.996) return true;
    }
  }
  return false;
}

/** Trace the run under `pt` (image px, the index's own frame).
 *   ppf          image px per foot (0 = unknown: dash gaps are not bridged)
 *   zoom         screen px per image px — sets the hit tolerance
 *   layerOf      per-segment layer index (optional): a layered run never
 *                walks onto another layer
 *   pageBounds   {minX,minY,maxX,maxY}: a run that ends on the sheet edge
 *                says so instead of "dead end"
 *   scaleConfirmed  false when the sheet's scale is a guess
 * Returns { refusal } or the run: points (travel order), length_px,
 * vertices (elbow / tee / crossing with turn angles), stops (forward and
 * backward, each with a reason; an ambiguous stop carries the candidate
 * fan), segs walked, and the origin a committed run stamps. */
export function traceLine(index, pt, opts = {}) {
  if (!index || !index.numCandidates) return { refusal: REFUSAL_NO_LINEWORK };
  const hit = nearestSegment(index, pt[0], pt[1], hitTolerancePx(opts.zoom || 1, 0));
  if (!hit) return { refusal: REFUSAL_NO_LINE };
  const picked=index.inkIndex&&nearestSegment(index.inkIndex,pt[0],pt[1],hitTolerancePx(opts.zoom||1,0));
  const zoom=opts.zoom||1;
  if(picked&&picked.dist*zoom+1<hit.dist*zoom&&hit.dist*zoom>4){
    return {blockedInk:true,refusal:"The closest ink is hatching or annotation. Alt-click reviews only that stroke; move onto a wall face to trace its run."};
  }
  const walk = walkBothDirections(index, hit.seg, opts.ppf || 0, { dash: null, layerOf: opts.layerOf || null },
    opts.pageBounds ? { pageBounds: opts.pageBounds } : {});
  const factors = [];
  const stops = [walk.stops.forward, walk.stops.backward];
  if (stops.some((s) => s.reason === "ambiguous")) factors.push("ambiguous_stop");
  if (stops.some((s) => s.reason === "cap")) factors.push("cap");
  if (walk.dashBridges) factors.push("bridged_dash_gap");
  if (opts.scaleConfirmed === false) factors.push("scale_unconfirmed");
  const partial = possibleContinuation(index, walk, opts.ppf);
  if (partial) factors.push("possible_continuation");
  const confidence = factors.length ? Math.min(...factors.map((f) => TRACE_FACTOR_CONFIDENCE[f])) : 1;
  // A closed run (both ends stop "loop") meets itself at one corner, and each
  // direction records that corner — keep it once.
  const vertices = [];
  for (const v of walk.vertices) {
    if (vertices.some((u) => u.kind === v.kind && Math.abs(u.x - v.x) < 1e-6 && Math.abs(u.y - v.y) < 1e-6)) continue;
    vertices.push(v);
  }
  const candidates = walk.stops.forward.candidates || walk.stops.backward.candidates;
  const pen = index.meta[hit.seg] >> 4;
  return {
    seed: { seg: hit.seg, at: [r2(hit.px), r2(hit.py)] },
    points: walk.points,
    length_px: walk.length,
    vertices,
    stops: walk.stops,
    segs: walk.segs,
    pen,
    dash_bridges: walk.dashBridges,
    ...(partial ? { partial: true } : {}),
    origin: {
      method: "traced", reviewed: false, confidence,
      confidence_factors: factors.length ? factors.map((f) => (f === "bridged_dash_gap" ? `bridged_dash_gap(${walk.dashBridges})` : f)) : [],
      trace: {
        seed: { seg: hit.seg, x: r2(hit.px), y: r2(hit.py) },
        segs: walk.segs, pen,
        stops: { forward: stopRecord(walk.stops.forward), backward: stopRecord(walk.stops.backward) },
        ...(candidates ? { candidates: candidates.length } : {}),
      },
    },
  };
}

/** The origin a HUMAN-committed trace stamps (Enter on the canvas). The walk's
 * origin carries reviewed:false (the engine proposes); the estimator committing
 * it is the review — one_click_v1 does the same — so it lands as ink, not a
 * pencil proposal needing a second Accept. Segment indices only mean something
 * inside the session's index, so the receipt keeps the COUNT (seg_count).
 * Agent proposals (MCP trace_line) never come through here: they stay pencil. */
export function committedTraceOrigin(res) {
  const { segs, ...trace } = res.origin.trace || {};
  return { ...res.origin, reviewed: true, trace: { ...trace, seg_count: (segs || res.segs || []).length } };
}

const stopRecord = (s) => ({ reason: s.reason, x: r2(s.x), y: r2(s.y), ...(s.candidates ? { candidates: s.candidates.length } : {}) });

/** Plain words for a stop reason — the chip and the MCP note both read it. */
export function stopWords(reason) {
  return {
    dead_end: "the line ends",
    sheet_edge: "the sheet edge",
    ambiguous: "a branch (more than one way on — pick it up from there)",
    family_change: "a different pen",
    branch_joins_main: "a junction with a heavier line",
    equipment: "a symbol",
    riser: "a riser",
    cap: "the length cap",
    loop: "where it closes on itself",
  }[reason] || reason;
}

/** One line for a staged trace: "42.5 LF · 3 corners · stops at a branch / the line ends". */
export function traceSummary(res, upp) {
  const lf = upp ? `${r2(res.length_px * upp)} LF` : `${Math.round(res.length_px)} px (no scale)`;
  const n = (k) => res.vertices.filter((v) => v.kind === k).length;
  const pl = (c, w) => (c ? `${c} ${w}${c === 1 ? "" : "s"}` : null);
  const ends = [res.stops.backward.reason, res.stops.forward.reason].map(stopWords);
  return [res.partial ? 'Partial run — review continuation' : null, lf, pl(n("elbow"), "corner"), pl(n("tee"), "tee"), pl(n("crossing"), "crossing"),
    res.dash_bridges ? pl(res.dash_bridges, "dash gap") + " crossed" : null,
    `ends: ${ends[0] === ends[1] ? ends[0] : `${ends[0]} / ${ends[1]}`}`].filter(Boolean).join(" · ");
}
