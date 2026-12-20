// W1: work done less than a second before a reload or a window close was lost (drawn shapes, counts, scale and units).
// The canvas saves 700 ms after the last edit (debounced), and a reload or close inside that wait dropped the save. Every
// pending save now goes out when the page hides (visibilitychange → hidden), on pagehide and on beforeunload, and the
// desktop shell asks the page to flush and waits before it closes the window (lib/unloadFlush.js,
// pages/TakeoffCanvas.jsx, desktop/src-tauri/src/close.rs). A scale change was also lost a few seconds after it was
// made: a send to the estimate built its payload before the change and saved it after, over it (lib/payloadEpoch.js
// payloadOlderThanSent).
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createUnloadFlush, flushPlan, keepaliveFits, KEEPALIVE_MAX_BYTES } from "../frontend/src/lib/unloadFlush.js";
import { stampPayloadEpoch, stampPayloadSeq, payloadSeq, payloadOlderThanSent } from "../frontend/src/lib/payloadEpoch.js";

let pass = 0;
const tests = [];
const t = (name, fn) => tests.push([name, fn]);
const src = (p) => readFileSync(new URL(`../${p}`, import.meta.url), "utf8");

// a window and a document that fire what the test says
function page() {
  const listeners = new Map();
  const target = {
    addEventListener: (type, fn) => { if (!listeners.has(type)) listeners.set(type, new Set()); listeners.get(type).add(fn); },
    removeEventListener: (type, fn) => listeners.get(type)?.delete(fn),
    fire: (type, event = {}) => { for (const fn of [...(listeners.get(type) || [])]) fn({ type, ...event }); },
    count: (type) => listeners.get(type)?.size || 0,
  };
  const doc = { visibilityState: "visible", ...target };
  return { target, doc, listeners };
}

t("a pending save goes out when the page hides, on pagehide and on beforeunload", async () => {
  for (const [what, fire] of [
    ["visibilitychange → hidden", (p) => { p.doc.visibilityState = "hidden"; p.doc.fire("visibilitychange"); }],
    ["pagehide", (p) => p.target.fire("pagehide")],
    ["beforeunload", (p) => p.target.fire("beforeunload")],
  ]) {
    const p = page();
    const flush = createUnloadFlush({ target: p.target, doc: p.doc });
    flush.install();
    const reasons = [];
    flush.register("canvas", (reason) => { reasons.push(reason); });
    fire(p);
    assert.equal(reasons.length, 1, `${what} flushed the pending save`);
  }
});

t("a page that becomes visible again flushes nothing", () => {
  const p = page();
  const flush = createUnloadFlush({ target: p.target, doc: p.doc });
  flush.install();
  let n = 0;
  flush.register("canvas", () => { n++; });
  p.doc.visibilityState = "visible"; p.doc.fire("visibilitychange");
  assert.equal(n, 0);
});

t("install is once; an unregistered saver is not flushed; one that throws does not stop the others", async () => {
  const p = page();
  const flush = createUnloadFlush({ target: p.target, doc: p.doc });
  flush.install(); flush.install();
  assert.equal(p.target.count("pagehide"), 1);
  const ran = [];
  const off = flush.register("a", () => ran.push("a"));
  flush.register("b", () => { throw new Error("boom"); });
  flush.register("c", async () => { await null; ran.push("c"); });
  off();
  await flush.flushAll("desktop-close");
  assert.deepEqual(ran, ["c"]);
});

t("flushAll waits for every saver to finish (the desktop close waits on it)", async () => {
  const p = page();
  const flush = createUnloadFlush({ target: p.target, doc: p.doc });
  let landed = false;
  flush.register("canvas", () => new Promise((r) => setTimeout(() => { landed = true; r("saved"); }, 20)));
  await flush.flushAll("desktop-close");
  assert.equal(landed, true);
  assert.equal(flush.closing, false);
  flush.markClosing();
  assert.equal(flush.closing, true);
});

t("flushPlan: nothing unsaved, nothing to send", () => {
  assert.deepEqual(flushPlan({ latest: null, pending: true, saveState: "saving", reason: "pagehide" }), { action: "none" });
  assert.deepEqual(flushPlan({ latest: {}, pending: false, saveState: "saved", reason: "pagehide" }), { action: "none" });
});

t("flushPlan: an edit still in its 700 ms wait is saved now", () => {
  const latest = {};
  assert.deepEqual(flushPlan({ latest, pending: true, saveState: "saving", reason: "hidden" }), { action: "save" });
  assert.deepEqual(flushPlan({ latest, pending: true, saveState: "saving", reason: "pagehide" }), { action: "save" });
  // a failed save waiting on its retry goes too
  assert.deepEqual(flushPlan({ latest, pending: false, saveState: "error", reason: "pagehide" }), { action: "save" });
});

