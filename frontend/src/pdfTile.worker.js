// Tile-render worker — ported from OpenTakeoff #86 (pdfTile.worker.ts there).
// Owns one pdf.js instance PER WORKER, renders requested tiles into an
// OffscreenCanvas, transfers the result back as an ImageBitmap (zero-copy).
// The compositor (lib/tileCompositor.js) hashes sheets across a small pool of
// these so group-mode panels render in parallel — see lib/tilePool.js.
//
// Three worker-realm overrides, all discovered live on the OpenTakeoff port —
// pdf.js's DOM defaults dereference `document` (absent in a Worker):
//   1. GlobalWorkerOptions.workerSrc IS set below — pdf.js 4.x does NOT fall
//      back to in-context ("fake worker") parsing when it's unset; the first
//      getDocument() in a fresh realm throws `No "GlobalWorkerOptions.
//      workerSrc" specified.` So the parse step runs in a nested worker —
//      an extra thread hop, still entirely off the main UI thread.
//   2. CanvasFactory: the default allocates SCRATCH canvases mid-render
//      (pattern tiles, transparency groups) via document.createElement —
//      every render dies without an OffscreenCanvas factory.
//   3. FilterFactory + ownerDocument: the default filter factory needs SVG
//      filter elements, and FontLoader gates embedded-font binding on
//      `ownerDocument.fonts` — without `ownerDocument: self` every glyph
//      paints as a .notdef tofu box. Workers have their own FontFaceSet
//      (self.fonts) and OffscreenCanvas text drawing reads from it.
//
// Protocol:
//   in : { type:"openSheet", sheetKey, pageNum, data: ArrayBuffer|null, docKey? }
//        (data is null when the pool believes this worker still holds docKey's parse)
//        { type:"renderTile", reqId, sheetKey, scale, rect:{x,y,w,h}, dark, encode? }
//        { type:"cancel", reqId }
//        { type:"closeSheet", sheetKey }
//   out: { type:"sheetReady", sheetKey } | { type:"sheetError", sheetKey, message, needData? }
//        { type:"tile", reqId, sheetKey, bitmap: ImageBitmap, w, h }
//        { type:"tileBlob", reqId, blob: Blob|null }   (after "tile", only when encode was asked)
//        { type:"tileError", reqId, sheetKey, message }

if (typeof Promise.withResolvers !== "function") {
  // pdf.js 4.x needs this on any global scope predating Baseline 2024
  Promise.withResolvers = function withResolvers() {
    let resolve, reject;
    const promise = new Promise((res, rej) => { resolve = res; reject = rej; });
    return { promise, resolve, reject };
  };
}

import * as pdfjsLib from "pdfjs-dist";
import pdfWorkerUrl from "pdfjs-dist/build/pdf.worker.min.mjs?url";

pdfjsLib.GlobalWorkerOptions.workerSrc = pdfWorkerUrl;

class OffscreenCanvasFactory {
  create(width, height) {
    if (width <= 0 || height <= 0) throw new Error("Invalid canvas size");
    const canvas = new OffscreenCanvas(width, height);
    return { canvas, context: canvas.getContext("2d", { willReadFrequently: true }) };
  }
  reset(cc, width, height) {
    if (!cc.canvas) throw new Error("Canvas is not specified");
    if (width <= 0 || height <= 0) throw new Error("Invalid canvas size");
    cc.canvas.width = width; cc.canvas.height = height;
  }
  destroy(cc) {
    if (!cc.canvas) throw new Error("Canvas is not specified");
    cc.canvas.width = 0; cc.canvas.height = 0;
    cc.canvas = null; cc.context = null;
  }
}

// pdf.js's own Node build ships `class NodeFilterFactory extends
// BaseFilterFactory {}` — every method returns "none", filters degrade
// gracefully — so a no-op factory is the upstream-sanctioned behavior for a
// DOM-less realm, not a hack.
class WorkerFilterFactory {
  addFilter() { return "none"; }
  addHCMFilter() { return "none"; }
  addAlphaFilter() { return "none"; }
  addLuminosityFilter() { return "none"; }
  addHighlightHCMFilter() { return "none"; }
  destroy() { /* nothing cached */ }
}

