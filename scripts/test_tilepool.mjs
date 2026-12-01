// lib/tilePool.js settles every promise it hands out: a crashed worker rejects what waits on it
// and is replaced, cancel/dispose reject instead of leaving awaiting paints hung.
import assert from "node:assert/strict";

const made = [];
globalThis.Worker = class FakeWorker {
  constructor() { this.sent = []; this.terminated = false; made.push(this); }
  postMessage(msg) { this.sent.push(msg); }
  terminate() { this.terminated = true; }
};
const { createTilePool } = await import("../frontend/src/lib/tilePool.js");
const flush = () => new Promise((r) => setTimeout(r, 0));
const settle = (p) => p.then((v) => ({ ok: v }), (e) => ({ err: e }));

{
  const pool = createTilePool(1);
  const open = settle(pool.openSheet("a.pdf", 1, new ArrayBuffer(4)));
  const tile = settle(pool.requestTile({ sheetKey: "a.pdf", scale: 1, rect: { x: 0, y: 0, w: 1, h: 1 } }).promise);
  const w = made.at(-1);
  w.onerror({ message: "boom" });
  assert.equal((await open).err.message, "boom");
  assert.equal((await tile).err.message, "boom");
  assert.equal(w.terminated, true);
  // the next request starts a fresh worker, and the sheet can be opened again
  pool.openSheet("a.pdf", 1, new ArrayBuffer(4)).catch(() => {});
  await flush();
  assert.notEqual(made.at(-1), w);
  assert.equal(made.at(-1).sent[0].type, "openSheet");
  pool.dispose();
}

{
  const pool = createTilePool(1);
  const req = pool.requestTile({ sheetKey: "b.pdf", scale: 1, rect: { x: 0, y: 0, w: 1, h: 1 } });
  req.cancel();
  const cancelled = await settle(req.promise);
  assert.equal(cancelled.err.name, "RenderingCancelledException");
  assert.match(cancelled.err.message, /Rendering cancelled/);
  assert.equal(made.at(-1).sent.at(-1).type, "cancel");
  // a tile that lands after its cancel is closed, not leaked
  let closed = false;
  made.at(-1).onmessage({ data: { type: "tile", reqId: req.reqId, bitmap: { close() { closed = true; } } } });
  assert.equal(closed, true);

  const open = settle(pool.openSheet("b.pdf", 1, new ArrayBuffer(4)));
  const pendingTile = settle(pool.requestTile({ sheetKey: "b.pdf", scale: 1, rect: { x: 0, y: 0, w: 1, h: 1 } }).promise);
  pool.dispose();
  assert.match((await open).err.message, /disposed/);
  assert.match((await pendingTile).err.message, /disposed/);
  assert.match((await settle(pool.requestTile({ sheetKey: "b.pdf", scale: 1, rect: {} }).promise)).err.message, /disposed/);
}

{
  // a failed open is forgotten, so a retry really re-sends to the worker
  const pool = createTilePool(1);
  const first = settle(pool.openSheet("c.pdf", 1, new ArrayBuffer(4)));
  await flush();
  const w = made.at(-1);
  w.onmessage({ data: { type: "sheetError", sheetKey: "c.pdf", message: "Invalid PDF" } });
  assert.equal((await first).err.message, "Invalid PDF");
  pool.openSheet("c.pdf", 1, new ArrayBuffer(4)).catch(() => {});
  await flush();
  assert.equal(w.sent.filter((m) => m.type === "openSheet").length, 2);
  assert.equal(w.sent.at(-1).data.byteLength, 4);   // the failed parse is not assumed held
  pool.dispose();
}

{
  // a second page of a file this worker holds is opened without the bytes; if the worker dropped
  // the parse meanwhile it asks, and the bytes go then
  const pool = createTilePool(1);
  let fetched = 0;
  const bytes = () => { fetched++; return Promise.resolve(new ArrayBuffer(4)); };
  pool.openSheet("d.pdf", 1, bytes, "d@1");
  await flush();
  const w = made.at(-1);
  assert.equal(w.sent.at(-1).data.byteLength, 4);
  w.onmessage({ data: { type: "sheetReady", sheetKey: "d.pdf" } });
  const second = settle(pool.openSheet("d.pdf#2", 2, bytes, "d@1"));
  await flush();
  assert.equal(w.sent.at(-1).data, null);
  assert.equal(fetched, 1);
  w.onmessage({ data: { type: "sheetError", sheetKey: "d.pdf#2", message: "document not held", needData: true } });
  await flush();
  assert.equal(fetched, 2);
  assert.equal(w.sent.at(-1).data.byteLength, 4);
  w.onmessage({ data: { type: "sheetReady", sheetKey: "d.pdf#2" } });
  assert.ok((await second).ok === undefined && !(await second).err);

  // an encode request hands back the PNG after the tile; a cancelled one resolves null
  const req = pool.requestTile({ sheetKey: "d.pdf", scale: 1, rect: { x: 0, y: 0, w: 1, h: 1 }, encode: true });
  assert.equal(w.sent.at(-1).encode, true);
  w.onmessage({ data: { type: "tile", reqId: req.reqId, w: 1, h: 1, bitmap: {} } });
  w.onmessage({ data: { type: "tileBlob", reqId: req.reqId, blob: { size: 9 } } });
  assert.equal((await req.blob).size, 9);
  const gone = pool.requestTile({ sheetKey: "d.pdf", scale: 1, rect: { x: 0, y: 0, w: 1, h: 1 }, encode: true });
  gone.promise.catch(() => {});
  gone.cancel();
  assert.equal(await gone.blob, null);
  pool.dispose();
}

console.log("tilePool ok");
