// Annotations reconciliation (#93) — deciding what a stale writer adopts.
//
// The whole-document PUT declares the rev it was built from; the server 409s
// when the document moved underneath. The client's answer must never be "PUT
// again harder" (that IS the clobber the 2026-07-21 incident was made of —
// a recovery import replaying a pre-proposal snapshot ate 8 of 14 pending
// agent pencils, 200 OK on both sides). It has to merge.
//
// The whole merge turns on one question, and it is not "what does the server
// have that I don't". It is "what does the server have that I have NEVER
// SEEN". A session that deleted a shape on purpose still doesn't have it — but
// it knows about it, and re-adding it would resurrect deleted work. So the
// session carries the set of every shape id it has ever observed, and adoption
// is exactly the ids outside that set: someone else's new work.
//
// Pure on purpose (no React, no fetch) so it can be tested directly.
import { SHAPE_GEOMETRY, SHAPE_QTY_INPUTS, SHAPE_FOLLOWS_GEOMETRY, applyCanvasOps } from "./canvasOps.js";

/** Shapes on the server this session has never seen — the ones to adopt. */
export function adoptedShapes(serverShapes, knownIds) {
  return (serverShapes || []).filter((s) => s && s.id && !knownIds.has(s.id));
}

/** Every id the session should now consider seen (its own + the server's). */
export function learnIds(knownIds, ...shapeLists) {
  for (const list of shapeLists) {
    for (const s of list || []) if (s && s.id) knownIds.add(s.id);
  }
  return knownIds;
}

// ── #201, the live poll ─────────────────────────────────────────────────────
//
// "Adopt what I have never seen" is correct for the 409 it was written for,
// where the only concurrent writer was propose_takeoff APPENDING brand-new
// shapes. It is not sufficient for a canvas that polls, because two agent verbs
// mutate records the session already knows about:
//
//   agent-shapes/revise      moves an existing pending proposal's geometry
//   propose-condition-edit   stamps origin on an EXISTING build-up row to mark
//                            it proposed-for-remove or proposed-patch
//
// Holding a stale copy of either and PUTting the whole document erases the
// agent's work and returns 200 — the 2026-07-21 incident again, through a
// different door. Polling makes that window frequent instead of rare, so the
// rule has to grow before the poll ships.
//
// The rule that closes it: AN UNREVIEWED AGENT RECORD IS SERVER-AUTHORITATIVE.
// The agent owns its pencil until a human accepts it, and the estimator's
// Accept is exactly what flips origin.reviewed — from that moment the session's
// copy wins again. Everything else stays session-authoritative, because the
// canvas is where the human's work lives and a background poll must never
// overwrite that.

/** The agent's pencil: proposed by a machine, not yet accepted by a human. */
export function isAgentPencil(rec) {
  const o = rec && rec.origin;
  return !!o && o.reviewed === false
    && typeof o.actor === "string" && o.actor.startsWith("agent");
}

/**
 * Accepted HERE. The exception that keeps the rule honest: the estimator's
 * Accept is the moment a pencil becomes ink, and it lands in this session
 * before it lands on the server. Between those two moments the server still
 * says "pencil" — and taking its word for it would un-accept work the human
 * just signed off, every two seconds, until the save caught up.
 */
export function isAcceptedHere(rec) {
  const o = rec && rec.origin;
  return !!o && o.reviewed === true;
}

// ── two HUMAN sessions (2026-09-21) ─────────────────────────────────────────
//
// Everything above assumes the only other writer is an agent. It is not: the
// same estimator with two tabs, or an estimator and an agent driving the canvas
// UI on the estimator's behalf, are two human sessions, and "known id → keep ours" makes
// each of them overwrite the other with records it never edited. On a large job
// that silently moved nine reassigned bathrooms back to the wrong finish,
// un-accepted a build-up edit, and threw away a Send-to-Scope link so the same
// question was asked twice.
//
// The rule that closes it needs one more piece of state: what the SERVER last
// told this session about each record (`base`). Then
//   ours == base, server != base  → we never touched it and someone else did:
//                                   take the server's
//   ours != base                  → we edited it: ours wins, as before
//   no base entry                 → we cannot tell, so ours wins, as before
// Deletions are deliberately NOT covered: a record missing from the server is
// still kept (see reconcileList). Dropping one on the word of another session's
// document is how a stale tab would spread a deletion instead of a revert.

/** Key-order-independent JSON, so a record that round-tripped through state compares equal. */
export function serializeRec(rec) {
  const walk = (v) => {
    if (Array.isArray(v)) return v.map(walk);
    if (v && typeof v === "object") {
      const o = {};
      for (const k of Object.keys(v).sort()) if (v[k] !== undefined) o[k] = walk(v[k]);
      return o;
    }
    return v;
  };
  return JSON.stringify(walk(rec));
}