t("flushPlan: the latest payload already sent is not sent twice", () => {
  const latest = {};
  assert.deepEqual(flushPlan({ latest, pending: false, saveState: "saving", sent: { payload: latest, id: "a", done: false }, reason: "pagehide" }), { action: "none" });
});

t("flushPlan: leaving while an older save is in the air sends the latest at once, after that save", () => {
  const latest = {}, older = {};
  const sent = { payload: older, id: "save-1", done: false };
  // the page is going: a save queued behind the one in the air would never be sent
  assert.deepEqual(flushPlan({ latest, pending: true, saveState: "saving", sent, reason: "pagehide" }), { action: "jump", afterSave: "save-1" });
  assert.deepEqual(flushPlan({ latest, pending: true, saveState: "saving", sent, reason: "beforeunload" }), { action: "jump", afterSave: "save-1" });
  // the page stays (a hidden tab, the desktop close that waits): the ordinary queue sends it after the one in the air
  assert.deepEqual(flushPlan({ latest, pending: true, saveState: "saving", sent, reason: "hidden" }), { action: "save" });
  assert.deepEqual(flushPlan({ latest, pending: true, saveState: "saving", sent, reason: "desktop-close" }), { action: "save" });
  // queued behind the save in the air: the page that stays lets the queue send it; the page that goes cannot wait
  assert.deepEqual(flushPlan({ latest, queued: true, saveState: "saving", sent, reason: "desktop-close" }), { action: "none" });
  assert.deepEqual(flushPlan({ latest, queued: true, saveState: "saving", sent, reason: "pagehide" }), { action: "jump", afterSave: "save-1" });
  // that save already landed: nothing to jump
  assert.deepEqual(flushPlan({ latest, pending: true, saveState: "saving", sent: { ...sent, done: true }, reason: "pagehide" }), { action: "save" });
});

t("keepalive takes a body under the browser's 64 KB budget, counted in bytes", () => {
  assert.ok(KEEPALIVE_MAX_BYTES < 64 * 1024);
  assert.equal(keepaliveFits(JSON.stringify({ shapes: [] })), true);
  assert.equal(keepaliveFits("x".repeat(KEEPALIVE_MAX_BYTES)), true);
  assert.equal(keepaliveFits("x".repeat(KEEPALIVE_MAX_BYTES + 1)), false);
  // 3 bytes each in UTF-8: fits in characters, not in bytes
  assert.equal(keepaliveFits("€".repeat(Math.ceil(KEEPALIVE_MAX_BYTES / 2))), false);
});

t("a payload built before one already sent is stale (the send's save over a scale change)", () => {
  const beforeScale = stampPayloadSeq({ sheets: [{ sheet_id: "A101.pdf", units_per_px: 1 }] }, 4);
  const withScale = stampPayloadSeq({ sheets: [{ sheet_id: "A101.pdf", units_per_px: 0.0278 }] }, 7);
  assert.equal(payloadSeq(withScale), 7);
  assert.equal(payloadOlderThanSent(withScale, 4), false);
  assert.equal(payloadOlderThanSent(beforeScale, 7), true);
  assert.equal(payloadOlderThanSent(withScale, 7), false, "the same payload again (a retry) is not stale");
  assert.equal(payloadOlderThanSent({}, 7), false, "an unstamped payload is never stale");
  // buildPayload stamps both at once
  assert.equal(payloadSeq(stampPayloadEpoch({}, 2, 9)), 9);
  // the stamp never reaches the wire
  assert.deepEqual(Object.keys(withScale), ["sheets"]);
});

t("the canvas, the API and the desktop shell are wired to it", () => {
  const canvas = src("frontend/src/pages/TakeoffCanvas.jsx");
  assert.match(canvas, /unloadFlush\.register\(/, "the canvas registers its pending save");
  assert.match(canvas, /flushPlan\(/, "the canvas decides with flushPlan");
  assert.match(canvas, /after_save/, "a jump save names the save in the air");
  assert.match(canvas, /payloadOlderThanSent\(/, "a stale payload is rebuilt, never saved over a newer one");
  const api = src("frontend/src/api.js");
  assert.match(api, /putAnnotations: \(id, body, \{ keepalive/, "putAnnotations takes keepalive");
  assert.match(api, /keepaliveFits\(/);
  const flushLib = src("frontend/src/lib/unloadFlush.js");
  assert.match(flushLib, /__otpFlushSaves/, "the desktop shell's hook");
  const shell = src("desktop/src-tauri/src/shell.rs");
  assert.match(shell, /CloseRequested/, "the window close waits for the flush");
  assert.match(shell, /flush_page\(/);
  const close = src("desktop/src-tauri/src/close.rs");
  assert.match(close, /__otpFlushSaves/);
  const main = src("backend/main.py");
  assert.match(main, /after_save/, "the server takes a save that follows this tab's own save in the air");
});

for (const [name, fn] of tests) { await fn(); pass++; console.log("ok  " + name); }
console.log(`\n${pass} passed`);
