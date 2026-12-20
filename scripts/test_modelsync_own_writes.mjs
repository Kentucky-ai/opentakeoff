// One person's own saves never conflict, even with two in flight at once (tester 2026-12-15: a single user got
// "The estimate changed while you were editing"). Reproduced in the app: on the way into the Estimate the canvas sent its
// change (no base revision) and the Estimate's bring-in left at the same moment with the revision on screen; the canvas's
// save landed first and the bring-in was refused as stale by the server's whole-model check. lib/modelSync.js ownWrites:
// the project page's next write reads its base once this tab's writes in flight (the canvas's included) have landed.
// Replays the page's wiring (ProjectDetail.jsx) against the real api.js with a fake backend that enforces that check.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { api, onModelRevisions } from "../frontend/src/api.js";
import { ownRevisions, ownWrites, tabModelWrites, versionedEstimateApi } from "../frontend/src/lib/modelSync.js";

const server = { rev: 1, held: [], sent: [] };
function respond(status, body, saved) {
  const headers = new Map(saved ? [["x-model-revs", `p:${saved}`]] : []);
  return { ok: status < 400, status, statusText: "", headers: { get: (k) => headers.get(k.toLowerCase()) ?? null }, json: async () => body };
}
globalThis.fetch = (url, init) => new Promise((resolve) => {
  const body = JSON.parse(init.body || "{}");
  const h = init.headers instanceof Headers ? Object.fromEntries(init.headers.entries()) : Object.fromEntries(Object.entries(init.headers || {}).map(([k, v]) => [k.toLowerCase(), v]));
  const base = body.base_rev !== undefined ? body.base_rev : h["if-match"] !== undefined ? Number(h["if-match"]) : undefined;
  server.sent.push({ url: String(url), base });
  server.held.push(() => {
    // every route here is a whole-model write: a stale base is refused, as check_model_revision does
    if (base !== undefined && base !== server.rev) return resolve(respond(409, { detail: { error: "stale_model_rev", base_rev: base, current_rev: server.rev, message: "The estimate changed while you were editing. Reload it before saving." } }));
    server.rev += 1;
    resolve(respond(200, { ok: true, project_id: "p", rev: server.rev }, server.rev));
  });
});
const flush = async (n = 20) => { for (let i = 0; i < n; i++) await new Promise((r) => setImmediate(r)); };
const answerNext = async () => { for (let i = 0; i < 40 && !server.held.length; i++) await flush(1); assert.ok(server.held.length, "a request is waiting"); server.held.shift()(); await flush(); };

// the page: same refs and rules as ProjectDetail.jsx
const page = { modelRev: 1, own: ownRevisions(), stale: [] };
onModelRevisions((projectId, rev) => { if (projectId === "p") page.own.add(rev); });
const client = (writes) => versionedEstimateApi(api, {
  getRev: () => page.own.advance(page.modelRev), onBusy: () => {}, onConflict: () => assert.fail("no field conflict"),
  onStale: (detail) => page.stale.push(detail), onSaved: () => {}, writes,
});

// 1. what broke: without waiting, the bring-in leaves with the revision on screen while the canvas's send is in flight
{
  const bare = client(null);
  const canvasSend = api.commitCanvas("p", { c1: "fp" });             // the canvas: no base revision
  const bringIn = bare.commitCanvas("p", { c1: "fp" });               // the Estimate, on the way in
  const refused = assert.rejects(bringIn, /changed while you were editing/);
  await flush();
  assert.equal(server.sent.at(-1).base, 1, "the bring-in carries the revision on screen");
  await answerNext(); await canvasSend;                                // the canvas's save lands first: rev 2
  await answerNext();
  await refused;
  assert.equal(page.stale.length, 1, "…and the person is told somebody else changed it: the bug");
  page.stale.length = 0;
}
// 2. the fix: the page's write waits for this tab's writes in flight, then reads its base past them
{
  const guarded = client(tabModelWrites);
  const before = server.sent.length;
  const canvasSend = api.commitCanvas("p", { c1: "fp" });             // rev 2 → 3
  assert.equal(tabModelWrites.pending("p"), 1, "api.js tracks the canvas's send");
  const bringIn = guarded.commitCanvas("p", { c1: "fp" });
  await flush();
  assert.equal(server.sent.length, before + 1, "the bring-in waits for the send in flight");
  await answerNext(); await canvasSend;
  await answerNext();
  assert.equal((await bringIn).rev, 4);
  assert.equal(server.sent.at(-1).base, 3, "its base is the canvas's own save");
  // two quick edits, both issued before either answered: the second's base is the first's save
  const a = guarded.setContainerRounding("p", "job");
  const b = guarded.setAtticStock("p", { requirements: [] });
  await flush();
  assert.equal(server.sent.at(-1).base, 4);
  await answerNext(); await a;
  await answerNext(); await b;
  assert.equal(server.sent.at(-1).base, 5);
  // and an edit right after a canvas send: the same
  const send = api.commitCanvas("p", { c2: "fp" });
  const edit = guarded.setEstimatingRule("p", "pattern_waste", "decision");
  await answerNext(); await send;
  await answerNext(); await edit;
  assert.equal(server.sent.at(-1).base, 7);
  assert.deepEqual(page.stale, [], "none of one's own saves ever reads as a conflict");
  assert.equal(tabModelWrites.pending("p"), 0);
}
// 3. the tracker: a failed write settles too, a write never waits for itself, and a hung one is waited out
{
  const timers = [];
  const w = ownWrites({ limitMs: 50, setTimer: (fn) => { timers.push(fn); return timers.length; }, clearTimer: () => {} });
  let fail; const failing = new Promise((_, reject) => { fail = reject; });
  w.track("p", failing).catch(() => {});
  let done = false; w.settled("p").then(() => { done = true; });
  fail(new Error("refused")); await flush();
  assert.ok(done && w.pending("p") === 0, "a refused write settles the wait");
  w.track("p", new Promise(() => {}));                                 // never answers
  let out = false; w.settled("p").then(() => { out = true; });
  await flush(); assert.equal(out, false);
  timers.at(-1)(); await flush();
  assert.equal(out, true, "a write that never answers holds the next one only up to the limit");
  assert.equal(await w.settled("q"), undefined, "nothing in flight: no wait");
}
const detail = readFileSync(new URL("../frontend/src/pages/ProjectDetail.jsx", import.meta.url), "utf8");
assert.match(detail, /writes: tabModelWrites,/, "the project page's writes wait for this tab's own");
const apiSrc = readFileSync(new URL("../frontend/src/api.js", import.meta.url), "utf8");
assert.match(apiSrc, /export const api = trackedEstimateWrites\(makeApi\(\)\);/);
console.log("modelSync own writes: a canvas send and the bring-in, two quick edits, an edit after a send — never a conflict");
