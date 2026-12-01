// Round-3 three-person release-gate fixes (FIX4): redo is a new op and never wedges sync (N1); a teammate's condition
// setting survives a concurrent edit of another field (N2); a condition deleted under a teammate is dropped from their
// hand, and undo of a confirmed delete restores exactly what it removed (N3).
import assert from "node:assert/strict";
import { createLiveSync, refusedRecordOps } from "../frontend/src/lib/liveSync.js";
import { diffAnnotations, applyCanvasOps } from "../frontend/src/lib/canvasOps.js";
import { mergeServerDoc, mergeFields, snapshotDoc, learnDocIds } from "../frontend/src/lib/annReconcile.js";
import { planConditionDelete, deleteAfterConfirm, activeConditionLost } from "../frontend/src/lib/conditionDelete.js";
import { refusalNotice } from "../frontend/src/lib/syncNotices.js";

const tick = () => new Promise((resolve) => setImmediate(resolve));
function harness(send) {
  const sockets = [], data = new Map(), errors = [];
  let n = 0;
  const sync = createLiveSync({ projectId: "p1", userId: "dana@example.invalid", origin: "https://example.invalid",
    storage: { getItem: (key) => data.get(key) ?? null, setItem: (key, value) => data.set(key, value) }, uuid: () => `id-${++n}`,
    websocket: (url) => { const socket = { url, close() { this.closed = true; }, open() { this.onopen(); } }; sockets.push(socket); return socket; },
    sse: () => ({ close() {} }), send, onError: (error) => errors.push(error),
    timer: (fn, delay) => ({ fn, delay }), cancelTimer: () => {}, random: () => 0.5, wake: () => () => {} });
  return { sync, sockets, errors, data };
}

// ── N1: draw → undo → redo are three operations with three ids ──────────────────────────────────────────────────
{
  const rect = { id: "shp-3", sheet_id: "A101", condition_id: "c1", measure_role: "area", verts_norm: [[0, 0], [1, 0], [1, 1]] };
  const empty = { shapes: [], conditions: [{ id: "c1", finish_tag: "CNC-1" }] }, drawn = { ...empty, shapes: [rect] };
  const draw = diffAnnotations(empty, drawn), undo = diffAnnotations(drawn, empty), redo = diffAnnotations(empty, drawn);
  assert.deepEqual([draw, undo, redo].map((ops) => ops.map((op) => [op.id, op.op])), [[["shp-3", "create"]], [["shp-3", "delete"]], [["shp-3", "create"]]]);
  assert.ok([...draw, ...redo].every((op) => !("client_op_id" in op)), "a diff never carries an earlier op id");
  const sent = [];
  const h = harness(async (projectId, ops) => { sent.push(...ops); return { seq: sent.length, ops }; });
  h.sync.start(); h.sockets[0].open();
  for (const ops of [draw, undo, redo]) { h.sync.enqueue(ops); await tick(); await tick(); }
  const ids = sent.map((op) => op.client_op_id);
  assert.equal(new Set(ids).size, 3, `redo is a fresh operation: ${ids}`);
  h.sync.stop();
}
console.log("Collab round 3: draw, undo and redo of one rect are three operations with three ids (redo never replays the draw's id)");