// A shape is compared without what a canvas derives for itself (lib/canvasOps.js DERIVED_FIELDS + `computed`, which
// only ever travels with a real edit): a canvas that backfilled a legacy shape's gid, or re-figured its quantity
// without the sheet's page size, has not edited it — reading it as "ours" kept the stale outline over a teammate's
// move and the next save sent it back as an update.
const SHAPE_DERIVED = ["gid", "text_spans", "vector_segs_norm", "quantity_status", "computed"];
export const serializeShape = (s) => { const out = { ...(s || {}) }; for (const key of SHAPE_DERIVED) delete out[key]; return serializeRec(out); };

// A condition is compared WITHOUT its build-up: rows reconcile on their own,
// one by one, so an edit to one row must not pin the whole condition to "ours".
const condSansRows = (c) => { const { buildup, ...rest } = c || {}; return rest; };

const isPlain = (v) => !!v && typeof v === "object" && !Array.isArray(v);
const same = (a, b) => serializeRec(a ?? null) === serializeRec(b ?? null);

/**
 * Three-way merge of one record: `base` is what the server last showed this session, `ours` the local copy, `theirs`
 * the server's newer copy. Per field: unchanged here → theirs (absent there stays absent); changed here → ours.
 * Nested plain objects merge the same way; an append-only list both sides grew from the base (a decision trail)
 * keeps both sides' new entries.
 */
export function mergeFields(base, ours, theirs) {
  const out = {};
  for (const key of new Set([...Object.keys(base || {}), ...Object.keys(ours || {}), ...Object.keys(theirs || {})])) {
    const b = base?.[key], o = ours?.[key], t = theirs?.[key];
    let value;
    if (same(o, b)) value = t;
    else if (same(t, b)) value = o;
    else if (isPlain(b) && isPlain(o) && isPlain(t)) value = mergeFields(b, o, t);
    else if (Array.isArray(b) && Array.isArray(o) && Array.isArray(t) && o.length >= b.length && t.length >= b.length
      && same(o.slice(0, b.length), b) && same(t.slice(0, b.length), b)) value = [...t, ...o.slice(b.length)];
    else value = o;
    if (value !== undefined) out[key] = value;
  }
  return out;
}

// ── shapes, field by field (2026-11-01, FIX5) ───────────────────────────────
//
// A shape changed on both sides used to stay whole as ours: Sam dragged a room while Dana relabelled it, Dana's
// canvas kept the old outline, and her next save sent it back — Sam's move reverted in Dana's name. Shapes now merge
// like conditions, with one difference: the GEOMETRY is one unit (lib/canvasOps.js SHAPE_GEOMETRY), and what is
// figured from it (SHAPE_FOLLOWS_GEOMETRY: the numbers, the server's quantity status, the captured PDF context) goes
// with it. So a quantity never pairs one person's outline with another's numbers:
//   geometry      changed here → ours (this unsent edit lands after theirs: the later writer); else theirs
//   other fields  mergeFields: a field only one side changed is that side's; both → ours (the later writer)
//   derived       from the side whose quantity inputs (geometry + SHAPE_QTY_INPUTS) the merged record has; when the
//                 merged record mixes them (Sam's outline, Dana's condition or height) neither side's numbers are
//                 true: `refigure` (the canvas's ruler) figures them again and the id is reported, because this
//                 re-figure is the one that must be saved. Without a ruler (or when it cannot figure — no page size
//                 yet) the geometry's own numbers stand.
const pick = (rec, keys) => {
  const out = {};
  for (const key of keys) {
    const [head, child] = key.split(".");
    const value = child ? rec?.[head]?.[child] : rec?.[head];
    if (value !== undefined) out[key] = value;
  }
  return out;
};
const omit = (rec, keys) => { const out = { ...(rec || {}) }; for (const key of keys) delete out[key]; return out; };
const qtyInputs = (rec) => serializeRec({ ...pick(rec, SHAPE_GEOMETRY), ...pick(rec, SHAPE_QTY_INPUTS) });
const figured = (value) => !!value && typeof value === "object" && !Array.isArray(value) && Object.keys(value).length > 0;

/** Three-way merge of one shape (`base`: what the server last showed, without derived fields). `{ shape, refigured }`. */
export function mergeShape(base, ours, theirs, refigure = null) {
  const moved = !same(pick(ours, SHAPE_GEOMETRY), pick(base, SHAPE_GEOMETRY));
  const geometry = moved ? ours : theirs, other = moved ? theirs : ours;
  const apart = [...SHAPE_GEOMETRY, ...SHAPE_FOLLOWS_GEOMETRY, "gid"];
  const out = mergeFields(omit(base, apart), omit(ours, apart), omit(theirs, apart));
  for (const key of SHAPE_GEOMETRY) if (key in geometry) out[key] = geometry[key];
  const gid = theirs?.gid || ours?.gid;
  if (gid) out.gid = gid;
  const inputs = qtyInputs(out);
  const source = qtyInputs(geometry) === inputs ? geometry : qtyInputs(other) === inputs ? other : null;
  for (const key of SHAPE_FOLLOWS_GEOMETRY) if (key in (source || geometry)) out[key] = (source || geometry)[key];
  if (source || !refigure) return { shape: out, refigured: false };
  let numbers = null;
  try { numbers = refigure(out); } catch { numbers = null; }
  if (!figured(numbers)) return { shape: out, refigured: false };
  // reported even when the numbers come out the same: an edit still in the air may carry numbers figured from the
  // old outline, and the save diff sends this re-figure only where it differs from what the server will hold
  return { shape: { ...out, computed: numbers }, refigured: true };
}

