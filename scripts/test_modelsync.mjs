import assert from "node:assert/strict";
import { conflictList, conflictRetryArgs, estimateWriteArgs, modelFromWrite, ownRevisions, refreshAction, versionedEstimateApi } from "../frontend/src/lib/modelSync.js";
import { api } from "../frontend/src/api.js";

const state = { localRev: 7, remote: { rev: 8, updated_by: "Dana" }, own: ownRevisions(), focused: false, busy: false, visible: true };
assert.equal(refreshAction(state), "refresh");
assert.equal(refreshAction({ ...state, focused: true }), "banner");
for (const patch of [{ visible: false }, { busy: true }, { localRev: 8 }]) {
  assert.equal(refreshAction({ ...state, ...patch }), "none");
}
// this tab's own save (named in X-Model-Revs) applies without a banner even mid-draft
const mine = ownRevisions(); mine.add(8);
assert.equal(refreshAction({ ...state, own: mine, focused: true }), "refresh");
const error = Object.assign(new Error("Conflict"), { status: 409, detail: {
  error: "field_conflict", current_rev: 9,
  conflicts: [{ field: "qty", yours: 5, theirs: 3, changed_by: "Dana" }, { field: "unit_cost", yours: 12, theirs: 8, changed_by: "Dana" }],
} });
assert.equal(conflictList(error).length, 2);
assert.deepEqual(conflictList({ ...error, status: 500 }), []);
assert.deepEqual(conflictList({ status: 409, detail: { error: "stale_model_rev" } }), []);

const args = ["project", "addon_update", { id: "a", fields: { qty: 5, unit_cost: 12, label: "Tile" } }];
const retry = conflictRetryArgs("edit", args, error.detail.conflicts, ["theirs", "mine"]);
assert.deepEqual(retry[2].fields, { qty: 3, unit_cost: 12, label: "Tile" });
assert.equal(args[2].fields.qty, 5);
const margins = conflictRetryArgs("edit", ["p", "margin", { fields: { margin_pct: 15 } }],
  [{ field: "labor_margin_pct", theirs: 10 }], ["theirs"]);
assert.deepEqual(margins[2].fields, { labor_margin_pct: 10, material_margin_pct: 15 });
assert.deepEqual(conflictRetryArgs("edit", ["p", "travel", { fields: { travel: { miles: 5 } } }],
  [{ field: "travel.miles", theirs: 8 }], ["theirs"])[2].fields, { travel: { miles: 8 } });

let resolveConflict, busy = 0, baseline = 7, saved = 0;
const calls = [];
const client = versionedEstimateApi({ edit: async (...values) => {
  calls.push(values);
  if (calls.length === 1) throw error;
  return { rev: 10 };
} }, {
  getRev: () => baseline, onBusy: (delta) => { busy += delta; }, onStale: () => {},
  onConflict: () => new Promise((resolve) => { resolveConflict = resolve; }),
  onSaved: () => { saved++; },
});
const pending = client.edit(...args);
await new Promise((resolve) => setImmediate(resolve));
assert.equal(calls.length, 1); // no retry until someone explicitly resolves it
assert.equal(busy, 1);
baseline = 25; // an unrelated observation must not replace the conflict's explicit revision
args[2].fields.qty = 99; // retry the captured edit, not later keystrokes
resolveConflict(["theirs", "mine"]);
await pending;
assert.equal(calls[0][3], 7);
assert.equal(calls[1][3], 9);
assert.equal(calls[1][2].fields.qty, 3);
assert.equal(saved, 1);
assert.equal(busy, 0);

for (const choices of [null, ["theirs", "theirs"]]) {
  let attempts = 0;
  const cancel = versionedEstimateApi({ edit: async () => { attempts++; throw error; } }, {
    getRev: () => 7, onBusy: () => {}, onStale: () => {}, onSaved: () => assert.fail("saved cancellation"),
    onConflict: async () => choices,
  });
  await assert.rejects(cancel.edit(...args), (e) => e.cancelled);
  assert.equal(attempts, 1);
}
let stale = null;
const rejected = Object.assign(new Error("Stale"), { status: 409, detail: { error: "stale_model_rev", current_rev: 20 } });
const staleClient = versionedEstimateApi({ edit: async () => { throw rejected; } }, {
  getRev: () => 7, onBusy: () => {}, onStale: (detail) => { stale = detail; }, onSaved: () => {},
  onConflict: () => assert.fail("whole-model conflict was retried"),
});
await assert.rejects(staleClient.edit(...args), (e) => e === rejected);
assert.equal(stale.current_rev, 20);

