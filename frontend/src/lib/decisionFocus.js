// Decisions evidence → canvas: the pure half of "click the screenshot and it
// goes to the full page with the question areas highlighted". No DOM, no React — node-testable (scripts/test_decisionfocus.mjs).
//
// Frame: every box is [x0, y0, x1, y1] in page fractions, origin top-left, y
// down — the frame find_text / read_sheet_text / get_sheet_image return and the
// canvas panels draw in (sheet_image.py: rotation already applied). A citation
// an agent located with find_text therefore opens on the canvas unconverted.

// Ordered, clamped [x0,y0,x1,y1] — or null. Accepts the canvas's
// [[x0,y0],[x1,y1]] rect pair too (source-trace / capture rects).
export function normBox(b) {
  if (Array.isArray(b) && b.length === 2 && Array.isArray(b[0]) && Array.isArray(b[1])) b = [b[0][0], b[0][1], b[1][0], b[1][1]];
  if (!Array.isArray(b) || b.length !== 4) return null;
  if (!b.every((n) => typeof n === "number" && Number.isFinite(n))) return null;
  const c = (v) => Math.max(0, Math.min(1, v));
  const x0 = c(Math.min(b[0], b[2])), x1 = c(Math.max(b[0], b[2]));
  const y0 = c(Math.min(b[1], b[3])), y1 = c(Math.max(b[1], b[3]));
  if (x1 - x0 <= 0 || y1 - y0 <= 0) return null;
  return [x0, y0, x1, y1];
}

// A citation that can open on the canvas: a sheet AND a region.
export function isLocatable(c) {
  return !!(c && c.sheet_id && normBox(c.bbox_norm));
}

// Every locatable citation of a question, question-level first then by option,
// each tagged with where it came from — the ◀ ▶ order in the canvas focus bar.
export function questionSpots(q) {
  const out = [];
  const push = (c, opt) => {
    if (!isLocatable(c)) return;
    out.push({
      sheet_id: c.sheet_id, label: c.sheet_label || "", ref: c.ref || "", text: c.text || "",
      box: normBox(c.bbox_norm), hl: (c.highlights || []).map(normBox).filter(Boolean), opt: opt || "",
    });
  };
  for (const c of q?.citations || []) push(c, "");
  for (const o of q?.options || []) for (const c of o.citations || []) push(c, o.key);
  return out;
}

// ── URL contract: /projects/:id/canvas?focus=<base64url JSON> ──────────────
// One param so the whole walk (every spot of the question, which one is open,
// the question's words for the bar) survives a reload or a pasted link.
function b64urlEncode(s) {
  const bytes = new TextEncoder().encode(s);
  let bin = "";
  for (const b of bytes) bin += String.fromCharCode(b);
  return btoa(bin).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}
function b64urlDecode(s) {
  const pad = s.replace(/-/g, "+").replace(/_/g, "/") + "===".slice((s.length + 3) % 4);
  const bin = atob(pad);
  const bytes = Uint8Array.from(bin, (ch) => ch.charCodeAt(0));
  return new TextDecoder().decode(bytes);
}

const r4 = (n) => Math.round(n * 1e4) / 1e4;

// The walk kinds a link carries. Only Scope (the Scope tab's citation, drawn in
// cobalt) rides the URL; every other walk has always reopened from a link in the
// Decision style and keeps doing so.
const URL_KINDS = new Set(["Scope"]);

export function encodeFocus({ q = "", n = 0, title = "", spots = [], i = 0, kind = "" }) {
  const lean = spots.map((s) => ({
    s: s.sheet_id, l: s.label || undefined, r: s.ref || undefined, o: s.opt || undefined, t: s.title || undefined,
    b: s.box.map(r4), h: s.hl?.length ? s.hl.map((h) => h.map(r4)) : undefined,
  }));
  return b64urlEncode(JSON.stringify({ q, n, t: title.slice(0, 160), i, p: lean, k: URL_KINDS.has(kind) ? kind : undefined }));
}