// ── N1 root cause (client): this person's own create echoing back AFTER they undid it never brings it back ───────────
{
  const { ownEchoIds } = await import("../frontend/src/lib/annReconcile.js");
  const s1 = { id: "s1", condition_id: "c1", sheet_id: "A101", measure_role: "area" }, s3 = { ...s1, id: "shp-3" };
  const server0 = { shapes: [s1], conditions: [{ id: "c1", finish_tag: "CNC-1" }] };
  const base = snapshotDoc(new Map(), server0), known = learnDocIds(new Set(), server0);
  // Dana drew shp-3 (its create is in the air), pressed ⌘Z before the live channel echoed it back
  const local = { shapes: [s1], conditions: server0.conditions };
  const echo = { shapes: [s1, s3], conditions: server0.conditions };
  const own = ownEchoIds([{ kind: "shape", entity_id: "shp-3", op: "create", client_op_id: "dana-op" }], (id) => id === "dana-op");
  const merged = mergeServerDoc(local, echo, known, base, own, { gone: {}, revived: {} });
  assert.deepEqual(merged.shapes.map((s) => s.id), ["s1"], "the undone rect stays undone (it used to be adopted as someone's new work)");
  assert.equal(merged.changed, false);
  // so the next save sends nothing for it — not a create on a base older than her own delete (the 409 that wedged the tab)
  assert.deepEqual(diffAnnotations(applyCanvasOps(echo, [{ kind: "shape", id: "shp-3", op: "delete" }]), { ...local, shapes: merged.shapes }), []);
  // a teammate's create of a record this canvas never saw is still adopted
  const foreign = ownEchoIds([{ kind: "shape", entity_id: "shp-3", op: "create", client_op_id: "sam-op" }], (id) => id === "dana-op");
  assert.deepEqual(mergeServerDoc(local, echo, known, base, foreign, { gone: {}, revived: {} }).shapes.map((s) => s.id), ["s1", "shp-3"]);
  // and once this canvas has sent a record it is known: a later snapshot without an echo record does not adopt it back
  const sent = learnDocIds(new Set(known), { shapes: [s1, s3] });
  assert.deepEqual(mergeServerDoc(local, echo, sent, base, null, { dropUnchangedGone: true }).shapes.map((s) => s.id), ["s1"]);
}
console.log("Collab round 3: an own rect undone before its echo arrives stays undone; nothing is re-created in a stale base");

// ── N1: a refused op is dropped and reported; the session stays live and later edits still go out ─────────────────
{
  const sent = [], rejected = [], conflicts = [];
  const gone = Object.assign(new Error("The condition this takeoff was drawn on was deleted"), { status: 409,
    detail: { error: "condition_gone", kind: "shape", id: "s-orphan", condition_id: "c1", current_seq: 40 } });
  const h = harness(async (projectId, ops) => {
    sent.push(ops.map((op) => op.id));
    if (ops.some((op) => op.id === "s-orphan")) throw gone;
    return { seq: 40 + sent.length, ops };
  });
  h.sync.subscribe("rejected", (value) => rejected.push(value)); h.sync.subscribe("conflict", (value) => conflicts.push(value));
  h.sync.enqueue([{ kind: "shape", id: "s-orphan", op: "create", fields: { id: "s-orphan", condition_id: "c1" } },
    { kind: "shape", id: "s-ok", op: "update", fields: { label: "Hall" } }]);
  h.sync.enqueue([{ kind: "shape", id: "s-later", op: "create", fields: { id: "s-later", condition_id: "c2" } }]);
  h.sync.start(); h.sockets[0].open(); await tick(); await tick(); await tick();
  assert.deepEqual(sent, [["s-orphan", "s-ok"], ["s-ok"], ["s-later"]], "the refused op is dropped; the rest of its batch and the next batch go out");
  assert.equal(h.sync.paused, false); assert.equal(conflicts.length, 0); assert.equal(h.sync.pending.length, 0);
  assert.equal(rejected.length, 1); assert.deepEqual(rejected[0].item.ops.map((op) => op.id), ["s-orphan"]);
  assert.equal(JSON.parse(h.data.values().next().value).length, 0, "the durable outbox no longer holds it: a reload cannot replay it");
  // a later edit after the refusal still goes out at once
  h.sync.enqueue([{ kind: "shape", id: "s-next", op: "create", fields: { id: "s-next", condition_id: "c2" } }]); await tick(); await tick();
  assert.deepEqual(sent.at(-1), ["s-next"]); h.sync.stop();

  // which ops a refusal names
  const ops = [{ kind: "shape", id: "a", op: "create", client_op_id: "1" }, { kind: "shape", id: "b", op: "update", client_op_id: "2" }];
  assert.deepEqual(refusedRecordOps(ops, 409, { error: "entity_gone", kind: "shape", id: "a" }).map((op) => op.id), ["a"]);
  assert.equal(refusedRecordOps(ops, 409, { error: "entity_gone", kind: "shape", id: "b" }), null, "an edit of a gone record is the quiet drop, not a refusal");
  assert.deepEqual(refusedRecordOps(ops, 409, { error: "idempotency_key_reused", client_op_id: "2" }).map((op) => op.id), ["b"]);
  assert.equal(refusedRecordOps(ops, 409, { error: "field_conflict", conflicts: [] }), null, "a field conflict is still the person's choice");
  assert.equal(refusedRecordOps(ops, 500, { error: "condition_gone", kind: "shape", id: "a" }), null);
  // the person is told plainly, with the teammate's name when known
  assert.equal(refusalNotice({ error: "condition_gone", kind: "shape", id: "s9", condition_id: "c1" }, [], (key) => (key === "condition:c1" ? "Dana Estimator" : null)),
    "Dana Estimator deleted the condition you were drawing with, so that takeoff was not saved. Pick another condition and draw it again.");
  assert.match(refusalNotice({ error: "entity_gone", kind: "shape", id: "s3" }, []), /^A teammate deleted this takeoff while you were bringing it back/);
  assert.equal(refusalNotice({ error: "sheet_locked" }, []), null, "a lock says its own words");
}
console.log("Collab round 3: a refused op is dropped and named; the rest of its batch, later batches and later edits still save; no pause");

