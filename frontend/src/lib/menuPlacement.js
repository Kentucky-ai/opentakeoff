// Where a dropdown menu opens so all of it is on screen (live test 2026-12-14: at 1440 x 900 the Estimate's Export menu
// opened down past the fold and its left edge was cut by the Bid total card). Pure: the rectangles in, the placement out;
// pages/project/Workspace.jsx ProjectMenu measures them. Pinned by scripts/test_menu_placement.mjs.

/** The box a menu inside `el` can be seen in: the viewport, narrowed by every ancestor that clips its overflow. */
export function visibleBounds(el, win = typeof window !== "undefined" ? window : null) {
  let box = { top: 0, left: 0, right: win?.innerWidth ?? Infinity, bottom: win?.innerHeight ?? Infinity };
  for (let node = el?.parentElement; node && win; node = node.parentElement) {
    const s = win.getComputedStyle(node);
    if (!/(hidden|clip|auto|scroll)/.test(`${s.overflowX} ${s.overflowY}`)) continue;
    const r = node.getBoundingClientRect();
    box = { top: Math.max(box.top, r.top), left: Math.max(box.left, r.left), right: Math.min(box.right, r.right), bottom: Math.min(box.bottom, r.bottom) };
  }
  return box;
}

/**
 * `button`, `menu` ({ top, bottom, left, right, height, width }): the trigger and the menu as first drawn (below the
 * trigger, right edges together); `bounds`: visibleBounds. → { up, alignLeft, maxHeight }: open above the trigger when
 * it does not fit below and there is more room above; line up the left edges when the menu would be cut on the left;
 * a menu taller than the room it gets scrolls inside itself (maxHeight, px) instead of running off the page.
 */
export function menuPlacement({ button, menu, bounds, gap = 6, margin = 8 }) {
  const below = bounds.bottom - button.bottom - gap - margin, above = button.top - bounds.top - gap - margin;
  const up = menu.height > below && above > below;
  const room = Math.max(120, up ? above : below);
  const alignLeft = menu.left < bounds.left && button.left + menu.width <= bounds.right;
  return { up, alignLeft, maxHeight: menu.height > room ? Math.floor(room) : null };
}
