// symbol_sweep core — the canvas's symbol-sweep engine, driven over the MCP.
//
// OpenTakeoff Premium built symbol counting canvas-first: frontend/src/lib/symbolsweep.js
// (OT #177/#182 port + three Premium-only extensions) behind the marquee and
// click-to-count. An agent could not reach it at all. This module is the agent
// half, and it imports that SAME engine (the trace.js → lib/oneclick.js
// precedent): what the agent counts is what the estimator's marquee counts,
// by construction, not by two codebases agreeing.
//
// The one thing the MCP must do that the canvas gets for free is ASSEMBLE A
// SHEET'S LINEWORK. The canvas has every segment of an open sheet in memory;
// the MCP reads /canvas/sheet-vectors, which caps a window at 60k segments and
// says `truncated` when it bites. So a whole sheet is read as a quadtree:
// fetch the page, split any truncated window into four, recurse to a stated
// depth, and refuse — never undercount — if a window is still truncated
// there. The backend keeps a segment in every window it CROSSES, so a
// segment is counted once by content: per window, key → multiplicity; across
// windows, the max multiplicity (genuine duplicate ink — fill and stroke drawn
// separately — survives; cross-window repeats don't).
//
// Frame: segments are converted from the reply's normalized page fractions to
// page points × PX_PER_PT (2) — the canvas's own image px at RENDER_SCALE 2 —
// so the engine's pixel tolerances mean what they mean on the canvas.
//
// Pure except for the injected fetch; no pngjs, no network of its own
// (scripts/test_symbolsweep_mcp.mjs drives it on synthetic windows).
import { fingerprintSymbol, clusterFromPoint, sweepAcrossSheets, buildNegative, affineOptionsFromWire, AFFINE_WIRE_DEFAULT } from "../frontend/src/lib/symbolsweep.js";
import { PX_PER_PT } from "./tracevec.js";
import { SETTINGS as READING_SETTINGS } from "../frontend/src/lib/reading/settings.mjs";
import {isolatedSeed,inlineQuestions,learnLegend} from "../frontend/src/lib/reading/symbolExtras.mjs";
import {clusterSweepQuestions} from "../frontend/src/lib/sweepQuestions.mjs";
import { computeCanvasSweep, computeCanvasSweepAcross, canvasSeed, textSymbolSweep } from "../frontend/src/lib/canvasSweep.ts";

const PLACE_NEAR_MISS = 0.85;      // see the promote rule in the sweep rows
// see the promote rule in the sweep rows (plumbing field test 2026-12-04)
export function placeNearMisses(row) {
  const promote=w=>!w.hold&&!!w.transform&&w.score>=PLACE_NEAR_MISS&&w.transform.rms_px<=w.transform.tol_px;
  return {...row,matches:[...row.matches,...row.withheld.filter(promote).map(w=>({...w,near_miss:true}))],
    withheld:row.withheld.filter(w=>!promote(w))};
}
const SEG_CLIP = 2;                 // clip-path chords are not ink (backend/sheet_image.py flag bit)
export const TILE_MAX_DEPTH = 4;    // 4 → at most 256 windows per sheet
/** A seed thinner than BOTH bars is a tick or a text stroke (the canvas's
 * thin-seed warning, presentSweep) — counted, disclosed, never proposed. */
export const THIN_SEED_SEGS = 5;
export const THIN_SEED_LEN_PX = 60;

const split4 = ([x0, y0, x1, y1]) => {
  const mx = (x0 + x1) / 2, my = (y0 + y1) / 2;
  return [[x0, y0, mx, my], [mx, y0, x1, my], [x0, my, mx, y1], [mx, my, x1, y1]];
};

/** Whole-sheet linework in image px. fetchWindow(crop) → the raw
 * /canvas/sheet-vectors reply for [x0,y0,x1,y1] page fractions. Returns
 * { segs, page_pt, pages, windows, seg_count, image_frac }. Throws when the
 * sheet is too dense to read whole at maxDepth (an honest refusal, not a
 * partial count). */