/**
 * Record what the server (or a save we just landed, which makes it the server's
 * copy too) holds for every record in `doc`. Namespaced, because a build-up row
 * key and a shape id are different id spaces.
 */
export function snapshotDoc(base, doc) {
  if (!base || !doc) return base;
  for (const s of doc.shapes || []) if (s && s.id) base.set("s:" + s.id, serializeShape(s));
  for (const m of doc.markups || []) if (m && m.id) base.set("m:" + m.id, serializeRec(m));
  for (const a of doc.approvals || []) if (a && a.id) base.set("a:" + a.id, serializeRec(a));
  for (const c of doc.conditions || []) {
    if (!c || !c.id) continue;
    base.set("c:" + c.id, serializeRec(condSansRows(c)));
    for (const r of c.buildup || []) if (r && r.key) base.set("r:" + r.key, serializeRec(r));
  }
  return base;
}

/**
 * Reconcile one id-keyed list against the server's copy of it.
 *   unseen id                                  → adopt (someone else's new work)
 *   known id, server is a pencil, not accepted → take the server record
 *   known id, OUR copy is a pencil but the     → take the server record (the
 *     server's no longer is                      pencil's lifecycle moved on
 *                                                without us: accepted or edited
 *                                                elsewhere — holding the stale
 *                                                pencil and PUTting it back is
 *                                                the un-accept clobber of
 *                                                2026-08-17)
 *   known id, ours is a pencil, server DROPPED → drop ours, when the server's
 *     it with a withdrawn_by_agent tombstone     tombstones say the agent took
 *                                                it back (2026-08-17: the stale
 *                                                tab's PUT resurrected every
 *                                                withdrawn proposal, and the
 *                                                agent's re-proposals then read
 *                                                as duplicates)
 *   known id, anything else                    → keep ours
 * Returns the ORIGINAL array reference when nothing changed, so callers can
 * skip a render on identity alone. Local order is preserved; adoptions append.
 * `withdrawn` is the set of ids the server doc tombstoned as withdrawn_by_agent
 * (shapes only — build-up rows and markups have no tombstones).
 */
