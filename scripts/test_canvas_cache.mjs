// Returning to a sheet is instant: lib/tileCompositor.js keeps recent sheets open in the worker
// pool and their finished bases as bitmaps, and lib/canvasSession.js keeps one project's session
// across canvas mounts (live 2026-10-19: every return to the canvas re-downloaded, re-parsed and
// re-rasterized the set).
import assert from "node:assert/strict";

const made = [];
globalThis.Worker = class FakeWorker {
  constructor() { this.sent = []; made.push(this); }
  postMessage(msg) {
    this.sent.push(msg);
    // answer like pdfTile.worker.js: open succeeds, a render returns a bitmap of the rect
    queueMicrotask(() => {
      if (msg.type === "openSheet") this.onmessage({ data: { type: "sheetReady", sheetKey: msg.sheetKey } });
      if (msg.type === "renderTile") {
        const bitmap = { width: msg.rect.w, height: msg.rect.h, closed: false, close() { this.closed = true; } };
        this.onmessage({ data: { type: "tile", reqId: msg.reqId, sheetKey: msg.sheetKey, w: msg.rect.w, h: msg.rect.h, bitmap } });
        if (msg.encode) this.onmessage({ data: { type: "tileBlob", reqId: msg.reqId, blob: { size: 1000, w: msg.rect.w, h: msg.rect.h } } });
      }
    });
  }
  terminate() {}
};
// the packed tier decodes a PNG: the fake "blob" decodes to a bitmap of its size
globalThis.createImageBitmap = async (src, opts) => ({
  width: opts?.resizeWidth ?? src.w ?? src.width, height: opts?.resizeHeight ?? src.h ?? src.height, closed: false, close() { this.closed = true; },
});
const sent = (type) => made.flatMap((w) => w.sent.filter((m) => m.type === type));
const canvas = () => ({ width: 0, height: 0, drawn: [], getContext() { const c = this; return { drawImage(b) { c.drawn.push(b); } }; } });

const { createTileCompositor } = await import("../frontend/src/lib/tileCompositor.js");
const comp = createTileCompositor();
const bytes = Promise.resolve(new Uint8Array(8));
const settle = () => new Promise((r) => setTimeout(r, 0));   // the sharp pass runs behind paintBase

comp.openSheet("A.pdf#1", 1, bytes, 3000, 2000, "A.pdf@s1");
const first = canvas();
await comp.paintBase(first, "A.pdf#1", 3000, 2000, false);
// paintBase resolves with the screen-size preview up (long edge 1800), not after the sharp pass
assert.equal(first.width, 1800);
await settle();
assert.equal(first.width, 3000);
const firstRenders = sent("renderTile").length;
assert.ok(firstRenders >= 1);
assert.equal(sent("openSheet").length, 1);
assert.equal(sent("openSheet")[0].docKey, "A.pdf@s1");

// another sheet, then back: no re-open, no re-render — the cached base paints
comp.resetAll();
comp.openSheet("A.pdf#2", 2, bytes, 3000, 2000, "A.pdf@s1");
await comp.paintBase(canvas(), "A.pdf#2", 3000, 2000, false);
await settle();
comp.resetAll();
const before = sent("renderTile").length;
comp.openSheet("A.pdf#1", 1, bytes, 3000, 2000, "A.pdf@s1");
const back = canvas();
await comp.paintBase(back, "A.pdf#1", 3000, 2000, false);
assert.equal(sent("renderTile").length, before);
assert.equal(sent("openSheet").length, 2);
assert.equal(back.drawn.length, 1);
assert.equal(back.drawn[0].closed, false);
assert.equal(sent("closeSheet").length, 0);

// dark mode is its own render
await comp.paintBase(canvas(), "A.pdf#1", 3000, 2000, true);
await settle();
assert.ok(sent("renderTile").length > before);

// a re-uploaded file (new sha) reopens and re-renders
comp.resetAll();
const n = sent("renderTile").length;
comp.openSheet("A.pdf#1", 1, bytes, 3000, 2000, "A.pdf@s2");
await comp.paintBase(canvas(), "A.pdf#1", 3000, 2000, false);
await settle();
assert.equal(sent("closeSheet").length, 1);
assert.equal(sent("openSheet").length, 3);
assert.ok(sent("renderTile").length > n);

// only the last few sheets stay open, and never the current group's
comp.resetAll();
for (let p = 1; p <= 12; p++) comp.openSheet(`B.pdf#${p}`, p, bytes, 100, 100, "B.pdf@s1");
await new Promise((r) => setTimeout(r, 0));
assert.equal(sent("closeSheet").length, 1 + 2);   // A#2 and A#1 evicted; all 12 of B are the current group
comp.resetAll();
comp.openSheet("C.pdf#1", 1, bytes, 100, 100, "C.pdf@s1");
assert.equal(sent("closeSheet").length, 3 + 5);   // down to 8 open

