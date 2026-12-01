// Eraser over the live ops channel (#201): erase → ⌘Z → erase within a second or
// two (Set E A101, 2026-10-29). The canvas folds every live packet — including
// the echo of ITS OWN ops — through annReconcile.mergeServerDoc. Taken as some
// other writer's edit, the echo of the first cut (or of the undo) replaced the
// newer local shape: the undone cut came back, the second cut was dropped, and
// nothing told the estimator. The invariant here: after any interleaving of
// save / ack / echo with erase / undo / erase, the server shape and the canvas
// shape are identical, every cut that is on screen is saved, and no hole repeats.
//
// The glue below mirrors TakeoffCanvas.jsx's collab adapter (saveAnnotationsOnce,
// the "*" and "ack" subscribers, applyServerDoc); the libraries are the real ones,
// the transport is liveSync's own queue over a fake socket and a fake /ops server.
import assert from "node:assert/strict";
import { createLiveSync } from "../frontend/src/lib/liveSync.js";
import { diffAnnotations, applyCanvasOps } from "../frontend/src/lib/canvasOps.js";
import { mergeServerDoc, snapshotDoc, learnDocIds, ownEchoIds, recordWriters, stillOwn, unsupersededIds } from "../frontend/src/lib/annReconcile.js";
import { applyShapeCommand } from "../frontend/src/lib/shapeCommands.js";
import { eraseFrom } from "../frontend/src/lib/cutout.js";

const clone = (value) => JSON.parse(JSON.stringify(value));
const tick = async (n = 6) => { for (let i = 0; i < n; i++) await new Promise((resolve) => setImmediate(resolve)); };
const localEvents = (ops) => ops.map((op) => ({ ...op, after: op.op === "delete" ? null : op.op === "move" ? { order_key: op.order_key }
  : { ...op.fields, ...(op.unset?.length ? { __unset_fields: op.unset } : {}) } }));
const TRIANGLE = [[0.2, 0.2], [0.4, 0.2], [0.3, 0.4]];
const VESTIBULE = [[0.6, 0.6], [0.8, 0.6], [0.8, 0.8], [0.6, 0.8]];