export function reconcileList(localList, serverList, knownIds, idKey = "id", withdrawn = null, sync = null, own = null, hints = null) {
  const local = localList || [];
  const server = serverList || [];
  const gone = hints?.gone, revived = hints?.revived;
  if (!server.length && !(withdrawn && withdrawn.size) && !gone?.size && !hints?.dropUnchangedGone) {
    return { list: localList, adopted: [], refreshed: 0, dropped: 0, changed: false };
  }
  const byId = new Map();
  for (const r of server) if (r && r[idKey]) byId.set(r[idKey], r);
  let refreshed = 0, dropped = 0;
  const seen = new Set();
  const kept = [];
  for (const r of local) {
    const rid = r && r[idKey];
    if (!rid) { kept.push(r); continue; }
    seen.add(rid);
    const s = byId.get(rid);
    if (!s) {
      // The server no longer has it. Ours stays — a session that deleted or is
      // still drafting keeps its own copy — UNLESS ours is an agent pencil the
      // server explicitly tombstoned: the agent owns its pencil until a human
      // accepts it, and the tombstone is the server saying it took it back.
      if (isAgentPencil(r) && withdrawn && withdrawn.has(rid)) { dropped++; continue; }
      // A teammate deleted it (the live op stream says so): the delete is the last word, even over an unsent local
      // edit — keeping it is how an open canvas re-created a deleted shape in its own person's name (FINAL2 run).
      if (gone && gone.has(rid)) { dropped++; continue; }
      // A canonical snapshot (collab resync) without it: a copy this session never changed since the server last
      // showed it was deleted elsewhere. One edited here, or never on the server (a new draft), stays.
      if (hints?.dropUnchangedGone && sync && sync.base) {
        const was = sync.base.get(sync.ns + rid);
        if (was !== undefined && (sync.ser || serializeRec)(r) === was) { dropped++; continue; }
      }
      kept.push(r);
      continue;
    }
    // This session's OWN write coming back (ownEchoIds below): the server's
    // copy is what we sent, and ours may already be newer (an undo, a second
    // erase). Nothing in it is anyone else's news, so ours stands.
    if (own && own.has(rid)) { kept.push(r); continue; }
    // A delegated correction is a new geometry version even on accepted ink.
    // Adopt it once, then preserve subsequent edits made after seeing it.
    const correction = s.origin?.agent_correction;
    if (correction?.id && correction.id !== r.origin?.agent_correction?.id) {
      refreshed++;
      kept.push({ ...r, verts_norm: s.verts_norm, computed: s.computed,
        origin: { ...r.origin, agent_correction: correction } });
      continue;
    }
    if (s !== r && !isAcceptedHere(r) && (isAgentPencil(s) || isAgentPencil(r))) {
      // server pencil → the agent revised it under us; ours pencil / server not →
      // it was accepted (origin stripped or reviewed:true) in another session.
      // Either way the pencil's truth lives server-side until it is ink HERE.
      refreshed++;
      kept.push(s);
      continue;
    }
    // Two human sessions: a record we have not touched since the server last
    // showed it to us, that the server now shows differently, is someone else's
    // edit — take it. `sync` = { base, ns, ser?, take? }; absent → the old rule.
    if (sync && sync.base && s !== r) {
      const ser = sync.ser || serializeRec;
      const was = sync.base.get(sync.ns + rid);
      if (was !== undefined && ser(r) === was && ser(s) !== was) {
        refreshed++;
        kept.push(sync.take ? sync.take(r, s) : s);
        continue;
      }
      // Both sides changed it since the base: field by field. What we changed stays ours; a field only the
      // teammate changed is theirs. Keeping our whole copy put our stale value of THEIR field back on the next save,
      // in our name (FINAL3 run: Dana set CNC-1's line colour, Sam its fill at the same moment, and Dana's canvas
      // reverted Sam's fill). The same field changed on both sides stays ours: the later writer wins that field.
      if (was !== undefined && sync.fieldMerge && ser(s) !== was && ser(r) !== was) {
        let prior = null;
        try { prior = JSON.parse(was); } catch { prior = null; }
        if (prior && typeof prior === "object") {
          const merged = sync.fieldMerge(r, s, prior);
          if (ser(merged) !== ser(r)) { refreshed++; kept.push(merged); continue; }
        }
      }
    }
    kept.push(r);
  }
  const adopted = [];
  for (const s of server) {
    const sid = s && s[idKey];
    // a known id is adopted again only when a teammate re-created it (a restore): this session has no copy of it
    if (!sid || seen.has(sid) || (knownIds.has(sid) && !revived?.has(sid))) continue;
    // This session's OWN write echoing back for a record it no longer has: it was deleted here after it was sent (draw,
    // ⌘Z before the echo). Adopting it as "someone's new work" brought the undone rect back, the next save re-created it
    // on a base older than this person's own delete, and the tab stopped syncing (FINAL3 run, N1).
    if (own && own.has(sid)) continue;
    adopted.push(s);
    seen.add(sid);
  }
  const changed = refreshed > 0 || adopted.length > 0 || dropped > 0;
  return { list: changed ? [...kept, ...adopted] : localList, adopted, refreshed, dropped, changed };
}

/**
 * Conditions reconcile twice: as records in their own right, and as the
 * build-up row lists hanging off them — propose_condition_edit writes rows,
 * not conditions, so a condition-level merge alone would drop every one.
 */
