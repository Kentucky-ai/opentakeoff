// Web Worker for tiled ONNX wall/opening/room segmentation on scanned sheets.
// Runs onnxruntime-web locally with Cache Storage persistence and zero external network calls.
import ortWasmUrl from "onnxruntime-web/ort-wasm-simd-threaded.asyncify.wasm?url";
import ortMjsUrl from "onnxruntime-web/ort-wasm-simd-threaded.asyncify.mjs?url";
import {
  SCAN_SEG_OVERLAP,
  SCAN_SEG_TILE,
  accumulateTileLogits,
  checkSheetReadability,
  extractScanGeometry,
  extractTileNCHW,
  finalizeAccumulatedProbs,
  makeTileWindow,
  planTiles,
} from "./scanSegCore.js";

const MANIFEST_URL = "/models/scan-seg/manifest.json";
const CACHE_PREFIX = "otp-scan-seg-";

let session = null;
let loadedRev = null;
let ortMod = null;

async function sha256Hex(buf) {
  const digest = await crypto.subtle.digest("SHA-256", buf);
  return [...new Uint8Array(digest)].map((b) => b.toString(16).padStart(2, "0")).join("");
}

async function fetchModelBuffer(entry, rev) {
  const cacheName = `${CACHE_PREFIX}${rev}`;
  const url = entry.url;
  if (typeof caches !== "undefined") {
    try {
      const cache = await caches.open(cacheName);
      const hit = await cache.match(url);
      if (hit) {
        const buf = await hit.arrayBuffer();
        if (buf.byteLength === entry.bytes && (await sha256Hex(buf)) === entry.sha256) {
          return buf;
        }
      }
      const res = await fetch(url, { credentials: "same-origin" });
      if (!res.ok) throw new Error(`Model fetch failed (${res.status})`);
      const buf = await res.arrayBuffer();
      if (buf.byteLength !== entry.bytes || (await sha256Hex(buf)) !== entry.sha256) {
        throw new Error("Model integrity check failed");
      }
      await cache.put(url, new Response(buf.slice(0), { headers: { "Content-Type": "application/octet-stream" } }));
      return buf;
    } catch {
      // Fall through to direct fetch without cache
    }
  }
  const res = await fetch(url, { credentials: "same-origin" });
  if (!res.ok) throw new Error(`Model fetch failed (${res.status})`);
  const buf = await res.arrayBuffer();
  if (buf.byteLength !== entry.bytes || (await sha256Hex(buf)) !== entry.sha256) {
    throw new Error("Model integrity check failed");
  }
  return buf;
}

async function ensureSession() {
  const mRes = await fetch(MANIFEST_URL, { credentials: "same-origin", cache: "no-cache" });
  if (!mRes.ok) throw new Error("Scan segmentation model unavailable");
  const manifest = await mRes.json();
  if (session && loadedRev === manifest.rev) return { session, manifest };

  if (!ortMod) {
    ortMod = await import("onnxruntime-web/webgpu");
    ortMod.env.wasm.wasmPaths = { wasm: ortWasmUrl, mjs: ortMjsUrl };
    ortMod.env.wasm.numThreads = 1;
  }

  const entry = manifest.files?.[0];
  if (!entry) throw new Error("Empty scan-seg manifest");
  const modelBuf = await fetchModelBuffer(entry, manifest.rev);

  try {
    session = await ortMod.InferenceSession.create(modelBuf, { executionProviders: ["webgpu", "wasm"] });
  } catch {
    session = await ortMod.InferenceSession.create(modelBuf, { executionProviders: ["wasm"] });
  }
  loadedRev = manifest.rev;
  return { session, manifest };
}

self.onmessage = async (ev) => {
  const msg = ev.data;
  if (!msg || msg.type !== "segment") return;
  const { id, rgba, width, height, upp } = msg;
  try {
    const gate = checkSheetReadability(rgba, width, height, { upp });
    if (!gate.readable) {
      self.postMessage({ type: "unreadable", id, ...gate });
      return;
    }

    const { session: sess, manifest } = await ensureSession();
    const tileSize = manifest.tileSize || SCAN_SEG_TILE;
    const overlap = manifest.overlap || SCAN_SEG_OVERLAP;
    const tiles = planTiles(width, height, tileSize, overlap);
    const win = makeTileWindow(tileSize);

    const n = width * height;
    const acc = new Float32Array(3 * n);
    const weightAcc = new Float32Array(n);

    for (let i = 0; i < tiles.length; i++) {
      const tile = tiles[i];
      const tensorData = extractTileNCHW(rgba, width, height, tile.x0, tile.y0, tileSize);
      const inputTensor = new ortMod.Tensor("float32", tensorData, [1, 3, tileSize, tileSize]);
      const outputs = await sess.run({ input: inputTensor });
      const logits = outputs.logits.data;
      accumulateTileLogits(acc, weightAcc, logits, tile, width, tileSize, win);
      inputTensor.dispose?.();
      outputs.logits.dispose?.();
      self.postMessage({ type: "progress", id, done: i + 1, total: tiles.length });
    }

    const probs = finalizeAccumulatedProbs(acc, weightAcc, width, height);
    const geom = extractScanGeometry(probs, width, height);
    self.postMessage(
      {
        type: "result",
        id,
        width,
        height,
        wallMask: geom.wallMask,
        openingMask: geom.openingMask,
        boundaryMask: geom.boundaryMask,
        openings: geom.openings,
        wallSegments: geom.wallSegments,
        snapPoints: geom.snapPoints,
        rooms: geom.rooms,
      },
      [geom.wallMask.buffer, geom.openingMask.buffer, geom.boundaryMask.buffer],
    );
  } catch (err) {
    self.postMessage({ type: "error", id, message: err?.message || "Scan segmentation failed" });
  }
};
