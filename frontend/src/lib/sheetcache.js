// Which sheets' derived caches survive a sheet switch (pure; node-tested).
//
// The canvas derives expensive per-sheet state — operator-list vector
// extraction, snap grids, flood masks — and used to CLEAR all of it on every
// group change, so flipping back to the sheet you just left re-paid the whole
// extraction (seconds on a dense sheet). Retention is an LRU over sheet keys:
// the current group always survives, plus the most recently used others up to
// `cap`. Everything else is dropped, which is what bounds memory on a
// 100-page set browsed sheet by sheet.

export const RETAINED_SHEETS = 6;

/** One step of the LRU: fold the new group into the recency list and answer
 * which keys' caches to keep. `recent` is most-recent-LAST and never grows
 * past a small multiple of the cap (the list itself is bookkeeping, not the
 * caches). Returns { recent, keep:Set }. */
export function retainRecent(recent, groupKeys, cap = RETAINED_SHEETS) {
  const rest = recent.filter((k) => !groupKeys.includes(k));
  const next = [...rest, ...groupKeys].slice(-(cap * 4));
  const keep = new Set([...next.slice(-cap), ...groupKeys]);
  return { recent: next, keep };
}

/** Drop every entry of `map` whose sheet (per `keyOf`) is not kept. */
export function pruneMap(map, keep, keyOf = (k) => k) {
  for (const k of [...map.keys()]) if (!keep.has(keyOf(k))) map.delete(k);
}
