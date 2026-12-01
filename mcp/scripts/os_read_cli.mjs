#!/usr/bin/env node
// The free plan readers of the open-source OpenTakeoff app, run on this computer (backend/os_reading.py).
//
// Free = what the open-source app does today, no more (owner decision 2026-11-24). The open-source app reads every
// sheet's text layer with pdf.js and, from it alone, the sheet number, the printed scale, the plan-set search index and
// the sheet graph (roles, schedule tables, room tags, detail callouts, revision markers) with resolve_tag; its door
// reader reads every swing from the page's vectors. This CLI runs exactly that code: frontend/src/lib/os holds the
// open-source files verbatim (Kentucky-ai/opentakeoff web/src/lib @ 5570658, AGPL-3.0), and the page loading below is
// the open-source MCP's own (mcp/src/pdf.ts openPdf/textSpans). Nothing here is the Plan Indexer: no index service, no
// OCR, no spec books, no project record, no legends, no placed doors or walls.
//
//   node os_read_cli.mjs read         stdin {files:[{path,name}], pages?, graph?}  stdout {pages:[…], graph, failed}
//   node os_read_cli.mjs search       stdin {indexes:[SheetIndex], q}            stdout {hits:[SheetHit]}
//   node os_read_cli.mjs resolve-tag  stdin {graph, tag}                         stdout ResolveResult
//   node os_read_cli.mjs doors        stdin {path, page}                         stdout {doors:[ReadDoor], …}
//   node os_read_cli.mjs door-docs    stdin {files:[{path,name}]}                stdout {schedule, sets, setsKey}: the Doors
//                                     suite's set-wide read (doorSuite.ts readDoorSchedule / readHardwareSets), as the
//                                     open-source canvas reads it (TakeoffCanvas doorDocs)
//   node os_read_cli.mjs door-sheet   stdin {path, page, marks:[…]}              stdout {doors, withheld, tone, marks, …}: one
//                                     sheet's doors for the Doors suite (doorReader.ts + doorSuite.ts matchDoorTags), as
//                                     the open-source canvas reads them (TakeoffCanvas doorReads / doorView)
//   node os_read_cli.mjs schedule     stdin {spans, pageHasText}                 stdout {route: ImportRoute, boxTerms}
//   node os_read_cli.mjs one-click    stdin {path, page, seeds:[[x,y]], upp?, sensitivity?}  stdout {results:[{status, ring?}]}
//   node os_read_cli.mjs index        stdin {key, items:[{str}], source}         stdout SheetIndex (planIndex.ts buildSheetIndex:
//                                     a sheet read by the open-source on-device OCR in the browser, its text-layer runs
//                                     and OCR words together, as the open-source planSearch ocrSheetIndex keeps them)
import { register } from "node:module";
import { readFile } from "node:fs/promises";
import { createRequire } from "node:module";
import path from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

// stdout is the reply: pdf.js prints its warnings through console.log
const saved = { log: console.log, warn: console.warn, info: console.info };
console.log = console.warn = console.info = (...args) => process.stderr.write(args.join(" ") + "\n");

const here = path.dirname(fileURLToPath(import.meta.url));
const OS = path.resolve(here, "../../frontend/src/lib/os");
register(pathToFileURL(path.join(here, "os_read_hooks.mjs")).href, import.meta.url);
const lib = (name) => import(pathToFileURL(path.join(OS, name)).href);

const requireOs = createRequire(path.join(OS, "sheets.ts"));
const PDFJS_ROOT = path.dirname(requireOs.resolve("pdfjs-dist/package.json"));
// the same pdfjs-dist the open-source readers import (frontend/node_modules), in its Node build
const pdfjs = await import(pathToFileURL(path.join(PDFJS_ROOT, "legacy", "build", "pdf.mjs")).href);

