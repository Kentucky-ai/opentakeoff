// Estimate › Add line from the keyboard (drywall trade check 2026-11-21: 39 Tab stops from the page top to Add line).
// Alt+N opens the add-line row from anywhere on the estimate, except while typing in a field; the skip link at the top
// of the estimate says so. Pure; scripts/test_add_line_shortcut.mjs.
export const ADD_LINE_KEYS = "Alt+N";
const typing = (el) => !!el && (el.isContentEditable || ["INPUT", "TEXTAREA", "SELECT"].includes(el.tagName));
export function isAddLineKey(e) {
  return !!e && e.altKey && !e.ctrlKey && !e.metaKey && (e.code === "KeyN" || String(e.key).toLowerCase() === "n") && !typing(e.target);
}
