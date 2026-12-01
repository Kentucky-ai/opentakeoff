// A queued estimate/comment write whose op is discarded unsent (conflict resolution, reload)
// settles as a cancellation instead of leaving its caller — and versionedEstimateApi's busy
// count, which holds the page's refresh — waiting forever.
import assert from "node:assert/strict";
import { createLiveSync } from "../frontend/src/lib/liveSync.js";
import { queuedEstimateApi } from "../frontend/src/lib/estimateQueue.js";
import { commentAction } from "../frontend/src/lib/commentSync.js";
import { versionedEstimateApi } from "../frontend/src/lib/modelSync.js";

let id = 0;
// never connects, so every op stays queued
const sync = createLiveSync({ projectId: "p1", userId: "u1", origin: "https://example.invalid", storage: null,
  uuid: () => `op-${++id}`, websocket: () => ({ close() {} }), timer: () => ({}), cancelTimer: () => {},
  watchTimer: () => ({}), cancelWatch: () => {}, wake: () => () => {} });
sync.start();

let busy = 0;
const queued = queuedEstimateApi({ edit: async () => ({}) }, { getSync: () => sync, onRecovered: async () => {}, getModel: () => ({}) });
const client = versionedEstimateApi(queued, { getRev: () => 3, onBusy: (delta) => { busy += delta; }, onStale: () => {},
  onConflict: async () => null, onSaved: async () => {} });
const write = client.edit("p1", "notes", { text: "a" }).then(() => null, (error) => error);
const comment = commentAction(sync, "createComment", ["p1", { body: "hi" }]).then(() => null, (error) => error);
await new Promise((resolve) => setImmediate(resolve));
assert.equal(busy, 1);
const ids = sync.pending.flatMap((item) => item.ops.map((op) => op.client_op_id));
assert.equal(ids.length, 2);
for (const opId of ids) sync.discard(opId);
const [writeError, commentError] = await Promise.all([write, comment]);
assert.equal(writeError.cancelled, true);
assert.equal(commentError.cancelled, true);
assert.equal(commentError.queuedOpId, ids[1]);
assert.equal(busy, 0);
assert.equal(sync.pending.length, 0);
sync.stop();
console.log("queued writes: a discarded op settles its estimate/comment promise and frees the busy count");