const READER = "opentakeoff-os@5570658";
let input = "";
for await (const chunk of process.stdin) { input += chunk; if (input.length > 256 * 1024 * 1024) throw new Error("input limit"); }
const job = JSON.parse(input || "{}");
const mode = process.argv[2];

async function openPdf(filePath) {
  const bytes = await readFile(filePath);
  return pdfjs.getDocument({
    data: new Uint8Array(bytes), verbosity: 0, isEvalSupported: false, cMapPacked: true,
    standardFontDataUrl: path.join(PDFJS_ROOT, "standard_fonts") + path.sep,
    cMapUrl: path.join(PDFJS_ROOT, "cmaps") + path.sep,
  }).promise;
}

// mcp/src/pdf.ts rawSpans/textSpans (open-source MCP), unchanged: one box per pdf.js run in image px (2 px per pt),
// rotation-aware, abutting runs joined.
function rawSpans(textContent, viewport, RENDER_SCALE) {
  const out = [];
  for (const it of textContent.items || []) {
    const str = it.str || "";
    if (!str.trim()) continue;
    const t = pdfjs.Util.transform(viewport.transform, it.transform);
    const x = t[4], y = t[5];
    const w = (it.width || 0) * RENDER_SCALE;
    const h = (it.height || 0) * RENDER_SCALE || Math.hypot(t[2], t[3]);
    const dn = Math.hypot(t[0], t[1]) || 1, un = Math.hypot(t[2], t[3]) || 1;
    const dx = t[0] / dn, dy = t[1] / dn, ux = t[2] / un, uy = t[3] / un;
    const xs = [x, x + w * dx, x + h * ux, x + w * dx + h * ux];
    const ys = [y, y + w * dy, y + h * uy, y + w * dy + h * uy];
    const rot = ((Math.round((Math.atan2(dy, dx) * 180) / Math.PI) % 360) + 360) % 360;
    out.push({ str, ox: +x.toFixed(1), oy: +y.toFixed(1),
      x0: +Math.min(...xs).toFixed(1), y0: +Math.min(...ys).toFixed(1),
      x1: +Math.max(...xs).toFixed(1), y1: +Math.max(...ys).toFixed(1), ...(rot ? { rot } : {}) });
  }
  return out;
}

