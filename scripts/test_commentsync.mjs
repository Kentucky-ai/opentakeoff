import assert from "node:assert/strict";
import {
  applyCommentOps,
  commentAction,
  commentAnchors,
} from "../frontend/src/lib/commentSync.js";
const root = {
  id: "c1",
  thread_id: "c1",
  body: "Review",
  author: "dana",
  created_at: "2026-01-01",
  resolved_at: null,
};
const update = {
  kind: "comment",
  id: "c1",
  op: "update",
  after: { body: "Reviewed", mentions: ["robin"] },
  seq: 8,
};
const rows = applyCommentOps([root], [update]);
assert.equal(rows[0].body, "Reviewed");
assert.equal(root.body, "Review");
assert.deepEqual(applyCommentOps(rows, [update]), rows);
assert.equal(
  applyCommentOps(rows, [{ kind: "comment", id: "c1", op: "delete" }]).length,
  0,
);
const anchors = commentAnchors({
  annotations: { shapes: [{ id: "s1" }], sheets: [{ sheet_id: "A101" }] },
  model: {
    scope_items: [{ id: "si1", finish_tag: "LVT-1" }],
    rfis: [{ id: "r1", title: "Clarification" }],
  },
});
assert.deepEqual(
  anchors.map((option) => option.anchor),
  [
    { kind: "project_meta", entity_id: "root" },
    { shape_id: "s1" },
    { sheet_id: "A101", region: [0, 0, 1, 1] },
    { kind: "scope_item", entity_id: "si1" },
    { rfi_id: "r1" },
  ],
);
// labels say what a person reads (a condition, a sheet), never a storage key or an id
const labelled = commentAnchors({
  annotations: {
    conditions: [{ id: "cnd-1", finish_tag: "CPT-1" }],
    shapes: [{ id: "shp-mvv17ho6-81bfd1d87f42439d90bec78b3a8d4efa", condition_id: "cnd-1", sheet_id: "bidset.pdf#13" }],
    sheets: [{ sheet_id: "bidset.pdf#13" }],
  },
});
assert.deepEqual(labelled.map((option) => option.label), ["Project", "Shape: CPT-1 #1 on bidset p.13", "Sheet: bidset p.13"]);
assert.ok(labelled.every((option) => !/shp-|[0-9a-f]{16}|\.pdf#/.test(option.label)));
const handlers = new Map();
let pending;
const sync = {
  subscribe: (kind, handler) => {
    handlers.set(kind, handler);
    return () => handlers.delete(kind);
  },
  enqueue: (ops) => {
    pending = { ops: ops.map((op) => ({ ...op, client_op_id: "stable-1" })) };
    return pending;
  },
};
const original = { body: "Original" };
const sent = commentAction(sync, "createComment", ["p1", original]);
original.body = "Changed";
assert.equal(pending.ops[0].fields.args[1].body, "Original");
handlers.get("ack")({ ops: [{ client_op_id: "other" }] });
assert.equal(handlers.size, 3);   // ack, conflict, discard
handlers.get("ack")({ ops: [{ client_op_id: "stable-1" }], seq: 9 });
assert.equal((await sent).seq, 9);
assert.equal(handlers.size, 0);
const refused = commentAction(sync, "patchComment", [
  "p1",
  "c1",
  { body: "Draft" },
]).catch((error) => error);
handlers.get("conflict")({
  error: Object.assign(new Error("refused"), { status: 403 }),
  item: pending,
});
assert.equal((await refused).queuedOpId, "stable-1");
assert.equal(handlers.size, 0);
console.log(
  "Comment sync: immutable partial replay, anchors, frozen outbox intent, matched receipts and conflict identity passed",
);
