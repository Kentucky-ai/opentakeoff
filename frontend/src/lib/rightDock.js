// The right side: one panel open at a time — the Assistant (a shell-level drawer) or the Schedules workspace (a canvas
// column). Opening either closes the other, like tabs (owner, November 6: "it should open one at a time"; before, the
// second one popped out as a floating window over the drawing, which read as a stray black box). A panel floats only
// when the person drags it off the side. Each panel publishes its docked width as a CSS variable on <html> (--assistant-w,
// --schedules-w). Pure rules are node-tested (scripts/test_right_dock.mjs).

export const MIN_DRAWING = 360;   // the drawing column never drops below this beside the docked panels
export const SCHEDULES_MIN = 480;
export const RAIL = 64;           // the launcher strip (styles/canvas.css --cv-dock-w)
export const SIDEBAR = 64;        // the app's collapsed left rail (styles/ui.css --ot-rail-w)

// Do the panels fit next to a usable drawing? widths: { assistant, schedules } in px (0 or missing = closed).
export function dockFits(viewport, widths = {}, minDrawing = MIN_DRAWING) {
  const used = (Number(widths.assistant) || 0) + (Number(widths.schedules) || 0) + RAIL + SIDEBAR;
  return (Number(viewport) || 0) - used >= minDrawing;
}

// The widest the Schedules workspace may be with the assistant at `assistant` px (never under SCHEDULES_MIN).
export function schedulesMax(viewport, assistant = 0) {
  return Math.max(SCHEDULES_MIN, (Number(viewport) || 0) - (Number(assistant) || 0) - RAIL - SIDEBAR - MIN_DRAWING);
}

export function clampSchedules(width, viewport, assistant = 0) {
  const n = Number(width) || (Number(viewport) || 0) * 0.5;
  return Math.round(Math.max(SCHEDULES_MIN, Math.min(schedulesMax(viewport, assistant), n)));
}

const VAR = { assistant: "--assistant-w", schedules: "--schedules-w" };

export function dockedWidths() {
  if (typeof document === "undefined") return {};
  const css = getComputedStyle(document.documentElement);
  const px = (name) => parseFloat(css.getPropertyValue(name)) || 0;
  return { assistant: px(VAR.assistant), schedules: px(VAR.schedules) };
}

export function publishDockWidth(panel, width) {
  if (typeof document === "undefined") return;
  const value = `${Math.max(0, Math.round(Number(width) || 0))}px`;
  if (document.documentElement.style.getPropertyValue(VAR[panel]) === value) return;
  document.documentElement.style.setProperty(VAR[panel], value);
  window.dispatchEvent(new CustomEvent("otp:dock-change", { detail: { panel, width: parseFloat(value) } }));
}

const OTHER = { assistant: "schedules", schedules: "assistant" };
// The event each panel closes on (Assistant.jsx listens for spline:ask-close, TakeoffCanvas for otp:schedules-close).
export const CLOSE_EVENT = { assistant: "spline:ask-close", schedules: "otp:schedules-close" };

// The panel that opening `panel` closes, or null for a panel outside the pair.
export function closesOnOpen(panel) {
  return OTHER[panel] || null;
}

// `panel` just opened: close the other one, docked or floating (components/useFloatPanel.jsx).
export function closeOther(panel) {
  if (typeof window === "undefined") return;
  const other = closesOnOpen(panel);
  if (other) window.dispatchEvent(new Event(CLOSE_EVENT[other]));
}
