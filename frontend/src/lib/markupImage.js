// Pure image-markup geometry — no DOM, no deps, no Date/Math.random. Every helper
// is total (never throws) and guards non-finite / degenerate inputs, so the risky
// canvas/PDF integration math is node-testable in isolation. An `image` markup is
// `at` (center, normalized 0..1) + `w` (a fraction of sheet WIDTH) + a fixed
// `aspect` (= natural height / width). Port of OpenTakeoff #346 (Kevin Murphy).
//
// WIDTH-ANCHORED, on purpose: the placed box is `bw = w*sheetW`, `bh = bw*aspect`,
// so a tall image (aspect > 1) grows past `w*sheetW` in height.

// Width fraction bounds — an image is 2%..200% of sheet width.
const MIN_W = 0.02;
const MAX_W = 2;

// Placed box in target px. Guard-fail → {0,0} (a caller renders nothing rather
// than a phantom box). `w` is clamped to the [MIN_W, MAX_W] rails HERE so every
// caller (render, hit-test, export) is bounded — an imported/corrupt record with
// an extreme `w` can't mint a giant box.
export function imagePlacedBox(w, aspect, sheetW) {
  if (!(w > 0 && Number.isFinite(w) && aspect > 0 && Number.isFinite(aspect) && Number.isFinite(sheetW))) return { bw: 0, bh: 0 };
  const bw = clampImageWidth(w) * sheetW;
  return { bw, bh: bw * aspect };
}

// A marquee rect (image px, any corner order) → image-markup geometry.
// Degenerate width or non-finite sheet dims → {w:0, aspect:0}; at is always
// clamped into [0,1] and finite (never NaN/Infinity).
export function captureRectToImageGeom(rect, sheetW, sheetH) {
  const x0 = Number(rect?.x0), y0 = Number(rect?.y0), x1 = Number(rect?.x1), y1 = Number(rect?.y1);
  const dx = Math.abs(x1 - x0), dy = Math.abs(y1 - y0);
  const okSheet = sheetW > 0 && sheetH > 0 && Number.isFinite(sheetW) && Number.isFinite(sheetH);
  if (!okSheet || !(dx > 0) || !Number.isFinite(dx) || !Number.isFinite(dy)) return { at: [0, 0], w: 0, aspect: 0 };
  return { at: [clamp01((x0 + x1) / 2 / sheetW), clamp01((y0 + y1) / 2 / sheetH)], w: dx / sheetW, aspect: dy / dx };
}

// Resize by dragging the bottom-right corner while the top-left corner (fixedTL)
// stays put. Clamp `w` FIRST, THEN derive bh and the new center from the clamped
// box — so the top-left is invariant even at the clamp rails. Cross-axis
// normalization is explicit: bw over sheetW, bh over sheetH.
export function resizeImageFromCorner(fixedTL, pointer, aspect, sheetW, sheetH) {
  const tlx = Number(fixedTL?.x), tly = Number(fixedTL?.y);
  if (!(sheetW > 0 && Number.isFinite(sheetW) && sheetH > 0 && Number.isFinite(sheetH) && aspect > 0 && Number.isFinite(aspect))) {
    return { w: clampImageWidth(NaN), at: [0, 0] };
  }
  const w = clampImageWidth((Number(pointer?.x) - tlx) / sheetW);
  const bw = w * sheetW, bh = bw * aspect;
  // NOT clamped to [0,1]: the center may sit past the edge at the clamp rails,
  // which is what keeps the fixed top-left corner invariant during a resize.
  return { w, at: [(tlx + bw / 2) / sheetW, (tly + bh / 2) / sheetH] };
}

// Clamp a width fraction into [MIN_W, MAX_W]; NaN / non-finite → MIN_W.
export function clampImageWidth(w) {
  if (!Number.isFinite(w)) return MIN_W;
  return Math.min(MAX_W, Math.max(MIN_W, w));
}

// aspect = height / width; w<=0 or non-finite → fallback 1 (square).
export function aspectFromDims(w, h) {
  if (!(w > 0) || !Number.isFinite(w) || !Number.isFinite(h)) return 1;
  return h / w;
}

// Sniff the embeddable format from a data URL. Only PNG and JPEG round-trip
// (the store re-encodes to one of these); everything else → null. EXACT media
// type, terminated by a `;` param or the `,` before the payload — this is a
// security gate (render / hit-test / export accept only what it returns), so
// `data:image/jpeg2000,…` must NOT read as jpeg.
export function pickEmbedFormat(src) {
  if (typeof src !== "string") return null;
  if (/^data:image\/jpeg[;,]/.test(src)) return "jpg";
  if (/^data:image\/png[;,]/.test(src)) return "png";
  return null;
}

// Frame-hugging caption text for a source-traced capture: "Source: <label> ·
// p.<page>". `label` empty/non-string → "" (the caller skips rendering). A
// `page` that isn't a positive finite integer omits the "· p.<page>" clause.
export function sourceCaption(label, page) {
  if (typeof label !== "string" || !label) return "";
  const hasPage = Number.isFinite(page) && page > 0 && Number.isInteger(page);
  return hasPage ? `Source: ${label} · p.${page}` : `Source: ${label}`;
}

// The Captures panel's list: GLOBAL — every image markup in the project, not
// filtered to the sheets currently open — narrowed by the always-on name search
// over `text` (case-insensitive substring; an empty/whitespace query returns
// every capture unfiltered, never an empty list).
export function filterCaptures(markups, query) {
  const images = markups.filter((m) => m.type === "image");
  const q = (query || "").trim().toLowerCase();
  return q ? images.filter((m) => (m.text || "").toLowerCase().includes(q)) : images;
}

function clamp01(n) {
  if (!Number.isFinite(n)) return 0;
  return Math.min(1, Math.max(0, n));
}
