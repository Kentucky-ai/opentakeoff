// Canvas auto-send — the canvas sends its own unsent work to scope once the
// edits settle, so nobody has to remember the button.
//
// Why: "making guys commit to estimate is difficult and they always forget to
// press the button or press it multiple times". #282 made
// the Estimate and Bid tabs send for the estimator on the way in. The canvas
// was left out on the argument that the work there is half-drawn — but a
// half-drawn polygon is not in `shapes` until finishShape mints it, and the
// unsent rule (lib/dirty.js) only ever counts minted shapes. What CAN be mid-
// flight is a drag, a marquee or a pan; those are the gestureLive() gates.
//
// The commit is an ASSIGNMENT (pinned by the backend idempotency test), so a
// send that lands on the same numbers changes nothing but an audit line. The
// only thing a send must not do on its own is answer the reconcile question
// ("is CPT7 the same finish as this existing scope item?") — a wrong link is a
// silently wrong bid. So an auto-send that would have to ask HOLDS, says so in
// the status bar, and leaves the amber button to carry it; pressing the button
// opens the question as it always did.
//
// Everything here is pure so scripts/test_autosend.mjs pins the rules. The
// canvas owns the timers and the refs.
import { sendFingerprint, conditionFingerprint, dirtyConditionIds } from "./dirty.js";
import { tx } from "../i18n/index.js";

// How long the canvas must sit still (no quantity-moving edit, autosave landed)
// before it sends. Long enough that a run of rooms traced one after another
// batches into one send; short enough that the estimate is current by the time
// anyone walks over to read it.
export const AUTO_SEND_SETTLE_MS = 8000;
// A gesture at fire time does not cancel the send, it defers it — a pan ends
// without a state change, so nothing else would re-arm the timer. A hidden tab
// is deliberately NOT a gate: the autosave already runs there, a send from a
// background tab hurts nothing, and macOS reports an occluded window as
// hidden — a canvas behind another window would never send.
export const AUTO_SEND_RETRY_MS = 1500;

/** One stable string for "this exact set of unsent work". The same key seen
 *  twice means the previous attempt already ran on these numbers (held on a
 *  reconcile question, or failed) — the canvas does not retry until an edit
 *  changes the key, or the button is pressed. Empty when nothing is unsent.
 *  `removed`: conditions already in the estimate that were deleted since the last send — their quantities leave
 *  the estimate only when the canvas sends (trade check 2026-10-30: a deleted condition kept its $1 placeholder
 *  lines in the bid, because a deletion left nothing "unsent").
 *  `restored`: conditions this person's undo brought back that had been in the estimate. Their record still carries
 *  the old send stamp, so they read clean — but the delete's removal may have reached the estimate meanwhile (their own
 *  auto-send, or a teammate's Send), leaving the canvas reading "in estimate" over an emptied line (FIX6 run: a tester's
 *  CNC-8 came back at 699 SF while its scope item read "no takeoff yet"). The undoer's canvas sends them once; the
 *  commit is an assignment, so when nothing had left it changes nothing but an audit line. */
export function autoSendKey(dirtyIds, conditions, shapes, removed = [], restored = []) {
  const byId = new Map((conditions || []).map((c) => [c.id, c]));
  const dirty = [...(dirtyIds || [])].filter((id) => byId.has(id));
  const owed = new Set(dirty);
  return [
    ...dirty.sort().map((id) => `${id}:${sendFingerprint(byId.get(id), shapes)}`),
    ...[...(removed || [])].filter((id) => !byId.has(id)).sort().map((id) => `${id}:removed`),
    ...[...(restored || [])].filter((id) => byId.has(id) && !owed.has(id)).sort().map((id) => `${id}:restored`),
  ].join("\n");
}

/** The unsent conditions this canvas may send on its own: only those this person changed. Any open canvas sees
 *  every teammate's unsent work, and a send writes the estimate in the sender's name — Sam's canvas sending Dana's
 *  receptacles read "19 → 21 · Sam Rivera" (three-person run, 2026-11-01). A teammate's work is theirs to send (their
 *  canvas does, after it settles); the button still sends everything, on purpose. */
export function ownedConditionIds(dirtyIds, ownIds) {
  return new Set([...(dirtyIds || [])].filter((id) => ownIds?.has(id)));
}

/** A claim ends when the condition leaves: a teammate's delete of a condition this person had unsent work on, or a
 *  teammate's (re)create of one (an undo of their delete brings back what it removed, this person's rects included),
 *  is the teammate's to send. Without this, Sam's canvas kept "CNC-1 is mine" through Dana's delete, and when Dana's undo
 *  restored it with Sam's earlier rects, Sam's idle canvas sent the estimate, stamped the condition and wrote audit
 *  rows in his name (three-person run N3b, 2026-11-01). `ops`: one live packet; `isOwn(client_op_id)`: this session's
 *  own ops (their echo never ends a claim). Returns `own` itself when nothing changes. */
export function releasedByTeammates(own, ops, isOwn) {
  if (!own?.size) return own;
  let out = own;
  for (const op of ops || []) {
    const id = op?.entity_id ?? op?.id;
    if (op?.kind !== "condition" || (op.op !== "delete" && op.op !== "create") || !out.has(id)) continue;
    if (op.client_op_id && isOwn?.(op.client_op_id)) continue;
    if (out === own) out = new Set(own);
    out.delete(id);
  }
  return out;
}

/** What is left of a claim once the canvas holds the whole project: a condition that is gone (deleted, while this tab
 *  was open or away), or whose work is all in the estimate (whoever sent it — a teammate's Send covers this person's
 *  rects too), is no longer this person's to send. Kept, the stale claim made this canvas send the NEXT change anyone
 *  made to it, in this person's name. A deletion this person made rides `removed` (autoSendKey), not this set.
 *  Returns `own` itself when nothing changes. */
