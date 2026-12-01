import assert from "node:assert/strict";
import { acquireProjectSync, createLiveSync, parseSse } from "../frontend/src/lib/liveSync.js";

const tick = () => new Promise((resolve) => setImmediate(resolve));
function harness(extra = {}) {
  const sockets = [], scheduled = [], fallbacks = [], data = new Map(), errors = [];
  let id = 0;
  const storage = { getItem: (key) => data.get(key) ?? null, setItem: (key, value) => data.set(key, value) };
  const options = { projectId: "p1", userId: "dana@example.invalid", origin: "https://example.invalid", storage,
    uuid: () => `id-${++id}`,
    websocket: (url) => { const socket = { url, close() { this.closed = true; this.onclose?.(); }, open() { this.onopen(); }, packet(packet) { this.onmessage({ data: JSON.stringify(packet) }); }, fail(code) { this.onclose(code ? { code } : undefined); } }; sockets.push(socket); return socket; },
    sse: (url, callbacks) => { fallbacks.push({ url, callbacks }); return { close() {} }; },
    send: async () => ({ seq: 1, ops: [] }), onError: (error) => errors.push(error),
    timer: (fn, delay) => { const item = { fn, delay }; scheduled.push(item); return item; }, cancelTimer: (item) => { item.cancelled = true; },
    random: () => 0.5, wake: () => () => {}, ...extra };   // 0.5 = no jitter; no browser wake events
  const sync = createLiveSync(options);
  return { sync, options, sockets, scheduled, fallbacks, data, errors, advance() { const item = scheduled.find((timer) => !timer.cancelled && !timer.used); assert.ok(item); item.used = true; item.fn(); return item.delay; } };
}
const packet = (from, to = from) => ({ type: "ops", project_id: "p1", seq_from: from, seq_to: to,
  ops: Array.from({ length: to - from + 1 }, (_, index) => ({ seq: from + index, kind: "shape", id: `s-${from + index}`, op: "update", after: { label: "Entry" } })) });

{
  let requests = 0;
  const h = harness({onResync: async () => { if (++requests === 1) throw Object.assign(new Error("temporary outage"),{status:503}); return {seq:9000}; }});
  h.sync.start();h.sockets[0].open();h.sockets[0].packet({type:"resync",project_id:"p1",seq:9000});await tick();
  const queued = h.sync.enqueue([{kind:"shape",id:"s",op:"update",fields:{area_sf:12}}], 7);
  assert.equal(h.sync.paused,true);assert.deepEqual(h.sync.pending,[queued]);
  assert.equal(h.advance(),1000);await tick();
  assert.equal(requests,2);assert.equal(h.sync.lastSeq,9000);assert.equal(h.sync.paused,false);
  h.sync.stop();
}
{
  let finish;
  const h = harness({onResync: () => new Promise(resolve => {finish=resolve;})});
  h.sync.start();h.sockets[0].open();h.sockets[0].packet({type:"resync",seq:9000});await tick();
  h.sync.stop();finish({seq:9000});await tick();
  assert.equal(h.sockets.length,1);assert.equal(h.sync.lastSeq,0);
}
{
  const h=harness({onResync:async()=>{throw Object.assign(new Error("access removed"),{status:403});}});
  h.sync.start();h.sockets[0].open();h.sockets[0].packet({type:"resync",seq:9000});await tick();
  assert.equal(h.sync.paused,true);assert.equal(h.scheduled.length,0);h.sync.stop();
}
{
  const h=harness({onResync:async()=>{h.sync.setLive(false);return {seq:9000};}});
  h.sync.start();h.sockets[0].open();h.sockets[0].packet({type:"resync",seq:9000});await tick();
  assert.equal(h.sync.lastSeq,9000);assert.equal(h.sync.paused,false);assert.equal(h.sync.mode,'poll');assert.equal(h.sync.online,true);
  h.sync.stop();
}

