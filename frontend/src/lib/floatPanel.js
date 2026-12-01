// Floating side panels (the Assistant and the Schedules workspace): press and hold the panel's header and drag it
// off the right side to float it as a window you can move and resize; drag it back to the right edge to dock it
// again. The pure half — when a drag undocks or docks, and keeping a floating window on screen — is node-tested
// (scripts/test_float_panel.mjs); components/useFloatPanel.js wires it to pointer events and saves it per person.

export const UNDOCK_PX = 48;     // a docked header dragged this far left (or down) becomes a floating window
export const DOCK_ZONE = 40;     // releasing a floating window this close to the right edge docks it
export const MIN_W = 340, MIN_H = 260;
export const KEEP_VISIBLE = 120; // at least this much of a floating window's header stays on screen

export function shouldUndock(start, now) {
  return Math.abs(start.x - now.x) >= UNDOCK_PX || Math.abs(start.y - now.y) >= UNDOCK_PX;
}

export function inDockZone(pointerX, viewportW) {
  return viewportW - pointerX <= DOCK_ZONE;
}

// Size and keep a floating window reachable: never larger than the window, fully on screen vertically, and at least
// KEEP_VISIBLE px of it on screen sideways.
export function clampFloat(rect, vw, vh) {
  const w = Math.round(Math.max(MIN_W, Math.min(vw - 16, Number(rect.w) || 420)));
  const h = Math.round(Math.max(MIN_H, Math.min(vh - 16, Number(rect.h) || vh * 0.7)));
  const x = Math.round(Math.max(KEEP_VISIBLE - w, Math.min(vw - KEEP_VISIBLE, Number(rect.x) || 0)));
  const y = Math.round(Math.max(0, Math.min(vh - h, Number(rect.y) || 0)));   // fully on screen top to bottom
  return { x, y, w, h };
}

// Where a panel lands when it leaves the dock: under the pointer, keeping the grab point's offset in the header.
export function undockRect(panelRect, grab, pointer, vw, vh) {
  const w = Math.min(panelRect.w, Math.max(MIN_W, vw * 0.4));
  const h = Math.min(panelRect.h, Math.max(MIN_H, vh * 0.75));
  const offsetX = Math.min(w - 24, Math.max(24, (grab.x - panelRect.x) * (w / panelRect.w)));
  return clampFloat({ x: pointer.x - offsetX, y: pointer.y - Math.max(12, grab.y - panelRect.y), w, h }, vw, vh);
}

export function defaultFloat(vw, vh, w = 420) {
  return clampFloat({ x: vw - w - 96, y: 72, w, h: Math.round(vh * 0.7) }, vw, vh);
}

export const TITLE_H = 44;   // a minimized window shows only its title bar

// Resize a floating window by dragging one of its edges or corners ("n", "se", "w", …) by (dx, dy). The opposite
// edge stays put; sizes respect the minimums and the window stays on screen.
export function resizeRect(rect, edge, dx, dy, vw, vh) {
  let { x, y, w, h } = rect;
  if (edge.includes("e")) w = Math.max(MIN_W, Math.min(vw - x, w + dx));
  if (edge.includes("s")) h = Math.max(MIN_H, Math.min(vh - y, h + dy));
  if (edge.includes("w")) { const nw = Math.max(MIN_W, w - dx); x = x + (w - nw); w = nw; if (x < 0) { w += x; x = 0; } }
  if (edge.includes("n")) { const nh = Math.max(MIN_H, h - dy); y = y + (h - nh); h = nh; if (y < 0) { h += y; y = 0; } }
  return { x: Math.round(x), y: Math.round(y), w: Math.round(w), h: Math.round(h) };
}
