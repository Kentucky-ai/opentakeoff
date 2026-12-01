// A canvas only ever writes what its own person did (three-person run FINAL2, 2026-11-01): tester deleted Dana's CPT-1
// rect and Sam's open canvas — which never touched it — re-created it in Sam's name every 3–4 s (a tester's canvas deleted
// it again each time). The live channel folded the delete into the canvas's server copy (the diff base) but the merge
// kept the local shape ("the server no longer has it → ours stays"), so the next autosave diffed a create. A teammate
// restoring a shape (honest undo re-creates the same id) was the mirror image: the id was "known", never adopted, and
// every other canvas sent a delete. This pins the canvas's live fold exactly as TakeoffCanvas runs it:
//   next = applyCanvasOps(server, ops); merged = mergeServerDoc(local, next, known, base, own, liveOpsHints(ops, isOwn));
//   snapshotDoc(base, next); intent = next; ops = diffAnnotations(intent, payload-from-merged).
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { stampPayloadEpoch, payloadIsStale } from "../frontend/src/lib/payloadEpoch.js";
import { diffAnnotations, applyCanvasOps } from "../frontend/src/lib/canvasOps.js";
import { mergeServerDoc, snapshotDoc, learnDocIds, ownEchoIds, liveOpsHints } from "../frontend/src/lib/annReconcile.js";

let pass = 0;
const t = (name, fn) => { fn(); pass++; console.log(`  ok  ${name}`); };
const copy = (v) => JSON.parse(JSON.stringify(v));
const sq = (id, over = {}) => ({ id, sheet_id: "a.pdf#1", condition_id: "c1", measure_role: "floor_area", verts_norm: [[0, 0], [1, 0], [1, 1]], computed: { area_sf: 50 }, ...over });

// One canvas: its local state (what buildPayload sends), its server copy (the diff base) and the reconcile base.
function canvas(serverDoc, { mine = new Set(), legacyGid = false } = {}) {
  const server = copy(serverDoc);
  // what the canvas holds locally: hydrate backfills a legacy shape's gid (lib: withGids) — derived, never sent
  const local = copy(server);
  if (legacyGid) local.shapes = local.shapes.map((s) => (s.gid ? s : { ...s, gid: `legacy-${s.id}` }));
  const known = learnDocIds(new Set(), server), base = snapshotDoc(new Map(), server);
  const isOwn = (cid) => mine.has(cid);
  return {
    server, local, known, base, isOwn,
    receive(ops) {   // TakeoffCanvas subscribe("*") → adoptCanvasDocument(next, false, own, true, hints)
      const next = applyCanvasOps(this.server, ops, {});
      const merged = mergeServerDoc(this.local, next, this.known, this.base, ownEchoIds(ops, isOwn), liveOpsHints(ops, isOwn));
      learnDocIds(this.known, next); snapshotDoc(this.base, next);
      this.local = { ...this.local, shapes: merged.shapes, conditions: merged.conditions, markups: merged.markups, approvals: merged.approvals };
      this.server = next;
    },
    resync(snapshot) {   // onResync → reload(): a fetched snapshot, no op list
      const next = copy(snapshot);
      const merged = mergeServerDoc(this.local, next, this.known, this.base, null, { dropUnchangedGone: true });
      learnDocIds(this.known, next); snapshotDoc(this.base, next);
      this.local = { ...this.local, shapes: merged.shapes, conditions: merged.conditions, markups: merged.markups, approvals: merged.approvals };
      this.server = next;
    },
    save() { return diffAnnotations(this.server, this.local); },
  };
}
const doc = { units: "imperial", sheets: [{ sheet_id: "a.pdf#1", units_per_px: 0.05 }], conditions: [{ id: "c1", finish_tag: "CPT-1" }],
  shapes: [sq("s1", { gid: "g-1" }), sq("s2", { gid: "g-2" })], markups: [{ id: "m1", text: "check" }], approvals: [], sheet_levels: {} };
const op = (o) => ({ seq: 1, client_op_id: "terry-op", ...o });
const del = (id, kind = "shape") => op({ kind, id, op: "delete", after: null });
const upd = (id, after) => op({ kind: "shape", id, op: "update", after });

