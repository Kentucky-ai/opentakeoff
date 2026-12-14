// Sheet-render compositor glue — the DOM/Worker orchestration layer over the
// pdf.js worker pool (tilePool.js). Pure pyramid math still lives in tiles.js
// (tested by scripts/test_tiles.mjs); this file is the untested glue, same
// split as the canvas's other render effects.
//
// Two layers per panel, so pan/zoom never blanks:
//   BASE  — the WHOLE sheet, painted ONCE per sheet in two phases: an instant
//           coarse pass (the pyramid's level 0), then the EXACT density that
//           fills BASE_TARGET_AREA (the old MAX_PANEL_AREA raster budget).
//           Never re-rendered on pan/zoom after that. Phase 2 is a correctness
//           fix, not polish: the detail layer deliberately doesn't repaint
//           mid-gesture, so the base is what a fast pan — and any zoom past
//           the base's density — actually shows most of the time.
//           (OpenTakeoff #107 + #108.)
//   DETAIL — repositioned/resized to [visible region + margin] on settle, and
//           active at every zoom WHERE IT IS ACTUALLY SHARPER THAN THE BASE
//           (see paintDetail's density floor). One per PANEL — every panel in
//           a group gets independent sharpness.
//
// ONE pdf.js render per layer, never a tile grid. pdf.js replays the ENTIRE
// page operator list on every render(), however little of the page lands in
// the target canvas, so a render's cost tracks the SHEET's complexity, not the
// rect's area — N tiles cost N full replays. OpenTakeoff #109 established that
// for the viewport crop; it is just as true of the base, which was being
// composed from a 512²-tile grid: a 48"x36" bid set is 108 tiles at the budget
// density, i.e. 108 full replays of an E-size architectural sheet to open one
// page, serialized (renders on one page can't overlap — see the worker). That
// bought nothing even in memory, because paintBaseAtLevel materialized the
// full-size composite anyway AND cached every tile: ~3x the peak of the single
// render that replaced it. Measured on a large retail sheet (6912x5184
// logical): 112 replays per sheet open, down to 2.
//
// Dark mode: rendered inverted BY THE WORKER before transfer, so no
// main-thread pixel work.

import { RENDER_SCALE } from "./sheets.js";
import { createTilePool } from "./tilePool.js";
import { buildLevels, levelDims, fitDensity } from "./tiles.js";
import { CONSTRAINED } from "./deviceBudget.js";

// The base layer's phase-2 target — deliberately the SAME number as the old
// codebase's MAX_PANEL_AREA, not a new tuning constant. The goal isn't a new
// budget, it's parity with the raster quality that shipped for years.
// Phones and tablets (lib/deviceBudget.js) take 12MP: under iOS Safari's 16.7MP canvas ceiling.
const BASE_TARGET_AREA = CONSTRAINED ? 12_000_000 : 28_000_000;
// Sanity ceiling on ONE detail crop's backing store. In normal use the crop is
// viewport*dpr — about 8MP — at every zoom, because zooming in shrinks the
// image-space region by exactly the factor it raises the density. This is a
// backstop for an abnormally large panel, not a quality knob: at real screen
// sizes it never binds.
const MAX_CROP_AREA = CONSTRAINED ? 10_000_000 : 40_000_000;

// Sheets stay OPEN in the worker pool after the estimator moves on, so flipping back to one of the
// last few skips the PDF parse and page load. The sheets of the current group are never closed.
// phones and tablets keep two (lib/deviceBudget.js): each open sheet holds its page state in the worker
const KEEP_OPEN = CONSTRAINED ? 2 : 8;
// A finished base (phase 2, ~28MP) is kept as an ImageBitmap, so returning to a sheet — another
// sheet and back, or leaving the canvas page and coming back — paints at once instead of
// re-rasterizing the whole page. ~112MB a sheet at the budget, so this holds the last four.
const BASE_CACHE_BYTES = CONSTRAINED ? 96_000_000 : 480_000_000;
// Every sheet visited (or pre-rendered as a neighbour) also keeps a PREVIEW: the whole sheet at about
// screen size (long edge PREVIEW_LONG_PX, ~9MB on a 36x24 sheet, so a whole set fits). A switch paints it at once and is ready to work,
// and the sharp base renders behind it — so clicking through a 36-sheet set never shows a blank
// "Rendering sheet…" twice for the same sheet, even after its sharp base left the cache above.
const PREVIEW_LONG_PX = 1800;
const PREVIEW_CACHE_BYTES = CONSTRAINED ? 64_000_000 : 320_000_000;
// Every sharp base is also kept as the PNG the worker encodes beside it (~1-5MB against ~72MB raw),
// so a sheet whose raw bitmap left BASE_CACHE_BYTES comes back sharp by a ~0.2 s decode instead of
// a re-render. 256MB holds a whole bid set and more.
const PACKED_CACHE_BYTES = CONSTRAINED ? 64_000_000 : 256_000_000;

