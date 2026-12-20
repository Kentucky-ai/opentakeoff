// The conditions' one numbering (tester W14): the pinned conditions first, in palette order, then every other condition in
// list order. The rail's number badges, the Takeoffs panel's badges and the 1–9 keys all read it, so no two rows show the
// same number and a key reaches an unpinned condition once some are pinned. Pure: no React.

/** Condition ids in numbering order. `palette`: the pinned ids (stale or repeated ones are skipped). */
export function hotkeyOrder(conditions = [], palette = []) {
  const ids = (conditions || []).map((c) => c?.id).filter(Boolean);
  const known = new Set(ids);
  const pinned = [...new Set((palette || []).filter((id) => known.has(id)))];
  const seen = new Set(pinned);
  return [...pinned, ...ids.filter((id) => !seen.has(id))];
}

/** A condition's number (1-based) in that order, or 0 when it is not in the list. */
export function hotkeyNumber(conditions, palette, id) {
  return hotkeyOrder(conditions, palette).indexOf(id) + 1;
}

/** The condition id key `n` (1–9) makes active, or null. */
export function hotkeyCondition(conditions, palette, n) {
  if (!Number.isInteger(n) || n < 1 || n > 9) return null;
  return hotkeyOrder(conditions, palette)[n - 1] || null;
}