t("a teammate's delete removes the shape here and the next save sends nothing", () => {
  const sam = canvas(doc);
  sam.receive([del("s1")]);
  assert.deepEqual(sam.local.shapes.map((s) => s.id), ["s2"], "the deleted shape is gone from this canvas");
  assert.deepEqual(sam.save(), [], "no resurrecting create");
});

t("…even when this canvas had moved that shape before the delete (and the shape's author's canvas too)", () => {
  const sam = canvas(doc, { mine: new Set(["sam-move"]) });
  sam.local.shapes[0] = { ...sam.local.shapes[0], verts_norm: [[0, 0], [3, 0], [3, 3]] };
  const moved = sam.save();
  assert.equal(moved.length, 1); assert.equal(moved[0].op, "update");
  sam.receive([op({ kind: "shape", id: "s1", op: "update", client_op_id: "sam-move", after: { verts_norm: [[0, 0], [3, 0], [3, 3]] } })]);
  assert.deepEqual(sam.save(), [], "own echo: nothing more to send");
  sam.receive([del("s1")]);
  assert.deepEqual(sam.save(), [], "the delete is the last word: no create with Sam's outline");
  assert.ok(!sam.local.shapes.some((s) => s.id === "s1"));
  const dana = canvas(doc);   // drew it; a teammate's delete is theirs to make
  dana.receive([del("s1")]);
  assert.deepEqual(dana.save(), []);
});

t("a teammate's delete of a markup / condition also stays deleted", () => {
  const sam = canvas(doc);
  sam.receive([del("m1", "markup")]);
  assert.deepEqual(sam.save(), []);
  assert.equal(sam.local.markups.length, 0);
});

t("a teammate's update or move is adopted, never re-sent — including on a legacy shape whose gid this canvas backfilled", () => {
  const legacy = { ...doc, shapes: [sq("s1"), sq("s2", { gid: "g-2" })] };
  const sam = canvas(legacy, { legacyGid: true });
  assert.deepEqual(sam.save(), [], "opened: nothing to send");
  sam.receive([upd("s1", { verts_norm: [[0, 0], [2, 0], [2, 2]], computed: { area_sf: 200 } })]);
  assert.deepEqual(sam.local.shapes[0].verts_norm, [[0, 0], [2, 0], [2, 2]], "the move shows here");
  assert.deepEqual(sam.save(), [], "no update reverting the teammate's move");
  sam.receive([op({ kind: "shape", id: "s2", op: "move", after: { order_key: "a000000000009V" } })]);
  assert.deepEqual(sam.save(), [], "a re-order is nothing to send");
});

t("a teammate's restore (undo of a delete re-creates the same id) is adopted, not deleted again", () => {
  const terry = canvas(doc, { mine: new Set(["terry-del"]) });
  terry.local.shapes = terry.local.shapes.filter((s) => s.id !== "s1");
  assert.deepEqual(terry.save().map((o) => `${o.id}:${o.op}`), ["s1:delete"]);
  terry.receive([op({ kind: "shape", id: "s1", op: "delete", client_op_id: "terry-del", after: null })]);
  assert.deepEqual(terry.save(), []);
  terry.receive([op({ kind: "shape", id: "s1", op: "create", client_op_id: "dana-undo", after: sq("s1", { gid: "g-1" }) })]);
  assert.ok(terry.local.shapes.some((s) => s.id === "s1"), "the restored shape shows here");
  assert.deepEqual(terry.save(), [], "no second delete in a tester's name");
});

t("local work still saves: a create and a delete made here are exactly their own operations", () => {
  const sam = canvas(doc);
  sam.local.shapes = [...sam.local.shapes, sq("s9", { gid: "g-9" })];
  assert.deepEqual(sam.save().map((o) => `${o.id}:${o.op}`), ["s9:create"]);
  sam.receive([del("s2")]);   // a teammate's delete meanwhile keeps this person's unsent new shape
  assert.deepEqual(sam.save().map((o) => `${o.id}:${o.op}`), ["s9:create"]);
  sam.local.shapes = sam.local.shapes.filter((s) => s.id !== "s1");
  assert.deepEqual(sam.save().map((o) => `${o.id}:${o.op}`).sort(), ["s1:delete", "s9:create"]);
});