export function reconcileConditions(localConds, serverConds, knownIds, base = null, removedKeys = null, own = null, hints = null) {
  // condition fields come from the server when untouched here; its ROWS are left
  // as ours at this level and settled one by one just below
  const top = reconcileList(localConds, serverConds, knownIds, "id", null, base && {
    base, ns: "c:", ser: (c) => serializeRec(condSansRows(c)),
    take: (r, s) => ({ ...s, buildup: r.buildup }),
    fieldMerge: (r, s, b) => {
      const merged = mergeFields(b, condSansRows(r), condSansRows(s));
      return Object.prototype.hasOwnProperty.call(r, "buildup") ? { ...merged, buildup: r.buildup } : merged;
    },
  }, own, hints);
  const byId = new Map();
  for (const c of serverConds || []) if (c && c.id) byId.set(c.id, c);
  let rows = 0, changed = top.changed;
  const list = (top.list || []).map((c) => {
    const s = byId.get(c && c.id);
    if (!s || s === c || (own && own.has(c.id))) return c;
    let out = c;
    if (Array.isArray(s.buildup)) {
      const r = reconcileList(c.buildup, s.buildup, knownIds, "key", null, base && { base, ns: "r:" });
      if (r.changed) {
        // adopted rows AND refreshed ones both count: a row newly marked
        // proposed-for-remove is exactly as much news to the estimator as a new
        // row is, and it is the one an id-keyed count would miss
        rows += r.adopted.length + r.refreshed;
        changed = true;
        out = { ...out, buildup: r.list };
      }
    }
    // A REMOVED row stays removed. "Known id, server dropped it → keep ours" is
    // right for a shape this session deleted on purpose, and exactly wrong for a
    // build-up row ANOTHER session removed: the stale copy here re-PUT it, and
    // every accepted removal on a large job came back (41 rows,
    // original pencil timestamps intact). A removal now leaves a tombstone on
    // the document (removed_buildup), and a tombstoned key is dropped from any
    // copy — pencil, ink, edited here, it does not matter: the removal is the
    // last word, the way withdrawn_by_agent is for a shape.
    if (removedKeys && removedKeys.size && Array.isArray(out.buildup)) {
      const kept = out.buildup.filter((r) => !(r && r.key && removedKeys.has(r.key)));
      if (kept.length !== out.buildup.length) {
        changed = true;
        out = { ...out, buildup: kept };
      }
    }
    // roll_setup is written by its own endpoint (agent) and by the Roll panel
    // (session) — a session that never opened the panel holds a condition with
    // NO roll_setup, and PUTting that whole condition back is how a configured
    // roll spec got wiped to nothing on 2026-08-17. A copy that never had one
    // adopts the server's; a session that HAS one keeps its own edits.
    if (s.roll_setup_revision && s.roll_setup_revision !== out.roll_setup_revision) {
      changed = true;
      out = { ...out, roll_setup_revision: s.roll_setup_revision };
      if (s.roll_setup != null) out.roll_setup = s.roll_setup;
      else delete out.roll_setup;
      // the baseline the roll endpoint stamped travels with the spec (lib/dirty.js
      // rollSetupUnsent) — dropping it would hide the agent's change from the estimate
      if (Object.prototype.hasOwnProperty.call(s, "committed_roll_setup")) out.committed_roll_setup = s.committed_roll_setup;
    } else if (out.roll_setup == null && s.roll_setup != null) {
      changed = true;
      out = out === c ? { ...c, roll_setup: s.roll_setup } : { ...out, roll_setup: s.roll_setup };
    }
    // tile_setup (the tile layout opt-in) is never CLEARED by a client — off is `enabled: false` —
    // so a copy without one adopts the server's, the roll_setup rule above
    if (out.tile_setup == null && s.tile_setup != null) {
      changed = true;
      out = out === c ? { ...c, tile_setup: s.tile_setup } : { ...out, tile_setup: s.tile_setup };
    }
    return out;
  });
  return { list: changed ? list : localConds, adopted: top.adopted, rows, changed };
}

/**
 * Fold the server's document into this session's by the pencil rule above.
 * `arrived` counts what landed per kind, so the caller can tell the estimator
 * something showed up without diffing the document a second time.
 */
// `hints`: liveOpsHints(ops) for a live packet ({ gone, revived } per list), or { dropUnchangedGone: true } for a
// canonical collab snapshot (a resync), whose missing records were deleted elsewhere.
// `refigure` (optional): the canvas's ruler, shape → computed (see mergeShape). `refigured` in the result: the shape
// ids whose numbers were figured again here and must be saved (canvasOps.diffAnnotations `refigured`).
export function mergeServerDoc(local, server, knownIds, base = null, own = null, hints = null, { refigure = null } = {}) {
  const doc = server || {};
  const refigured = new Set();
  // Withdrawn-by-agent tombstones: the server's word that the agent took a
  // pending proposal back. A stale local copy of one must be dropped, not
  // kept-and-resaved — resurrection is how one withdrawn ring became two
  // "duplicate" proposals on 2026-08-17.
  const withdrawn = new Set();
  for (const t of doc.rejected_proposals || []) {
    if (t && t.reject_mode === "withdrawn_by_agent" && t.shape_id) withdrawn.add(t.shape_id);
  }
  // A shape the person removed through the assistant's card (backend shape_review.py) is gone for every tab: the
  // server's removed_shapes is the last word, the way a teammate's live delete is.
  const removed = new Set((doc.removed_shapes || []).map((t) => t && t.shape_id).filter(Boolean));
  for (const s of doc.shapes || []) if (s && s.id) removed.delete(s.id);
  const hint = (list) => {
    const gone = list === "shapes" && removed.size ? new Set([...(hints?.gone?.[list] || []), ...removed]) : hints?.gone?.[list];
    return hints || gone ? { gone, revived: hints?.revived?.[list], dropUnchangedGone: !!hints?.dropUnchangedGone } : null;
  };
  const conditions = reconcileConditions(local.conditions, doc.conditions, knownIds, base,
    rowTombstoneKeys(local.removed_buildup, doc.removed_buildup), own?.conditions, hint("conditions"));
  // a shape is compared on what a person edits: the fields a canvas derives for itself (a backfilled legacy gid, the
  // PDF context a commit captures, the server's quantity refresh, a re-figure) never make a teammate's move "ours"
  const shapes = reconcileList(local.shapes, doc.shapes, knownIds, "id", withdrawn, base && { base, ns: "s:", ser: serializeShape,
    take: (r, s) => (s.gid || !r.gid ? s : { ...s, gid: r.gid }),
    fieldMerge: (r, s, b) => { const m = mergeShape(b, r, s, refigure); if (m.refigured) refigured.add(r.id); return m.shape; } },
  own?.shapes, hint("shapes"));
  // A record this person and a teammate both wrote within one live packet (Dana's reassign and Sam's drag committed
  // back to back): the server's copy is assembled from both ops, so its numbers may belong to only one of them.
  if (refigure && hints?.mixed?.shapes?.size && shapes.list) {
    const list = shapes.list.map((s) => {
      if (!s || !hints.mixed.shapes.has(s.id) || refigured.has(s.id)) return s;
      let numbers = null;
      try { numbers = refigure(s); } catch { numbers = null; }
      if (!figured(numbers)) return s;
      refigured.add(s.id);
      return same(numbers, s.computed) ? s : { ...s, computed: numbers };
    });
    if (list.some((s, i) => s !== shapes.list[i])) { shapes.list = list; shapes.changed = true; }
  }
  const markups = reconcileList(local.markups, doc.markups, knownIds, "id", null, base && { base, ns: "m:", fieldMerge: (r, s, b) => mergeFields(b, r, s) }, own?.markups, hint("markups"));
  const approvals = reconcileList(local.approvals, doc.approvals, knownIds, "id", null, base && { base, ns: "a:", fieldMerge: (r, s, b) => mergeFields(b, r, s) }, own?.approvals, hint("approvals"));
  return {
    shapes: shapes.list, conditions: conditions.list,
    markups: markups.list, approvals: approvals.list,
    changed: shapes.changed || conditions.changed || markups.changed || approvals.changed,
    refigured,
    // What the estimator is told landed. A REFRESHED record counts alongside an
    // adopted one: an agent revising a proposal already on the sheet changes
    // what is in front of them just as much as a new one appearing, and a count
    // that only sees new ids would let the revision land in silence.
    arrived: {
      shapes: shapes.adopted.length + shapes.refreshed,
      conditions: conditions.adopted.length,
      buildup: conditions.rows,
      markups: markups.adopted.length + markups.refreshed,
      approvals: approvals.adopted.length + approvals.refreshed,
    },
  };
}