const sheets = new Map();   // sheetKey → { ready: Promise<page>, chain: Promise<void>, docKey }
// Range requests in 256 KB pieces: a drawing page's content streams are large, and fewer round trips beat finer ones.
const RANGE_CHUNK = 256 * 1024;
const docs = new Map();     // docKey (file@sha) → { task, refs } — one parse per file per worker, oldest idle first
// A file none of this worker's open sheets uses stays parsed (up to IDLE_DOCS of them): clicking
// through a set opens and closes sheets constantly, and dropping the parse at zero meant re-parsing
// the whole PDF on the next sheet of it this worker got.
const IDLE_DOCS = 2;

function release(docKey) {
  const doc = docs.get(docKey);
  if (!doc || --doc.refs > 0) return;
  docs.delete(docKey); docs.set(docKey, doc);   // most recently idle last
  const idle = [...docs].filter(([, d]) => d.refs <= 0);
  for (const [key, d] of idle.slice(0, Math.max(0, idle.length - IDLE_DOCS))) {
    docs.delete(key);
    d.task.destroy().catch(() => {});
  }
}
const inflight = new Map(); // reqId → { cancelled, task? }

function invertOffscreen(canvas) {
  const ctx = canvas.getContext("2d");
  ctx.save();
  ctx.setTransform(1, 0, 0, 1, 0, 0);
  ctx.globalCompositeOperation = "difference";
  ctx.fillStyle = "#fff";
  ctx.fillRect(0, 0, canvas.width, canvas.height);
  ctx.restore();
}

// One pdf.js document for a file (docKey), from its bytes or, for a {url} source, by range requests.
function openDoc(docKey, data) {
  const load = (source) => pdfjsLib.getDocument({
    ...source,
    verbosity: 0,
    isEvalSupported: false, // a plan is untrusted: no font program is ever compiled with eval/new Function (pdf.js CVE-2024-4367 class)
    CanvasFactory: OffscreenCanvasFactory,
    FilterFactory: WorkerFilterFactory,
    ownerDocument: self, // FontLoader reads .fonts — see header note 3
  });
  let task;
  if (data && data.url) {
    // By URL: only the byte ranges this worker's pages need are fetched (the session cookie authenticates
    // them), instead of waiting for the whole set to download. A server or file that cannot answer ranges
    // falls back to the whole file, as before.
    const { url, httpHeaders } = data;
    // a URL object: pdf.js resolves a string against window.location, which a worker does not have
    let current = null;
    try { current = load({ url: new URL(url), httpHeaders, disableAutoFetch: true, disableStream: true, rangeChunkSize: RANGE_CHUNK }); } catch { /* the whole file, below */ }
    const promise = (current ? current.promise : Promise.reject(new Error("range load unavailable"))).catch(async () => {
      current?.destroy().catch(() => {});
      const res = await fetch(url, { credentials: "same-origin", headers: httpHeaders || {} });
      if (!res.ok) throw new Error(`source fetch ${res.status}`);
      current = load({ data: new Uint8Array(await res.arrayBuffer()) });
      return current.promise;
    });
    task = { promise, destroy: () => (current ? current.destroy() : Promise.resolve()) };
  } else {
    task = load({ data });
  }
  const doc = { task, refs: 0 };
  docs.set(docKey, doc);
  task.promise.catch(() => { if (docs.get(docKey) === doc) docs.delete(docKey); });
  return doc;
}

