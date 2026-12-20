// Where the canvas's toasts sit (pages/TakeoffCanvas.jsx): above whatever occupies the bottom of the drawing under them —
// the dock, the suggestion card, the Schedules drawer, a floating Assistant, the sweep's bar — so a notification never
// lands on a panel (owner, 2026-10-30). Pure: scripts/test_toast_place.mjs.
// [data-sweep-target]: the Symbol count's "Count as" row with the new count's name (live test r30, item 17a: the "13 found"
// toast covered the name being typed). [data-qq-warn]: the double-count card ("Keep both" / "Trim mine", in the float zone
// at the bottom right, which reaches into the toasts' band below about 1500 px): the "Pasted" toast covered its buttons.
export const TOAST_AVOID = ".cv-float-tools .annotation-tool-row, .rv-card, .ps-panel.ps-floating, .as-panel.as-floating, .qq-chips, [data-bottom-bar], [data-sweep-target], [data-qq-warn]";
export const TOAST_HALF_WIDTH = 290;   // the toasts' band either side of the centre

/** The toasts' bottom offset in px, from the boxes ({ top, bottom, left, right, width }) of the TOAST_AVOID elements in a
 *  w × h window: above the highest one in the lower 60 % of the window that reaches into the toasts' band. */
export function toastBottom(rects, w, h) {
  const band = [w / 2 - TOAST_HALF_WIDTH, w / 2 + TOAST_HALF_WIDTH];
  let top = h;
  for (const r of rects || []) {
    if (!r || !r.width || r.bottom < h * 0.4 || r.right < band[0] || r.left > band[1]) continue;
    top = Math.min(top, r.top);
  }
  return Math.max(40, Math.round(h - top + 10));
}