function world({ pencil = false } = {}) {
  const shape0 = { id: "main-ops", sheet_id: "A101", condition_id: "c1", measure_role: "floor_area",
    verts_norm: [[0.1, 0.1], [0.9, 0.1], [0.9, 0.9], [0.1, 0.9]], computed: { area_sf: 64 },
    ...(pencil ? { origin: { actor: "agent:floor", reviewed: false } } : {}) };
  // ── a fake /ops server: field replace/unset like collab/apply.py, change-log rows out ──
  const server = { seq: 1, doc: { shapes: [clone(shape0)] }, pendingAcks: [], echoes: [] };
  function commit(ops, actor = "dana") {
    const rows = [];
    for (const op of ops) {
      const row = server.doc.shapes.find((s) => s.id === op.id);
      server.seq += 1;
      // dotted paths, like collab/apply.py's _set/_unset
      const at = (path) => { const keys = path.split("."); let data = row; for (const key of keys.slice(0, -1)) data = data[key] ??= {}; return [data, keys.at(-1)]; };
      for (const [path, value] of Object.entries(op.fields || {})) { const [data, key] = at(path); data[key] = clone(value); }
      for (const path of op.unset || []) { const [data, key] = at(path); delete data[key]; }
      const after = { ...clone(op.fields || {}), ...Object.fromEntries((op.unset || []).map((key) => [key, null])),
        ...(op.unset?.length ? { __unset_fields: [...op.unset].sort() } : {}) };
      rows.push({ seq: server.seq, actor, kind: op.kind, id: op.id, entity_id: op.id, op: op.op, after, client_op_id: op.client_op_id || null });
    }
    server.echoes.push({ type: "ops", project_id: "p1", seq_from: rows[0].seq, seq_to: server.seq, ops: clone(rows) });
    return { seq: server.seq, ops: rows };
  }
  let socket = null, n = 0;
  const sync = createLiveSync({ projectId: "p1", userId: "dana@example.invalid", initialSeq: 1, origin: "https://example.invalid",
    storage: { getItem: () => null, setItem() {} }, uuid: () => `op-${++n}`,
    websocket: (url) => (socket = { url, close() {}, send() {} }), wake: () => () => {}, random: () => 0.5,
    timer: () => ({}), cancelTimer() {}, watchTimer: () => ({}), cancelWatch() {},
    send: (projectId, ops) => { const receipt = commit(ops); return new Promise((resolve) => server.pendingAcks.push(() => resolve(receipt))); } });
  // ── the canvas: shapes + undo stack + the collab adapter state ──
  const c = { shapes: [clone(shape0)], undo: [], serverDoc: { shapes: [clone(shape0)] }, intent: { shapes: [clone(shape0)] },
    base: new Map(), known: new Set(), writers: new Map(), serverDocSeq: 1, draftSeq: null };
  snapshotDoc(c.base, c.serverDoc); learnDocIds(c.known, c.serverDoc);
  const applyServerDoc = (doc, own) => {
    const merged = mergeServerDoc({ shapes: c.shapes }, doc, c.known, c.base, own);
    learnDocIds(c.known, doc); snapshotDoc(c.base, doc);
    if (merged.changed && merged.shapes !== c.shapes) c.shapes = applyShapeCommand(c.shapes, { type: "sync", shapes: merged.shapes }).shapes;
  };
  const pendingOps = () => sync.pending.flatMap((batch) => batch.ops);
  sync.subscribe("*", async (ops, packet) => {
    if (c.draftSeq == null && diffAnnotations(c.intent, { shapes: c.shapes }).length) c.draftSeq = sync.lastSeq;
    c.serverDocSeq = packet.seq_to;
    const next = applyCanvasOps(c.serverDoc, ops, {});
    recordWriters(c.writers, ops, sync.isOwn);
    applyServerDoc(next, ownEchoIds(ops, sync.isOwn));
    c.serverDoc = next;
    c.intent = applyCanvasOps(next, localEvents(pendingOps()), {});
  });
  sync.subscribe("ack", async (receipt) => {
    const receiptOps = (receipt.ops || []).map((op) => ({ ...op, id: op.entity_id || op.id }));
    if (c.serverDocSeq >= receipt.seq) {
      const confirmed = applyCanvasOps(c.serverDoc, receiptOps, {});
      snapshotDoc(c.base, confirmed);
      applyServerDoc(c.serverDoc, stillOwn(ownEchoIds(receiptOps, () => true), c.writers));
      c.intent = applyCanvasOps(c.serverDoc, localEvents(pendingOps()), {});
    }
  });
  sync.start(); socket.onopen();
  const api = {
    c, server, sync,
    shape: () => c.shapes.find((s) => s.id === "main-ops"),
    serverShape: () => server.doc.shapes.find((s) => s.id === "main-ops"),
    erase(ring) {   // TakeoffCanvas.eraseAt → one `erase` command, recorded
      const s = api.shape();
      const hit = eraseFrom(s.verts_norm, s.verts_norm_holes || [], ring);
      assert.equal(hit?.kind, "cut");
      const res = applyShapeCommand(c.shapes, { type: "erase", deleteIds: [],
        targets: [{ id: s.id, next: { verts_norm: hit.outer, verts_norm_holes: hit.holes, computed: { area_sf: +(hit.area * 100).toFixed(4) } } }] });
      c.shapes = res.shapes; c.undo.push(res.inverse);
    },
    undo() { c.shapes = applyShapeCommand(c.shapes, c.undo.pop()).shapes; },
    save() {   // the 700 ms debounced autosave (saveAnnotationsOnce, collab branch)
      const ops = diffAnnotations(c.intent, { shapes: c.shapes });
      if (ops.length) sync.enqueue(ops, c.draftSeq ?? sync.lastSeq);
      c.intent = applyCanvasOps(c.intent, localEvents(ops), {});
      c.draftSeq = null;
    },
    async ack() { await tick(); server.pendingAcks.shift()(); await tick(); },
    async echo() { await tick(); socket.onmessage({ data: JSON.stringify(server.echoes.shift()) }); await tick(); },
    async settle() {
      for (let i = 0; i < 10; i++) {
        api.save(); await tick();
        while (server.pendingAcks.length || server.echoes.length) {
          if (server.echoes.length) await api.echo();
          if (server.pendingAcks.length) await api.ack();
        }
      }
    },
  };
  return api;
}

const ringKey = (ring) => JSON.stringify(ring.map((p) => p.map((v) => +v.toFixed(9))));
function assertConverged(w, expectedHoles, label) {
  const local = w.shape(), stored = w.serverShape();
  assert.equal(w.sync.pending.length, 0, `${label}: nothing left unsent`);
  assert.deepEqual(stored, local, `${label}: the server shape is what the canvas shows`);
  const holes = (stored.verts_norm_holes || []).map(ringKey);
  assert.equal(new Set(holes).size, holes.length, `${label}: no duplicated hole`);
  assert.equal(holes.length, expectedHoles, `${label}: hole count`);
}