async function readSet() {
  const { RENDER_SCALE, detectScale, extractSheetNumber } = await lib("sheets.ts");
  const { joinAbuttingSpans } = await lib("textjoin.ts");
  const { readSheetNumber, sheetItems } = await lib("sheetName.ts");
  const { buildSheetIndex } = await lib("planIndex.ts");
  const { buildSheetGraph, classifySheetRole } = await lib("sheetgraph.ts");
  const { extractVectorGeometry } = await lib("oneclick.ts");
  const { imageRectsOf, pictureRegions, unreadPictures, linesOverRegion } = await lib("pictures.ts");
  const { indexIsScanLike } = await lib("planIndex.ts");
  const pages = [], inputs = [], failed = [];
  const wantPages = job.pages !== false, wantGraph = job.graph !== false;
  let vecBudget = 30_000_000, skippedHeavy = 0;   // the open-source MCP's drawn-delta budget (session.ts ensureGraph)
  for (const f of job.files || []) {
    let doc;
    try { doc = await openPdf(f.path); } catch (error) { failed.push({ file: f.name, reason: "unreadable_pdf", detail: String(error?.message || error).slice(0, 200) }); continue; }
    try {
      // page_from/page_to (1-based, inclusive): the backend reads a big set in a few of these at once (os_reading.file_pages)
      const from = Math.max(1, Number(f.page_from) || 1), to = Math.min(doc.numPages, Number(f.page_to) || doc.numPages);
      for (let n = from; n <= to; n++) {
        const page = await doc.getPage(n);
        const vp = page.getViewport({ scale: RENDER_SCALE }), vp1 = page.getViewport({ scale: 1 });
        const viewport = { width: vp.width, height: vp.height, transform: vp.transform };
        const tc = await page.getTextContent();
        const key = n === 1 ? f.name : `${f.name}#${n}`;
        if (job.quick) {
          // the sheet list only: size, title-block number, printed scale (what the open-source load_plan reads). No spans,
          // index, pictures or operator list: those wait for the search that needs them (a full read).
          const extractedQ = extractSheetNumber(tc, viewport), readQ = readSheetNumber(sheetItems(tc, viewport)), detectedQ = detectScale(tc, viewport);
          pages.push({ key, file: f.name, page: n, rotate: page.rotate, width_pt: vp1.width, height_pt: vp1.height, width_px: vp.width, height_px: vp.height,
            sheet_number: readQ || extractedQ || null, detected_scale: detectedQ ? { label: detectedQ.label, upp: detectedQ.upp, multi: !!detectedQ.multi } : null,
            has_text: (tc.items || []).length > 0, quick: true });
          try { page.cleanup(); } catch { /* best effort */ }
          continue;
        }
        const spans = joinAbuttingSpans(rawSpans(tc, viewport, RENDER_SCALE)).map(({ ox: _ox, oy: _oy, ...s }) => s);
        const extracted = extractSheetNumber(tc, viewport);
        const read = readSheetNumber(sheetItems(tc, viewport));
        const detected = detectScale(tc, viewport);
        const graphSpans = spans.map((t) => ({ str: t.str, x: t.x0, y: t.y0, w: t.x1 - t.x0, h: t.y1 - t.y0, ...(t.rot ? { rot: t.rot } : {}) }));
        const indexItems = spans.map((t) => ({ str: t.str, x: t.x0, y: t.y1, h: t.y1 - t.y0, w: t.x1 - t.x0 }));
        let segs;
        if (wantGraph && job.vectors !== false && graphSpans.some((t) => /^\d{1,2}$/.test(t.str.trim()))) {
          const role = classifySheetRole({ key, sheet_number: extracted, spans: graphSpans }).role;
          if (role === "plan" || role === "schedule" || role === "demolition" || role === "unknown") {
            if (vecBudget <= 0) skippedHeavy++;
            else {
              const opList = await page.getOperatorList();
              segs = extractVectorGeometry(opList, viewport.transform, pdfjs.OPS).segs;
              vecBudget -= segs.length / 4;
            }
          }
        }
        if (wantGraph) inputs.push({ key, sheet_number: extracted, spans: graphSpans, ...(segs?.length ? { segs } : {}) });
        if (wantPages) {
          // the page's unread pictures (open-source pictures.ts measurePage, on these runs): an image the text layer can't
          // read could print a code, so plan search and Import from schedule's "on the plans?" say such a sheet is not
          // fully checked. A scan is decided by its text alone; an op list pdf.js can't produce is "failed".
          const index = buildSheetIndex(key, indexItems, "text");
          let pictures = [];
          if (!indexIsScanLike(index)) {
            try {
              const ol = await page.getOperatorList();
              const placed = imageRectsOf(ol, viewport.transform, pdfjs.OPS).map((r) => ({ x0: r.x0 / RENDER_SCALE, y0: r.y0 / RENDER_SCALE, x1: r.x1 / RENDER_SCALE, y1: r.y1 / RENDER_SCALE }));
              const regions = pictureRegions(placed);
              pictures = regions.length ? unreadPictures(regions, (r) => linesOverRegion(indexItems, r, RENDER_SCALE)).map((r) => r.bbox) : [];
            } catch { pictures = "failed"; }
          }
          pages.push({ key, file: f.name, page: n, rotate: page.rotate, width_pt: vp1.width, height_pt: vp1.height,
            width_px: vp.width, height_px: vp.height, sheet_number: read || extracted || null,
            detected_scale: detected ? { label: detected.label, upp: detected.upp, multi: !!detected.multi } : null,
            spans, index: { ...index, pictures } });
        }
        try { page.cleanup(); } catch { /* best effort */ }
      }
    } finally {
      await doc.destroy();
    }
  }
  if (!wantGraph) return { reader: READER, pages, failed };
  const graph = buildSheetGraph(inputs);
  if (skippedHeavy) graph.notes.push(`drawn-delta hunt skipped on ${skippedHeavy} sheet(s) — the set's linework exceeded the vector budget; text revision markers (Δ2 / REV 2) were still read everywhere`);
  return { reader: READER, ...(wantPages ? { pages } : {}), graph, failed };
}