export async function sheetSegsPx(fetchWindow, { maxDepth = TILE_MAX_DEPTH, region } = {}) {
  if (region && (!Array.isArray(region) || region.length !== 4 || region.some(n=>!Number.isFinite(n)||n<0||n>1)
      || region[0]>=region[2] || region[1]>=region[3])) throw new Error('region must be an ordered page-fraction rectangle');
  const queue = [{ crop: region || [0, 0, 1, 1], depth: 0 }];
  const leaves = [];
  let first = null;
  while (queue.length) {
    const { crop, depth } = queue.shift();
    const r = await fetchWindow(crop);
    if (!first) first = r;
    if (r?.truncated) {
      if (depth >= maxDepth) {
        throw new Error(`this sheet is too dense to read whole: a 1/${2 ** depth}-page window still holds ` +
          `${r.seg_total ?? "?"} segments (over the ${r.seg_count ?? "?"}-segment window budget). ` +
          "Nothing was counted rather than a partial count — sweep a narrower sheet list, or count this sheet on the canvas.");
      }
      for (const c of split4(crop)) queue.push({ crop: c, depth: depth + 1 });
      continue;
    }
    leaves.push(r);
  }
  const [W, H] = first?.page_pt || [0, 0];
  const best = new Map();           // content key → [x1,y1,x2,y2 (px), max multiplicity, meta byte]
  const order = [];
  const hasLum = leaves.every(r => Array.isArray(r.lum) && r.lum.length === (r.segs || []).length / 4);
  for (const r of leaves) {
    const segs = r.segs || [], flags = r.flags || [], widths = r.widths || [];
    const here = new Map();
    for (let i = 0, j = 0; i + 3 < segs.length; i += 4, j++) {
      if ((flags[j] || 0) & SEG_CLIP) continue;
      const key = `${segs[i]},${segs[i + 1]},${segs[i + 2]},${segs[i + 3]}${hasLum ? `,L${r.lum[j]}` : ''}`;
      here.set(key, (here.get(key) || 0) + 1);
      if (!best.has(key)) {
        best.set(key, [segs[i] * W * PX_PER_PT, segs[i + 1] * H * PX_PER_PT,
          segs[i + 2] * W * PX_PER_PT, segs[i + 3] * H * PX_PER_PT, 0, metaByte(flags[j], widths[j]), hasLum ? r.lum[j] : null]);
        order.push(key);
      }
    }
    for (const [k, n] of here) { const b = best.get(k); if (n > b[4]) b[4] = n; }
  }
  const out = [], meta = [], lum = [];
  for (const k of order) {
    const b = best.get(k);
    for (let n = 0; n < b[4]; n++) { out.push(b[0], b[1], b[2], b[3]); meta.push(b[5]); if (hasLum) lum.push(b[6]); }
  }
  return { segs: out, meta: Uint8Array.from(meta), page_pt: [W, H], pages: first?.pages ?? null, windows: leaves.length,
    ...(hasLum ? {lum: Uint8Array.from(lum)} : {}),
    seg_count: out.length >> 2, image_frac: first?.image_frac ?? null, ...(region ? {region} : {}) };
}

/** The canvas's per-segment meta byte from a sheet-vectors row: the low bits
 * are the same curve / clip / fill-only flags, the high nibble the device pen
 * width (stroke width in points × PX_PER_PT, rounded up, capped at 15) — what
 * extractVectorGeometry packs, so the line tracer's same-pen rule reads the
 * agent's sheet exactly as the canvas's. */
export function metaByte(flag, widthPt) {
  const pen = Math.min(15, Math.max(0, Math.ceil((Number(widthPt) || 0) * PX_PER_PT)));
  return (pen << 4) | ((flag || 0) & 7);
}

export const toPx = ([x, y], [W, H]) => [x * W * PX_PER_PT, y * H * PX_PER_PT];
export const toNorm = ([x, y], [W, H]) => [+(x / (W * PX_PER_PT)).toFixed(6), +(y / (H * PX_PER_PT)).toFixed(6)];

