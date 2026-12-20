#!/usr/bin/env node
// Zero-dependency geometry CLI — how the Python backend runs the JS engines
// WITHOUT a second implementation (the one-engine rule) and without
// mcp/node_modules (the deployed tree doesn't have them; this file imports
// only repo-local modules with no external deps — which is why it can run the
// VECTOR trace tier but not the raster one: pngjs stays in mcp/trace.js).
//
// Mode 1 (one-shot):  node engine_cli.mjs shared-runs   < JSON, > JSON
//
//   stdin  {"pairs":[{"key":"0","a":[[fx,fy],…],"b":[[fx,fy],…]}, …],
//           "opts":{"step_ft":0.25,"touch_ft":0.0833,"max_gap_ft":1.0,"min_len_ft":1.0}}
//   stdout {"ok":true,"results":[{"key":"0","runs":[{"kind":"butt"|"wall",
//           "length_ft":…,"gap_ft":…,"at":[fx,fy],"path":[[fx,fy],…]}]}]}
//
// Modes 2/3 (CONVERSATIONAL, line-delimited JSON both ways): the retry-ladder
// POLICY lives in tracevec.js/detect.js — re-implementing it in Python would
// fork the engine — but the DATA lives on the Python side, so the CLI asks
// for windows over the pipe:
//
//   node engine_cli.mjs trace-room
//     line 1 in   {"page_pt":[W,H],"seed_norm":[x,y],"units_per_px":u,"sensitivity":s}
//     CLI  out    {"fetch":{"crop":[x0,y0,x1,y1],"drop":[names]|null}}   (repeated)
//     line in     the raw sheet-vectors reply for that window
//     CLI  out    {"done":{status, verts_norm?, area_sf?, …}}            (exit 0)
//
//   node engine_cli.mjs detect-rooms
//     line 1 in   {"page_pt":[W,H],"lines":[…sheet-lines rows…],
//                  "units_per_px":u,"min_area_sf":m,"sensitivity":s}
//     …same fetch conversation per probe…
//     CLI  out    {"done":{rooms:[…],skipped:{…},label_count}}
//
// Mode 4 (one-shot):  node engine_cli.mjs dxf   < JSON, > JSON   (#316)
//
//   stdin  {"sheets":[{"sheet_id":k,"label":"A-101","dims":{"w":W,"h":H},"upp":u,
//                      "shapes":[…],"conditions":[…]}, …],
//           "opts":{"units":"ft"|"m"}}
//   stdout {"ok":true,"results":[{"sheet_id":k,"dxf":"…","layers":[…],"entities":n,
//           "shapes":n,"skipped":[{id,reason}],"extents":{min,max}|null}]}
//   One frontend/src/lib/dxf.js for the canvas, the MCP verb and the backend
//   endpoint — the file a CAD user opens is the same bytes whichever door it
//   left by.
//
// Mode 6 (CONVERSATIONAL): node engine_cli.mjs trace-line     (the trace_line verb)
//
//   line 1 in   {"sheet_key":k,"point":[x,y],"upp":feet-per-px|null}
//   CLI  out    {"fetch":{"sheet":k,"crop":[…],"drop":null}}   (repeated)
//   line in     the raw sheet-vectors reply for that window
//   CLI  out    {"done":{…trace_line result…,"provenance":{…}}} or {"done":{"error":"…"}}
//   Whole-sheet assembly (symbols.js sheetSegsPx) + the walk (mcp/linetrace.js,
//   the canvas's lib/linetrace) — the same run a canvas click follows.
//
// Mode 5 (CONVERSATIONAL): node engine_cli.mjs symbol-sweep    (the symbol_sweep verb)
//
//   line 1 in   {"seed_key":k,"seed":{rect|point},"targets":[k…],"scales":{k:upp},
//                "match":{rotations?,mirror?,tolPx?}}
//   CLI  out    {"fetch":{"sheet":k,"crop":[x0,y0,x1,y1],"drop":null}}   (repeated, any sheet)
//   line in     the raw sheet-vectors reply for that window of that sheet
//   CLI  out    {"done":{seed,sheets,totals}} or {"done":{"error":"…"}}   (exit 0)
//   The whole-sheet quadtree assembly + the sweep itself are mcp/symbols.js, the
//   SAME module the MCP verb runs; Python only answers window fetches.
//
// Mode 6 (one-shot):  node engine_cli.mjs wall-model   < JSON, > JSON
//
//   stdin  {"shapes":[…],"conditions":[…],"sheetGeo":{k:{upp,w,h}},"mentions":[…]}
//   stdout {"ok":true,"out":<wallModelPayload>,"surround_parts":{…}|null}
//   frontend/src/lib/wallModel.js (the canvas's Wall elevations panel) — one model.
//
// Mode 7 (one-shot):  node engine_cli.mjs room-schedule   < JSON, > JSON
//
//   stdin  {"op":"read","sheet_id":k,"doc":<sheet-lines reply>,"model":<parsed model>|null}
//      or  {"op":"reconcile","docs":[{"key":k,"doc":<sheet-lines reply>}|{"key":k,"error":"…"}],"remaining":[k…]}
//   either may carry "graph": the plan index's stored sheet graph ({rooms, unmatched_tags, tables}); the schedule is
//   then read from the index (its tables come from the drawn grid) and "doc"/"docs" are only the fallback
//   stdout {"ok":true,"out":<read_room_finish_schedule | reconcile_rooms payload>}
//   frontend/src/lib/roomFinishTools.js (the sheet graph's room-finish reader) — the SAME
//   module the MCP verbs run. Needs Node's TypeScript stripping for sheetgraph.ts.
//
// Mode 8 (one-shot):  node engine_cli.mjs assembly-patch   < JSON, > JSON
//
//   stdin  {"items":[{"condition":<canvas condition>,"assembly":<library assembly>}, …]}
//   stdout {"ok":true,"results":[{"patch":{…}} | {"error":"…"}, …]}
//   frontend/src/lib/assemblyPatch.js — the condition panel's Apply assembly, one engine.
//
// Errors go to stderr + exit 1. Every unit conversion and every filesystem/
// network touch stays with the caller.
import { createInterface } from "node:readline";
import { sharedRuns } from "../../frontend/src/lib/transitions.js";
import { flattenCurve } from "../../frontend/src/lib/curve.js";
import { buildSheetDxf } from "../../frontend/src/lib/dxf.js";
import { traceRoomVector, ringQuantities } from "../tracevec.js";
import { computeShapeMetrics } from "../../frontend/src/lib/shapeMetrics.js";
import { quantityPreview } from "../../frontend/src/lib/quantityPreview.js";
import { reconcileTransitions } from "../../frontend/src/lib/derivedTransitions.js";
import { traceRoomSam } from "../sam.js";
// the net engine (mcp/tracenet.js → lib/netroom.js → lib/polyarr.ts → jsts)
// is the ONE mode with a package dependency; it is imported lazily inside its
// mode so every other mode keeps this file's zero-dependency contract on a
// host without frontend/node_modules (CI's backend job, a bare deploy)
import { SETTINGS as READING_SETTINGS } from "../../frontend/src/lib/reading/settings.mjs";
import { register } from "node:module";
// frontend/src/lib/os holds the open-source readers verbatim, with extensionless imports (os_read_hooks.mjs resolves them)
register(new URL("./os_read_hooks.mjs", import.meta.url).href, import.meta.url);
import { roomLabels, detectRoomsDrive } from "../detect.js";