{
  const h = harness(), delivered = [];
  h.sync.subscribe("shape", (ops) => delivered.push(...ops.map((op) => op.seq)));
  h.sync.start(); h.sockets[0].open(); h.sockets[0].packet(packet(1, 3)); await tick();
  h.sockets[0].packet(packet(1, 3)); await tick();
  assert.deepEqual(delivered, [1, 2, 3]); assert.equal(h.sync.lastSeq, 3);
  h.sockets[0].packet(packet(5)); await tick();
  assert.equal(h.sync.lastSeq, 3); assert.equal(h.advance(), 1000);
  assert.match(h.sockets[1].url, /last_seq=3$/);
  h.sockets[1].open(); h.sockets[1].packet(packet(4, 5)); await tick();
  assert.deepEqual(delivered, [1, 2, 3, 4, 5]);
  h.sync.stop();
}
{
  // OTP_LIVE_TRANSPORT=sse: the server accepts the upgrade and closes it with 1013. The socket opened (which clears the
  // failure count), but the client must still go straight to SSE instead of retrying WebSockets forever.
  const h = harness(); h.sync.start();
  h.sockets[0].open(); h.sockets[0].fail(1013); assert.equal(h.sync.mode, "sse"); h.advance(); await tick();
  assert.equal(h.sockets.length, 1); assert.equal(h.fallbacks.length, 1); assert.match(h.fallbacks[0].url, /\/live\?/); h.sync.stop();
}
{
  const h = harness(); h.sync.start();
  h.sockets[0].fail(); assert.equal(h.advance(), 1000);
  h.sockets[1].fail(); assert.equal(h.sync.mode, "sse"); assert.equal(h.advance(), 2000);
  assert.equal(h.fallbacks.length, 1); h.fallbacks[0].callbacks.open(); await tick();
  h.fallbacks[0].callbacks.message(packet(1)); await tick(); assert.equal(h.sync.lastSeq, 1);
  for (let index = 0; index < 7; index++) { h.fallbacks.at(-1).callbacks.close(); h.advance(); await tick(); }
  assert.equal(h.scheduled.at(-1).delay, 30000);
  h.sync.stop();
}
{
  const h = harness(); h.sync.start(); h.sockets[0].open();
  let resolve;
  h.sync.subscribe("shape", () => new Promise((done) => { resolve = done; }));
  h.sockets[0].packet(packet(1)); await tick(); assert.equal(h.sync.lastSeq, 0);
  resolve(); await tick(); assert.equal(h.sync.lastSeq, 1);
  h.sync.stop();
}
{
  let accepted = 0, attempts = 0;
  const receipts = new Map(), sent = [];
  const h = harness({ send: async (_pid, ops, base) => {
    sent.push({ ops, base }); attempts++;
    if (!receipts.has(ops[0].client_op_id)) { accepted++; receipts.set(ops[0].client_op_id, { seq: 7, ops: [] }); }
    if (attempts === 1) throw new Error("response lost after commit");
    return receipts.get(ops[0].client_op_id);
  } });
  const source = [{ kind: "addon", id: "a", op: "update", fields: { qty: 3 } }];
  const queued = h.sync.enqueue(source, 4); source[0].fields.qty = 99;
  assert.equal(h.sync.pending.length, 1); assert.equal(queued.ops[0].fields.qty, 3);
  h.sync.start(); h.sockets[0].open(); await tick();
  assert.equal(h.sync.pending.length, 1); h.advance(); h.sockets[1].open(); await tick();
  assert.equal(accepted, 1); assert.equal(h.sync.pending.length, 0);
  assert.deepEqual(sent[0], sent[1]); assert.equal(sent[1].base, 4);
  assert.match(queued.ops[0].client_op_id, /^id-/); h.sync.stop();
}
{
  const h = harness(); h.sync.enqueue([{ kind: "addon", id: "a", op: "update", fields: { qty: 3 } }], 2);
  const replayed = [];
  const reloaded = createLiveSync({ ...h.options, send: async (_pid, ops, base) => { replayed.push({ ops, base }); return { seq: 3 }; } });
  assert.deepEqual(reloaded.pending, h.sync.pending);
  const other = createLiveSync({ ...h.options, userId: "robin@example.invalid" }); assert.equal(other.pending.length, 0);
  reloaded.start(); h.sockets.at(-1).open(); await tick();
  assert.equal(replayed.length, 1); assert.equal(reloaded.pending.length, 0); reloaded.stop();
}
{
  let calls = 0;
  const conflict = Object.assign(new Error("Quantity changed"), { status: 409, detail: { error: "field_conflict" } });
  const h = harness({ send: async () => { calls++; throw conflict; } });
  let refused;
  h.sync.subscribe("conflict", (value) => { refused = value; });
  h.sync.enqueue([{ kind: "addon", id: "a", op: "update", fields: { qty: 3 } }]);
  h.sync.start(); h.sockets[0].open(); await tick();
  assert.equal(calls, 1); assert.equal(h.sync.paused, true); assert.equal(refused.error, conflict);
  assert.equal(h.sync.pending.length, 1); assert.equal(h.scheduled.length, 0); h.sync.stop();
}
{
  // A teammate's sheet lock refuses ONE batch (423 sheet_locked): it is dropped and its optimistic change rolled back
  // (rejected + discard), the person is told why, and the session stays live — later batches still save.
  const sent = [];
  const locked = Object.assign(new Error("Sam Estimator has locked this sheet."), { status: 423,
    detail: { error: "sheet_locked", sheet_id: "plan.pdf#3", holder_name: "Sam Estimator", message: "Sam Estimator has locked this sheet." } });
  const h = harness({ send: async (projectId, ops) => { sent.push(ops[0].id); if (ops[0].id === "on-locked") throw locked; return { seq: sent.length, ops }; } });
  const rejected = [], discarded = [], conflicts = [], acks = [];
  h.sync.subscribe("rejected", (value) => rejected.push(value));
  h.sync.subscribe("discard", (value) => discarded.push(value));
  h.sync.subscribe("conflict", (value) => conflicts.push(value));
  h.sync.subscribe("ack", (value) => acks.push(value));
  const first = h.sync.enqueue([{ kind: "shape", id: "on-locked", op: "update", fields: { label: "x" } }]);
  h.sync.enqueue([{ kind: "shape", id: "elsewhere", op: "update", fields: { label: "y" } }]);
  h.sync.start(); h.sockets[0].open(); await tick(); await tick();
  assert.deepEqual(sent, ["on-locked", "elsewhere"], "the next batch still saves");
  assert.equal(h.sync.paused, false); assert.equal(h.sync.online, true); assert.equal(h.sockets[0].closed, undefined);
  assert.equal(h.sync.pending.length, 0); assert.equal(h.sync.lastConflict, null); assert.equal(conflicts.length, 0);
  assert.equal(rejected.length, 1); assert.equal(rejected[0].error, locked); assert.deepEqual(rejected[0].item, first);
  assert.deepEqual(discarded.map((d) => d.ops.map((op) => op.client_op_id)), [first.ops.map((op) => op.client_op_id)]);
  assert.equal(acks.length, 1); assert.ok(h.errors.some((error) => error === locked), "the locked message is surfaced");
  // the batch is gone from durable storage too: a reload does not replay it into the lock again
  assert.equal(JSON.parse(h.data.get([...h.data.keys()][0])).length, 0);
  h.sync.stop();
}
{
  let snapshot;
  const h = harness({ onResync: async () => { snapshot = true; return { seq: 9000 }; } });
  h.sync.start(); h.sockets[0].open(); h.sockets[0].packet({ type: "resync", project_id: "p1", seq: 9000 }); await tick();
  assert.equal(snapshot, true); assert.equal(h.sync.lastSeq, 9000); assert.match(h.sockets.at(-1).url, /last_seq=9000$/); h.sync.stop();
}
{
  const h = harness();
  const a = acquireProjectSync(h.options), b = acquireProjectSync(h.options);
  assert.equal(a.sync, b.sync); const count = h.sockets.length;
  a.release(); assert.equal(h.sockets.at(-1).closed, undefined); b.release(); assert.equal(h.sockets.length, count); assert.equal(h.sockets.at(-1).closed, true);
}
{
  let finish;
  const calls = [];
  const h = harness({ send: async (_pid, ops) => { calls.push(ops); if (calls.length === 1) await new Promise((resolve) => { finish = resolve; }); return { seq: calls.length }; } });
  const first = h.sync.enqueue([{ kind: "addon", id: "a", op: "update", fields: { qty: 3 } }]);
  h.sync.start(); h.sockets[0].open(); await tick();
  h.sync.discard(first.ops[0].client_op_id);
  const second = h.sync.enqueue([{ kind: "addon", id: "b", op: "update", fields: { qty: 5 } }]);
  finish(); await tick();
  assert.equal(calls.length, 2); assert.equal(calls[1][0].client_op_id, second.ops[0].client_op_id); assert.equal(h.sync.pending.length, 0); h.sync.stop();
}
{
  const h = harness(); let snapshots = 0;
  h.sync.subscribe("resync", () => { snapshots++; });
  h.sync.start(); h.sockets[0].open(); h.sockets[0].packet(packet(3)); await tick();
  h.advance(); h.sockets[1].open(); h.sockets[1].packet(packet(3)); await tick();
  assert.equal(snapshots, 1); assert.equal(h.sync.paused, true); assert.equal(h.sync.lastSeq, 0); h.sync.stop();
}
{
  const h = harness({ storage: { getItem: () => "[]", setItem: () => { throw new Error("storage full"); } } });
  h.sync.enqueue([{ kind: "addon", id: "a", op: "update", fields: { qty: 3 } }]);
  assert.equal(h.sync.pending.length, 1); assert.match(h.errors[0].message, /cannot retain unsent/);
}
{
  let finish, calls = 0;
  const h = harness({ send: async () => { calls++; await new Promise((resolve) => { finish = resolve; }); return { seq: 2 }; } });
  const batch = h.sync.enqueue([{ kind: "addon", id: "a", op: "update", fields: { qty: 3 } }, { kind: "addon", id: "b", op: "update", fields: { qty: 5 } }]);
  h.sync.start(); h.sockets[0].open(); await tick();
  h.sync.discard(batch.ops[0].client_op_id); finish(); await tick();
  assert.equal(h.sync.pending.length, 0); assert.equal(calls, 1); h.sync.stop();
}
{
  const h = harness();
  h.sync.subscribe("status", () => { throw new Error("observer failed"); });
  h.sync.start(); h.sockets[0].open(); await tick();
  assert.ok(h.errors.some((error) => error.message === "observer failed"));
  h.sockets[0].packet(packet(1)); await tick(); assert.equal(h.sync.lastSeq, 1); h.sync.stop(); await tick();
}
{
  const h = harness(); let finish;
  h.sync.subscribe("shape", () => new Promise((resolve) => { finish = resolve; }));
  h.sync.start(); h.sockets[0].open(); h.sockets[0].packet(packet(1)); await tick();
  h.sync.hydrate(10); finish(); await tick();
  assert.equal(h.sync.lastSeq, 10); h.sync.stop();
}
{
  let sent = 0;
  const h = harness({ live: false, send: async () => { sent++; return {seq:1}; } });
  h.sync.start(); h.sync.enqueue([{kind:"shape",id:"s1",op:"create",fields:{id:"s1"}}]); await tick();
  assert.equal(h.sockets.length,0); assert.equal(h.sync.mode,"poll"); assert.equal(sent,1); assert.equal(h.sync.pending.length,0); h.sync.stop();
}
{
  const h = harness(); h.sync.start(); h.sockets[0].open();
  h.sync.setLive(false); assert.equal(h.sync.mode,"poll"); assert.equal(h.sync.online,true); assert.equal(h.sockets[0].closed,true);
  h.sync.setLive(true); assert.equal(h.sockets.length,2); h.sync.stop();
}
{
  let finish; const sent = [];
  const h = harness({ send: async (_pid, ops) => { sent.push(ops); if (sent.length === 1) await new Promise(resolve => { finish = resolve; }); return {seq:sent.length,ops}; } });
  const a = acquireProjectSync(h.options);
  a.sync.enqueue([{kind:"shape",id:"s1",op:"create",fields:{id:"s1"}}]); h.sockets[0].open(); await tick();
  a.release(); const b = acquireProjectSync(h.options); assert.equal(a.sync,b.sync);
  b.sync.enqueue([{kind:"shape",id:"s2",op:"create",fields:{id:"s2"}}]); h.sockets[1].open(); finish(); await tick();
  assert.equal(sent.length,2); assert.equal(b.sync.pending.length,0); b.release(); await tick();
  const c=acquireProjectSync(h.options); assert.notEqual(c.sync,b.sync); c.release(); await tick();
}
assert.deepEqual(parseSse(': ping\n\ndata: {"type":"ping"}\n\nid: 7\ndata: {"type":"ops",\ndata: "ops":[]}\n\ndata: partial'),
  { messages: [{ type: "ping" }, { type: "ops", ops: [] }], rest: "data: partial" });
