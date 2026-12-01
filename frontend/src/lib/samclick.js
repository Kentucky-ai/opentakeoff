// samclick — the browser half of the SAM2 click-to-room tier (sam2-room-v1).
//
// Hybrid-serving design: the ENCODER runs server-side per grid-snapped
// window (canvas/sam-embedding, fp16, LRU both sides); the 16.5 MB DECODER
// runs here in onnxruntime-web (WebGPU, wasm fallback), one pass per click.
// The window/component/ring math is lib/samcore.js — shared with the server
// engine (mcp/sam.js) so an agent's click and an estimator's click can never
// trace differently. Everything loads lazily: a session that never one-clicks
// on a SAM-enabled backend never pays for ort or the decoder.
import {
  samStartLevel, samWindow, seedComponent, maskToWindowRing,
  SAM_BASE_SPAN_PT, SAM_GROW, SAM_MAX_TRIES, SAM_MODEL_PX,
} from "./samcore.js";
// direct file path (not the package specifier): ort-web's exports map hides
// dist/*.wasm, and the "bundle" build only inlines the JS loader — the wasm
// binary itself must ship from OUR origin (no CDN reach)
import wasmUrl from "../../node_modules/onnxruntime-web/dist/ort-wasm-simd-threaded.jsep.wasm?url";
import { authedFetch } from "../authToken.js";

let _ready = null;          // Promise<{ort, session}> — one decoder per tab
const _embeds = new Map();  // `${sheet}|${crop}` -> Promise<{tensors}> (≈8 MB each)
const EMBED_CACHE_MAX = 6;

async function ensureSession() {
  if (_ready) return _ready;
  _ready = (async () => {
    const ort = await import("onnxruntime-web");
    // the bundle build inlines the JS loader; only the .wasm binary needs a
    // URL, and Vite's ?url import pins it to our own origin (no CDN)
    ort.env.wasm.wasmPaths = { wasm: wasmUrl };
    ort.env.wasm.numThreads = 1;   // no COOP/COEP headers → no SAB; be explicit
    const res = await authedFetch("/api/sam/decoder.onnx");
    if (!res.ok) throw new Error(`decoder fetch ${res.status}`);
    const buf = await res.arrayBuffer();
    let session;
    try {
      session = await ort.InferenceSession.create(buf, { executionProviders: ["webgpu", "wasm"] });
    } catch {
      session = await ort.InferenceSession.create(buf, { executionProviders: ["wasm"] });
    }
    return { ort, session };
  })();
  _ready.catch(() => { _ready = null; });   // a failed init retries next click
  return _ready;
}

// fp16 → fp32, element-wise. ~4.2M elements per window: single-digit ms.
function halfToFloat(u16) {
  const out = new Float32Array(u16.length);
  for (let i = 0; i < u16.length; i++) {
    const h = u16[i];
    const s = (h & 0x8000) << 16;
    let e = (h >> 10) & 0x1f, m = h & 0x3ff;
    let bits;
    if (e === 0) {
      if (m === 0) bits = s;
      else {                       // subnormal
        e = 1;
        while (!(m & 0x400)) { m <<= 1; e--; }
        m &= 0x3ff;
        bits = s | ((e + 112) << 23) | (m << 13);
      }
    } else if (e === 31) bits = s | 0x7f800000 | (m << 13);
    else bits = s | ((e + 112) << 23) | (m << 13);
    _f32[0] = 0; _u32[0] = bits;
    out[i] = _f32[0];
  }
  return out;
}
const _buf = new ArrayBuffer(4);
const _f32 = new Float32Array(_buf);
const _u32 = new Uint32Array(_buf);