// process.exit() abandons pending stdout writes, and on macOS a pipe's writes are asynchronous: an answer
// past the pipe buffer (~64 KB — a dense sheet's symbol sweep) reached the backend cut mid-string. Wait for
// the stream to drain before exiting. (A write callback fires only after every earlier write was flushed.)
const exitClean = (code) => new Promise(() => process.stdout.write("", () => process.exit(code)));

const read = async () => {
  let buf = "";
  for await (const chunk of process.stdin) buf += chunk;
  return buf;
};

// Line-delimited conversation: an async iterator of parsed stdin lines + a
// fetchVectors bridge that writes a request line and awaits the reply line.
function conversation() {
  const rl = createInterface({ input: process.stdin, crlfDelay: Infinity });
  const queue = [];
  const waiters = [];
  rl.on("line", (ln) => {
    if (!ln.trim()) return;
    const v = JSON.parse(ln);
    const w = waiters.shift();
    if (w) w(v); else queue.push(v);
  });
  const next = () => queue.length ? Promise.resolve(queue.shift())
    : new Promise((resolve) => waiters.push(resolve));
  const fetchVectors = async (crop, drop) => {
    process.stdout.write(JSON.stringify({ fetch: { crop, drop: drop || null } }) + "\n");
    return next();
  };
  // SAM tier bridge: the mask lives Python-side (ONNX sessions + embed cache),
  // the geometry stays here — same split as fetchVectors, one more verb.
  const fetchSam = async (req) => {
    process.stdout.write(JSON.stringify({ fetch_sam: req }) + "\n");
    return next();
  };
  // NET tier bridge: the whole sheet's ink (uncapped segs + figures + words)
  // in one hop — the network is a property of the sheet, not of a window.
  const fetchInk = async () => {
    process.stdout.write(JSON.stringify({ fetch_ink: true }) + "\n");
    return next();
  };
  // symbol-sweep reads many sheets, so the window request names its sheet.
  const fetchSheetVectors = async (sheet, crop) => {
    process.stdout.write(JSON.stringify({ fetch: { sheet, crop, drop: null } }) + "\n");
    return next();
  };
  return { next, fetchVectors, fetchSam, fetchInk, fetchSheetVectors };
}

