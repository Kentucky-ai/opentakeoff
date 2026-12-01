import assert from "node:assert/strict";
import {
  proposalGroups,
  reviewProposal,
} from "../frontend/src/lib/proposalSync.js";
const rows = [
  { id: "p1", group_id: "turn-1", status: "pending" },
  { id: "p2", group_id: "turn-1", status: "pending" },
  { id: "p3", group_id: "turn-2", status: "accepted" },
];
assert.equal(proposalGroups(rows).length, 1);
assert.deepEqual(proposalGroups(rows)[0].rows, rows.slice(0, 2));
assert.equal(rows.length, 3);
const handlers = new Map();
let queued, hydrated;
const discarded = [];
const sync = {
  lastSeq: 11,
  lastConflict: {
    item: { ops: [{ kind: "proposal_write", client_op_id: "refused" }] },
  },
  discard: (id) => discarded.push(id),
  hydrate: (seq) => {
    hydrated = seq;
  },
  subscribe(event, fn) {
    handlers.set(event, fn);
    return () => handlers.delete(event);
  },
  enqueue(ops) {
    queued = ops;
    return { ops: [{ client_op_id: "review" }] };
  },
};
const action = reviewProposal(sync, "maple", "p1", false, ["p1", "p2"]);
assert.equal(queued[0].kind, "proposal_write");
assert.deepEqual(queued[0].fields.args, ["maple", "p1", false, ["p1", "p2"]]);
assert.deepEqual(discarded, ["refused"]);
assert.equal(hydrated, 11);
handlers.get("ack")({ seq: 12, ops: [{ client_op_id: "review" }] });
await action;
assert.equal(handlers.size, 0);
console.log(
  "Pending proposal groups and explicit review receipt/recovery pass.",
);
