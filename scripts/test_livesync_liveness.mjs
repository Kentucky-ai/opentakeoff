// lib/liveSync.js liveness: a silent channel is reconnected by the watchdog, an opened channel
// resets the backoff, retries are jittered, and coming back online retries at once.
import assert from "node:assert/strict";
import { createLiveSync, LIVE_WATCHDOG_MS } from "../frontend/src/lib/liveSync.js";

// 2.5 × the server's PING_SECONDS (backend/collab/team/live.py)
assert.equal(LIVE_WATCHDOG_MS, 2.5 * 20 * 1000);

function harness(extra = {}) {
  const sockets = [], retries = [], watches = [];
  let woken = null, id = 0;
  const clock = (list) => [(fn, delay) => { const item = { fn, delay }; list.push(item); return item; }, (item) => { item.cancelled = true; }];
  const [timer, cancelTimer] = clock(retries), [watchTimer, cancelWatch] = clock(watches);
  const sync = createLiveSync({ projectId: "p1", userId: "u1", origin: "https://example.invalid", storage: null,
    uuid: () => `id-${++id}`, send: async () => ({ seq: 1, ops: [] }), onError: () => {},
    websocket: (url) => { const socket = { url, close() { this.closed = true; }, open() { this.onopen(); }, packet(p) { this.onmessage({ data: JSON.stringify(p) }); }, fail() { this.onclose(); } }; sockets.push(socket); return socket; },
    sse: () => { throw new Error("these cases stay on WebSockets"); },
    timer, cancelTimer, watchTimer, cancelWatch, random: () => 0.5, wake: (fn) => { woken = fn; return () => { woken = null; }; }, ...extra });
  const live = (list) => list.filter((item) => !item.cancelled && !item.used);
  const fire = (item) => { item.used = true; item.fn(); };
  return { sync, sockets, retries, watches, live, fire, wake: () => woken?.(), get woken() { return woken; } };
}
const tick = () => new Promise((resolve) => setImmediate(resolve));

{
  // a half-open socket: opened, then silence — the watchdog closes it and reconnects
  const h = harness();
  h.sync.start(); h.sockets[0].open();
  assert.equal(h.live(h.watches).length, 1);
  assert.equal(h.live(h.watches)[0].delay, LIVE_WATCHDOG_MS);
  // every packet (a ping included) re-arms it
  h.sockets[0].packet({ type: "ping", project_id: "p1" }); await tick();
  assert.equal(h.live(h.watches).length, 1);
  assert.equal(h.watches.filter((item) => item.cancelled).length, 1);
  h.fire(h.live(h.watches)[0]);
  assert.equal(h.sync.online, false);
  assert.equal(h.sockets[0].closed, true);
  assert.equal(h.live(h.retries).length, 1);
  h.fire(h.live(h.retries)[0]);
  assert.equal(h.sockets.length, 2);
  h.sync.stop();
  assert.equal(h.live(h.watches).length, 0);
}

{
  // the backoff starts over once a connection opens, instead of carrying a long delay into the next drop
  const h = harness();
  h.sync.start(); h.sockets[0].fail(); h.fire(h.live(h.retries)[0]);
  h.sockets[1].fail(); assert.equal(h.live(h.retries)[0].delay, 2000);
  h.sync.stop();
  const g = harness();
  g.sync.start(); g.sockets[0].open(); g.sockets[0].fail(); g.fire(g.live(g.retries)[0]);
  g.sockets[1].open(); g.sockets[1].fail();
  assert.equal(g.live(g.retries)[0].delay, 1000);
  g.sync.stop();
}

{
  // jitter stays within ±25% of the nominal delay
  for (const [random, delay] of [[0, 750], [1, 1250], [0.5, 1000]]) {
    const h = harness({ random: () => random });
    h.sync.start(); h.sockets[0].fail();
    assert.equal(h.live(h.retries)[0].delay, delay);
    h.sync.stop();
  }
}

{
  // back online / tab visible again: a pending backoff is skipped and the channel reconnects now
  const h = harness();
  h.sync.start();
  h.sockets[0].open(); h.sockets[0].fail();   // an opened socket dropping keeps the WebSocket transport
  assert.equal(h.live(h.retries).length, 1);
  const count = h.sockets.length;
  h.wake();
  assert.equal(h.sockets.length, count + 1);
  assert.equal(h.live(h.retries).length, 0);
  // a wake while connected changes nothing
  h.sockets.at(-1).open(); h.wake();
  assert.equal(h.sockets.length, count + 1);
  h.sync.stop();
  assert.equal(h.woken, null);
}

console.log("Live sync liveness: watchdog, backoff reset on open, jitter and wake-up reconnect passed");