/** Seed → fingerprint on the seed sheet. seed = {rect:[x0,y0,x1,y1]} (a
 * marquee, page fractions) or {point:[x,y]} (click-to-seed: the connected ink
 * cluster under the point, the canvas's clusterFromPoint). Engine refusals
 * pass through verbatim — they are already instructive. */
export function seedFingerprint(sheet, seed, { engine, legendMode = READING_SETTINGS.modes.symbol_legend } = {}) {
  let rect;
  if (seed?.rect) {
    const [x0, y0, x1, y1] = seed.rect;
    rect = [toPx([x0, y0], sheet.page_pt), toPx([x1, y1], sheet.page_pt)];
  } else if (seed?.point) {
    const cl = isolatedSeed(sheet.segs, toPx(seed.point, sheet.page_pt), legendMode)
      || clusterFromPoint(sheet.segs, toPx(seed.point, sheet.page_pt));
    if (!cl) throw new Error("no symbol ink within 8 px of that point (or only a tick/text stroke) — aim ON the symbol's linework, or pass seed.rect around one whole instance");
    rect = cl.rect;
  } else {
    throw new Error("seed needs rect [x0,y0,x1,y1] or point [x,y] (page fractions)");
  }
  const fp = engine === "v2" ? fingerprintSymbol(sheet.segs, rect, { engine: "v2" }) : fingerprintSymbol(sheet.segs, rect);
  const thin = fp.segments < THIN_SEED_SEGS && fp.totalLen < THIN_SEED_LEN_PX;
  return { fp, rect, thin };
}

/** Which engine a call wants. The DEFAULT is Precise ("v2", 2026-10-22: what the canvas Symbol tool sweeps with,
 * so the agent counts what the estimator's tool counts). engine:"v1" names the long-standing matcher
 * (symbolsweep.js), unchanged; with an argument only v2 honours (an affine bound, affine:true, exclude
 * counter-examples, variant_guard:false) it is a contradiction and refuses. */
export function engineFromWire({ engine, affine, variant_guard, exclude } = {}) {
  const needsV2 = (affine && affine !== false) || (exclude && exclude.length) || variant_guard === false;
  if (engine === "v1" && needsV2) {
    throw new Error('affine, exclude and variant_guard:false belong to the Precise engine — drop engine:"v1"');
  }
  return engine === "v1" ? "v1" : "v2";
}

/** The tool wire's match options → the engine's. engine "v1": only rotations / mirror / tol_px apply, as ever.
 * engine "v2" (default): the canvas's Precise setting — the bounded stretch/shear refinement at AFFINE_WIRE_DEFAULT
 * unless the call says affine:false or states its own bounds — and variant_guard:false counts richer variants. */
export function matchOptionsFromWire({ rotations, mirror, tol_px, affine, variant_guard, engine, exclude } = {}) {
  const eng = engineFromWire({ engine, affine, variant_guard, exclude });
  const wire = eng === "v2" && affine !== false ? { ...AFFINE_WIRE_DEFAULT, ...(typeof affine === "object" && affine ? affine : {}) } : null;
  return {
    ...(eng === "v2" ? { engine: "v2" } : {}),
    ...(rotations != null ? { rotations } : {}),
    ...(mirror != null ? { mirror } : {}),
    ...(tol_px != null ? { tolPx: tol_px } : {}),
    ...(wire ? { affine: affineOptionsFromWire(wire) } : {}),
    ...(variant_guard != null && eng === "v2" ? { variantGuard: variant_guard } : {}),
  };
}

/** Counter-examples (exclude, page-fraction rects on the SEED sheet) → the
 * engine's negatives, read once where they were boxed and carried to every
 * target sheet. A box holding no recognisable instance of the seed, or
 * nothing that tells it apart from one, is an instructive refusal — a
 * negative identical to the seed would reject every real match. */
