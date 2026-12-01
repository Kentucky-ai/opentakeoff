// Panels that open on their own only once per project (doors trade check 2026-11-21): on a doors project
// Door schedules opened over the canvas on every load and sheet switch (on a phone it covered the whole drawing), and
// the locked Plan Indexer card came back on every visit, over the double-count panel. `store` is localStorage (or a
// stand-in); a store that throws (private mode) means "not seen yet" and nothing is remembered.
const key = (what, projectId) => `otp:${what}-seen:${projectId}`;
const seen = (store, k) => { try { return !!store?.getItem(k); } catch { return false; } };
const mark = (store, k) => { try { store?.setItem(k, "1"); } catch { /* private mode: session only */ } };

/** Door schedules opens by itself the first time a doors project is opened on a screen wider than a phone. */
export function autoOpenDoorSchedules(projectId, { phone = false, store = globalThis.localStorage } = {}) {
  if (!projectId || phone) return false;
  const k = key("door-schedules", projectId);
  if (seen(store, k)) return false;
  mark(store, k);
  return true;
}

// The locked Plan Indexer card is not here: one store for it, lib/nextStepCard.js lockedCardClosed / closeLockedCard
// (flooring's), and the canvas closes it for the next visit once it has been shown (doors' rule).

export const PHONE_MAX = 760;