self.onmessage = async (e) => {
  const msg = e.data;
  if (msg.type === "loadDoc") {
    // the page's sheet is about to open here: start reading its file now, alongside the page's own read
    if (!docs.has(msg.docKey)) openDoc(msg.docKey, msg.data);
    return;
  }
  if (msg.type === "openSheet") {
    if (sheets.has(msg.sheetKey)) return; // idempotent — same file, already opening/open
    // One pdf.js document per FILE in this worker, shared by every page of it opened here: a page
    // switch within a set no longer re-parses the whole PDF. Counted, so the last closeSheet of a
    // file destroys its document (and its nested parse worker) instead of keeping it for the pool's life.
    const docKey = msg.docKey || msg.sheetKey;
    let doc = docs.get(docKey);
    if (!doc && !msg.data) {
      self.postMessage({ type: "sheetError", sheetKey: msg.sheetKey, message: "document not held", needData: true });
      return;
    }
    if (!doc) doc = openDoc(docKey, msg.data);
    doc.refs++;
    const ready = doc.task.promise.then((d) => d.getPage(msg.pageNum));
    const entry = { ready, chain: Promise.resolve(), docKey };
    sheets.set(msg.sheetKey, entry);
    ready.then(
      () => self.postMessage({ type: "sheetReady", sheetKey: msg.sheetKey }),
      (err) => {
        if (sheets.get(msg.sheetKey) === entry) sheets.delete(msg.sheetKey);
        release(docKey);
        self.postMessage({ type: "sheetError", sheetKey: msg.sheetKey, message: String(err?.message || err) });
      },
    );
    return;
  }

  if (msg.type === "closeSheet") {
    const entry = sheets.get(msg.sheetKey);
    if (!entry) return;
    sheets.delete(msg.sheetKey);
    // after the renders already queued on this sheet (they hold the page) have finished
    entry.chain.then(async () => {
      try { (await entry.ready).cleanup(); } catch { return; /* never opened: its failure already released the doc */ }
      release(entry.docKey);
    });
    return;
  }

  if (msg.type === "cancel") {
    const f = inflight.get(msg.reqId);
    if (f) { f.cancelled = true; try { f.task?.cancel(); } catch { /* already done */ } }
    return;
  }

  if (msg.type === "renderTile") {
    const { reqId, sheetKey, scale, rect, dark, encode } = msg;
    const entry = sheets.get(sheetKey);
    const flag = { cancelled: false };
    inflight.set(reqId, flag);
    if (!entry) {
      inflight.delete(reqId);
      self.postMessage({ type: "tileError", reqId, sheetKey, message: "sheet not open" });
      return;
    }
    // renders on the same page can't overlap — serialize per sheet
    entry.chain = entry.chain.then(async () => {
      if (flag.cancelled) { inflight.delete(reqId); return; }
      try {
        const page = await entry.ready;
        if (flag.cancelled) { inflight.delete(reqId); return; }
        const canvas = new OffscreenCanvas(Math.max(1, rect.w), Math.max(1, rect.h));
        const ctx = canvas.getContext("2d");
        const viewport = page.getViewport({ scale });
        const renderTask = page.render({
          canvasContext: ctx,
          viewport,
          transform: [1, 0, 0, 1, -rect.x, -rect.y],
        });
        flag.task = renderTask;
        await renderTask.promise;
        if (flag.cancelled) { inflight.delete(reqId); return; }
        if (dark) invertOffscreen(canvas);
        inflight.delete(reqId);
        if (!encode) {
          const bitmap = canvas.transferToImageBitmap();
          self.postMessage({ type: "tile", reqId, sheetKey, w: rect.w, h: rect.h, bitmap }, [bitmap]);
          return;
        }
        // A whole sharp sheet the compositor keeps: the pixels go back at once, and a PNG of them
        // (~1-5MB for a 72MB bitmap) follows for its compressed tier. The encode is not awaited on
        // this sheet's render chain, so the next render never waits on it.
        const bitmap = await createImageBitmap(canvas);
        self.postMessage({ type: "tile", reqId, sheetKey, w: rect.w, h: rect.h, bitmap }, [bitmap]);
        canvas.convertToBlob({ type: "image/png" }).then(
          (blob) => self.postMessage({ type: "tileBlob", reqId, blob }),
          () => self.postMessage({ type: "tileBlob", reqId, blob: null }),
        );
      } catch (err) {
        inflight.delete(reqId);
        // RenderingCancelledException on supersede/cancel is expected, not an error
        if (err?.name === "RenderingCancelledException" || flag.cancelled) return;
        self.postMessage({ type: "tileError", reqId, sheetKey, message: String(err?.message || err) });
      }
    });
  }
};