const mode = process.argv[2];
try {
  if (mode === "curve-points") {
    const { points_norm, dims } = JSON.parse(await read());
    if (!Array.isArray(points_norm) || points_norm.length>256 || points_norm.length<2 ||
        ![dims?.w,dims?.h].every(v=>Number.isFinite(v)&&v>0) || points_norm.some(p=>!Array.isArray(p)||p.length!==2||p.some(v=>!Number.isFinite(v)||v<0||v>1))) throw Error("Invalid bounded spline");
    const points=flattenCurve(points_norm.map(([x,y])=>[x*dims.w,y*dims.h])).map(([x,y])=>[x/dims.w,y/dims.h]);
    process.stdout.write(JSON.stringify({ok:true,points_norm:points}));
  } else if (mode === "quantity-preview") {
    const { items, conditions } = JSON.parse(await read());
    process.stdout.write(JSON.stringify({ ok: true, ...quantityPreview(items, conditions) }));
  } else if (mode === "linked-transitions") {
    const { shapes, conditions, sheetGeo } = JSON.parse(await read());
    process.stdout.write(JSON.stringify({ ok: true, ...reconcileTransitions(shapes, conditions, sheetGeo) }));
  } else if (mode === "candidate-quantities") {
    const { items, condition } = JSON.parse(await read());
    const quantities = items.map(({ shape, dependencies }) =>
      computeShapeMetrics(shape, dependencies.dims, dependencies.upp, condition, dependencies));
    process.stdout.write(JSON.stringify({ ok: true, quantities }));
  } else if (mode === "shared-runs") {
    const { pairs, opts } = JSON.parse(await read());
    if (!Array.isArray(pairs)) throw new Error("stdin must carry {pairs: [...]}");
    const results = pairs.map(({ key, a, b }) => ({
      key,
      runs: sharedRuns(a, b, opts || {}).map((r) => ({
        kind: r.kind, length_ft: r.length_ft, gap_ft: r.gap_ft, at: r.at, path: r.path,
      })),
    }));
    process.stdout.write(JSON.stringify({ ok: true, results }));
  } else if (mode === "dxf") {
    const { sheets, opts } = JSON.parse(await read());
    if (!Array.isArray(sheets)) throw new Error("stdin must carry {sheets: [...]}");
    const results = sheets.map((sheet) => ({ sheet_id: sheet.sheet_id, ...buildSheetDxf(sheet, opts || {}) }));
    process.stdout.write(JSON.stringify({ ok: true, results }));
  } else if (mode === "trace-room") {
    const { next, fetchVectors } = conversation();
    const job = await next();
    const res = await traceRoomVector(fetchVectors, job.page_pt, job.seed_norm,
                                      job.units_per_px || 0, job.sensitivity);
    if (res.status === "ok" && job.units_per_px) {
      Object.assign(res, ringQuantities(res.verts_norm, job.page_pt, job.units_per_px));
    }
    process.stdout.write(JSON.stringify({ done: res }) + "\n");
    await exitClean(0);
  } else if (mode === "trace-room-sam") {
    const { next, fetchVectors, fetchSam } = conversation();
    const job = await next();
    const res = await traceRoomSam(fetchSam, fetchVectors, job.page_pt, job.seed_norm,
                                   job.units_per_px || 0);
    if (res.status === "ok" && job.units_per_px) {
      Object.assign(res, ringQuantities(res.verts_norm, job.page_pt, job.units_per_px));
    }
    process.stdout.write(JSON.stringify({ done: res }) + "\n");
    await exitClean(0);
  } else if (mode === "trace-room-net") {
    // the wall-network engine (OT #330/#334 port) — the canvas's One-Click on a
    // vector sheet, run over the backend's whole-sheet ink
    const { next, fetchInk } = conversation();
    const job = await next();
    let netTraceRoom;
    try { ({ netTraceRoom } = await import("../tracenet.js")); }
    catch (e) { throw new Error(`net engine unavailable on this host (needs frontend/node_modules for jsts, and Node ≥22.6 for .ts imports): ${e?.message || e}`); }
    const ink = await fetchInk();
    const res = ink && ink.error ? { status: "error", reason: String(ink.error) }
      : netTraceRoom(ink, job.page_pt, job.seed_norm, job.units_per_px || 0, job.mode || "room");
    process.stdout.write(JSON.stringify({ done: res }) + "\n");
    await exitClean(0);
  } else if (mode === "detect-rooms") {
    const { next, fetchVectors } = conversation();
    const job = await next();
    const legacyLabels=roomLabels(job.lines||[]);
    // named room tags as the Plan Indexer read them (graph.rooms[].name_bbox, page fractions; docs/INDEXER_API_GAPS.md 8)
    const namedLabels=READING_SETTINGS.modes.rooms==='on'?(job.named_rooms||[]).map(room=>({room:room.tag,bbox:room.bbox,
      name_bbox:room.name_bbox,seed_norm:[(room.bbox[0]+room.bbox[2])/2,(room.bbox[1]+room.bbox[3])/2]})):[];
    const named=namedLabels;
    const sameLabel=(a,b)=>a.room===b.room&&a.bbox.every((value,i)=>Math.abs(value-b.bbox[i])<1e-5);
    // Names enrich existing labels; one named room must never erase the other
    // shape-validated labels on the sheet. Preserve their exact seed/order.
    let labels=legacyLabels.map(label=>{
      const corroborated=namedLabels.find(named=>sameLabel(label,named));
      return corroborated?{...label,name_bbox:corroborated.name_bbox}:label;
    });
    labels.push(...namedLabels.filter(named=>!legacyLabels.some(label=>sameLabel(label,named))));
    const labelCorroboration=labels.every(label=>label.name_bbox)?'name':named.length?'mixed':'shape_only';
    if (Array.isArray(job.region) && job.region.length === 4) {
      const [x0,y0,x1,y1]=job.region;
      labels=labels.filter(label=>label.seed_norm[0]>=x0&&label.seed_norm[0]<=x1&&label.seed_norm[1]>=y0&&label.seed_norm[1]<=y1);
    }
    const found = labels.length;
    // rooms filter: the caller names the rooms it means ("detect the bathrooms"
    // → the agent reads the numbers off the schedule/plan first and passes
    // them). Requested numbers with no matching label come back in `unmatched`
    // — named, never guessed.
    let unmatched = [];
    if (Array.isArray(job.rooms) && job.rooms.length) {
      const want = job.rooms.map((r) => String(r).trim().toUpperCase());
      labels = labels.filter((lb) => want.includes(lb.room));
      const have = new Set(labels.map((lb) => lb.room));
      unmatched = want.filter((r) => !have.has(r));
    }
    // max_rooms cap: a detect turn must FIT THE CHAT LOOP (the Cloudflare edge
    // kills ~100s requests — a 524 banks nothing and eats the narration).
    // Labels past the cap come back in `remaining` so the next turn continues.
    const cap = Math.max(1, Math.min(25, job.max_rooms | 0 || 10));
    const remaining = labels.slice(cap).map((lb) => lb.room);
    labels = labels.slice(0, cap);
    if (!labels.length) {
      process.stdout.write(JSON.stringify({ done: { rooms: [], label_count: found, unmatched, remaining,
        skipped: { label_count: found, traced: 0, withheld: 0, duplicates: 0, bubbles: 0, implausible: 0 } } }) + "\n");
      await exitClean(0);
    }
    const tracer = (seed) => traceRoomVector(fetchVectors, job.page_pt, seed,
                                             job.units_per_px || 0, job.sensitivity);
    const { rooms, skipped } = await detectRoomsDrive(tracer, labels, job.page_pt,
                                                      job.units_per_px || 0,
                                                      { min_area_sf: job.min_area_sf,
                                                        lines: job.lines,
                                                        on_progress:({rooms,skipped,completed})=>process.stdout.write(JSON.stringify({partial:{
                                                          rooms,skipped,label_count:found,unmatched,
                                                          remaining:[...labels.slice(completed).map(label=>label.room),...remaining],
                                                          coverage:{labels_examined:completed,labels_total:found,
                                                            analyzed_fraction:completed/Math.max(1,found)},
                                                        }})+'\n') });
    skipped.label_count = found;   // "labels found on the sheet" — not the capped slice
    process.stdout.write(JSON.stringify({ done: { rooms, skipped, label_count: found,
                                                  unmatched, remaining,
      partial:!!(remaining.length||unmatched.length||skipped.withheld||skipped.bubbles||skipped.implausible),
      ...((remaining.length||unmatched.length||skipped.withheld||skipped.bubbles||skipped.implausible)?{
        reason:remaining.length?'region_too_large':'no_closed_boundary'}:{}),
      coverage:{labels_examined:labels.length,labels_total:found,
        analyzed_fraction:labels.length/Math.max(1,found),absence_claimed:false,label_corroboration:labelCorroboration},
    } }) + "\n");
    await exitClean(0);
  } else if (mode === "symbol-sweep") {
    const { next, fetchSheetVectors } = conversation();
    const job = await next();
    const { sheetSegsPx, sweepSheets, matchOptionsFromWire } = await import("../symbols.js");
    const cache = new Map();
    const read = async (key) => {
      if (!cache.has(key)) cache.set(key, await sheetSegsPx((crop) => fetchSheetVectors(key, crop),{region:job.region}));
      return cache.get(key);
    };
    let out;
    try {
      await read(job.seed_key);
      if (job.seed_spans) cache.get(job.seed_key).spans = job.seed_spans;
      if (job.seed_span_coverage) cache.get(job.seed_key).legend_coverage = job.seed_span_coverage;
      const started = Date.now();
      for (const k of job.targets || []) {
        try { await read(k); } catch (e) { cache.set(k, { segs: [], page_pt: null, error: String(e?.message || e) }); }
        if (job.target_spans?.[k] && cache.get(k)?.segs?.length) cache.get(k).spans = job.target_spans[k];
      }
      // job.wire = the tool's own option names (rotations/mirror/tol_px/engine/
      // affine/variant_guard), mapped exactly as the MCP verb maps them: the
      // standard engine unless one of them (or exclude) asks for the opt-in one;
      // job.match (engine names) is the older wire, kept for callers
      const match = job.wire ? matchOptionsFromWire({ ...job.wire, exclude: job.exclude }) : (job.match || {});
      out = sweepSheets(cache, job.seed_key, job.seed, job.targets || [], { scales: job.scales || {}, match,
        ...(job.exclude?.length ? { exclude: job.exclude } : {}),
        ...(job.budget_s ? { deadline: started + job.budget_s * 1000 } : {}) });
      for (const row of out.sheets) {
        const err = cache.get(row.sheet_id)?.error;
        if (err) row.note = `not searched — ${err}`;
      }
    } catch (e) {
      process.stdout.write(JSON.stringify({ done: { error: String(e?.message || e) } }) + "\n");
      await exitClean(0);
    }
    process.stdout.write(JSON.stringify({ done: out }) + "\n");
    await exitClean(0);
  } else if (mode === "schedule-plan-match") {
    const { next, fetchSheetVectors } = conversation();
    const job = await next();
    const { sheetSegsPx } = await import("../symbols.js");
    const { PX_PER_PT } = await import("../tracevec.js");
    const { schedulePlanMatch } = await import("../../frontend/src/lib/schedulePlanMatch.mjs");
    const contexts = [];
    for (const context of job.contexts || []) {
      if (context.current === false || context.superseded_by || !['plan','unknown'].includes(context.role || 'unknown')) {
        contexts.push(context); continue;
      }
      try {
        const vector = await sheetSegsPx(crop => fetchSheetVectors(context.key, crop));
        const [w,h] = vector.page_pt;
        contexts.push({...context, segs:vector.segs, width:w*PX_PER_PT, height:h*PX_PER_PT,
          spans:(context.items || []).map(([str,x0,y0,x1,y1])=>({str,x0:x0*w*PX_PER_PT,y0:y0*h*PX_PER_PT,
            x1:x1*w*PX_PER_PT,y1:y1*h*PX_PER_PT}))});
      } catch (error) { contexts.push({...context,error:String(error?.message || error)}); }
    }
    process.stdout.write(JSON.stringify({done:schedulePlanMatch(job.graph,contexts,job.options)})+"\n");
    await exitClean(0);
  } else if (mode === "trace-line") {
    const { next, fetchSheetVectors } = conversation();
    const job = await next();
    const { sheetSegsPx } = await import("../symbols.js");
    const { traceLineOnSheet, traceProvenance } = await import("../linetrace.js");
    let out;
    try {
      const sheet = await sheetSegsPx((crop) => fetchSheetVectors(job.sheet_key, crop));
      if (!sheet.segs.length) throw new Error("this sheet has no vector linework to trace (a scan, or nothing drawn) — trace the run by hand on the canvas");
      const t = traceLineOnSheet(sheet, job.point, { upp: job.upp || null, exemplar:job.exemplar===true, through:job.through||[], until:job.until||[] });
      if (t.refusal) throw new Error(t.refusal);
      out = { ...t, provenance: traceProvenance(t, job.point) };
    } catch (e) {
      process.stdout.write(JSON.stringify({ done: { error: String(e?.message || e) } }) + "\n");
      await exitClean(0);
    }
    process.stdout.write(JSON.stringify({ done: out }) + "\n");
    await exitClean(0);
  } else if (mode === "wall-model") {
    const { shapes, conditions, sheetGeo, mentions } = JSON.parse(await read());
    const { wallModelFromDoc, wallModelPayload } = await import("../../frontend/src/lib/wallModel.js");
    const { surroundParts } = await import("../../frontend/src/lib/showerParts.js");
    const model = wallModelFromDoc({ shapes: shapes || [], conditions: conditions || [], sheetGeo: sheetGeo || {}, mentions: mentions || [] });
    const out = wallModelPayload(model);
    const sp = surroundParts({ model, conditions: conditions || [], mentions: mentions || [] });
    let surround = null;
    if (sp.surrounds.length) {
      surround = {
        surrounds: sp.surrounds.map((x) => ({ wall: x.wall.id, name: x.name, kind: x.kind, copies: x.copies, tiled_sf: x.tiledSf, run_ft: x.runFt, height_ft: x.heightFt,
          band_lf: x.bandLf, band: x.band, inside_corners: x.insideCorners, outside_corners: x.outsideCorners, system: x.system, system_source: x.systemSource, carried: x.carried })),
        order: sp.order, trims: sp.trims, decisions: sp.decisions, totals: sp.totals,
      };
    }
    process.stdout.write(JSON.stringify({ ok: true, out, surround_parts: surround }));
  } else if (mode === "assembly-patch") {
    // Re-applying a changed Library assembly to the conditions that use it (backend/assembly_uses.py): the SAME
    // assemblyPatch the condition panel's Apply assembly runs (frontend/src/lib/assemblyPatch.js), one per condition.
    const { items } = JSON.parse(await read());
    if (!Array.isArray(items)) throw new Error("stdin must carry {items: [...]}");
    const { assemblyPatch } = await import("../../frontend/src/lib/assemblyPatch.js");
    const results = items.map(({ condition, assembly }) => {
      try { return { patch: assemblyPatch(condition, assembly) }; } catch (e) { return { error: String(e?.message || e) }; }
    });
    process.stdout.write(JSON.stringify({ ok: true, results }));
  } else if (mode === "room-schedule") {
    const job = JSON.parse(await read());
    const { readScheduleResult, reconcileResult } = await import("../../frontend/src/lib/roomFinishTools.js");
    const out = job.op === "reconcile"
      ? reconcileResult({ docs: job.docs || [], remaining: job.remaining || [], graph: job.graph || null })
      : readScheduleResult({ sheet_id: job.sheet_id, doc: job.doc || null, model: job.model || null, graph: job.graph || null });
    process.stdout.write(JSON.stringify({ ok: true, out }));
  } else {
    throw new Error(`unknown mode ${JSON.stringify(mode)} — expected "shared-runs", "dxf", "trace-room", "trace-room-sam", "trace-room-net", "detect-rooms", "symbol-sweep", "trace-line", "wall-model", "assembly-patch" or "room-schedule"`);
  }
} catch (e) {
  console.error(String(e?.message || e));
  process.exit(1);
}
