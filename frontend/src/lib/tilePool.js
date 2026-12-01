import { CONSTRAINED } from "./deviceBudget.js";
// Main-thread client for a small pool of pdfTile.worker.js instances —
// ported from OpenTakeoff #86 (lib/tilePool.ts there). A sheet's pdf.js
// Document/Page state lives in exactly one worker (render tasks on the same
// page can't overlap), chosen by hashing the sheet key across the pool — so
// DIFFERENT panels in a sheet group land on DIFFERENT workers and render in
// parallel, which is the whole point of a POOL rather than one worker.

// one worker on a phone or tablet: each worker holds its own copy of the parsed PDF (lib/deviceBudget.js)
const POOL_SIZE = CONSTRAINED ? 1 : Math.max(1, Math.min(3, (typeof navigator !== "undefined" ? navigator.hardwareConcurrency : 4) - 1 || 2));

function hashKey(key) {
  let h = 5381;
  for (let i = 0; i < key.length; i++) h = ((h << 5) + h + key.charCodeAt(i)) | 0;
  return h >>> 0;
}

// A cancelled tile settles with the name/message pdf.js uses, so callers'
// "cancellation is routine" checks stay quiet about it.
function cancelledError() {
  const e = new Error("Rendering cancelled");
  e.name = "RenderingCancelledException";
  return e;
}