// ── N2: a teammate's condition field survives a concurrent edit of another field ──────────────────────────────────
{
  const cond = { id: "cnc-1", finish_tag: "CNC-1", color: "#c96442", fill_color: "#c96442", multiplier: 1, edits: [{ field: "x", ts: 1 }], buildup: [{ key: "r1", item: "Slab" }] };
  const shapes = [{ id: "s1", condition_id: "cnc-1", sheet_id: "A101", measure_role: "area" }];
  const server0 = { shapes, conditions: [cond] };
  const base = snapshotDoc(new Map(), server0), known = learnDocIds(new Set(), server0);
  // Dana (this canvas) sets line colour + multiplier; not saved yet
  const dana = { shapes, conditions: [{ ...cond, color: "#2563eb", multiplier: 2, edits: [...cond.edits, { field: "multiplier", ts: 3 }] }] };
  // Sam's save arrives first: line colour + fill colour
  const sam = { shapes, conditions: [{ ...cond, color: "#0d9488", fill_color: "#9333ea", edits: [...cond.edits, { field: "color", ts: 2 }] }] };
  const merged = mergeServerDoc(dana, sam, known, base);
  const mine = merged.conditions[0];
  assert.equal(mine.fill_color, "#9333ea", "Sam's fill (a field Dana never touched) is kept");
  assert.equal(mine.color, "#2563eb", "the same field on both sides: this person's later edit stands");
  assert.equal(mine.multiplier, 2);
  assert.deepEqual(mine.buildup, cond.buildup);
  assert.deepEqual(mine.edits.map((e) => e.field), ["x", "color", "multiplier"], "both decision-trail entries are kept");
  // what Dana's canvas now sends: only the fields Dana changed, never Sam's fill back
  const ops = diffAnnotations(sam, { ...dana, conditions: merged.conditions });
  assert.deepEqual(ops.map((op) => [op.kind, op.op]), [["condition", "update"]]);
  assert.deepEqual(Object.keys(ops[0].fields).sort(), ["color", "edits", "multiplier"]);
  assert.ok(!("fill_color" in ops[0].fields));
  // applied on the server's copy, both people's fields survive
  const after = applyCanvasOps(sam, ops.map((op) => ({ ...op, after: op.fields })));
  assert.deepEqual([after.conditions[0].color, after.conditions[0].fill_color, after.conditions[0].multiplier], ["#2563eb", "#9333ea", 2]);
  // a record changed only by the teammate is still taken whole, and one changed only here stays ours
  assert.equal(mergeServerDoc({ shapes, conditions: [cond] }, sam, known, base).conditions[0].fill_color, "#9333ea");
  assert.equal(mergeServerDoc(dana, server0, known, base).conditions[0].color, "#2563eb");
  // the field rule itself: nested objects merge, a removed field stays removed, absent stays absent
  assert.deepEqual(mergeFields({ a: 1, n: { x: 1, y: 1 }, gone: 1 }, { a: 2, n: { x: 2, y: 1 }, gone: 1 }, { a: 1, n: { x: 1, y: 3 } }),
    { a: 2, n: { x: 2, y: 3 } });
  // markups merge by field the same way
  const mk = { id: "mk-1", sheet_id: "A101", text: "Verify", color: "#111" };
  const mkBase = snapshotDoc(new Map(), { markups: [mk] });
  const m = mergeServerDoc({ markups: [{ ...mk, text: "Verify slab" }] }, { markups: [{ ...mk, color: "#e11" }] }, learnDocIds(new Set(), { markups: [mk] }), mkBase);
  assert.deepEqual([m.markups[0].text, m.markups[0].color], ["Verify slab", "#e11"]);
}
console.log("Collab round 3: concurrent edits to different condition fields both survive; the same field goes to the later writer; only changed fields are sent");

