import assert from "node:assert/strict";
import { queuedEstimateApi } from "../frontend/src/lib/estimateQueue.js";
const handlers = new Map(),
  pending = [];
const sync = {
  subscribe(kind, fn) {
    if (!handlers.has(kind)) handlers.set(kind, new Set());
    handlers.get(kind).add(fn);
    return () => handlers.get(kind).delete(fn);
  },
  enqueue(ops) {
    const result = {
      ops: ops.map((op) => ({ ...op, client_op_id: "write-" + (pending.length + 1) })),
    };
    pending.push(result);
    return result;
  },
};
const emit = async (kind, value) =>
  Promise.all([...(handlers.get(kind) || [])].map((fn) => fn(value)));
const source = { edit: async () => ({ legacy: true }) };
let current = null,
  recovered = 0;
const api = queuedEstimateApi(source, {
  getSync: () => current,
  onRecovered: async () => {
    recovered++;
  },
});
assert.deepEqual(await api.edit("p1", "notes", { text: "a" }), { legacy: true });
current = sync;
const original = { fields: { qty: 3 } };
const saved = api.edit("p1", "addon_update", original, 4);
original.fields.qty = 99;
assert.equal(pending[0].ops[0].fields.args[2].fields.qty, 3);
assert.equal(pending[0].ops[0].fields.args[3], 4);
await emit("ack", { ops: [{ client_op_id: "unrelated" }], result: { wrong: true } });
await emit("ack", { ops: [{ client_op_id: "write-1" }], result: { rev: 5 } });
assert.deepEqual(await saved, { rev: 5 });
const refused = api.edit("p1", "addon_update", { fields: { qty: 5 } }, 4);
const conflict = Object.assign(new Error("conflict"), { status: 409 });
const outcome = refused.catch((error) => error);
await emit("conflict", { error: conflict, item: pending[1] });
assert.equal((await outcome).queuedOpId, "write-2");
const interrupted = api.edit("p1", "addon_update", { fields: { qty: 7 } }, 5);
const recovery = interrupted.catch((error) => error);
await emit("ack", { ops: [{ client_op_id: "write-3" }], recovered: true });
assert.equal((await recovery).cancelled, true);
assert.equal(recovered, 1);
assert.equal(handlers.get("ack").size, 0);
assert.equal(handlers.get("conflict").size, 0);
console.log(
  "Estimate queue: legacy fallback, original args/revision, matched receipts, conflict identity and committed-response recovery passed",
);