// Exercise the real API signatures, including header-only and optional arguments.
const requests = [];
// usage events (track() → POST /api/app/activity) are not estimate API calls
globalThis.fetch = async (url, init) => { if (!String(url).includes("/api/app/activity")) requests.push({ url, init }); return { ok: true, status: 200, json: async () => ({ rev: 4 }) }; };
const samples = {
  edit: ["p", "addon_update", { id: "a", fields: { qty: 5 } }], createRfi: ["p", { title: "Check tile" }],
  resolveRfi: ["p", "r", {}], deleteRfi: ["p", "r"], setScopeMeasure: ["p", "s", { area_sf: 50 }],
  setContainerRounding: ["p", "job"], setAtticStock: ["p", {}], setEstimatingRule: ["p", "waste", "job"],
  updateGeneral: ["p", {}], upsertAlternate: ["p", {}], answerQuestion: ["p", "q", {}],
  raiseQuestion: ["p", {}], deleteQuestion: ["p", "q"], buildEstimate: ["p"], travelDistance: ["p"],
  buildRfq: ["p"], patchRfq: ["p", {}], siteWalk: ["p"], exportVersion: ["p"],
  applyTemplate: ["p", "t"], estimateTemplateApply: ["p", "t"], mergeScope: ["p", "s", ["old"]], commitCanvas: ["p"],
};
const real = versionedEstimateApi(api, { getRev: () => 3, onBusy: () => {}, onConflict: () => {}, onStale: () => {}, onSaved: () => {} });
for (const name of Object.keys(estimateWriteArgs)) {
  await real[name](...samples[name]);
  const { init } = requests.at(-1);
  assert.equal(JSON.parse(init.body || "{}").base_rev ?? Number(init.headers["If-Match"]), 3, name);
  await api[name](...samples[name]);
  const legacy = requests.at(-1).init;
  assert.equal(JSON.parse(legacy.body || "{}").base_rev, undefined, name);
  assert.equal(legacy.headers["If-Match"], undefined, name);
}
// a submitted bid answers 423; the confirmed resend (locked_ok) keeps the same revision
globalThis.window = { confirm: () => true };
for (const [name, args] of [["edit", samples.edit], ["deleteRfi", samples.deleteRfi], ["setAtticStock", samples.setAtticStock]]) {
  const sent = [];
  globalThis.fetch = async (url, init) => {
    sent.push({ url, init });
    return sent.length === 1
      ? { ok: false, status: 423, statusText: "Locked", headers: { get: () => null }, json: async () => ({ detail: { code: "bid_locked" } }) }
      : { ok: true, status: 200, json: async () => ({ rev: 4 }) };
  };
  await real[name](...args);
  assert.equal(sent.length, 2, name);
  for (const { url, init } of sent) {
    const rev = init.method === "DELETE" ? Number(init.headers["If-Match"]) : JSON.parse(init.body).base_rev;
    assert.equal(rev, 3, `${name} keeps the revision on ${url}`);
  }
  assert.ok(init2Locked(sent[1]), `${name} resend confirms the lock`);
}
function init2Locked({ url, init }) { return init.method === "DELETE" ? /locked_ok=1/.test(url) : JSON.parse(init.body).locked_ok === true; }
console.log("modelSync: refresh gating, explicit conflict choices, snapshots, cancellation, stale guards and 23 real API revisions passed");

// Merge regression: setScopeMeasure's confirmation flag (4th) and revision (LAST, 5th) can never
// be confused in either direction.
{
  const sent = [];
  const realFetch = globalThis.fetch;
  globalThis.fetch = async (url, init) => { sent.push(JSON.parse(init.body)); return new Response("{}", { status: 200, headers: { "content-type": "application/json" } }); };
  try {
    await api.setScopeMeasure("p1", "si-1", { area_sf: 5 }, true, 12);   // confirmed retry + rev
    await api.setScopeMeasure("p1", "si-1", { area_sf: 5 }, false, 12);  // rev only
    await api.setScopeMeasure("p1", "si-1", { area_sf: 5 }, 12);         // an integer in the flag slot is NOT a confirmation
    await api.setScopeMeasure("p1", "si-1", { area_sf: 5 }, "yes");      // nor is any other truthy value
    await api.setScopeMeasure("p1", "si-1", { area_sf: 5 }, true);       // confirmation alone carries no revision
  } finally { globalThis.fetch = realFetch; }
  assert.deepEqual(sent[0], { scope_item_id: "si-1", area_sf: 5, locked_ok: true, base_rev: 12 });
  assert.deepEqual(sent[1], { scope_item_id: "si-1", area_sf: 5, base_rev: 12 });
  assert.deepEqual(sent[2], { scope_item_id: "si-1", area_sf: 5 });
  assert.deepEqual(sent[3], { scope_item_id: "si-1", area_sf: 5 });
  assert.deepEqual(sent[4], { scope_item_id: "si-1", area_sf: 5, locked_ok: true });
  // through the versioned client: the retry's `true` stays in slot 4 and the revision lands in slot 5
  const calls = [];
  const client = versionedEstimateApi({ setScopeMeasure: async (...a) => { calls.push(a); return {}; } },
    { getRev: () => 9, onConflict: async () => "stop", onStale: () => {}, onBusy: () => {}, onSaved: async () => {} });
  await client.setScopeMeasure("p1", "si-1", { area_sf: 5 }, true);
  assert.deepEqual(calls[0].slice(3), [true, 9]);
  await client.setScopeMeasure("p1", "si-1", { area_sf: 5 }, false);
  assert.deepEqual(calls[1].slice(3), [false, 9]);
  assert.equal(estimateWriteArgs.setScopeMeasure, 4);
}

// A write's small receipt (it carries `rev`) is not the page's model: Add alternate used to adopt
// {project_id, alternates, priced, rev} as the model and the page threw on model.scope_items.length.
{
  const full = { rev: 3, scope_items: [], estimate_lines: [] };
  assert.equal(modelFromWrite(full), full, "a full model is adopted as is");
  assert.equal(modelFromWrite({ model: full, rev: 4 }), full, "an envelope's model is adopted");
  assert.equal(modelFromWrite({ project_id: "p1", alternates: [], priced: [], rev: 3 }), null, "an alternates receipt is not a model");
  assert.equal(modelFromWrite({ rev: 3 }), null);
  assert.equal(modelFromWrite(null), null);
  assert.equal(modelFromWrite(undefined), null);
  assert.equal(modelFromWrite("ok"), null);
  console.log("modelFromWrite: receipts are refetched, models are adopted");
}