async function embedFor(ort, projectId, sheetKey, crop) {
  const key = `${sheetKey}|${crop.map((c) => c.toFixed(6)).join(",")}`;
  let pr = _embeds.get(key);
  if (pr) return pr;
  pr = (async () => {
    const q = new URLSearchParams({ sheet: sheetKey, x0: crop[0], y0: crop[1], x1: crop[2], y1: crop[3] });
    const res = await authedFetch(`/api/projects/${encodeURIComponent(projectId)}/canvas/sam-embedding?${q}`);
    if (!res.ok) throw new Error(`embedding ${res.status}`);
    const meta = JSON.parse(res.headers.get("x-sam-meta") || "{}");
    const buf = await res.arrayBuffer();
    const tensors = {};
    let off = 0;
    for (const t of meta.tensors || []) {
      const n = t.shape.reduce((a, b) => a * b, 1);
      tensors[t.name] = new ort.Tensor("float32",
        halfToFloat(new Uint16Array(buf, off, n)), t.shape);
      off += n * 2;
    }
    if (!tensors.f0 || !tensors.f1 || !tensors.emb) throw new Error("embedding payload incomplete");
    return tensors;
  })();
  _embeds.set(key, pr);
  pr.catch(() => _embeds.delete(key));
  while (_embeds.size > EMBED_CACHE_MAX) _embeds.delete(_embeds.keys().next().value);
  return pr;
}

// One decoder pass over arbitrary prompt geometry. Labels follow SAM's native
// index embedding (HF modeling_sam2 embeds labels by index): 1 = foreground
// click, 2/3 = box top-left/bottom-right corners — the frozen prompt encoder's
// box pathway survived the points-only fine-tune (autopsy C.6, spike 270 val
// rooms ≥500 SF: box med IoU 0.956, fragments 0/270), so boxes need no
// re-export and no retrain.
async function decodePrompts(ort, session, tensors, coords, lbls) {
  const flat = new Float32Array(coords.length * 2);
  coords.forEach(([px, py], i) => { flat[i * 2] = px; flat[i * 2 + 1] = py; });
  const points = new ort.Tensor("float32", flat, [1, 1, coords.length, 2]);
  const labels = new ort.Tensor("int64", BigInt64Array.from(lbls.map((l) => BigInt(l))), [1, 1, lbls.length]);
  const out = await session.run({ ...tensors, points, labels });
  const ious = out.iou_scores.data;
  let k = 0;
  for (let i = 1; i < ious.length; i++) if (ious[i] > ious[k]) k = i;
  const logits = out.mask_logits;
  const [, , mh, mw] = logits.dims;
  const mask = new Uint8Array(mw * mh);
  const base = k * mw * mh;
  for (let i = 0; i < mw * mh; i++) mask[i] = logits.data[base + i] > 0 ? 1 : 0;
  return { mask, size: mw, iou: +ious[k] };
}

/** One click → ring in PANEL-LOCAL image px (the same space floodRegion's
 * trace lands in), or null on any failure — the caller falls back to the
 * flood, never errors at the human. */
export async function samTraceAt({ projectId, sheetKey, imgW, imgH, seedPx, upp }) {
  const { ort, session } = await ensureSession();
  // canvas renders at 2 px/pt, so pagePt is just img/2 and window image px
  // equal panel px 1:1 — the samcore math runs in the same frame both sides
  const pagePt = [imgW / 2, imgH / 2];
  const seedNorm = [seedPx[0] / imgW, seedPx[1] / imgH];
  let level = samStartLevel(upp);
  for (let t = 0; t < SAM_MAX_TRIES; t++, level++) {
    const span = Math.min(SAM_BASE_SPAN_PT * SAM_GROW ** level, Math.max(pagePt[0], pagePt[1]));
    const crop = samWindow(seedNorm, span, pagePt);
    const [x0, y0, x1, y1] = crop;
    const spanPt = Math.max((x1 - x0) * pagePt[0], (y1 - y0) * pagePt[1]);
    const toModel = (nx, ny) => [
      ((nx - x0) * pagePt[0] / spanPt) * SAM_MODEL_PX,
      ((ny - y0) * pagePt[1] / spanPt) * SAM_MODEL_PX,
    ];
    const tensors = await embedFor(ort, projectId, sheetKey, crop);
    const seedM = toModel(seedNorm[0], seedNorm[1]);
    const { mask, size, iou } = await decodePrompts(ort, session, tensors, [seedM], [1]);
    const cell = SAM_MODEL_PX / size;
    const comp = seedComponent(mask, size,
      Math.min(size - 1, (seedM[0] / cell) | 0), Math.min(size - 1, (seedM[1] / cell) | 0));
    if (!comp) return null;
    const winImgPx = spanPt * 2;
    const { ring, escaped } = maskToWindowRing(comp, size, winImgPx);
    if (!ring) return null;
    if (escaped) continue;   // room outgrew the window — grow and retry
    return { ring: ring.map(([x, y]) => [x + x0 * imgW, y + y0 * imgH]), samIou: +iou.toFixed(4) };
  }
  return null;
}