// ── #201 live ops: this session's own writes coming back (2026-10-30) ───────
//
// The live channel delivers EVERY committed op, this tab's own included, and the
// canvas folds each packet in through mergeServerDoc. An own op is old news by
// the time it echoes: the estimator may already have undone it or cut again.
// Folding it in as if someone else wrote it took the server's (older) copy by
// both rules above (an agent pencil is always server-authoritative; a record
// unchanged since base "was edited elsewhere"), so erase → ⌘Z → erase within a
// second or two brought the undone cut back and dropped the new one while the
// status bar still reported it (Set E A101, 2026-10-29).
//
// Records a packet touched ONLY through this session's ops are therefore kept
// as ours (the base still advances to the server's copy, so a later foreign
// edit is still detected). A record another writer touched in the same packet
// is folded in as before.
const OWN_KINDS = { shape: "shapes", condition: "conditions", markup: "markups", approval: "approvals" };

/** Per-list ids a batch of change-log ops touched only through ops `isOwn` recognises. */
export function ownEchoIds(ops, isOwn) {
  const own = {}, foreign = {};
  for (const list of Object.values(OWN_KINDS)) { own[list] = new Set(); foreign[list] = new Set(); }
  for (const op of ops || []) {
    const list = op && OWN_KINDS[op.kind];
    const id = op && (op.entity_id ?? op.id);
    if (!list || typeof id !== "string") continue;
    (op.client_op_id && isOwn(op.client_op_id) ? own : foreign)[list].add(id);
  }
  for (const list of Object.keys(own)) for (const id of foreign[list]) own[list].delete(id);
  return own;
}

/**
 * Who wrote each record LAST, as the live channel delivered it (true = this
 * session). The canvas feeds every packet through here and clears the map when
 * it adopts a snapshot instead (provenance unknown from then on).
 */
export function recordWriters(writers, ops, isOwn) {
  for (const op of ops || []) {
    const list = op && OWN_KINDS[op.kind];
    const id = op && (op.entity_id ?? op.id);
    if (list && typeof id === "string") writers.set(`${list}:${id}`, !!(op.client_op_id && isOwn(op.client_op_id)));
  }
  return writers;
}

/** The live ack path: of `own`, the records whose last delivered writer is still this session. */
export function stillOwn(own, writers) {
  const out = {};
  for (const list of Object.values(OWN_KINDS)) out[list] = new Set([...(own?.[list] || [])].filter((id) => writers.get(`${list}:${id}`) === true));
  return out;
}

/**
 * The poll-mode ack (no live channel, so no writer record): of the records our
 * receipt wrote, the ones the server still holds exactly as our write left them
 * (`confirmed`). One that differs is folded in as before.
 */