console.log("Live sync: gap/duplicate detection, backoff/SSE fallback, handler ordering, durable outbox/idempotent replay, conflict pause, resync, shared connections and SSE framing passed");

{
  // An accepted socket the server closes with 4403 (membership removed) ends the channel at once instead of retrying.
  const h = harness(); h.sync.start(); h.sockets[0].open();
  h.sockets[0].onclose({ code: 4403 }); await tick();
  assert.equal(h.sync.paused, true); assert.equal(h.errors.length, 1); assert.equal(h.errors[0].status, 403);
  assert.equal(h.scheduled.filter((timer) => !timer.cancelled).length, 0);
  // A socket that opened and later dropped does not count toward the two-failure SSE fallback.
  const g = harness(); g.sync.start(); g.sockets[0].open(); g.sockets[0].fail(); g.advance();
  g.sockets[1].open(); g.sockets[1].fail(); g.advance();
  assert.equal(g.sync.mode, "ws"); g.sync.stop();
  // 4401 on an opened socket is an expired session token (60 s), not a revoked seat: reconnect with the
  // refreshed cookie instead of stopping (live 2026-10-25: the canvas stopped listening a minute after opening).
  const e = harness(); e.sync.start(); e.sockets[0].open();
  e.sockets[0].onclose({ code: 4401 }); await tick();
  assert.equal(e.sync.paused, false); assert.equal(e.errors.length, 0);
  e.advance(); assert.equal(e.sockets.length, 2); e.sync.stop();
}
console.log("Live sync: close-code 4403 stops the channel, 4401 reconnects; opened sockets do not trigger the SSE fallback");
{
  // An edit and a teammate's delete crossed (409 entity_gone on that record): the delete is the last word. Only the
  // edits of that record are dropped (discard settles them), the rest of the batch still saves and the session stays
  // live — no conflict bar, no dropped channel. A create of a deleted record (a restore over a teammate's newer delete)
  // is refused, not a conflict: it is dropped and reported ("rejected", the page rolls it back and says so) and the
  // session stays live — pausing over it wedged the tab for good (FIX4, N1).
  const sent = [];
  const gone = Object.assign(new Error("gone"), { status: 409, detail: { error: "entity_gone", kind: "shape", id: "s-del", current_seq: 9 } });
  const h = harness({ send: async (projectId, ops) => { sent.push(ops.map((op) => op.id)); if (ops.some((op) => op.id === "s-del")) throw gone; return { seq: sent.length, ops }; } });
  const discarded = [], conflicts = [], acks = [];
  h.sync.subscribe("discard", (value) => discarded.push(value));
  h.sync.subscribe("conflict", (value) => conflicts.push(value));
  h.sync.subscribe("ack", (value) => acks.push(value));
  h.sync.enqueue([{ kind: "shape", id: "s-del", op: "update", fields: { label: "x" } }, { kind: "shape", id: "s-ok", op: "update", fields: { label: "y" } }]);
  h.sync.start(); h.sockets[0].open(); await tick(); await tick();
  assert.deepEqual(sent, [["s-del", "s-ok"], ["s-ok"]], "retried without the gone record");
  assert.equal(conflicts.length, 0); assert.equal(h.sync.paused, false); assert.equal(acks.length, 1);
  assert.equal(discarded.length, 1); assert.deepEqual(discarded[0].gone, { kind: "shape", id: "s-del" });
  assert.equal(h.sync.pending.length, 0); h.sync.stop();
  const r = harness({ send: async () => { throw gone; } });
  const c2 = [], rejected = []; r.sync.subscribe("conflict", (value) => c2.push(value)); r.sync.subscribe("rejected", (value) => rejected.push(value));
  r.sync.enqueue([{ kind: "shape", id: "s-del", op: "create", fields: { id: "s-del" } }]);
  r.sync.start(); r.sockets[0].open(); await tick();
  assert.equal(c2.length, 0); assert.equal(r.sync.paused, false);
  assert.equal(rejected.length, 1); assert.deepEqual(rejected[0].item.ops.map((op) => [op.id, op.op]), [["s-del", "create"]]);
  assert.equal(r.sync.pending.length, 0); r.sync.stop();
}
console.log("Live sync: an edit that crossed a teammate's delete is dropped, the rest saves, the session stays live");
