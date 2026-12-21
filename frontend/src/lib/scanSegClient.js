// Browser client for on-device scanned sheet wall, opening, and room segmentation.
// Runs tiled ONNX inference in scanSeg.worker.ts and caches per-sheet results in memory.

let worker = null;
let reqId = 0;
const pending = new Map();
const sheetCache = new Map(); // sheetKey -> segmentation result

function getWorker() {
  if (!worker) {
    worker = new Worker(new URL("./scanSeg.worker.ts", import.meta.url), { type: "module" });
    worker.onmessage = (ev) => {
      const msg = ev.data;
      if (!msg || !msg.id) return;
      const entry = pending.get(msg.id);
      if (!entry) return;
      if (msg.type === "progress") {
        entry.onProgress?.(msg.done, msg.total);
        return;
      }
      pending.delete(msg.id);
      if (msg.type === "unreadable") {
        entry.resolve({ readable: false, reason: msg.reason, message: msg.message, skewDeg: msg.skewDeg });
      } else if (msg.type === "result") {
        entry.resolve({
          readable: true,
          width: msg.width,
          height: msg.height,
          wallMask: msg.wallMask,
          openingMask: msg.openingMask,
          boundaryMask: msg.boundaryMask,
          openings: msg.openings,
          wallSegments: msg.wallSegments,
          snapPoints: msg.snapPoints,
          rooms: msg.rooms,
        });
      } else if (msg.type === "error") {
        entry.reject(new Error(msg.message || "Scan segmentation error"));
      }
    };
    worker.onerror = (err) => {
      for (const [, entry] of pending) entry.reject(new Error(err?.message || "Worker crashed"));
      pending.clear();
      worker = null;
    };
  }
  return worker;
}

export function getCachedScanSegmentation(key) {
  return sheetCache.get(key) || null;
}

export function clearScanSegmentationCache(key) {
  if (key) sheetCache.delete(key);
  else sheetCache.clear();
}

/**
 * Run (or return cached) tiled ONNX segmentation on a rendered sheet.
 * @param {{ key: string, rgba: Uint8ClampedArray|Uint8Array, width: number, height: number, upp?: number, onProgress?: (done:number,total:number)=>void }} opts
 */
export async function segmentScannedSheet({ key, rgba, width, height, upp = 0, onProgress }) {
  if (key && sheetCache.has(key)) {
    return sheetCache.get(key);
  }
  const w = getWorker();
  const id = ++reqId;
  const copy = new Uint8ClampedArray(rgba);
  const res = await new Promise((resolve, reject) => {
    pending.set(id, { resolve, reject, onProgress });
    w.postMessage({ type: "segment", id, rgba: copy, width, height, upp }, [copy.buffer]);
  });
  if (key && res.readable) {
    sheetCache.set(key, res);
  }
  return res;
}