export function unsupersededIds(own, serverDoc, confirmed) {
  const out = {};
  for (const list of Object.values(OWN_KINDS)) {
    const now = new Map((serverDoc?.[list] || []).map((r) => [r?.id, r]));
    const ours = new Map((confirmed?.[list] || []).map((r) => [r?.id, r]));
    out[list] = new Set([...(own?.[list] || [])].filter((id) => now.has(id) && ours.has(id)
      && serializeRec(now.get(id)) === serializeRec(ours.get(id))));
  }
  return out;
}

/**
 * Every id in a document — shapes, conditions AND their build-up rows, markups,
 * approvals. The poll learns the whole document, not just its shapes: an id
 * that is never learned is an id that gets adopted again on the next tick, and
 * a deleted one that comes back from the dead.
 */
export function learnDocIds(knownIds, doc) {
  if (!doc) return knownIds;
  learnIds(knownIds, doc.shapes, doc.markups, doc.approvals, doc.conditions);
  for (const c of doc.conditions || []) {
    for (const r of (c && c.buildup) || []) if (r && r.key) knownIds.add(r.key);
  }
  return knownIds;
}

/**
 * Merge for a context that cannot touch React state (the unmount flush):
 * everything we were about to write, plus anything we've never seen. Goes
 * through the same document rule as the live poll — the tail-of-session save
 * is the LEAST supervised write the canvas makes, so it gets the strongest
 * merge, not the weakest.
 *
 * Omit-when-empty keys (approvals, and the rest of buildPayload's diff-only
 * set) stay omitted unless the merge actually produced rows: a project that has
 * never been sealed must still round-trip byte-identical.
 */
export function mergeForFlush(payload, serverDoc, knownIds, base = null) {
  const merged = mergeServerDoc(payload, serverDoc, knownIds, base);
  const out = {
    ...payload,
    shapes: merged.shapes || [],
    base_rev: Number.isInteger(serverDoc && serverDoc.rev) ? serverDoc.rev : 0,
  };
  if (merged.conditions) out.conditions = merged.conditions;
  if (merged.markups) out.markups = merged.markups;
  if (merged.approvals && merged.approvals.length) out.approvals = merged.approvals;
  const tombs = unionRowTombstones(payload.removed_buildup, serverDoc && serverDoc.removed_buildup);
  if (tombs.length) out.removed_buildup = tombs;
  return out;
}

// ── removed build-up rows: the tombstone contract ────────────────────────────
//
// Same shape as rejected_proposals for shapes: a list that rides the document,
// is unioned on every fold-in (a session that never learned a tombstone would
// otherwise erase it with its next whole-doc PUT), and is capped. Keyed by
// cond_id + row key. `actor` says who removed it: a human accepting an agent's
// remove proposal, or a human's own × on the row.

export const ROW_TOMBSTONE_MAX = 1000;

const rowTombId = (t) => `${t.cond_id || ""}|${t.key}`;

/** Union two tombstone lists, first-seen order, capped. */
export function unionRowTombstones(a, b) {
  const seen = new Set();
  const out = [];
  for (const list of [a, b]) {
    for (const t of list || []) {
      if (!t || !t.key) continue;
      const id = rowTombId(t);
      if (seen.has(id)) continue;
      seen.add(id);
      out.push(t);
    }
  }
  return out.slice(-ROW_TOMBSTONE_MAX);
}

/** The set of row keys any of the lists tombstones. */
export function rowTombstoneKeys(...lists) {
  const keys = new Set();
  for (const list of lists) for (const t of list || []) if (t && t.key) keys.add(t.key);
  return keys;
}

/**
 * The tombstones one removal produces: the row itself, plus every row in a
 * family twin that FOLLOWS it (origin_key), because the family seam drops those
 * copies in the same edit and a stale tab would resurrect them by their own keys.
 */
export function tombstonesForRemoval(conditions, condId, key, actor = "human") {
  const c = (conditions || []).find((x) => x && x.id === condId);
  const row = ((c && c.buildup) || []).find((r) => r && r.key === key);
  const ts = new Date().toISOString();
  const out = [{ cond_id: condId, key, removed_ts: ts, actor }];
  for (const x of conditions || []) {
    if (!x || x.id === condId || x.variant_of !== condId) continue;
    for (const r of x.buildup || []) {
      if (!r || !r.key) continue;
      if (r.origin_key === key || (row && row.origin_key && r.origin_key === row.origin_key)) {
        out.push({ cond_id: x.id, key: r.key, removed_ts: ts, actor });
      }
    }
  }
  return out;
}