// Parse ?focus=… back into {q, n, title, i, spots}; null on anything malformed
// (a bad link degrades to the plain canvas, never an error screen).
export function decodeFocus(param) {
  if (!param || typeof param !== "string") return null;
  let obj;
  try { obj = JSON.parse(b64urlDecode(param)); } catch { return null; }
  if (!obj || !Array.isArray(obj.p)) return null;
  const spots = obj.p.map((s) => ({
    sheet_id: typeof s?.s === "string" ? s.s : "", label: s?.l || "", ref: s?.r || "", opt: s?.o || "", title: s?.t || "",
    box: normBox(s?.b), hl: Array.isArray(s?.h) ? s.h.map(normBox).filter(Boolean) : [],
  })).filter((s) => s.sheet_id && s.box);
  if (!spots.length) return null;
  const i = Number.isInteger(obj.i) ? Math.max(0, Math.min(spots.length - 1, obj.i)) : 0;
  return { q: String(obj.q || ""), n: Number(obj.n) || 0, title: String(obj.t || ""), i, spots, ...(URL_KINDS.has(obj.k) ? { kind: obj.k } : {}) };
}

export function focusHref(projectId, q, n, spotIndex = 0) {
  const spots = questionSpots(q);
  if (!spots.length) return "";
  const i = Math.max(0, Math.min(spots.length - 1, spotIndex));
  return `/projects/${encodeURIComponent(projectId)}/canvas?focus=${encodeFocus({ q: q.id, n, title: q.title || "", spots, i })}`;
}

// ── zoom ───────────────────────────────────────────────────────────────────
// The canvas transform {x, y, scale} that fits `box` (page fractions) of a
// panel (img {w,h} at stage offset xOffset) into a viewport (vw × vh px),
// padded by `pad` of the box on every side so the context around the question
// stays in view. Clamped to [minScale, maxScale] — a one-word box must not zoom
// to 40× and lose the sheet.
export function fitBoxTransform(box, img, xOffset, vw, vh, { pad = 0.6, minScale = 0.05, maxScale = 6, margin = 24 } = {}) {
  const b = normBox(box);
  if (!b || !img?.w || !img?.h || !(vw > 0) || !(vh > 0)) return null;
  const bw = (b[2] - b[0]) * img.w, bh = (b[3] - b[1]) * img.h;
  const w = bw * (1 + 2 * pad), h = bh * (1 + 2 * pad);
  const availW = Math.max(1, vw - 2 * margin), availH = Math.max(1, vh - 2 * margin);
  const scale = Math.max(minScale, Math.min(maxScale, Math.min(availW / w, availH / h)));
  const cx = xOffset + ((b[0] + b[2]) / 2) * img.w, cy = ((b[1] + b[3]) / 2) * img.h;
  return { x: vw / 2 - cx * scale, y: vh / 2 - cy * scale, scale };
}

// ── evidence thumbnail ──────────────────────────────────────────────────────
// The crop window around a citation (the box plus `pad` of context, at least
// `minSpan` of the page on each axis so a single tag still shows the room it
// sits in), and where the box/highlights land inside it as percentages — the
// panel paints them over the server-rendered crop, so the highlight is drawn
// from the same numbers the canvas uses.
export function cropAround(box, { pad = 0.8, minSpan = 0.12 } = {}) {
  const b = normBox(box);
  if (!b) return null;
  let w = (b[2] - b[0]) * (1 + 2 * pad), h = (b[3] - b[1]) * (1 + 2 * pad);
  w = Math.min(1, Math.max(minSpan, w)); h = Math.min(1, Math.max(minSpan, h));
  const cx = (b[0] + b[2]) / 2, cy = (b[1] + b[3]) / 2;
  let x0 = cx - w / 2, y0 = cy - h / 2;
  x0 = Math.max(0, Math.min(1 - w, x0)); y0 = Math.max(0, Math.min(1 - h, y0));
  return [x0, y0, x0 + w, y0 + h];
}

export function boxInCrop(box, crop) {
  const b = normBox(box), c = normBox(crop);
  if (!b || !c) return null;
  const cw = c[2] - c[0], ch = c[3] - c[1];
  const pct = (v) => Math.round(v * 1e4) / 100;
  const l = Math.max(0, (b[0] - c[0]) / cw), t = Math.max(0, (b[1] - c[1]) / ch);
  const r = Math.min(1, (b[2] - c[0]) / cw), btm = Math.min(1, (b[3] - c[1]) / ch);
  if (r <= l || btm <= t) return null;
  return { left: pct(l), top: pct(t), width: pct(r - l), height: pct(btm - t) };
}

// The sheet-image URL for a crop (the endpoint get_sheet_image drives).
export function cropImageUrl(projectId, sheetId, crop, px = 640) {
  const [x0, y0, x1, y1] = crop.map(r4);
  const q = new URLSearchParams({ sheet: sheetId, x0, y0, x1, y1, px: String(px) });
  return `/api/projects/${encodeURIComponent(projectId)}/canvas/sheet-image?${q}`;
}