export function pruneOwnConditions(own, conditions, dirtyIds) {
  if (!own?.size) return own;
  const live = new Set((conditions || []).map((c) => c?.id));
  const keep = [...own].filter((id) => live.has(id) && dirtyIds?.has(id));
  return keep.length === own.size ? own : new Set(keep);
}

/** This person's unsent conditions outlive a reload (a sheet switch that navigates, a closed tab): the canvas that
 *  next opens on this browser still sends them. Browser storage only; a failure just forgets (the button still sends). */
const ownKey = (projectId) => `otp-own-unsent:${projectId}`;
export function loadOwnConditions(storage, projectId) {
  try { const ids = JSON.parse(storage?.getItem(ownKey(projectId)) || "[]"); return new Set(Array.isArray(ids) ? ids.filter((x) => typeof x === "string") : []); }
  catch { return new Set(); }
}
export function saveOwnConditions(storage, projectId, ids) {
  try { if (ids?.size) storage?.setItem(ownKey(projectId), JSON.stringify([...ids])); else storage?.removeItem(ownKey(projectId)); }
  catch { /* this browser only */ }
}

/** Conditions an outgoing batch of this canvas's own operations touches: a condition edited, or a shape created,
 *  edited, moved between conditions or deleted (`before`: the shapes as they were, for a delete or a re-assign). */
export function touchedConditions(ops, shapesById, before = new Map()) {
  const out = new Set();
  for (const op of ops || []) {
    if (op.kind === "condition") out.add(op.id);
    if (op.kind !== "shape") continue;
    for (const cid of [op.fields?.condition_id, shapesById?.get(op.id)?.condition_id, before?.get(op.id)?.condition_id]) if (cid) out.add(cid);
  }
  return out;
}

/** Should the canvas arm a send right now? Pure — every input is a plain value
 *  the canvas reads off its refs/state. `why` names the first gate that held,
 *  for the test and for a future debug readout; never shown to the estimator. */
export function autoSendDecision({
  hydrated, key, lastKey, committing, reconcileOpen, gesture, saveState, locked = false,
}) {
  if (!hydrated) return { go: false, why: tx("not hydrated") };
  // Save safety (2026-09-27): a submitted / won / lost bid's estimate never moves on its own.
  // `locked` is true until the project record says otherwise (unknown = locked), so the
  // settle timer can never beat the record fetch. The edits still save to the takeoff; the
  // estimate waits for the confirmed ⋯ → Save to estimate… (lib/bidLock.js).
  if (locked) return { go: false, why: tx("submitted bid — estimate locked") };
  if (!key) return { go: false, why: tx("nothing unsent") };
  if (key === lastKey) return { go: false, why: tx("already attempted on these numbers") };
  if (committing) return { go: false, why: tx("a send is in flight") };
  if (reconcileOpen) return { go: false, why: tx("reconcile question open") };
  if (saveState === "saving") return { go: false, why: tx("autosave in flight") };
  if (gesture) return { go: false, why: tx("gesture live") };
  return { go: true, why: "" };
}

/** What a commit's landed scope adds up to, for the receipt: { sf, lf, ea, cy }. A volume item counts in CY and its
 *  footprint area is left out (it is not the quantity: a slab read "estimate now 100 SF" before). LF counts linear items
 *  only: an area item's perimeter is a by-product of its outline, not a quantity (B43: two rooms read "640 SF · 144 LF"). */
export function commitTotals(committed = []) {
  return (committed || []).reduce((a, c) => {
    const cy = Number(c?.volume_cy) || 0;
    const sf = cy ? 0 : Number(c?.area_sf) || 0;
    const lf = cy || sf ? 0 : Number(c?.perimeter_lf) || 0;
    return { sf: a.sf + sf, lf: a.lf + lf, ea: a.ea + (Number(c?.count) || 0), cy: a.cy + cy };
  }, { sf: 0, lf: 0, ea: 0, cy: 0 });
}

/** The status-bar receipt. Names what moved, so an estimate that changed under
 *  someone says what changed. `tags` are the conditions that were unsent before
 *  this send; `totalsText` is the WHOLE commit's landed total (the response
 *  sums every condition, not just the ones that moved), so it reads as where
 *  the estimate now stands rather than as the named conditions' quantity. */
export function autoSendReceipt(tags, totalsText) {
  const list = (tags || []).filter(Boolean);
  const named = list.length <= 4 ? list.join(", ") : `${list.slice(0, 3).join(", ")} +${list.length - 3} more`;
  return tx("Saved to estimate — {{v1}}{{v2}}", { v1: named || tx("no conditions"), v2: totalsText ? " " + tx("· estimate now {{totalsText}}", { totalsText }) : "" });
}

/** What a canvas left before its settle timer fired still owes the estimate: {condition id: fingerprint} of its unsent
 *  conditions, or null when nothing may be sent from here (not loaded yet, read-only, a submitted bid, a shared session
 *  where a teammate's work is theirs to send, a gesture still drawing). The server stamps these fingerprints on the
 *  commit (POST /canvas/commit), as the project page's "Bring in" does. Concrete trade check 2026-11-21: a bolt counted
 *  and the canvas left at once never reached the estimate. */
export function leaveSendFingerprints({ hydrated, readOnly, locked, collab, gesture, conditions, shapes }) {
  if (!hydrated || readOnly || locked !== false || collab || gesture) return null;
  const dirty = dirtyConditionIds(conditions || [], shapes || []);
  if (!dirty.size) return null;
  const fps = {};
  for (const c of conditions || []) if (dirty.has(c.id)) fps[c.id] = conditionFingerprint(c, shapes || []);
  return fps;
}