// ── a teammate's create / delete, as the live channel delivered it (2026-11-01) ─
//
// A record missing from the server is normally kept (reconcileList: a session that is still drafting keeps its own
// copy). On the live channel that is wrong for a record a TEAMMATE deleted: the canvas's diff base (its server copy)
// drops it, the merge kept it, and the next autosave diffed a create — tester deleted Dana's rect and Sam's untouched
// canvas re-created it in Sam's name every few seconds (FINAL2 run). The mirror image: a teammate restoring a record
// (an undo re-creates the same id) was never adopted by a canvas that already "knew" the id, and its next save sent a
// delete. The live op stream says exactly which records a teammate created or deleted; the merge honours both.
/** Per list: the ids teammates (ops `isOwn` does not recognise) deleted (`gone`) or created (`revived`) in `ops`. */
// `mixed` (shapes): records whose quantity (geometry, a quantity input or the numbers) this person AND a teammate
// both updated in the packet — mergeServerDoc re-figures them (see mergeShape).
export function liveOpsHints(ops, isOwn) {
  const gone = {}, revived = {}, mixed = { shapes: new Set() };
  for (const list of Object.values(OWN_KINDS)) { gone[list] = new Set(); revived[list] = new Set(); }
  const qty = { true: new Set(), false: new Set() };
  for (const op of ops || []) {
    const list = op && OWN_KINDS[op.kind];
    const id = op && (op.entity_id ?? op.id);
    if (!list || typeof id !== "string") continue;
    const mine = !!(op.client_op_id && isOwn(op.client_op_id));
    if (op.kind === "shape" && op.op === "update" && touchesQuantity(op)) qty[mine].add(id);
    if (mine) continue;
    if (op.op === "delete") { gone[list].add(id); revived[list].delete(id); }
    else if (op.op === "create") { revived[list].add(id); gone[list].delete(id); }
  }
  for (const id of qty.true) if (qty.false.has(id)) mixed.shapes.add(id);
  return { gone, revived, mixed };
}

const QTY_KEYS = [...SHAPE_GEOMETRY, ...SHAPE_QTY_INPUTS, "computed"];
function touchesQuantity(op) {
  const paths = [...Object.keys(op.after || op.fields || {}).filter((key) => key !== "__unset_fields"), ...(op.after?.__unset_fields || op.unset || [])];
  return paths.some((path) => QTY_KEYS.some((key) => path === key || path.startsWith(key + ".") || key.startsWith(path + ".")));
}

// ── this person's own write inside a packet a teammate also wrote (2026-11-01, FIX5) ─────────────────────────────
//
// The merge base is what the server last showed this canvas. When one live packet carries this person's op AND a
// teammate's op on the same record, the record is not an "own echo" (a teammate touched it), and against the OLD base
// this person's sent value reads as an unsaved edit of their own: the field merge then kept it over the teammate's
// LATER write of the same field and re-sent it (Dana's drag, then Sam's, committed back to back: Sam's reverted).
// The base for those records advances through this person's own ops first — what the server held just after their
// write — so their sent value is base, and whatever the teammate wrote after it is the teammate's.
/** Advance `base` for records touched by both own and foreign ops in `ops`, applied to `priorDoc` (own ops only). */
export function ownWriteBase(base, priorDoc, ops, isOwn) {
  if (!base || !priorDoc) return base;
  const own = ownEchoIds(ops, isOwn), all = ownEchoIds(ops, () => true);
  const both = {};
  let any = false;
  for (const list of Object.values(OWN_KINDS)) {
    both[list] = new Set([...all[list]].filter((id) => !own[list].has(id)
      && (ops || []).some((op) => OWN_KINDS[op?.kind] === list && (op.entity_id ?? op.id) === id && op.client_op_id && isOwn(op.client_op_id))));
    any ||= both[list].size > 0;
  }
  if (!any) return base;
  const mine = (ops || []).filter((op) => op?.client_op_id && isOwn(op.client_op_id) && both[OWN_KINDS[op.kind]]?.has(op.entity_id ?? op.id))
    .map((op) => ({ ...op, id: op.entity_id ?? op.id }));
  const after = applyCanvasOps(priorDoc, mine.filter((op) => op.op !== "move"));
  const only = {};
  for (const list of Object.values(OWN_KINDS)) only[list] = (after[list] || []).filter((r) => r && both[list].has(r.id));
  return snapshotDoc(base, only);
}


/**
 * Sheet scales the server holds for sheets this canvas has NO scale on: a server-side write (the slip-sheet carrying a
 * scale onto a re-issued sheet, revision_api.py) lands in the doc, and the files-mode poll merge adopted only shapes,
 * conditions and markups — the canvas's next save then sent its scale-less record for that sheet and erased the scale.
 * Never overrides a scale the canvas has (the person's own). Returns {scales, origins} to fold in ({} when none).
 */
export function adoptServerScales(localScales, serverSheets) {
  const scales = {}, origins = {};
  for (const s of serverSheets || []) {
    if (!s || !s.sheet_id || s.units_per_px == null || !(Number(s.units_per_px) > 0)) continue;
    if (localScales && localScales[s.sheet_id] != null) continue;
    scales[s.sheet_id] = s.units_per_px;
    if (s.scale_origin) origins[s.sheet_id] = s.scale_origin;
  }
  return { scales, origins };
}