export function seedNegatives(src, fp, exclude, match = {}) {
  return (exclude || []).map((r, i) => {
    const [x0, y0, x1, y1] = r;
    if (!(x1 > x0 && y1 > y0)) throw new Error(`exclude[${i}] needs x1 > x0 and y1 > y0`);
    const neg = buildNegative(fp, src.segs, [toPx([x0, y0], src.page_pt), toPx([x1, y1], src.page_pt)], match);
    if (!neg) throw new Error(`exclude[${i}] holds no recognisable instance of the seed, or nothing that tells it apart from one — box a look-alike that is NOT the symbol (the extra ink, or the line running through it)`);
    return neg;
  });
}

/** The whole sweep: seed on one sheet, match on each target. sheets is a Map
 * key → sheetSegsPx result (the seed sheet included); targets is the ordered
 * key list; scales optional key → units_per_px for the size-true disclosure;
 * exclude optional counter-example rects on the seed sheet. */
export function sweepSheets(sheets, seedKey, seed, targets, { scales = {}, match = {}, exclude, legendMode = READING_SETTINGS.modes.symbol_legend, deadline = null } = {}) {
  const src = sheets.get(seedKey);
  if (src?.region) {
    const r=src.region,b=seed?.rect || (seed?.point ? [...seed.point,...seed.point] : []);
    if (b.length!==4 || b.some(n=>!Number.isFinite(n)) || !(r[0]<=b[0]&&b[0]<=b[2]&&b[2]<=r[2]&&r[1]<=b[1]&&b[1]<=b[3]&&b[3]<=r[3]))
      throw new Error('region must contain the entire seed');
  }
  const { fp, rect, thin } = seedFingerprint(src, seed, { engine: match.engine, legendMode });
  if (exclude && exclude.length && match.engine !== "v2") throw new Error('exclude (counter-examples) needs the opt-in engine: pass engine:"v2"');
  const negatives = exclude && exclude.length ? seedNegatives(src, fp, exclude, match) : null;
  // The standard single-sheet Precise preset runs exactly the canvas's
  // geometry-only review (same matcher, positioning and question clustering;
  // no drawn tag is read or used to promote/demote a placement).
  // Explicit custom settings and cross-sheet searches retain their own path.
  // Precise on every sheet the agent names: the seed's own sheet runs the canvas Symbol tool's sweep exactly
  // (computeCanvasSweep), other sheets the same seed and matcher options through computeCanvasSweepAcross — so the
  // agent counts what the estimator's Symbol tool counts. Custom rotations/mirror/tolerance and counter-examples keep
  // their own path.
  const canvasPreset = match.engine === "v2"
    && !negatives
    && match.rotations == null && match.mirror == null && match.tolPx == null
    && JSON.stringify(match.affine) === JSON.stringify(affineOptionsFromWire(AFFINE_WIRE_DEFAULT));
  let res;
  if (canvasPreset) {
    const variantGuard = match.variantGuard ?? true;
    let seeded = null;
    const rows = [];
    const totals = { matches: 0, withheld: 0, sheets: 0, sheets_with_matches: 0, dropped: 0 };
    for (const key of targets) {
      const sh = sheets.get(key);
      if (!sh?.segs || sh.segs.length < 4) {
        rows.push({ key, source: key === seedKey, matches: [], withheld: [], candidates: { considered: 0, dropped: 0 },
          error: "no vector linework on this sheet (a scan, or nothing drawn) — it was not searched" });
        continue;
      }
      if (deadline != null && Date.now() > deadline && key !== seedKey) {
        rows.push({ key, source: false, matches: [], withheld: [], candidates: { considered: 0, dropped: 0 }, unsearched: true,
          error: "not searched within this call's time budget — sweep it again with sheet_ids naming it" });
        continue;
      }
      let r;
      if (key === seedKey) {
        r = computeCanvasSweep({ segs: src.segs, meta: src.meta, lum: src.lum, rect, spans: src.spans || [], variantGuard });
        if (!r.ok) throw new Error(r.refusal);
        fp.center = r.seed.center;
        fp.segments = r.seed.segments;
        fp.totalLen = r.seed.length_px;
      } else {
        seeded = seeded || canvasSeed({ segs: src.segs, meta: src.meta, lum: src.lum, rect, spans: src.spans || [] });
        if (!seeded.ok) {
          // a text symbol seed (a "$" switch drawn as a font character): its text, read on the other sheet
          const viaText = textSymbolSweep(src.spans || [], rect, sh.spans || []);
          if (!viaText) throw new Error(seeded.refusal);
          r = viaText;
        } else {
          r = computeCanvasSweepAcross({ fp: seeded.fp, rect, target: { segs: sh.segs, meta: sh.meta, lum: sh.lum, spans: sh.spans || [] },
            variantGuard, seedFill: seeded.seedFill, seedWord: seeded.seedWord });
        }
        if (!r.ok) { rows.push({ key, source: false, matches: [], withheld: [], candidates: { considered: 0, dropped: 0 }, error: r.refusal }); continue; }
      }
      rows.push({ key, source: key === seedKey, matches: r.matches, withheld: r.questions,
        candidates: { considered: r.considered, dropped: r.dropped }, ...(r.complete === false ? { complete: false } : {}),
        ...(r.off_pen_pattern ? { off_pen_pattern: r.off_pen_pattern } : {}) });
      totals.sheets++;
      totals.matches += r.matches.length;
      totals.withheld += r.questions.length;
      totals.dropped += r.dropped;
      if (r.matches.length) totals.sheets_with_matches++;
    }
    res = { sheets: rows, totals };
  } else {
    res = sweepAcrossSheets(fp, targets.map((k) => ({ key: k, segs: sheets.get(k)?.segs })),
      { ...match, ...(negatives ? { negatives } : {}), sourceKey: seedKey });
  }
  const srcUpp = scales[seedKey];
  const rows = res.sheets.map((s) => {
    const sh = sheets.get(s.key);
    const pp = sh?.page_pt || src.page_pt;
    const inside = m => { const p=toNorm(m.at,pp),r=sh?.region;return !r || (p[0]>=r[0]&&p[0]<=r[2]&&p[1]>=r[1]&&p[1]<=r[3]); };
    s = {...s,matches:s.matches.filter(inside),withheld:s.withheld.filter(inside)};
    const upp = scales[s.key];
    const scaleDiffers = srcUpp && upp && Math.abs(upp - srcUpp) / srcUpp > 0.01;
    const note = (s.error && s.unsearched) ? s.error : s.error || (scaleDiffers
      ? `drawn at a different scale than the seed's sheet (${upp.toPrecision(4)} vs ${srcUpp.toPrecision(4)} ft/px) — matching is size-true, so instances here are not found; seed on this sheet instead`
      : canvasPreset ? "Shared manual Precise geometry review applied; drawn tags are not read — identify equipment from the drawing." : undefined);
    let questions = [], extrasError;
    if (legendMode === 'on' && sh?.segs?.length) {
      try { questions = inlineQuestions(src,sh,rect,{sourceScale:srcUpp||null,targetScale:upp||null,
        excludeCenter:s.key===seedKey?fp.center:undefined}); }
      catch { extrasError = 'inline reader unavailable; existing symbol match retained'; }
    }
    // A near-miss of the shape matcher itself (no gate held it: not inline, size, fill, lettering, pen or density)
    // whose rigid fit is inside tolerance and that explains >= PLACE_NEAR_MISS of the seed's linework is placed as a
    // pencil candidate, not held: an untagged fixture's other instances are drawn mirrored or overlapped by pipe.
    // Plumbing field test 2026-12-04 (sample P1.01): the real mirrored WC 0.87, the real lav 1.0; the nearest
    // look-alike the shape matcher reached was a mop sink at 0.76. Inline-motif scores are not comparable (a lav scored
    // 0.91 against a WC seed) and stay held.
    s=placeNearMisses(s);
    const rawQuestions=[...s.withheld,...questions.filter(inside)
      .filter(question=>![...s.matches,...s.withheld].some(match=>Math.hypot(match.at[0]-question.at[0],match.at[1]-question.at[1])<6))
      .map(question=>({...question,hold:match.engine==='v2'?'inline':true}))];
    const reviewQuestions=match.engine==='v2'?clusterSweepQuestions(rawQuestions,rect):rawQuestions;
    return {
      sheet_id: s.key, source: s.source,
      matches: s.matches.map((m) => ({ at_norm: toNorm(m.at, pp), score: m.score, rotation: m.rotation, mirrored: m.mirrored,
        ...(m.label?.label ? {symbol_label:m.label.label} : {}),
        ...(m.near_miss ? {near_miss:true, note:m.reason} : {}),
        ...(m.transform ? { transform: m.transform } : {}), ...(m.extra != null ? { extra: m.extra } : {}) })),
      withheld: reviewQuestions.map((w) => ({ at_norm: toNorm(w.at, pp), score: w.score, reason: w.reason,
        ...(w.readings ? {readings:w.readings}:{}),
        ...(w.transform ? { transform: w.transform } : {}), ...(w.hold ? { hold: w.hold } : {}) })),
      ...(s.rejected ? { rejected: s.rejected.filter(inside).map((x) => ({ at_norm: toNorm(x.at, pp), score: x.score, by: x.by, mode: x.mode, evidence: x.evidence, reason: x.reason })) } : {}),
      candidates: s.candidates,
      ...(s.complete === false ? { complete: false } : {}),
      ...(sh ? { windows: sh.windows, seg_count: sh.seg_count } : {}),
      ...(note ? { note } : {}),
      ...(extrasError ? { extras_error:extrasError } : {}),
      ...(s.unsearched ? { searched:false } : {}),
      ...(s.off_pen_pattern ? { off_pen_pattern: s.off_pen_pattern, off_pen_note: `${s.off_pen_pattern} look-alikes in another pen (a background pattern such as a ceiling grid) were not listed as questions` } : {}),
      ...(sh?.region ? {searched_region:sh.region} : {}),
    };
  });
  return {
    seed: {
      sheet_id: seedKey, segments: fp.segments, length_px: Math.round(fp.totalLen * 10) / 10,
      center_norm: toNorm(fp.center, src.page_pt),
      rect_norm: [...toNorm(rect[0], src.page_pt), ...toNorm(rect[1], src.page_pt)],
      thin,
      ...(match.engine === "v2" ? { engine: "v2", affine:match.affine?.enabled===true } : {}),
      ...(negatives ? { negatives: negatives.map((n) => ({ mode: n.mode, segments: n.segments })) } : {}),
    },
    sheets: rows,
    ...(canvasPreset ? {note: "Precise uses the shared manual geometry-only review; placements carry no tag reading."} : {}),
    totals: { ...res.totals, ...(src.region ? {matches:rows.reduce((count,row)=>count+row.matches.length,0),
      sheets_with_matches:rows.filter(row=>row.matches.length).length} : {}),
      withheld:rows.reduce((count,row)=>count+row.withheld.length,0),
      with_seed: (src.region ? rows.reduce((count,row)=>count+row.matches.length,0) : res.totals.matches) + (targets.includes(seedKey) ? 1 : 0) },
    ...(src.region ? {partial:true,coverage:{complete:false,analyzed_fraction:(src.region[2]-src.region[0])*(src.region[3]-src.region[1]),
      searched_regions:rows.map(row=>({sheet:row.sheet_id,region:row.searched_region})),absence_claimed:false},
      next:'Only the requested region was searched; inspect other regions before claiming a whole-sheet count.'} : {}),
    ...(legendMode === 'on' && src.spans ? {legend:learnLegend(src.segs,src.spans)} : {}),
    ...(legendMode === 'on' ? {legend_coverage:src.legend_coverage||{complete:false,reason:'seed_text_coverage_unavailable'}} : {}),
  };
}
