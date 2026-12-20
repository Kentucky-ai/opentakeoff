// The canvas view (pan and zoom) kept across a trip away from the canvas: the Library from the price-list drop, the
// Estimate, any page that unmounts it. Coming back used to fit the sheet again, whatever the estimator had zoomed to, and
// a scale check made right after measured against a view that had just moved under the pointer (live, a timed run:
// 31'5" for a 10'7" dimension, +196%).
//
// Remembered per project and sheet group for this browser tab (sessionStorage, with an in-memory copy when storage is
// off). A view that was the fit comes back as a fit for the window as it is now; a zoomed view comes back exactly, as
// long as the sheet group still has the same size. Pure apart from the storage it is handed (scripts/test_canvas_view_restore.mjs).

export const VIEW_STORE_KEY = "otp.canvasView.v1";
const MAX_VIEWS = 40;
const memory = new Map();

/** The key of a project's sheet group ("" when there is none). */
export function viewKey(projectId, sheetKeys = []) {
  const keys = (sheetKeys || []).filter(Boolean);
  return projectId && keys.length ? `${projectId}|${keys.join(",")}` : "";
}

function readAll(store) {
  if (!store) return null;
  try { const v = JSON.parse(store.getItem(VIEW_STORE_KEY) || "{}"); return v && typeof v === "object" ? v : {}; } catch { return null; }
}

const finite = (n) => typeof n === "number" && Number.isFinite(n);
const validTf = (t) => !!t && finite(t.x) && finite(t.y) && finite(t.scale) && t.scale > 0;

/**
 * Remember a group's view: tf {x, y, scale}, fit (the view is the sheet fitted, not a zoom of the estimator's own),
 * w/h the group's stage size it was taken on.
 */
export function rememberView(store, key, { tf, fit = false, w = 0, h = 0 } = {}) {
  if (!key || !validTf(tf) || !(w > 0) || !(h > 0)) return;
  const entry = { tf: { x: tf.x, y: tf.y, scale: tf.scale }, fit: !!fit, w, h, at: Date.now() };
  memory.set(key, entry);
  const all = readAll(store);
  if (!all) return;
  all[key] = entry;
  const keys = Object.keys(all).sort((a, b) => (all[b]?.at || 0) - (all[a]?.at || 0));
  for (const k of keys.slice(MAX_VIEWS)) delete all[k];
  try { store.setItem(VIEW_STORE_KEY, JSON.stringify(all)); } catch { /* storage full or off: the in-memory copy stands */ }
}

/** The remembered view of a group whose stage is w × h now, else null (never remembered, or the sheets changed size). */
export function recallView(store, key, { w = 0, h = 0 } = {}) {
  if (!key) return null;
  const all = readAll(store);
  const got = (all && all[key]) || memory.get(key) || null;
  if (!got || !validTf(got.tf)) return null;
  if (Math.abs((got.w || 0) - w) > 1 || Math.abs((got.h || 0) - h) > 1) return null;
  return got;
}

/** The transform to show for a remembered view: a fit is fitted again for the window as it is now (fitTf), a zoom stands. */
export function restoredTransform(saved, fitTf) {
  if (!saved) return fitTf || null;
  return saved.fit ? (fitTf || saved.tf) : { ...saved.tf };
}

/** Whether a transform is the last fit (the window resize and the view memory both ask). */
export function isFit(tf, fitTf) {
  return !!tf && !!fitTf && tf.x === fitTf.x && tf.y === fitTf.y && tf.scale === fitTf.scale;
}

/**
 * A snapped or angle-locked aim point holds only for the view it was found in. A press that comes after the view moved
 * with no pointer move since (the canvas fitted or restored once its sheet was drawn, the reading screen stepping aside)
 * would place that point, found under the old view, instead of the point under the pointer now. stamp is what the last
 * pointer move recorded ({tf, left, top}); tf is the live transform object and rect the canvas's box now.
 */
export function aimIsFresh(stamp, tf, rect) {
  if (!stamp || !tf || stamp.tf !== tf) return false;
  if (!rect) return true;
  return Math.abs((stamp.left || 0) - (rect.left || 0)) < 0.5 && Math.abs((stamp.top || 0) - (rect.top || 0)) < 0.5;
}

// An angular tolerance alone can pull a long room edge across a wall.
// Keep the guide and the committed Area corner on the same side of this limit.
export function areaGuide(lock, pointer, scale, forced) {
  if (!lock || forced) return lock;
  const distance = Math.hypot(lock.pt[0] - pointer[0], lock.pt[1] - pointer[1]);
  return distance * scale <= 4 ? lock : null;
}
