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
// A condition deleted, or its delete undone, is one deliberate act, not a run of drawing: nothing is left to batch, and
// the person is watching the top bar's total move (tester 2026-12-15: after an Undo the top bar and the Estimate kept the
// post-delete total for 20 s and more, the canvas holding the undo for the whole settle). It goes once the autosave lands.
export const AUTO_SEND_PROMPT_MS = 400;

const structural = (key) => String(key || "").split("\n").filter((row) => /:(removed|restored)$/.test(row)).sort().join("\n");

/** How long the canvas waits before it sends `key`: at once (AUTO_SEND_PROMPT_MS) with a page of the project up
 *  (nobody is drawing) or when what is owed newly holds a condition delete or the undo of one (`removed` / `restored`
 *  rows of autoSendKey that `lastKey`, the last key sent, did not have); otherwise the settle that batches a run of rooms. */
export function autoSendWait(key, lastKey, { panelStage = false } = {}) {
  if (panelStage) return AUTO_SEND_PROMPT_MS;
  const now = structural(key);
  if (now && now !== structural(lastKey)) return AUTO_SEND_PROMPT_MS;
  return AUTO_SEND_SETTLE_MS;
}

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
  // a restored condition carries its owed-again stamp in the document (owedAgain), so it is still a restore after a reload
  const back = new Set([...(restored || [])].filter((id) => byId.has(id) && !owed.has(id)));
  for (const id of dirty) if (isOwedAgain(byId.get(id))) back.add(id);
  return [
    ...dirty.sort().map((id) => `${id}:${sendFingerprint(byId.get(id), shapes)}`),
    ...[...(removed || [])].filter((id) => !byId.has(id)).sort().map((id) => `${id}:removed`),
    ...[...back].sort().map((id) => `${id}:restored`),
  ].join("\n");
}

// An undone delete of a condition that had been in the estimate: its send stamp is kept, marked owed again. The delete's
// removal may have reached the estimate, so the condition reads unsent in the document itself, not only in this canvas's
// memory: an Undo and then a reload left the condition back on the canvas, out of the estimate, and nothing ever sent it
// (tester 2026-12-15: the top bar and the Estimate kept the post-delete total after a reload). Still truthy, so it still
// counts as sent once (a second delete is a removal to send); the next send stamps the real fingerprint over it.
const OWED_AGAIN = "owed-again:";
export function owedAgain(c) {
  return c?.committed_fp && !isOwedAgain(c) ? { ...c, committed_fp: OWED_AGAIN + c.committed_fp } : c;
}
export function isOwedAgain(c) {
  return typeof c?.committed_fp === "string" && c.committed_fp.startsWith(OWED_AGAIN);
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

/** What kind of opening a committed scope item is: "door", "window" or "" (anything else), by its conditions' trade, else
 *  its tag ("DR-A 3-0x6-8", "WN-SLIDER 4-0x3-0"). `conditions`: the canvas's conditions (each entry's cond_ids name them). */
export function committedKind(entry, conditions = []) {
  const ids = new Set(entry?.cond_ids || []);
  const trades = (conditions || []).filter((c) => ids.has(c?.id)).map((c) => String(c.trade || ""));
  const tag = String(entry?.finish_tag || "").trim().toUpperCase();
  if (trades.includes("windows") || (!trades.includes("doors") && /^WN\b|^WN-/.test(tag))) return "window";
  if (trades.includes("doors") || /^DR\b|^DR-/.test(tag)) return "door";
  return "";
}

/** The receipt's counts, per kind, so doors and windows are not one "16 EA" (retest 2026-12-16): ["8 doors", "8
 *  windows", "3 EA"]. `fmt` formats a number. */
export function countParts(committed = [], conditions = [], fmt = (n) => String(n)) {
  const by = { door: 0, window: 0, "": 0 };
  for (const c of committed || []) by[committedKind(c, conditions)] += Number(c?.count) || 0;
  return [
    by.door ? (by.door === 1 ? tx("1 door") : tx("{{n}} doors", { n: fmt(by.door) })) : "",
    by.window ? (by.window === 1 ? tx("1 window") : tx("{{n}} windows", { n: fmt(by.window) })) : "",
    by[""] ? `${fmt(by[""])} EA` : "",
  ].filter(Boolean);
}

/** The receipt's note on scope items this save updated rather than added (a condition already in the estimate: the
 *  commit's `reconciled`), per kind and in plain words: "4 door and 2 window conditions were already in the estimate:
 *  updated". It replaced "8 merged into existing scope items" (retest 2026-12-16: unclear, and doors and windows as one).
 *  "" when the save updated none. */
export function updatedNote(committed = [], conditions = []) {
  const by = { door: 0, window: 0, "": 0 };
  for (const c of committed || []) if (c?.reconciled) by[committedKind(c, conditions)] += 1;
  const n = by.door + by.window + by[""];
  if (!n) return "";
  const parts = [
    by.door ? tx("{{n}} for doors", { n: by.door }) : "",
    by.window ? tx("{{n}} for windows", { n: by.window }) : "",
    by[""] && (by.door || by.window) ? tx("{{n}} other", { n: by[""] }) : "",
  ].filter(Boolean);
  const head = n === 1 ? tx("1 condition was already in the estimate and was updated") : tx("{{n}} conditions were already in the estimate and were updated", { n });
  return parts.length ? `${head} (${parts.join(", ")})` : head;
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

/** The receipt of a send that only took deleted conditions out of the estimate, in plain words: "Deleted CT. Its 3
 *  estimate lines were removed." `tags` are the deleted conditions' names, `removed` the server's count of the estimate
 *  lines this send took out (commit answer `removed_lines`, [{ finish_tag, lines }]). It replaced "Saved to estimate —
 *  no conditions · estimate now 646 SF · 8 EA · 7 merged into existing scope items", which said nothing of the delete
 *  (tester 2026-12-15). */
export function deleteReceipt(tags, removed = []) {
  const names = [...new Set((tags || []).filter(Boolean))];
  const n = (removed || []).reduce((a, r) => a + (Number(r?.lines) || 0), 0);
  const who = names.length <= 4 ? names.join(", ") : `${names.slice(0, 3).join(", ")} +${names.length - 3} more`;
  const head = tx("Deleted {{who}}.", { who: who || tx("the condition") });
  const one = names.length <= 1;
  if (!n) return `${head} ${one ? tx("It had no lines in the estimate.") : tx("They had no lines in the estimate.")}`;
  if (n === 1) return `${head} ${one ? tx("Its estimate line was removed.") : tx("Their estimate line was removed.")}`;
  return `${head} ${one ? tx("Its {{n}} estimate lines were removed.", { n }) : tx("Their {{n}} estimate lines were removed.", { n })}`;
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
