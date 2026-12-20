// A sheet's scale change as a step of the canvas history (tester W16: Ctrl+Z did not undo a scale change). The step holds
// the sheet's scale and how it was set, before and after; undo puts the earlier one back (or none), redo sets it again.
// The takeoffs re-measure on their own when the scale changes (TakeoffCanvas's re-flow). Pure: no React.

/** The history entry for `key` changing from `before` to `after` ({ upp, origin }), or null when nothing changed. */
export function scaleEntry(key, before = {}, after = {}) {
  if (!key || (before.upp === after.upp && before.origin === after.origin)) return null;
  return { family: "scale", kind: "scale", key, before: { upp: before.upp, origin: before.origin }, after: { upp: after.upp, origin: after.origin } };
}

/** { scales, origins } with the entry's sheet set to its "before" (undo) or "after" (redo) side. */
export function applyScaleEntry(scales = {}, origins = {}, e, dir = "undo") {
  const side = dir === "undo" ? e.before : e.after;
  const put = (map, v) => {
    const next = { ...map };
    if (v === undefined || v === null) delete next[e.key];
    else next[e.key] = v;
    return next;
  };
  return { scales: put(scales, side.upp), origins: put(origins, side.origin) };
}