/** Density ceiling for a crop of this image-space size, from MAX_CROP_AREA. */
function cropDensityCap(iw, ih) {
  return Math.sqrt(MAX_CROP_AREA / Math.max(1, iw * ih));
}

/** `onSheetError(sheetKey, err)` tells the page a sheet never opened (bad bytes, crashed worker),
 *  so a blank panel is never a silent one. */
export function createTileCompositor({ onSheetError } = {}) {
  const pool = createTilePool();
  const levelsBySheet = new Map();
  const dimsBySheet = new Map();
  // The density the base composite is CURRENTLY painted at, per sheet — the
  // floor paintDetail refuses to render below. Written as each phase LANDS,
  // never ahead of it, so the floor always describes what is really on screen
  // (promising phase 2's density during phase 1 would suppress a crop that is
  // genuinely sharper than the coarse pass showing at that moment).
  const baseDensityBySheet = new Map();
  const opened = new Map();       // sheetKey → docKey, oldest use first (LRU order)
  let current = new Set();         // sheets opened since the last resetAll: never evicted
  const baseCache = new Map();     // `${sheetKey}|${dark}` → { bitmap, density, bytes }, oldest first
  let baseBytes = 0;
  const previewCache = new Map(); // `${sheetKey}|${dark}` → { bitmap, density, bytes }, oldest first
  let previewBytes = 0;
  const packedCache = new Map();  // `${sheetKey}|${dark}` → { blob, density, bytes }, oldest first
  let packedBytes = 0;
  const sharpInflight = new Set(); // promises of the visible sheets' sharp passes (prefetch waits on them)
  let prefetchGen = 0;
  const inflightPrefetch = new Map(); // sheetKey → cancel
  // Every render awaits this before hitting the worker — the bytes fetch
  // resolves well after openSheet() returns, so without this gate a base paint
  // kicked off right after openSheet() would race the worker's "openSheet"
  // message and come back "sheet not open".
  const readyBySheet = new Map();
  // In-flight WHOLE-SHEET renders, so resetAll can really cancel them. The
  // worker serializes renders per sheet and closeSheet only forgets the entry
  // — it does not drain the queue — so without this a fast tab-switch through
  // a 29-page set leaves each abandoned sheet's base render still burning a
  // worker ahead of the sheet the estimator is actually looking at.
  const inflightBase = new Map(); // sheetKey → cancel
  let generation = 0; // bumped on sheet/group change — invalidates in-flight paints

  function levelsFor(sheetKey, imgW, imgH) {
    let levels = levelsBySheet.get(sheetKey);
    if (!levels) { levels = buildLevels(imgW, imgH); levelsBySheet.set(sheetKey, levels); dimsBySheet.set(sheetKey, { w: imgW, h: imgH }); }
    return levels;
  }

  function dropBase(sheetKey) {
    for (const [k, e] of baseCache) {
      if (k.slice(0, k.lastIndexOf("|")) !== sheetKey) continue;
      baseCache.delete(k); baseBytes -= e.bytes; e.bitmap.close?.();
    }
    for (const [k, e] of previewCache) {
      if (k.slice(0, k.lastIndexOf("|")) !== sheetKey) continue;
      previewCache.delete(k); previewBytes -= e.bytes; e.bitmap.close?.();
    }
    for (const [k, e] of packedCache) {
      if (k.slice(0, k.lastIndexOf("|")) !== sheetKey) continue;
      packedCache.delete(k); packedBytes -= e.bytes;
    }
  }

  function keepPacked(key, blob, density) {
    const old = packedCache.get(key);
    if (old) { packedCache.delete(key); packedBytes -= old.bytes; }
    packedCache.set(key, { blob, density, bytes: blob.size });
    packedBytes += blob.size;
    for (const [k, e] of packedCache) {
      if (packedBytes <= PACKED_CACHE_BYTES || k === key) break;
      packedCache.delete(k); packedBytes -= e.bytes;
    }
  }

  function keepPreview(key, bitmap, density) {
    const old = previewCache.get(key);
    if (old) { previewCache.delete(key); previewBytes -= old.bytes; if (old.bitmap !== bitmap) old.bitmap.close?.(); }
    const bytes = bitmap.width * bitmap.height * 4;
    previewCache.set(key, { bitmap, density, bytes });
    previewBytes += bytes;
    for (const [k, e] of previewCache) {
      if (previewBytes <= PREVIEW_CACHE_BYTES || k === key) break;
      previewCache.delete(k); previewBytes -= e.bytes; e.bitmap.close?.();
    }
  }

  function previewDensity(imgW, imgH) {
    return Math.min(1, PREVIEW_LONG_PX / Math.max(1, imgW, imgH));
  }

  function closeSheet(sheetKey) {
    pool.closeSheet(sheetKey);
    opened.delete(sheetKey);
    readyBySheet.delete(sheetKey);
    levelsBySheet.delete(sheetKey);
    dimsBySheet.delete(sheetKey);
  }

  /** Idempotent per sheetKey and `docKey` (the file and its sha256: a
   *  re-uploaded file reopens and drops its cached renders, and sheets of one
   *  file share one parse per worker). `dataPromise` must resolve to
   *  bytes the worker can own — a Uint8Array is sliced to a fresh copy before
   *  transfer (so a caller-side per-file cache survives multiple pages of the
   *  same file); a bare ArrayBuffer is transferred as-is and detached. */
  function openSheet(sheetKey, pageNum, dataPromise, imgW, imgH, docKey = sheetKey) {
    if (opened.has(sheetKey) && opened.get(sheetKey) !== docKey) { closeSheet(sheetKey); dropBase(sheetKey); }
    const dims = dimsBySheet.get(sheetKey);
    if (dims && (dims.w !== imgW || dims.h !== imgH)) { levelsBySheet.delete(sheetKey); dropBase(sheetKey); }
    levelsFor(sheetKey, imgW, imgH);
    current.add(sheetKey);
    if (opened.has(sheetKey)) { opened.delete(sheetKey); opened.set(sheetKey, docKey); return; }
    opened.set(sheetKey, docKey);
    for (const k of opened.keys()) {
      if (opened.size <= KEEP_OPEN) break;
      if (!current.has(k)) closeSheet(k);
    }
    // The bytes are only fetched and copied when the sheet's worker does not already hold this file
    // (tilePool tracks it): every page of a 27MB set used to slice and transfer the whole PDF again.
    const ready = Promise.resolve().then(() => {
      if (readyBySheet.get(sheetKey) !== ready) throw new Error("sheet closed");
      return pool.openSheet(sheetKey, pageNum, () => dataPromise.then((data) => {
        // evicted or reopened while the bytes were on their way: opening it now would leak it in the worker
        if (readyBySheet.get(sheetKey) !== ready) throw new Error("sheet closed");
        return data instanceof Uint8Array ? data.slice().buffer : data;
      }), docKey);
    }).catch((err) => {
      if (String(err?.message) === "sheet closed") return;
      if (readyBySheet.get(sheetKey) === ready) closeSheet(sheetKey);
      // A sheet that never opens is a permanently blank panel, not a
      // recoverable/expected case (unlike a superseded/cancelled render) —
      // this must be visible, or the failure mode is silent forever.
      console.error(`[tiles] sheet failed to open: ${sheetKey}`, err);
      if (!String(err?.message || "").includes("tile pool disposed")) onSheetError?.(sheetKey, err);
    });
    readyBySheet.set(sheetKey, ready);
  }

  /** Cancels every in-flight render — call on group/sheet-set change. The
   *  sheets stay open (up to KEEP_OPEN) and their finished bases cached, so
   *  coming back to one is instant. */
  function resetAll() {
    generation++;
    for (const cancel of inflightBase.values()) { try { cancel(); } catch { /* done */ } }
    inflightBase.clear();
    prefetchGen++;
    for (const cancel of inflightPrefetch.values()) { try { cancel(); } catch { /* done */ } }
    inflightPrefetch.clear();
    current = new Set();
    baseDensityBySheet.clear();
  }

  /** Renders the WHOLE sheet at `density` in ONE pdf.js pass. `mode` "preview" keeps it in the
   *  preview tier; "sharp" keeps it raw and (as the worker's PNG) packed. The canvas is painted only
   *  while `myGen` is current, but finished pixels are cached either way — a sheet flicked past is
   *  never rendered twice. */
  async function paintWhole(canvas, sheetKey, imgW, imgH, density, dark, myGen, mode) {
    try { await readyBySheet.get(sheetKey); } catch { return; } // sheet failed to open
    if (myGen !== generation) return;
    const { w: lw, h: lh } = levelDims(imgW, imgH, density);
    const sharp = mode === "sharp";
    const { promise, blob, cancel } = pool.requestTile({
      sheetKey, scale: RENDER_SCALE * density, rect: { x: 0, y: 0, w: lw, h: lh }, dark, encode: sharp,
    });
    inflightBase.set(sheetKey, cancel);
    let bitmap;
    try {
      ({ bitmap } = await promise);
    } catch (err) {
      // A failed base degrades to a blank/stale panel, which reads as
      // breakage, not as blur — never swallow it. Cancellation is routine.
      if (!String(err?.message || "").includes("Rendering cancelled")) {
        console.warn(`[tiles] base render at density ${density} failed:`, err);
        // a crashed worker forgot the sheet: the next open must send it again
        if (myGen === generation) closeSheet(sheetKey);
      }
      return;
    } finally {
      if (inflightBase.get(sheetKey) === cancel) inflightBase.delete(sheetKey);
    }
    const key = `${sheetKey}|${dark ? 1 : 0}`;
    if (sharp) blob?.then((b) => { if (b) keepPacked(key, b, density); });
    if (myGen === generation) {
      canvas.width = lw; canvas.height = lh;
      canvas.getContext("2d")?.drawImage(bitmap, 0, 0);
      baseDensityBySheet.set(sheetKey, density);
    }
    if (mode === "preview") keepPreview(key, bitmap, density);
    else if (sharp) keepBase(key, bitmap, density);
    else bitmap.close();
  }

  /** Paints a packed (PNG) sharp base: one decode, no render. Falls back to rendering if the
   *  blob does not decode. */
  async function unpack(canvas, sheetKey, imgW, imgH, dark, myGen, packed) {
    const key = `${sheetKey}|${dark ? 1 : 0}`;
    let bitmap;
    try { bitmap = await createImageBitmap(packed.blob); } catch {
      if (packedCache.get(key) === packed) { packedCache.delete(key); packedBytes -= packed.bytes; }
      return paintWhole(canvas, sheetKey, imgW, imgH, packed.density, dark, myGen, "sharp");
    }
    if (packedCache.get(key) === packed) { packedCache.delete(key); packedCache.set(key, packed); }
    if (myGen === generation) {
      canvas.width = bitmap.width; canvas.height = bitmap.height;
      canvas.getContext("2d")?.drawImage(bitmap, 0, 0);
      baseDensityBySheet.set(sheetKey, packed.density);
    }
    keepBase(key, bitmap, packed.density);
  }

  function keepBase(key, bitmap, density) {
    const old = baseCache.get(key);
    if (old) { baseCache.delete(key); baseBytes -= old.bytes; old.bitmap.close?.(); }
    const bytes = bitmap.width * bitmap.height * 4;
    baseCache.set(key, { bitmap, density, bytes });
    baseBytes += bytes;
    for (const [k, e] of baseCache) {
      if (baseBytes <= BASE_CACHE_BYTES || k === key) break;
      baseCache.delete(k); baseBytes -= e.bytes; e.bitmap.close?.();
    }
  }

  /** Whole-sheet base, fastest picture first: the raw sharp base; else the screen-size preview with
   *  the sharp base (decoded from its PNG, or rendered) landing behind it; else the PNG; else a
   *  preview render. The sharp density is the EXACT budget (see fitDensity — snapping to a
   *  power-of-two level would spend 37% of the budget and cost 1.6x linear sharpness). Resolves
   *  once something is on screen; the sharp pass paints only while this sheet is still shown. */
  async function paintBase(canvas, sheetKey, imgW, imgH, dark) {
    levelsFor(sheetKey, imgW, imgH);
    const myGen = generation;
    const cacheKey = `${sheetKey}|${dark ? 1 : 0}`;
    const hit = baseCache.get(cacheKey);
    if (hit) {
      baseCache.delete(cacheKey); baseCache.set(cacheKey, hit);   // most recently used
      canvas.width = hit.bitmap.width; canvas.height = hit.bitmap.height;
      canvas.getContext("2d")?.drawImage(hit.bitmap, 0, 0);
      baseDensityBySheet.set(sheetKey, hit.density);
      return;
    }
    const bd = fitDensity(imgW, imgH, BASE_TARGET_AREA);
    const pd = Math.min(bd, previewDensity(imgW, imgH));
    const packed = packedCache.get(cacheKey);
    const pre = pd < bd ? previewCache.get(cacheKey) : null;
    if (pre) {
      previewCache.delete(cacheKey); previewCache.set(cacheKey, pre);
      canvas.width = pre.bitmap.width; canvas.height = pre.bitmap.height;
      canvas.getContext("2d")?.drawImage(pre.bitmap, 0, 0);
      baseDensityBySheet.set(sheetKey, pre.density);
    } else if (packed) {
      await unpack(canvas, sheetKey, imgW, imgH, dark, myGen, packed);
      return;
    } else {
      await paintWhole(canvas, sheetKey, imgW, imgH, pd, dark, myGen, pd >= bd ? "sharp" : "preview");
      if (pd >= bd) return;
    }
    if (myGen !== generation) return;
    const sharp = packed ? unpack(canvas, sheetKey, imgW, imgH, dark, myGen, packed)
      : paintWhole(canvas, sheetKey, imgW, imgH, bd, dark, myGen, "sharp");
    sharpInflight.add(sharp);
    sharp.finally(() => sharpInflight.delete(sharp));
  }

  /** Starts reading a sheet's file in its worker while the page still reads the sheet's dimensions. */
  function preload(sheetKey, dataPromise, docKey = sheetKey) {
    pool.preload(sheetKey, () => dataPromise, docKey);
  }

  /** Warms sheets the estimator is likely to open, in order, once the visible sheets' sharp passes
   *  are done: `sharp` items get a packed sharp base (and a preview from it), the rest a preview.
   *  Each item is { sheetKey, pageNum, dataPromise, docKey, dims: () => Promise<{w,h}>, sharp }.
   *  Warming never evicts a preview the estimator looked at, and a switch (resetAll) stops it. */
  async function warm(items, dark) {
    const myGen = prefetchGen;
    for (const it of items) {
      while (sharpInflight.size) {
        await Promise.allSettled([...sharpInflight]);
        if (myGen !== prefetchGen) return;
      }
      if (myGen !== prefetchGen) return;
      const key = `${it.sheetKey}|${dark ? 1 : 0}`;
      if (baseCache.has(key) || packedCache.has(key) || (!it.sharp && previewCache.has(key))) continue;
      let dims;
      try { dims = await it.dims(); } catch { continue; }
      if (myGen !== prefetchGen) return;
      const bd = fitDensity(dims.w, dims.h, BASE_TARGET_AREA);
      const pd = Math.min(bd, previewDensity(dims.w, dims.h));
      const sharp = it.sharp || pd >= bd;
      const { w: pw, h: ph } = levelDims(dims.w, dims.h, pd);
      if (!sharp && previewBytes + pw * ph * 4 > PREVIEW_CACHE_BYTES) continue;
      const wasCurrent = current.has(it.sheetKey);
      openSheet(it.sheetKey, it.pageNum, it.dataPromise, dims.w, dims.h, it.docKey);
      if (!wasCurrent) current.delete(it.sheetKey);   // a warmed sheet is evicted like any other open sheet
      try { await readyBySheet.get(it.sheetKey); } catch { continue; }
      if (myGen !== prefetchGen) return;
      const density = sharp ? bd : pd;
      const { w, h } = levelDims(dims.w, dims.h, density);
      const req = pool.requestTile({ sheetKey: it.sheetKey, scale: RENDER_SCALE * density, rect: { x: 0, y: 0, w, h }, dark, encode: sharp });
      inflightPrefetch.set(it.sheetKey, req.cancel);
      try {
        const { bitmap } = await req.promise;
        if (!sharp) { keepPreview(key, bitmap, pd); continue; }
        req.blob.then((b) => { if (b) keepPacked(key, b, bd); });
        if (pd < bd && !previewCache.has(key)) {
          try { keepPreview(key, await createImageBitmap(bitmap, { resizeWidth: pw, resizeHeight: ph, resizeQuality: "medium" }), pd); } catch { /* the PNG alone still serves */ }
        }
        bitmap.close();   // the raw tier is the estimator's recent sheets, never a guess
      } catch { /* cancelled by a switch, or the sheet failed: opening it renders as usual */ }
      finally { if (inflightPrefetch.get(it.sheetKey) === req.cancel) inflightPrefetch.delete(it.sheetKey); }
    }
  }

  /** Paints [x0,y0,x1,y1) (image px, margin applied by the caller) into
   *  `canvas`, sized to the region at `density`. Returns a disposer that stops
   *  this call from PAINTING anything further. */
  function paintDetail(canvas, sheetKey, panelXOffset, x0, y0, x1, y1, density, dark, onDone, panelYOffset = 0) {
    const dims = dimsBySheet.get(sheetKey);
    if (!dims) return { cancel() {} };
    // ONE render at exactly the density the screen asks for — no pyramid
    // snapping. A crop at full sharpness is (viewport/zoom) image px at
    // (zoom*dpr) density, and those cancel: it is viewport*dpr device px
    // (~8MP) at EVERY zoom. (OpenTakeoff #109.)
    const targetDensity = Math.min(density, cropDensityCap(x1 - x0, y1 - y0));

    // DENSITY FLOOR — the detail layer sits ON TOP of the base, so a crop
    // rendered below the base's density is a WORSE picture painted over a
    // better one. #113 established "a sharp crop is never replaced by a
    // coarser one"; that rule was only ever enforced against the previous
    // CROP, never against the base underneath, so below the base density the
    // canvas degraded itself on every settle.
    //
    // Nobody on a 2x display noticed, because the required density is
    // zoom x dpr: at dpr 2 the floor clears at 44% zoom. At dpr 1 — a Windows
    // box at 100% scaling, which is what most estimators are on — it doesn't
    // clear until 88%, and normal takeoff work on a 48"x36" bid set lives at
    // 28%-51%. A whole takeoff can be worked entirely inside
    // that band without ever seeing the sharp layer: the canvas rendered at
    // 40-73 ppi over a base that already had 127 ppi on screen, i.e. 2-3x
    // blurrier than doing nothing at all.
    //
    // Hiding is the whole fix — the base is already the entire sheet at
    // BASE_TARGET_AREA, already painted, already correct under this exact
    // region. Skipping also drops a full-sheet operator-list replay off every
    // settle at low zoom, which is where a slow machine could least afford it.
    const baseDensity = baseDensityBySheet.get(sheetKey);
    if (baseDensity !== undefined && targetDensity <= baseDensity) {
      canvas.style.display = "none";
      return { cancel() {} };
    }

    const bw = Math.max(1, Math.round((x1 - x0) * targetDensity));
    const bh = Math.max(1, Math.round((y1 - y0) * targetDensity));
    const myGen = generation;
    let live = true;

    // Compose OFF-DOM and reveal once, and never on a timer — A SHARP CROP IS
    // NEVER REPLACED BY A COARSER ONE. (OpenTakeoff #113.)
    //
    // The first port of this file painted straight onto the VISIBLE canvas, so
    // `canvas.width = bw` cleared and resized it, drew a coarse placeholder,
    // and only got sharp when the crop landed hundreds of ms later. Every pan
    // went sharp -> blurry -> sharp, and holding a gesture parked you in the
    // blurry half. Reported as "jumps and flashes and blurry just out of
    // focus"; confirmed from a screen recording, two frames at the SAME 1081%
    // zoom, one smeared and one crisp.
    //
    // Waiting costs nothing, because the previous crop stays CORRECT while we
    // wait: this canvas is positioned in SHEET space, so it pans with the
    // stage and its pixels stay pinned to the region they were rendered for. A
    // small pan is still covered (the crop carries a margin for exactly this),
    // and wherever it no longer reaches the BASE shows through — the "never
    // blank" guarantee doing its job. Base under NEW territory is honest; base
    // smeared over ground we already had sharp is not.
    //
    // (This is also why there is no placeholder underlay: pdf.js renders on an
    // opaque white background, so the crop covers `back` edge to edge and any
    // underlay is overpainted before the single reveal ever happens.)
    const back = document.createElement("canvas");
    back.width = bw; back.height = bh;
    const bctx = back.getContext("2d");
    if (!bctx) return { cancel() {} };

    const req = pool.requestTile({
      sheetKey,
      scale: RENDER_SCALE * targetDensity,
      rect: { x: Math.round(x0 * targetDensity), y: Math.round(y0 * targetDensity), w: bw, h: bh },
      dark,
    });
    req.promise.then(({ bitmap }) => {
      if (!live || myGen !== generation) { bitmap.close(); return; }
      // The ONLY path that touches the visible canvas.
      bctx.drawImage(bitmap, 0, 0);
      bitmap.close(); // one-off: nothing else will ever close it
      // POSITION, SIZE AND PIXELS LAND TOGETHER, in one task, or not at all.
      // This function owns all three; the caller must never pre-place the
      // canvas. Moving/resizing the visible box here first — which is what the
      // first port of this file left the sync loop doing — slides and STRETCHES
      // the previous crop's pixels into the new region's rectangle and parks
      // them there for the hundreds of ms until this render lands. The content
      // visibly leaps and rescales, then snaps back when the crop arrives: once
      // per settle, i.e. every time a pan or pinch stops. Reported as "the
      // screen jumps ... when i pan and zoom even slightly". Measured off the
      // recording: mean frame-to-frame pixel delta ~10/255 with ~0px of pure
      // translation at 0.08 correlation confidence — the signature of a stretch,
      // not a move. #113 fixed the sharp->blurry->sharp half of this; the
      // geometry half stayed eager. (OpenTakeoff carries the same rule.)
      if (canvas.width !== bw || canvas.height !== bh) {
        canvas.width = bw; canvas.height = bh;
      }
      canvas.style.left = `${panelXOffset + x0}px`; canvas.style.top = `${panelYOffset + y0}px`;
      canvas.style.width = `${x1 - x0}px`; canvas.style.height = `${y1 - y0}px`;
      canvas.style.display = "block";
      canvas.getContext("2d")?.drawImage(back, 0, 0);
      onDone();
    }).catch((err) => {
      // Deliberately does NOT touch the canvas. A failed crop means we have
      // nothing better than what is already on screen, and revealing anything
      // coarser would blur a view the user could still read.
      if (live && myGen === generation) console.warn("[tiles] detail crop failed — keeping the previous crop:", err);
    });

    return { cancel() { live = false; req.cancel(); } };
  }

  function dispose() {
    resetAll();
    for (const e of baseCache.values()) e.bitmap.close?.();
    baseCache.clear(); baseBytes = 0;
    for (const e of previewCache.values()) e.bitmap.close?.();
    previewCache.clear(); previewBytes = 0;
    packedCache.clear(); packedBytes = 0;
    opened.clear(); readyBySheet.clear(); levelsBySheet.clear(); dimsBySheet.clear();
    pool.dispose();
  }

  return { openSheet, preload, resetAll, paintBase, warm, paintDetail, dispose };
}
