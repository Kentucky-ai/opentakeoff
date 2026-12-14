// Canvas FOCUS mode (small-screen chrome collapse) — the spline_theme pattern:
// localStorage is the store, a window CustomEvent is the broadcast, and both
// the Takeoff Canvas (which collapses its own rows) and the Shell (which hides
// the app topbar on the canvas route) subscribe. Per-user, survives reload.
// Orthogonal to the sheet negative view (follows the look) and spline_theme (chrome
// palette) — this trades CHROME for canvas height, nothing else.

const KEY = "spline_canvas_focus";
const EVT = "spline:canvas-focus";

export function getFocusMode() {
  try { return localStorage.getItem(KEY) === "1"; } catch { return false; }
}

export function setFocusMode(on) {
  try { localStorage.setItem(KEY, on ? "1" : "0"); } catch { /* private mode — session-only */ }
  window.dispatchEvent(new CustomEvent(EVT, { detail: !!on }));
}

export function toggleFocusMode() {
  const next = !getFocusMode();
  setFocusMode(next);
  return next;
}

// Subscribe React state to focus changes (toggle here, or another surface).
// Returns the unsubscribe fn, so it can be a useEffect body directly.
export function onFocusModeChange(fn) {
  const h = (e) => fn(e.detail);
  window.addEventListener(EVT, h);
  return () => window.removeEventListener(EVT, h);
}

// Small-screen breakpoint for AUTOMATIC chrome compaction (icon-only tool
// faces, rarely-used actions folded into the ⋯ menu, slimmer row padding) —
// no toggle needed. Catches 13–14" laptop viewports (≈1440×820 in-browser,
// 1512×880 on a 14" MBP) while big displays keep the full labeled toolbar.
// Pure — the resize listener in the canvas feeds it live values.
export function isCompactViewport(w, h) {
  return w < 1500 || h < 900;
}

// ── what Focus frames (OpenTakeoff #678) ───────────────────────────────────
// Focus (the corner button, F, the View menu, the ⌘K palette) hides the chrome AND frames the work in hand, in this
// order: the selected shape(s), the selected markup, everything the active condition placed on the open sheets, else
// the whole sheet. Pure: boxes are normalized [x0, y0, x1, y1] per sheet; the canvas turns them into a view.
// Only what is on an open sheet and not hidden counts — framing something the person cannot see would look like a bug.
const finitePt = (p) => Array.isArray(p) && p.length >= 2 && Number.isFinite(p[0]) && Number.isFinite(p[1]);
function boxOf(points, pad = 0) {
  const pts = (points || []).filter(finitePt);
  if (!pts.length) return null;
  let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
  for (const [x, y] of pts) { if (x < x0) x0 = x; if (y < y0) y0 = y; if (x > x1) x1 = x; if (y > y1) y1 = y; }
  return [x0 - pad, y0 - pad, x1 + pad, y1 + pad];
}
// a count is one point: give it a little of the sheet around it so the view does not slam to maximum zoom
const shapeBox = (s) => boxOf(s.verts_norm, s.measure_role === "count" ? 0.02 : 0);
function markupPoints(m) {
  return m.quads?.flat() || m.pts || m.rect || [m.from, m.to, m.target, m.at].filter(Boolean);
}

export function focusTarget({ selectedIds = [], selectedMarkupId = null, shapes = [], markups = [], activeCond = "", openSheets = new Set(), hiddenConds = new Set() } = {}) {
  const shown = (s) => s && openSheets.has(s.sheet_id) && !hiddenConds.has(s.condition_id);
  const items = (list, box) => list.map((x) => ({ sheet_id: x.sheet_id, box: box(x) })).filter((it) => it.box);
  const sel = new Set(selectedIds);
  const picked = sel.size ? items(shapes.filter((s) => sel.has(s.id) && shown(s)), shapeBox) : [];
  if (picked.length) return { kind: "shape", items: picked };
  const mk = selectedMarkupId ? markups.find((m) => m.id === selectedMarkupId) : null;
  if (mk && openSheets.has(mk.sheet_id)) {
    const b = boxOf(markupPoints(mk));
    if (b) return { kind: "markup", items: [{ sheet_id: mk.sheet_id, box: b }] };
  }
  const placed = activeCond ? items(shapes.filter((s) => s.condition_id === activeCond && shown(s)), shapeBox) : [];
  if (placed.length) return { kind: "condition", items: placed };
  return { kind: "sheet", items: [] };
}

// The view transform that frames `items` on the stage. panels: [{ key, xOffset, img: { w, h } }] (stage = panel px +
// xOffset). A shape FILLS the view (small margin); a markup is centred with room around it; the active condition's work
// keeps the conditions locate's margin and its 1.5× cap; a region (the setup guide's room) fills the view. Returns null when nothing lands on a sized panel.
export function focusTransform(target, panels, vw, vh, { minScale = 0.05, maxScale = 8 } = {}) {
  if (!target?.items?.length || !(vw > 0) || !(vh > 0)) return null;
  const byKey = new Map((panels || []).map((p) => [p.key, p]));
  let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
  for (const { sheet_id, box } of target.items) {
    const p = byKey.get(sheet_id);
    if (!p?.img?.w || !p?.img?.h) continue;
    x0 = Math.min(x0, box[0] * p.img.w + p.xOffset); y0 = Math.min(y0, box[1] * p.img.h);
    x1 = Math.max(x1, box[2] * p.img.w + p.xOffset); y1 = Math.max(y1, box[3] * p.img.h);
  }
  if (!Number.isFinite(x0)) return null;
  const w = Math.max(x1 - x0, 1), h = Math.max(y1 - y0, 1);
  const look = { shape: { pad: 48, cap: maxScale }, markup: { pad: Math.min(vw, vh) * 0.35, cap: 2.5 }, condition: { pad: 90, cap: 1.5 },
    region: { pad: 40, cap: maxScale } }[target.kind]
    || { pad: 90, cap: 1.5 };
  const fit = Math.min((vw - look.pad) / w, (vh - look.pad) / h);
  const scale = Math.max(minScale, Math.min(maxScale, look.cap, fit > 0 ? fit : minScale));
  return { x: vw / 2 - ((x0 + x1) / 2) * scale, y: vh / 2 - ((y0 + y1) / 2) * scale, scale };
}