async function doors() {
  const { readDoors, splitDoors } = await lib("doorReader.ts");
  const { extractDoorVectors } = await lib("doorVectors.ts");
  const doc = await openPdf(job.path);
  try {
    const page = await doc.getPage(job.page || 1);
    // page points in the UNROTATED frame, y down (doorVectors.ts)
    const viewport = page.getViewport({ scale: 1, rotation: 0 });
    const opList = await page.getOperatorList();
    const vectors = extractDoorVectors(opList, viewport.transform, pdfjs.OPS);
    const reading = await readDoors(vectors, job.fpp);
    const { committed, withheld } = splitDoors(reading);
    return { page_pt: [viewport.width, viewport.height], rotate: page.rotate, ...reading,
      committed: committed.length, withheld: withheld.length };
  } finally {
    await doc.destroy();
  }
}

// The Doors suite's set-wide read, the open-source canvas's doorDocs effect unchanged: the door schedule (the first page
// whose text says DOOR SCHEDULE that readDoorSchedule reads, with the door-type labels on its sheet) and the hardware
// sets of specification section 08 71 00 (the first page that lists them). Boxes in the page's own viewport (rotation
// applied), page points.
async function doorDocs() {
  const { readDoorSchedule, readHardwareSets, textRuns } = await lib("doorSuite.ts");
  let schedule = null, sets = [], setsKey = null;
  for (const f of job.files || []) {
    if (schedule && sets.length) break;
    let doc;
    try { doc = await openPdf(f.path); } catch { continue; }   // a file that won't open has no text to read
    try {
      for (let i = 1; i <= doc.numPages; i++) {
        if (schedule && sets.length) break;
        const k = i > 1 ? `${f.name}#${i}` : f.name;
        try {
          const pg = await doc.getPage(i);
          const tc = await pg.getTextContent();
          const raw = tc.items.map((it) => it.str).join(" ");
          if (!schedule && /DOOR\s+SCHEDULE/i.test(raw)) {
            const vp = pg.getViewport({ scale: 1 });
            const s = readDoorSchedule(textRuns(tc.items, vp.transform));
            if (s) {
              const runs = textRuns(tc.items, vp.transform);
              const hs = runs.map((r) => r.h).sort((a, b) => a - b);
              const big = hs[Math.floor(hs.length * 0.9)] || 0;
              const types = runs.filter((r) => r.h >= big && r.h > 0 && /^[A-Z]{1,3}\s?\d?$/.test(r.str.trim()));
              schedule = { key: k, rows: s.rows, box: s.box, w: vp.width, h: vp.height, types };
            }
          }
          if (!sets.length && /08\s?71\s?00/.test(raw) && /\bSET\b/i.test(raw)) {
            let text = "", lastY = null;
            for (const it of tc.items) { if (lastY != null && Math.abs(it.transform[5] - lastY) > 2) text += "\n"; text += it.str; lastY = it.transform[5]; if (it.hasEOL) { text += "\n"; lastY = null; } }
            const got = readHardwareSets(text);
            if (got.length) { sets = got; setsKey = k; }
          }
        } catch { /* a page that can't be read is skipped; the suite still runs */ }
      }
    } finally {
      await doc.destroy();
    }
  }
  return { reader: READER, schedule, sets, setsKey };
}

