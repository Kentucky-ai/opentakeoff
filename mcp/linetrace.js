// trace_line core — the canvas's Trace line tool, driven over the MCP.
//
// The same walker (frontend/src/lib/linetrace) on the same linework: the
// sheet is assembled whole by symbols.js sheetSegsPx (quadtree over the
// capped /canvas/sheet-vectors windows), in canvas image px, with the meta
// byte (flags + pen width) the canvas's extractVectorGeometry packs — so a
// point the agent traces and a click the estimator makes follow the same run.
// Pure: the caller hands in the assembled sheet.
import { buildLineIndex, traceLine, traceSummary, stopWords } from "../frontend/src/lib/linetrace/lineTrace.js";
import { toPx, toNorm } from "./symbols.js";
import { classifyHatchSegs } from "../frontend/src/lib/oneclick.js";
import { distToSeg } from "../frontend/src/lib/geometry.js";
import { hitTolerancePx } from "../frontend/src/lib/linetrace/index.ts";
import { PX_PER_PT } from "./tracevec.js";
import {traceLineProposal} from "../frontend/src/lib/reading/linearCandidates.mjs";
import {SETTINGS as READING_SETTINGS} from "../frontend/src/lib/reading/settings.mjs";

const r2 = (v) => Math.round(v * 100) / 100;

/** Trace the run under `point` (page fractions) on an assembled sheet.
 * upp = feet per canvas px (the sheet's units_per_px) or null. Returns the
 * run in page fractions, or { refusal }. */
export function traceLineOnSheet(sheet, point, { upp = null, index = null, exemplar = false, through = [], until = [], readingMode = READING_SETTINGS.modes.linear } = {}) {
  const idx = index || buildLineIndex(sheet.segs, sheet.meta || null);
  const pp = sheet.page_pt;
  const W = pp[0] * PX_PER_PT, H = pp[1] * PX_PER_PT;
  const res = traceLineProposal(idx, toPx(point, pp), {
    mode:readingMode,
    exemplar,
    through:through.map(p=>toPx(p,pp)),until:until.map(p=>toPx(p,pp)),
    ppf: upp ? 1 / upp : 0, zoom: 1,
    pageBounds: { minX: 0, minY: 0, maxX: W, maxY: H },
    scaleConfirmed: !!upp,
  });
  if (res.refusal) {
    const [x,y] = toPx(point,pp);
    const hatch = classifyHatchSegs(sheet.segs,sheet.meta,1);
    const reach = hitTolerancePx(1,0);
    for (let i=0;i<hatch.length;i++) {
      if (hatch[i] && !(sheet.meta[i] & 6) &&
          distToSeg(x,y,...sheet.segs.slice(i*4,i*4+4))<=reach) {
        return {refusal:"Hatch-filtered linework at the selected point; the drawn stroke cannot safely be separated from the pattern. Draw this run manually with Linear."};
      }
    }
    return { refusal: res.refusal };
  }
  const stop = (s) => ({ reason: s.reason, words: stopWords(s.reason), at_norm: toNorm([s.x, s.y], pp),
    ...(s.candidates ? { ways_on: s.candidates.length } : {}) });
  return {
    length_px: r2(res.length_px),
    length_ft: upp ? r2(res.length_px * upp) : null,
    points_norm: res.points.map((q) => toNorm(q, pp)),
    vertices: res.vertices.map((v) => ({ kind: v.kind, at_norm: toNorm([v.x, v.y], pp), ...(v.turnDeg != null ? { turn_deg: r2(v.turnDeg) } : {}) })),
    stops: { backward: stop(res.stops.backward), forward: stop(res.stops.forward) },
    segments: res.segs.length,
    pen: res.pen,
    dash_gaps_crossed: res.dash_bridges,
    confidence: res.origin.confidence,
    confidence_factors: res.origin.confidence_factors,
    summary: traceSummary(res, upp),
    ...(res.reading ? {reading:res.reading} : {}),
    ...(res.reading_proposal ? {reading_proposal:{...res.reading_proposal,
      length_ft:upp?r2(res.reading_proposal.length_px*upp):null,
      points_norm:res.reading_proposal.points.map(point=>toNorm(point,pp)),
      coordinate_space:'render-pixels',proposal:true}} : {}),
  };
}

/** The allow-listed provenance an agent proposal carries (backend
 * _AGENT_TRACE_KEYS) — lands in origin.trace. */
export function traceProvenance(t, seed) {
  return {
    method: "trace_line", length_px: t.length_px, confidence: t.confidence,
    segments: t.segments, vertices: t.vertices.length,
    stop_forward: t.stops.forward.reason, stop_backward: t.stops.backward.reason,
    factors: t.confidence_factors.join(",").slice(0, 300),
    seed_x: seed[0], seed_y: seed[1],
  };
}
