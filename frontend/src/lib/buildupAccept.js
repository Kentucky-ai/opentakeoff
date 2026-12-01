// Accepting an agent's pencil on build-up rows (#91, propose_condition_edit's
// review half), one row or all of them.
//
// This is the per-row Accept moved out of TakeoffCanvas unchanged, so "Accept all"
// runs exactly the same code once per row instead of a second copy of the rules:
//   - the origin is KEPT and flipped to reviewed:true (never stripped: the live
//     poll and the 409 merge put a pencil back on a row with no "accepted here"
//     mark);
//   - a patch applies its fields, an add becomes ink, a remove drops the row and
//     TOMBSTONES it (annReconcile's removed_buildup contract) so a stale tab can't
//     bring it back;
//   - on a family PARENT the accepted edit reaches the twins through the same seam
//     a hand edit uses (propagateRowPatch / Add / Remove). Never rebaseChildren: a
//     re-base matched twin rows by origin_key alone and doubled every row that had
//     lost its link (2026-09-23);
//   - on a TWIN the row becomes that twin's own (markRowLocal).
//
// Accept-all goes PARENTS FIRST, then their twins, then theirs, so a twin's own
// pending patch lands after the parent's propagated one and wins. Pure: no React,
// no clock, no id generator of its own (mintKey/now are injected), so
// scripts/test_buildupaccept.mjs drives it deterministically.
import { propagateRowPatch, propagateRowAdd, propagateRowRemove, markRowLocal } from "./variants.js";
import { wasteEditPatch } from "./waste.js";
import { tombstonesForRemoval } from "./annReconcile.js";

// same test TakeoffCanvas uses: some condition follows this one
const isFamilyParent = (cs, id) => (cs || []).some((c) => c.variant_of === id);
const isPending = (r) => !!r && !!r.origin && r.origin.reviewed === false;

/** Keys of the rows on this condition that still carry an unreviewed proposal. */
export function pendingBuildupKeys(cond) {
  return ((cond && cond.buildup) || []).filter(isPending).map((r) => r.key);
}

/** How many build-up proposals are waiting, on one condition or across all of them. */
export function pendingBuildupCount(conds, condId = null) {
  let n = 0;
  for (const c of conds || []) if (c && (condId == null || c.id === condId)) n += pendingBuildupKeys(c).length;
  return n;
}

/**
 * Accept ONE pending row. Returns { conds, tombstones, accepted }. The input is
 * never mutated; a key that is not (or no longer) pending returns conds unchanged
 * with accepted:false, which is what makes accept-all safe to run twice.
 */
export function acceptBuildupRow(conds, condId, key, { mintKey, now = new Date().toISOString() } = {}) {
  const c = (conds || []).find((x) => x.id === condId);
  const before = ((c && c.buildup) || []).find((r) => r.key === key);
  if (!c || !isPending(before)) return { conds, tombstones: [], accepted: false };
  const op = before.origin.op;
  // Accepting a REMOVE proposal is a removal: tombstone the row and the twin rows that
  // follow it, read from the state BEFORE the edit (the followers are still there).
  const tombstones = op === "remove" ? tombstonesForRemoval(conds, condId, key, "human:accept") : [];
  let next = conds.map((x) => {
    if (x.id !== condId) return x;
    const bu = (x.buildup || []).flatMap((r) => {
      if (r.key !== key || !isPending(r)) return [r];
      if (r.origin.op === "remove") return [];
      const { patch, ...originRest } = r.origin;
      const origin = { ...originRest, reviewed: true, accepted_ts: now };
      const accepted = r.origin.op === "patch" ? { ...r, ...patch, origin } : { ...r, origin };
      const authored = r.origin.op === "patch" ? patch : r;
      // Human Keep makes explicit agent waste a condition override, just as
      // typing it does; the company default must not erase accepted waste.
      if (Object.hasOwn(authored || {}, "waste_pct")) Object.assign(accepted, wasteEditPatch(accepted.waste_pct));
      return [accepted];
    });
    return { ...x, buildup: bu };
  });
  if (c.variant_of) {
    next = next.map((x) => (x.id === condId ? markRowLocal(x, key) : x));
  } else if (isFamilyParent(conds, condId)) {
    if (op === "remove") next = propagateRowRemove(next, condId, key);
    else {
      const after = (next.find((x) => x.id === condId)?.buildup || []).find((r) => r.key === key);
      if (after && op === "add") next = propagateRowAdd(next, condId, after, mintKey);
      else if (after && op === "patch") next = propagateRowPatch(next, condId, key, { ...(before.origin.patch || {}), ...(Object.hasOwn(before.origin.patch || {}, "waste_pct") ? wasteEditPatch(after.waste_pct) : {}) });
    }
  }
  return { conds: next, tombstones, accepted: true };
}

