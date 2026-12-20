// Where the canvas's two working panels open (layout 2026-10-30, the approved mockup): over the drawing, in the dark
// glass of the canvas's floating controls, never in place of the takeoff column. Measured from the drawing area at the
// moment a panel opens, so it fits whatever the column and the window are doing; once the person drags or resizes a
// panel, components/useFloatPanel.jsx keeps their placement instead.
const GAP = 14, DOCK = 72, RAIL = 64;

export function drawArea() {
  if (typeof document === "undefined") return null;
  const el = document.querySelector("[data-draw-area]");
  return el ? el.getBoundingClientRect() : null;
}

// Schedules: a drawer rising from the dock, across the drawing (clear of the tool rail on the left).
export function schedulesRect() {
  const a = drawArea();
  if (!a || a.width < 520) return null;
  const x = Math.round(a.left + GAP + RAIL), w = Math.round(a.right - GAP - x);
  const h = Math.round(Math.min(Math.max(360, a.height * 0.56), a.height - DOCK - GAP * 2));
  return { x, y: Math.round(a.bottom - DOCK - h), w, h };
}

// The panel bar standing at the drawing's right edge (Conditions, Assistant…: .cv-dock, styles/canvas.css layout v2):
// its left edge, or null when it is not there (or not on the right).
export function panelBarLeft(a = drawArea()) {
  if (typeof document === "undefined" || !a) return null;
  const el = document.querySelector("[data-draw-area] .cv-dock");
  const b = el ? el.getBoundingClientRect() : null;
  return b && b.width > 0 && b.left > a.left + a.width / 2 ? Math.round(b.left) : null;
}

// Assistant: a card on the drawing's right, above the dock, left of the panel bar (never over it).
export function assistantRect() {
  const a = drawArea();
  if (!a || a.width < 520) return null;
  const right = Math.min(a.right, panelBarLeft(a) ?? a.right);
  const w = Math.round(Math.min(420, (right - a.left) * 0.45));
  // below the drawing strip (top centre while a tool is armed), above the dock
  const y = Math.round(a.top + 58), h = Math.round(a.bottom - DOCK - y);
  return { x: Math.round(right - GAP - w), y, w, h };
}

// Any other page: the same card at the right of the page's content, under the top bar.
export function pageAssistantRect() {
  if (typeof document === "undefined") return null;
  const el = document.querySelector(".ot-content");
  if (!el) return null;
  const a = el.getBoundingClientRect();
  if (a.width < 720) return null;
  const w = Math.round(Math.min(440, a.width * 0.4)), y = Math.round(a.top + GAP);
  return { x: Math.round(a.right - GAP - w), y, w, h: Math.round(Math.min(window.innerHeight, a.bottom) - GAP - y) };
}