/** Box-prompted pass — the large-room fragmentation fix (autopsy C.6). A point
 * click on a 600+ SF room grabs a bay or a furniture cluster (the decoder
 * learned hatch density as room evidence and a sparse-fill room runs out of
 * texture); a box forces the extent into the prompt channel AND defines the
 * window, killing both failure modes with zero retraining. boxPx comes from
 * the flood enclosure in panel-local image px; box-only prompting (labels 2/3,
 * no click point) is the 0/270-fragment arm from the spike. Returns the same
 * shape as samTraceAt, or null — the caller keeps the flood ring on any miss. */
export async function samTraceBox({ projectId, sheetKey, imgW, imgH, seedPx, boxPx }) {
  const { ort, session } = await ensureSession();
  const pagePt = [imgW / 2, imgH / 2];
  const boxNorm = [boxPx[0] / imgW, boxPx[1] / imgH, boxPx[2] / imgW, boxPx[3] / imgH];
  const ctrNorm = [(boxNorm[0] + boxNorm[2]) / 2, (boxNorm[1] + boxNorm[3]) / 2];
  // window = the box plus margin (the spike's truth-bbox windows carried ~this
  // much surround), floored at the training base span, capped at the page
  const boxSpanPt = Math.max((boxNorm[2] - boxNorm[0]) * pagePt[0],
                             (boxNorm[3] - boxNorm[1]) * pagePt[1]);
  const span = Math.min(Math.max(boxSpanPt * 1.35, SAM_BASE_SPAN_PT),
                        Math.max(pagePt[0], pagePt[1]));
  const crop = samWindow(ctrNorm, span, pagePt);
  const [x0, y0, x1, y1] = crop;
  const spanPt = Math.max((x1 - x0) * pagePt[0], (y1 - y0) * pagePt[1]);
  const toModel = (nx, ny) => [
    ((nx - x0) * pagePt[0] / spanPt) * SAM_MODEL_PX,
    ((ny - y0) * pagePt[1] / spanPt) * SAM_MODEL_PX,
  ];
  const tensors = await embedFor(ort, projectId, sheetKey, crop);
  const tl = toModel(boxNorm[0], boxNorm[1]);
  const br = toModel(boxNorm[2], boxNorm[3]);
  const { mask, size, iou } = await decodePrompts(ort, session, tensors, [tl, br], [2, 3]);
  // component extraction still seeds at the human's click — the box says where
  // the room is, the click says which component the human meant
  const seedM = toModel(seedPx[0] / imgW, seedPx[1] / imgH);
  const cell = SAM_MODEL_PX / size;
  const comp = seedComponent(mask, size,
    Math.max(0, Math.min(size - 1, (seedM[0] / cell) | 0)),
    Math.max(0, Math.min(size - 1, (seedM[1] / cell) | 0)));
  if (!comp) return null;
  const winImgPx = spanPt * 2;
  const { ring, escaped } = maskToWindowRing(comp, size, winImgPx);
  // a mask escaping a window that already surrounds the box by 35% is not the
  // room — hand the click back to the flood rather than ship an overrun
  if (!ring || escaped) return null;
  return { ring: ring.map(([x, y]) => [x + x0 * imgW, y + y0 * imgH]), samIou: +iou.toFixed(4) };
}
