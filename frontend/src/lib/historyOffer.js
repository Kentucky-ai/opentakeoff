// The canvas's "Deleted CT. Undo" toast (a condition delete, a merge, a shape delete) offers to undo ONE step: the one
// it names. Its Undo used to run the canvas's plain undo, which takes back whatever is on top of the history, and the
// toast could go while the person reached for it: the delete's own send to the estimate starts by clearing the last
// canvas message (that toast), and the receipt that follows stacked below it and pushed it up. A press on Undo then
// landed on the plan, where the armed Count tool placed a count, and Undo took back that count: the condition stayed
// deleted, Redo lit up and the estimate kept the post-delete total (QA re-check 2026-12-15).
//
// So the offer is bound to its entry: it is live while that entry is the top of the undo stack, withdrawn as soon as
// anything else is, and a clear of the canvas message (an empty setCommitMsg) leaves it standing. Pure.

/** The toast keys that carry an undo offer for one history entry. */
export const UNDO_OFFER_KEYS = new Set(["canvas-delete", "canvas-merge"]);

/** True while `entry` is the step plain Undo would take back (the top of `undo`). */
export function offerLive(undo, entry) {
  return !!entry && Array.isArray(undo) && undo.length > 0 && undo[undo.length - 1] === entry;
}

/** True when clearing the canvas message must leave the toast under `key` alone (its life is the history's). */
export function keepOnClear(key) {
  return UNDO_OFFER_KEYS.has(key);
}

/** The offer to keep after the stacks changed: `offer` ({ key, entry }) while its entry is still on top, else null. */
export function offerAfter(offer, undo) {
  return offer && offerLive(undo, offer.entry) ? offer : null;
}