// a sheet evicted before its bytes arrived is never sent to a worker
comp.resetAll();
let land;
const slow = new Promise((r) => { land = r; });
comp.openSheet("D.pdf#1", 1, slow, 100, 100, "D.pdf@s1");
comp.resetAll();
for (let p = 2; p <= 10; p++) comp.openSheet(`D.pdf#${p}`, p, bytes, 100, 100, "D.pdf@s1");
land(new Uint8Array(8));
await new Promise((r) => setTimeout(r, 0));
assert.equal(sent("openSheet").filter((m) => m.sheetKey === "D.pdf#1").length, 0);
comp.dispose();

// a sheet whose sharp base left the cache still comes back at once from its preview, then sharpens
{
  const c2 = createTileCompositor();
  c2.openSheet("E.pdf#1", 1, bytes, 3000, 2000, "E.pdf@s1");
  await c2.paintBase(canvas(), "E.pdf#1", 3000, 2000, false);
  c2.resetAll();                                  // left before the sharp pass ran
  const r0 = sent("renderTile").length;
  c2.openSheet("E.pdf#1", 1, bytes, 3000, 2000, "E.pdf@s1");
  const again = canvas();
  await c2.paintBase(again, "E.pdf#1", 3000, 2000, false);
  assert.equal(again.width, 1800);                // the preview, painted with no render
  await settle();
  assert.equal(sent("renderTile").length, r0 + 1); // only the sharp pass
  assert.equal(again.width, 3000);

  // warming: the next page gets a sharp base packed (and a preview from it), the rest a preview
  const dims = () => Promise.resolve({ w: 3000, h: 2000 });
  await c2.warm([
    { sheetKey: "E.pdf#2", pageNum: 2, dataPromise: bytes, docKey: "E.pdf@s1", dims, sharp: true },
    { sheetKey: "E.pdf#3", pageNum: 3, dataPromise: bytes, docKey: "E.pdf@s1", dims, sharp: false },
  ], false);
  await settle();
  const r1 = sent("renderTile").length;
  // the sharp neighbour paints from its preview, then its packed PNG — no render at all
  c2.resetAll();
  c2.openSheet("E.pdf#2", 2, bytes, 3000, 2000, "E.pdf@s1");
  const next = canvas();
  await c2.paintBase(next, "E.pdf#2", 3000, 2000, false);
  assert.equal(next.drawn[0].width, 1800);
  await settle();
  assert.equal(next.width, 3000);
  assert.equal(sent("renderTile").length, r1);
  // the preview-warmed page paints its preview at once and renders only its sharp pass
  c2.resetAll();
  c2.openSheet("E.pdf#3", 3, bytes, 3000, 2000, "E.pdf@s1");
  const third = canvas();
  await c2.paintBase(third, "E.pdf#3", 3000, 2000, false);
  assert.equal(third.width, 1800);
  await settle();
  assert.equal(sent("renderTile").length, r1 + 1);

  // a sheet whose raw sharp base was evicted comes back sharp from its PNG with no render
  c2.resetAll();
  for (let p = 10; p < 20; p++) {
    c2.openSheet(`F.pdf#${p}`, p, bytes, 3000, 2000, "F.pdf@s1");
    await c2.paintBase(canvas(), `F.pdf#${p}`, 3000, 2000, false);
    await settle();
    c2.resetAll();
  }
  const r2 = sent("renderTile").length;
  c2.openSheet("F.pdf#10", 10, bytes, 3000, 2000, "F.pdf@s1");
  const old = canvas();
  await c2.paintBase(old, "F.pdf#10", 3000, 2000, false);
  await settle();
  assert.equal(old.width, 3000);
  assert.equal(sent("renderTile").length, r2);

  // a second page of an open file is opened without re-sending the file's bytes
  const opens = sent("openSheet").filter((m) => m.docKey === "F.pdf@s1");
  assert.ok(opens.some((m) => m.data === null));
  c2.dispose();
}

// the session survives a canvas unmount and is the same object on return; another project replaces it
const { canvasSession, holdCanvasSession, releaseCanvasSession } = await import("../frontend/src/lib/canvasSession.js");
const s1 = canvasSession("p1");
holdCanvasSession(s1);
s1.bytes.set("x", 1);
releaseCanvasSession(s1);
assert.equal(canvasSession("p1"), s1);
assert.equal(s1.bytes.get("x"), 1);
holdCanvasSession(s1);
const s2 = canvasSession("p2");
assert.notEqual(s2, s1);
assert.equal(s1.bytes.size, 0);
releaseCanvasSession(s2);
holdCanvasSession(canvasSession("p2"));

console.log("canvas cache ok");