// One sheet for the Doors suite, the open-source canvas's doorReads effect and doorView match unchanged: the doors
// (doorReader.ts), the ones held back until answered (heldBack at DOOR_CUTOFFS.foundFirst), each swing's stroke tone
// (gray = likely existing), the schedule mark beside each door (matchDoorTags against the schedule's marks) and where a
// count mark goes inside each swing (countMarkPoints, never on a tag). Unrotated page points, y down.
async function doorSheet() {
  const { readDoors, DOOR_CUTOFFS } = await lib("doorReader.ts");
  const { extractDoorVectors } = await lib("doorVectors.ts");
  const { textRuns, heldBack, matchDoorTags, countMarkPoints } = await lib("doorSuite.ts");
  const { extractVectorGeometry, SEG_CURVE } = await lib("oneclick.ts");
  const doc = await openPdf(job.path);
  try {
    const pg = await doc.getPage(job.page || 1);
    const vp0 = pg.getViewport({ scale: 1, rotation: 0 });
    const [ol, tc] = await Promise.all([pg.getOperatorList(), pg.getTextContent()]);
    const reading = await readDoors(extractDoorVectors(ol, vp0.transform, pdfjs.OPS), job.fpp);
    const held = heldBack(reading.doors, DOOR_CUTOFFS.foundFirst);
    const runs = textRuns(tc.items, vp0.transform);
    const geo = extractVectorGeometry(ol, vp0.transform, pdfjs.OPS);
    const lums = reading.doors.map((d) => {
      const v = [];
      for (let i = 0, n = 0; i + 3 < geo.segs.length; i += 4, n++) {
        if (!(geo.meta[n] & SEG_CURVE) || !geo.lum) continue;
        const x = (geo.segs[i] + geo.segs[i + 2]) / 2, y = (geo.segs[i + 1] + geo.segs[i + 3]) / 2;
        if (x >= d.box[0] - 1 && x <= d.box[2] + 1 && y >= d.box[1] - 1 && y <= d.box[3] + 1) v.push(geo.lum[n]);
      }
      v.sort((a, b) => a - b);
      return v.length ? v[v.length >> 1] : null;
    });
    const known = lums.filter((x) => x != null).sort((a, b) => a - b);
    const typical = known.length ? known[known.length >> 1] : null;
    const tone = lums.map((l) => (l == null || typical == null ? null : l >= 100 && l >= typical + 45 ? "gray" : "dark"));
    const markSet = new Set((job.marks || []).map((m) => String(m).toUpperCase()));
    const tm = matchDoorTags(reading.doors, runs, markSet, { segs: geo.segs });
    const tags = runs.filter((r) => markSet.has(r.str.trim().toUpperCase()) || /^[A-Z]?\d{2,4}[A-Z]{0,2}$/.test(r.str.trim()));
    const points = reading.doors.map((d) => countMarkPoints(d, tags));
    return { reader: READER, doors: reading.doors, withheld: held, tone, rot: ((pg.rotate || 0) % 360 + 360) % 360,
      w0: vp0.width, h0: vp0.height, fpp: reading.fpp ?? null, marks: tm.marks, ambiguous: tm.ambiguous || {}, points };
  } finally {
    await doc.destroy();
  }
}

