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