// Depth in the family tree: 0 for a root, 1 for its twin, and so on. A broken or
// cyclic link stops counting rather than looping.
function depthOf(conds, cond) {
  const byId = new Map((conds || []).map((c) => [c.id, c]));
  let d = 0, cur = cond;
  const seen = new Set();
  while (cur && cur.variant_of && byId.has(cur.variant_of) && !seen.has(cur.id)) {
    seen.add(cur.id); cur = byId.get(cur.variant_of); d++;
  }
  return d;
}

/**
 * Accept every pending build-up row: on `condIds` (the active condition's Accept
 * all) or on every condition (the project-level one). Parents go before their
 * twins; within a condition, rows go in their listed order. Each row is re-read
 * from the CURRENT state, because accepting a parent's remove can take a twin's
 * pending copy with it. Returns { conds, tombstones, accepted }.
 */
export function acceptAllBuildup(conds, { condIds = null, mintKey, now = new Date().toISOString() } = {}) {
  const want = condIds ? new Set(condIds) : null;
  const order = (conds || [])
    .map((c, i) => ({ id: c.id, i, d: depthOf(conds, c) }))
    .filter((x) => !want || want.has(x.id))
    .sort((a, b) => a.d - b.d || a.i - b.i)
    .map((x) => x.id);
  let out = conds, tombstones = [], accepted = 0;
  for (const id of order) {
    const cur = out.find((c) => c.id === id);
    for (const key of pendingBuildupKeys(cur)) {
      const r = acceptBuildupRow(out, id, key, { mintKey, now });
      if (!r.accepted) continue;
      out = r.conds; tombstones = tombstones.concat(r.tombstones); accepted++;
    }
  }
  return { conds: out, tombstones, accepted };
}

/**
 * Dismiss ONE pending row (the canvas's "Dismiss" — Reject before 2026-09-27).
 * Returns { conds, tombstones, dismissed }. Nothing the agent proposed is applied:
 *   - add    → the row never happened: dropped, and its key TOMBSTONED so the
 *              live poll / a 409 merge cannot fold the server's pencil back in
 *              (the removed_buildup contract a Keep-of-remove already uses);
 *   - patch / remove → the row stays exactly as it was, and its origin is KEPT
 *              and flipped to reviewed:true with `dismissed_ts` (the proposed
 *              patch dropped). The old reject stripped the origin, which
 *              annReconcile reads as "not decided here" — the same trap that
 *              reverted 110 accepts on a large job — so a dismissed
 *              pencil could ride back in on the next poll tick.
 * The input is never mutated; a key that is not pending returns conds unchanged.
 */
export function dismissBuildupRow(conds, condId, key, { now = new Date().toISOString() } = {}) {
  const c = (conds || []).find((x) => x.id === condId);
  const before = ((c && c.buildup) || []).find((r) => r.key === key);
  if (!c || !isPending(before)) return { conds, tombstones: [], dismissed: false };
  const op = before.origin.op;
  const tombstones = op === "add" ? [{ cond_id: condId, key, removed_ts: now, actor: "human:dismiss" }] : [];
  const next = conds.map((x) => {
    if (x.id !== condId) return x;
    const bu = (x.buildup || []).flatMap((r) => {
      if (r.key !== key || !isPending(r)) return [r];
      if (r.origin.op === "add") return [];
      const { patch, ...originRest } = r.origin;
      return [{ ...r, origin: { ...originRest, reviewed: true, dismissed_ts: now } }];
    });
    return { ...x, buildup: bu };
  });
  return { conds: next, tombstones, dismissed: true };
}