// ── N3b: the undo record of a confirmed condition delete is taken after the confirm ───────────────────────────────
{
  let state = { conditions: [{ id: "c1", finish_tag: "CNC-1" }, { id: "c2", finish_tag: "CNC-2" }],
    shapes: [{ id: "sam-1", condition_id: "c1" }, { id: "dana-9", condition_id: "c2" }], markups: [{ id: "m1", condition_id: "c1" }], palette: ["c1"], activeCond: "c1" };
  let removed = null;
  const ran = await deleteAfterConfirm({
    ask: async (seen) => {
      assert.deepEqual(seen.shapes.map((s) => s.id), ["sam-1", "dana-9"]);
      // while the dialog is open, Sam draws a second box on CNC-1 (it arrives on this canvas)
      state = { ...state, shapes: [...state.shapes, { id: "sam-2", condition_id: "c1" }] };
      return true;
    },
    current: () => state,
    remove: (now) => { removed = planConditionDelete(now, new Set(["c1"])); },
  });
  assert.equal(ran, true);
  assert.deepEqual([...removed.doomed].sort(), ["sam-1", "sam-2"], "the box drawn while the dialog was open is part of the delete (and so of its undo)");
  assert.deepEqual(removed.survivors.map((c) => c.id), ["c2"]); assert.deepEqual(removed.tags, ["CNC-1"]);
  assert.deepEqual(removed.before.links, [["m1", "c1"]]); assert.equal(removed.before.active, "c1");
  // cancelled: nothing is planned or removed
  let touched = false;
  assert.equal(await deleteAfterConfirm({ ask: async () => false, current: () => state, remove: () => { touched = true; } }), false);
  assert.equal(touched, false);
}
console.log("Collab round 3: a condition delete confirmed in a dialog removes (and undo restores) what is there after the confirm");

// ── N3a: the condition in hand deleted elsewhere leaves the person's hand ────────────────────────────────────────
{
  const before = [{ id: "c1", finish_tag: "CNC-1" }, { id: "c2", finish_tag: "CNC-2" }];
  assert.deepEqual(activeConditionLost(before, [before[1]], "c1"), before[0]);
  assert.equal(activeConditionLost(before, before, "c1"), null);
  assert.equal(activeConditionLost(null, [before[1]], "c1"), null, "a load never reads as a delete");
  assert.equal(activeConditionLost(before, [before[1]], "c2"), null);
  assert.equal(activeConditionLost(before, [], ""), null);
}
console.log("Collab round 3: a condition deleted by a teammate is dropped as the active condition");

// ── observations: the per-sheet strip follows the catch-up's away rule; a roof plan follows Roofing ─────────────────
{
  const { sheetRegionsShown, stripText } = await import("../frontend/src/lib/catchup.js");
  const { sheetFollowDiscipline, sheetTradePackage } = await import("../frontend/src/lib/projectPackages.js");
  const regions = [{ id: "s1", change: "added" }, { id: "s2", change: "changed" }];
  assert.deepEqual(sheetRegionsShown(null, regions), [], "a teammate who never left (no catch-up) is shown no changed areas");
  assert.deepEqual(sheetRegionsShown({ empty: true, seq: 9 }, regions), []);
  assert.equal(stripText(null, sheetRegionsShown(null, regions).length), "", "so no 'Since you left' strip at all");
  assert.deepEqual(sheetRegionsShown({ empty: false, seq: 9, headline: "Dana: 2 takeoff changes." }, regions), regions);
  assert.equal(sheetFollowDiscipline("electrical", "EP1.21 Electrical - roof plan"), "electrical", "the number's letters win");
  assert.equal(sheetFollowDiscipline("", "Level 1 · A121 Roof plan"), "roofing");
  assert.equal(sheetFollowDiscipline("", "A101 Floor plan"), "");
  const packages = [{ id: "pkg-floor", label: "Flooring", trade: "flooring" }, { id: "pkg-roof", label: "Roofing", trade: "roofing" }];
  assert.equal(sheetTradePackage(packages, sheetFollowDiscipline("", "A121 ROOF PLAN")).id, "pkg-roof");
  assert.equal(sheetTradePackage(packages, sheetFollowDiscipline("", "A101 FLOOR PLAN")), null);
}
console.log("Collab round 3: a sheet's 'Since you left' areas show only with the project catch-up; a roof plan opens on Roofing");