// The interleavings that matter: where the first cut's echo and ack land
// relative to the undo, and the undo's relative to the second cut.
const scenarios = {
  "undo before the first cut's echo": async (w) => {
    w.erase(TRIANGLE); w.save(); await tick();
    w.undo(); await w.echo(); await w.ack();
    w.erase(VESTIBULE);
  },
  "undo between the first cut's echo and its ack": async (w) => {
    w.erase(TRIANGLE); w.save(); await tick();
    await w.echo(); w.undo(); await w.ack();
    w.erase(VESTIBULE);
  },
  "second cut before the undo's echo": async (w) => {
    w.erase(TRIANGLE); w.save(); await tick(); await w.echo(); await w.ack();
    w.undo(); w.save(); await tick();
    w.erase(VESTIBULE); await w.ack(); await w.echo();
  },
  "second cut before the undo's echo, echo after ack": async (w) => {
    w.erase(TRIANGLE); w.save(); await tick(); await w.echo(); await w.ack();
    w.undo(); w.save(); await tick();
    w.erase(VESTIBULE); await w.echo(); await w.ack();
  },
};
for (const pencil of [false, true]) {
  for (const [name, run] of Object.entries(scenarios)) {
    const w = world({ pencil });
    await run(w);
    // the canvas at rest: only the vestibule cut is on screen …
    await w.settle();
    // … and it is exactly what landed: the undone triangle stayed undone, the vestibule cut saved
    assertConverged(w, 1, `${pencil ? "pencil" : "drawn"} · ${name}`);
    assert.deepEqual(w.shape().verts_norm_holes.map(ringKey), w.serverShape().verts_norm_holes.map(ringKey));
    const [hole] = w.shape().verts_norm_holes;
    assert.ok(hole.every(([x, y]) => x >= 0.6 - 1e-9 && y >= 0.6 - 1e-9), `${name}: the surviving hole is the vestibule`);
  }
}

// Another writer's edit is still folded in after our own echo: the echo keeps
// ours but advances the base, so the two-human-sessions rule (and, for a pencil,
// the agent-owns-its-pencil rule) still sees the foreign change as news.
for (const pencil of [false, true]) {
  const w = world({ pencil });
  w.erase(TRIANGLE); w.save(); await tick(); await w.echo(); await w.ack();
  const row = w.serverShape(); row.label = "Lobby"; w.server.seq += 1;
  w.server.echoes.push({ type: "ops", project_id: "p1", seq_from: w.server.seq, seq_to: w.server.seq,
    ops: [{ seq: w.server.seq, actor: "sam", kind: "shape", id: "main-ops", entity_id: "main-ops", op: "update", after: { label: "Lobby" }, client_op_id: "their-op" }] });
  await w.echo();
  assert.equal(w.shape().label, "Lobby", `${pencil ? "pencil" : "drawn"}: a foreign edit after our echo is adopted`);
  assert.equal(w.shape().verts_norm_holes.length, 1, "our cut stays");
  await w.settle();
  assertConverged(w, 1, "foreign edit after our own");
}

// ownEchoIds / stillOwn / unsupersededIds contracts
{
  const isOwn = (id) => id.startsWith("mine");
  const own = ownEchoIds([
    { kind: "shape", id: "a", client_op_id: "mine-1" },
    { kind: "shape", id: "b", client_op_id: "mine-2" }, { kind: "shape", id: "b", client_op_id: "theirs-1" },
    { kind: "shape", id: "c", client_op_id: null },   // a server-derived op is not ours
    { kind: "condition", entity_id: "cond", client_op_id: "mine-3" },
    { kind: "annotation_setting", id: "units", client_op_id: "mine-4" },
  ], isOwn);
  assert.deepEqual([...own.shapes], ["a"]);
  assert.deepEqual([...own.conditions], ["cond"]);
  const writers = recordWriters(new Map(), [{ kind: "shape", id: "a", client_op_id: "mine-1" }, { kind: "shape", id: "a", client_op_id: "theirs" }], isOwn);
  assert.deepEqual([...stillOwn({ shapes: new Set(["a"]) }, writers).shapes], [], "superseded by another writer");
  recordWriters(writers, [{ kind: "shape", id: "a", client_op_id: "mine-9" }], isOwn);
  assert.deepEqual([...stillOwn({ shapes: new Set(["a"]) }, writers).shapes], ["a"]);
  const kept = unsupersededIds({ shapes: new Set(["a", "b"]) }, { shapes: [{ id: "a", label: "x" }, { id: "b", label: "theirs" }] },
    { shapes: [{ id: "a", label: "x" }, { id: "b", label: "ours" }] });
  assert.deepEqual([...kept.shapes], ["a"]);
}

// liveSync remembers what this tab queued, past the ack (the echo can come later)
{
  let n = 0;
  const saved = JSON.stringify([{ baseSeq: 3, ops: [{ kind: "shape", id: "s", op: "update", fields: {}, client_op_id: "restored-op" }] }]);
  const sync = createLiveSync({ projectId: "p1", userId: "dana@example.invalid", origin: "https://example.invalid",
    storage: { getItem: () => saved, setItem() {} }, uuid: () => `id-${++n}`, websocket: () => ({ close() {} }), wake: () => () => {},
    timer: () => ({}), cancelTimer() {}, watchTimer: () => ({}), cancelWatch() {}, send: async () => ({ seq: 4, ops: [] }) });
  assert.equal(sync.isOwn("restored-op"), true, "an outbox restored from this tab's storage is ours");
  const item = sync.enqueue([{ kind: "shape", id: "s", op: "update", fields: { label: "A" } }]);
  sync.discard(item.ops[0].client_op_id);
  assert.equal(sync.isOwn(item.ops[0].client_op_id), true);
  assert.equal(sync.isOwn("someone-else"), false);
}
console.log("eraser live-echo: ok");