// One-Click Area (the open-source MCP's one_click, mcp/src/session.ts oneClick, vector path): the page's vector
// geometry (oneclick.ts extractVectorGeometry) → the scale-pinned mask (buildMask) → the sealed flood at each seed
// (detectRooms.ts floodAtSeed) → the ring (traceRegion) snapped to the linework's endpoints (snapVertices). Image px at
// render scale 2, origin top-left. A sheet with no vector linework answers no_vectors.
async function oneClick() {
  const { RENDER_SCALE } = await lib("sheets.ts");
  const oc = await lib("oneclick.ts");
  const { floodAtSeed } = await lib("detectRooms.ts");
  const { buildSnapGrid, nearestSnap } = await lib("geometry.js");
  const { SNAP_CELL, SNAP_TOL } = await lib("takeoffConstants.ts");
  const doc = await openPdf(job.path);
  try {
    const page = await doc.getPage(job.page || 1);
    const viewport = page.getViewport({ scale: RENDER_SCALE });
    const vp1 = page.getViewport({ scale: 1 });
    const geo = oc.extractVectorGeometry(await page.getOperatorList(), viewport.transform, pdfjs.OPS);
    if (!geo.segs.length) return { status: "no_vectors", results: [] };
    const snap = buildSnapGrid(geo.points, SNAP_CELL);
    const pxPerFt = job.upp ? 1 / job.upp : 0;
    const mask = oc.buildMask(geo.segs, viewport.width, viewport.height, oc.MASK_MAX_DIM, geo.meta, pxPerFt, pxPerFt,
      { pageW: vp1.width, pageH: vp1.height, renderScale: RENDER_SCALE, baseScale: RENDER_SCALE }, null);
    const results = (job.seeds || []).map(([x, y]) => {
      const r = floodAtSeed(mask, x, y, job.sensitivity ?? oc.SENS_BALANCED);
      if (r.status !== "ok") return { status: r.status };
      const ring = oc.snapVertices(oc.traceRegion(r), (px, py, d) => nearestSnap(snap, px, py, d), SNAP_TOL);
      if (ring.length < 3) return { status: "degenerate" };
      return { status: "ok", ring: ring.map(([vx, vy]) => [Math.round(vx * 10) / 10, Math.round(vy * 10) / 10]) };
    });
    return { status: "ok", width_px: viewport.width, height_px: viewport.height, results };
  } finally {
    await doc.destroy();
  }
}

// Import from schedule on a marquee (the open-source canvas's importScheduleFromRect): the box's runs read by
// scheduleRead.ts readScheduleSpans and routed by scheduleRoute.ts, and the box's own plan-search terms (codeUse.ts
// boxTerms, #498/#527), built from the same runs the sheet's index entry was.
async function scheduleBox() {
  const { readScheduleSpans } = await lib("scheduleRead.ts");
  const { routeScheduleRead, countTextRuns } = await lib("scheduleRoute.ts");
  const { buildSheetIndex } = await lib("planIndex.ts");
  const spans = job.spans || [];
  const graphSpans = spans.map((t) => ({ str: t.str, x: t.x0, y: t.y0, w: t.x1 - t.x0, h: t.y1 - t.y0, ...(t.rot ? { rot: t.rot } : {}) }));
  const route = routeScheduleRead(readScheduleSpans(graphSpans), { textRuns: countTextRuns(graphSpans), pageHasText: !!job.pageHasText });
  const boxTerms = buildSheetIndex("box", spans.map((t) => ({ str: t.str, x: t.x0, y: t.y1, h: t.y1 - t.y0, w: t.x1 - t.x0 })), "text").terms;
  return { route, boxTerms };
}

let out;
try {
  if (mode === "read") out = await readSet();
  else if (mode === "search") {
    const { searchPlan } = await lib("planIndex.ts");
    out = { hits: searchPlan(job.indexes || [], String(job.q || "")) };
  } else if (mode === "resolve-tag") {
    const { resolveTag } = await lib("sheetgraph.ts");
    out = resolveTag(job.graph, String(job.tag || ""));
  } else if (mode === "doors") out = await doors();
  else if (mode === "door-docs") out = await doorDocs();
  else if (mode === "door-sheet") out = await doorSheet();
  else if (mode === "schedule") out = await scheduleBox();
  else if (mode === "one-click") out = await oneClick();
  else if (mode === "index") {
    const { buildSheetIndex } = await lib("planIndex.ts");
    out = buildSheetIndex(String(job.key || ""), (job.items || []).map((t) => ({ str: String(t.str || "") })), job.source === "ocr" ? "ocr" : "text");
  }
  else throw new Error("unknown os reading operation: " + mode);
} finally {
  Object.assign(console, saved);
}
process.stdout.write(JSON.stringify(out));