export function createTilePool(size = POOL_SIZE) {
  const workers = [];
  const sheetWorker = new Map();
  const sheetReady = new Map();   // sheetKey → { resolve, reject, promise, idx, retry }
  const held = new Map();         // worker idx → docKeys it was sent the bytes of (it may have dropped one since)
  const pending = new Map();      // reqId → { resolve, reject, idx }
  const blobs = new Map();        // reqId → { resolve, idx }: the PNG an `encode` request sends after its tile
  let nextReqId = 1;
  let disposed = false;

  function ensureWorker(i) {
    if (!workers[i]) {
      const w = new Worker(new URL("../pdfTile.worker.js", import.meta.url), { type: "module" });
      w.onmessage = (e) => onMessage(e.data);
      // A crashed worker (or one whose message cannot be read) never answers again: fail what
      // waits on it and drop it, so the next request starts a fresh worker.
      w.onerror = (e) => crashed(i, w, e?.message || "tile worker crashed");
      w.onmessageerror = () => crashed(i, w, "tile worker message could not be read");
      workers[i] = w;
    }
    return workers[i];
  }

  function crashed(i, w, message) {
    if (workers[i] !== w) return;
    try { w.terminate(); } catch { /* already gone */ }
    workers[i] = null;
    held.delete(i);
    const err = new Error(message);
    for (const [reqId, p] of pending) if (p.idx === i) { pending.delete(reqId); p.reject(err); }
    for (const [reqId, b] of blobs) if (b.idx === i) { blobs.delete(reqId); b.resolve(null); }
    for (const [key, entry] of sheetReady) if (entry.idx === i) { sheetReady.delete(key); entry.reject(err); }
  }

  function onMessage(m) {
    if (m.type === "sheetReady") { sheetReady.get(m.sheetKey)?.resolve(); return; }
    if (m.type === "sheetError") {
      const entry = sheetReady.get(m.sheetKey);
      if (m.needData && entry?.retry) { entry.retry(); return; }   // the worker dropped that file: send the bytes
      if (entry) held.get(entry.idx)?.delete(entry.docKey);         // a file that failed to parse is not held
      sheetReady.delete(m.sheetKey);   // a failed open is not remembered: the next openSheet asks again
      entry?.reject(new Error(m.message));
      return;
    }
    if (m.type === "tile") {
      const p = pending.get(m.reqId);
      pending.delete(m.reqId);
      if (p) p.resolve({ w: m.w, h: m.h, bitmap: m.bitmap }); else m.bitmap?.close?.();   // cancelled meanwhile
      return;
    }
    if (m.type === "tileBlob") { blobs.get(m.reqId)?.resolve(m.blob || null); blobs.delete(m.reqId); return; }
    if (m.type === "tileError") {
      pending.get(m.reqId)?.reject(new Error(m.message)); pending.delete(m.reqId);
      blobs.get(m.reqId)?.resolve(null); blobs.delete(m.reqId);
      return;
    }
  }

  function workerFor(sheetKey) {
    let idx = sheetWorker.get(sheetKey);
    if (idx == null) { idx = hashKey(sheetKey) % size; sheetWorker.set(sheetKey, idx); }
    return { w: ensureWorker(idx), idx };
  }

  /** Idempotent — calling twice for the same sheetKey is a no-op after the
   *  first. `getData()` resolves to an ArrayBuffer that is TRANSFERRED (a fresh
   *  copy, not a buffer any main-thread pdf.js instance still owns), or to a
   *  `{ url, httpHeaders }` source the worker loads by range requests; it is only
   *  called when the sheet's worker does not already hold `docKey`'s parse.
   *  `docKey` names the file version: sheets of one file on the same worker
   *  share one parse. A bare ArrayBuffer is accepted for `getData` too. */
  function openSheet(sheetKey, pageNum, getData, docKey = sheetKey) {
    if (disposed) return Promise.reject(new Error("tile pool disposed"));
    let entry = sheetReady.get(sheetKey);
    if (entry) return entry.promise;
    let resolve, reject;
    const promise = new Promise((res, rej) => { resolve = res; reject = rej; });
    const { idx } = workerFor(sheetKey);
    const fetch = typeof getData === "function" ? getData : () => Promise.resolve(getData);
    const send = (withData) => {
      if (sheetReady.get(sheetKey) !== entry || !workers[idx]) return;
      if (!withData) { workers[idx].postMessage({ type: "openSheet", sheetKey, pageNum, data: null, docKey }); return; }
      Promise.resolve(fetch()).then((data) => {
        if (sheetReady.get(sheetKey) !== entry || !workers[idx]) { reject(new Error("sheet closed")); return; }
        if (!held.has(idx)) held.set(idx, new Set());
        held.get(idx).add(docKey);
        // the bytes are transferred; a {url} source (the worker fetches what it needs) is copied
        workers[idx].postMessage({ type: "openSheet", sheetKey, pageNum, data, docKey }, data instanceof ArrayBuffer ? [data] : []);
      }, (err) => { if (sheetReady.get(sheetKey) === entry) { sheetReady.delete(sheetKey); reject(err); } });
    };
    entry = { resolve, reject, promise, idx, docKey, retry: () => { held.get(idx)?.delete(docKey); entry.retry = null; send(true); } };
    sheetReady.set(sheetKey, entry);
    send(!held.get(idx)?.has(docKey));
    return promise;
  }

  /** Starts reading `docKey`'s file in the worker `sheetKey` will open on, before the sheet itself is opened
   *  (its page dimensions are still being read on the page). Only a `{ url }` source is sent ahead; the later
   *  openSheet finds the file held, and a worker that dropped it meanwhile asks for it again as usual. */
  function preload(sheetKey, getSource, docKey) {
    if (disposed) return;
    const { idx } = workerFor(sheetKey);
    if (held.get(idx)?.has(docKey)) return;
    if (!held.has(idx)) held.set(idx, new Set());
    held.get(idx).add(docKey);
    Promise.resolve(getSource()).then((source) => {
      if (source && source.url && workers[idx]) workers[idx].postMessage({ type: "loadDoc", data: source, docKey });
      else held.get(idx)?.delete(docKey);
    }, () => held.get(idx)?.delete(docKey));
  }

  /** `req.encode` also asks for a PNG of the tile: `blob` resolves to it, or to null (cancelled,
   *  failed, or no encode asked). */
  function requestTile(req) {
    const reqId = nextReqId++;
    if (disposed) return { promise: Promise.reject(new Error("tile pool disposed")), blob: Promise.resolve(null), reqId, cancel() {} };
    const { w, idx } = workerFor(req.sheetKey);
    const blob = req.encode ? new Promise((resolve) => blobs.set(reqId, { resolve, idx })) : Promise.resolve(null);
    const promise = new Promise((resolve, reject) => {
      pending.set(reqId, { resolve, reject, idx });
      w.postMessage({ type: "renderTile", reqId, sheetKey: req.sheetKey, scale: req.scale, rect: req.rect, dark: req.dark, encode: !!req.encode });
    });
    // settles the promise as a routine cancellation — an awaiting base paint must not hang forever
    const cancel = () => {
      const p = pending.get(reqId);
      if (!p) return;
      pending.delete(reqId);
      if (workers[p.idx] === w) w.postMessage({ type: "cancel", reqId });
      p.reject(cancelledError());
      blobs.get(reqId)?.resolve(null); blobs.delete(reqId);
    };
    return { promise, blob, reqId, cancel };
  }

  function closeSheet(sheetKey) {
    const idx = sheetWorker.get(sheetKey);
    if (idx != null && workers[idx]) workers[idx].postMessage({ type: "closeSheet", sheetKey });
    sheetWorker.delete(sheetKey);
    sheetReady.get(sheetKey)?.reject(new Error("sheet closed"));   // no-op once it opened
    sheetReady.delete(sheetKey);
  }

  function dispose() {
    disposed = true;
    for (const w of workers) w?.terminate();
    workers.length = 0;
    const err = new Error("tile pool disposed");
    for (const p of pending.values()) p.reject(err);
    for (const b of blobs.values()) b.resolve(null);
    blobs.clear();
    for (const entry of sheetReady.values()) entry.reject(err);
    sheetWorker.clear(); sheetReady.clear(); pending.clear(); held.clear();
  }

  return { openSheet, preload, requestTile, closeSheet, dispose };
}
