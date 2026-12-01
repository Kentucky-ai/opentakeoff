// #43 regression: an estimator's own consecutive edits must never refuse each other.
//
// Replays the page's wiring (ProjectDetail.jsx) against the real api.js + modelSync.js with a
// fake backend that enforces the server's whole-model stale check and answers with the
// X-Model-Revs header the backend now sends. The sequence is the one that broke: focus box A,
// change it, TAB to box B before A's save answers, then change B.
import assert from "node:assert/strict";
import { api, onModelRevisions } from "../frontend/src/api.js";
import { incomingModel, ownRevisions, refreshAction, versionedEstimateApi } from "../frontend/src/lib/modelSync.js";

// ── fake backend: one project "p", whole-model writes refuse a stale base_rev ──
const server = { rev: 1, updatedBy: "Robin", held: [] };
function respond(status, body, saved) {
  const headers = new Map(saved ? [["x-model-revs", `p:${saved}`]] : []);
  return { ok: status < 400, status, statusText: "", headers: { get: (k) => headers.get(k.toLowerCase()) ?? null },
    json: async () => body };
}
globalThis.fetch = (url, init) => new Promise((resolve) => {
  const body = JSON.parse(init.body || "{}");
  const answer = () => {
    // whole-model routes refuse any stale base; /edit is a field-level decision (own edits never conflict)
    if (!url.endsWith("/edit") && body.base_rev !== undefined && body.base_rev !== server.rev) {
      return resolve(respond(409, { detail: { error: "stale_model_rev", base_rev: body.base_rev, current_rev: server.rev } }));
    }
    server.rev += 1;
    resolve(respond(200, { project_id: "p", rev: server.rev, updated_by: "Robin" }, server.rev));
  };
  server.held.push(answer);   // the test decides when each save answers
});
const flush = () => new Promise((resolve) => setImmediate(resolve));
async function answerNext() {
  for (let i = 0; i < 20 && !server.held.length; i++) await flush();   // authedFetch resolves its headers first
  server.held.shift()();
  for (let i = 0; i < 5; i++) await flush();
}

// ── the page: same refs and rules as ProjectDetail.jsx ──
const page = { modelRev: 1, focusRev: null, drafting: false, banner: null, own: ownRevisions() };
onModelRevisions((projectId, rev) => {
  if (projectId !== "p") return;
  page.own.add(rev);
  if (page.focusRev !== null) page.focusRev = page.own.advance(page.focusRev);
});
const setModel = (next) => {
  const action = incomingModel({ localRev: page.modelRev, rev: next.rev, own: page.own, drafting: page.drafting });
  if (action === "banner") page.banner = next.updated_by;
  if (action === "apply") page.modelRev = next.rev;
};
const focus = () => { page.focusRev = page.own.advance(page.modelRev); page.drafting = true; };
const blur = () => { page.focusRev = null; page.drafting = false; };
const client = versionedEstimateApi(api, {
  getRev: () => page.focusRev ?? page.own.advance(page.modelRev),
  onBusy: () => {}, onConflict: () => assert.fail("no field conflict expected"),
  onStale: (detail) => assert.fail(`own edit refused as stale: ${JSON.stringify(detail)}`),
  onSaved: (result) => setModel(result),
});

// focus A (container rounding), change it; blur fires the save, then focus lands on B
focus();
const first = client.setContainerRounding("p", "job");
blur();
focus();                                   // B's baseline is captured BEFORE A's save answers
assert.equal(page.focusRev, 1);
await answerNext();                        // A's save answers rev 2 while B has focus
await first;
assert.equal(page.banner, null, "our own save must not read as 'Updated by <yourself>'");
assert.equal(page.modelRev, 2, "the response to our own write is applied");
assert.equal(page.focusRev, 2, "the open draft's baseline moved past our own save");
// change B (attic stock — a whole-model write that refuses any stale base)
const second = client.setAtticStock("p", { requirements: [] });
blur();
await answerNext();
await second;
assert.equal(page.modelRev, 3);

// two saves in flight from this tab at once: both revisions are ours
focus();
const a = client.setContainerRounding("p", "per_line");
const b = client.edit("p", "notes", { fields: { notes: "x" } });
await answerNext(); await answerNext();
await Promise.all([a, b]);
assert.equal(page.banner, null);
assert.equal(page.focusRev, 5);
blur();

// ── somebody else: same person through the assistant / an agent / a second tab ──
server.rev += 1;                           // rev 6, made by no request of this tab
const remote = { rev: server.rev, updated_by: "Robin" };   // SAME name as this tab's user
const state = { localRev: page.modelRev, remote, own: page.own, focused: false, busy: false, visible: true };
assert.equal(refreshAction(state), "refresh", "a same-name write from another surface refreshes an idle page");
assert.equal(refreshAction({ ...state, focused: true }), "banner", "…and banners an open draft");
focus();
setModel({ project_id: "p", rev: 6, updated_by: "Robin" });
assert.equal(page.banner, "Robin", "a foreign revision never silently replaces an open draft");
assert.equal(page.modelRev, 5);
blur();
// a poll that sees only this tab's own saves applies them, focused or not, never a banner
const ownOnly = ownRevisions(); ownOnly.add(7); ownOnly.add(8);
assert.equal(refreshAction({ localRev: 6, remote: { rev: 8, updated_by: "Robin" }, own: ownOnly, focused: true, busy: false, visible: true }), "refresh");
assert.equal(incomingModel({ localRev: 6, rev: 8, own: ownOnly, drafting: true }), "apply");
assert.equal(incomingModel({ localRev: 6, rev: 9, own: ownOnly, drafting: true }), "banner");
assert.equal(incomingModel({ localRev: 6, rev: 5, own: ownOnly, drafting: false }), "ignore");
console.log("modelSync own revisions: tab-between-fields saves advance, out-of-order own saves, same-name foreign writes still refresh");