t("a resync snapshot without the shape drops an untouched copy; an edited one, or one never on the server, stays", () => {
  const sam = canvas(doc);
  sam.local.shapes = [...sam.local.shapes, sq("s9", { gid: "g-9" })];   // drawn here, not yet sent
  sam.resync({ ...doc, shapes: [doc.shapes[1]] });                      // s1 deleted while offline
  assert.deepEqual(sam.local.shapes.map((s) => s.id).sort(), ["s2", "s9"]);
  assert.deepEqual(sam.save().map((o) => `${o.id}:${o.op}`), ["s9:create"]);
  const dana = canvas(doc);
  dana.local.shapes[0] = { ...dana.local.shapes[0], verts_norm: [[5, 5], [6, 5], [6, 6]] };   // her unsent edit
  dana.resync({ ...doc, shapes: [doc.shapes[1]] });
  assert.ok(dana.local.shapes.some((s) => s.id === "s1"), "an unsent local edit is not silently thrown away by a snapshot");
});

t("liveOpsHints: only teammates' creates and deletes, per list", () => {
  const h = liveOpsHints([del("s1"), op({ kind: "shape", id: "s3", op: "create", after: {} }), op({ kind: "shape", id: "s4", op: "delete", client_op_id: "mine" }),
    del("c9", "condition"), op({ kind: "sheet", id: "x", op: "delete" })], (cid) => cid === "mine");
  assert.deepEqual([...h.gone.shapes], ["s1"]); assert.deepEqual([...h.revived.shapes], ["s3"]);
  assert.deepEqual([...h.gone.conditions], ["c9"]);
  // a delete followed by a create of the same id in one packet ends created (and vice versa)
  const h2 = liveOpsHints([del("s1"), op({ kind: "shape", id: "s1", op: "create", after: {} })], () => false);
  assert.deepEqual([...h2.gone.shapes], []); assert.deepEqual([...h2.revived.shapes], ["s1"]);
});

t("a payload built before a teammate's change folded in is never diffed (FIX3: Dana's send reverted Sam's move)", () => {
  // the race: Dana's auto-send holds a payload from the render before Sam's move landed in her diff base
  const dana = canvas(doc);
  let epoch = 0;
  const stale = stampPayloadEpoch(copy(dana.local), epoch);
  dana.receive([upd("s1", { verts_norm: [[0, 0], [4, 0], [4, 4]] })]); epoch++;   // adoptCanvasDocument → saveGate.advance
  assert.equal(diffAnnotations(dana.server, stale).length, 1, "diffing it would send the old outline back in Dana's name");
  assert.equal(payloadIsStale(stale, epoch), true, "so the save refuses it");
  const fresh = stampPayloadEpoch(copy(dana.local), epoch);                        // the next render
  assert.equal(payloadIsStale(fresh, epoch), false);
  assert.deepEqual(diffAnnotations(dana.server, fresh), [], "and the fresh render has nothing to send");
  assert.equal(payloadIsStale({ any: 1 }, 3), false, "an unstamped payload (files mode, flush) is never refused");
  // wired: the canvas stamps every payload with its render's epoch, the collab save refuses a stale one, the send
  // builds from the latest render after awaiting its enrichment, and the autosave retries a stale payload
  const src = readFileSync(new URL("../frontend/src/pages/TakeoffCanvas.jsx", import.meta.url), "utf8");
  assert.match(src, /const renderAdoptEpoch = saveGateRef\.current\.epoch\(\);/);
  assert.match(src, /return stampPayloadEpoch\(\{/);
  assert.match(src, /if \(payloadIsStale\(payload, saveGateRef\.current\.epoch\(\)\)\) return "saving";\n\s*const operations = diffAnnotations\(intentDocRef\.current, payload, \{ derived: send(, refigured: refiguredShapesRef\.current)? \}\);/);
  assert.match(src, /const payload = collab \? buildPayloadRef\.current\(\) : buildPayload\(enriched\);/);
  assert.match(src, /adoptCanvasDocumentRef\.current\(next, false, ownEchoIds\(ops, sync\.isOwn\), true, liveOpsHints\(ops, sync\.isOwn\)\);/, "the live fold passes the hints");
  assert.match(src, /mergeServerDoc\(live, server, knownShapeIdsRef\.current, serverBaseRef\.current, own, hints(, \{ refigure \})?\)/);
});

console.log(`collab remote ops: ${pass} checks passed`);
