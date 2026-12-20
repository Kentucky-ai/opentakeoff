// lib/modelRuns.js + lib/modelLock.js: every model run sends model_run_started once and ends in exactly one model_run_finished or
// model_run_failed with a reason code (timeouts and the app closing included); a paid or permission refusal from ANY model run is
// the paid-feature lock, and a refusal for the card is "Add a card".
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const root = path.join(path.dirname(fileURLToPath(import.meta.url)), "..");
const R = await import(pathToFileURL(path.join(root, "frontend/src/lib/modelRuns.js")).href);
const L = await import(pathToFileURL(path.join(root, "frontend/src/lib/modelLock.js")).href);

// a fake clock and timers the test drives
function rig(opts = {}) {
  let t = 1_000_000;
  const timers = new Map();
  let id = 0;
  const sent = [];
  const runs = R.createModelRuns({ track: (n, p) => sent.push([n, p]), now: () => t,
    setTimer: (f, ms) => { id += 1; timers.set(id, { f, at: t + ms }); return id; }, clearTimer: (i) => timers.delete(i), ...opts });
  const advance = async (ms) => {
    t += ms;
    for (const [i, tm] of [...timers]) if (tm.at <= t) { timers.delete(i); tm.f(); }
    await new Promise((r) => setTimeout(r, 0));
  };
  return { runs, sent, advance, timers, names: () => sent.map(([n]) => n) };
}

// 1. Run models' click notes the price; the panel's own Run starts the run ONCE with it (was: started twice)
{
  const { runs, sent, advance } = rig();
  runs.intend("hvac", { sheets: 1, price_usd: 1.5, free_sheet: false });
  assert.equal(sent.length, 0, "a menu click is not a run");
  assert.equal(runs.start("hvac", { sheets: 1 }, "hvac:p1:A1"), true);
  assert.equal(runs.start("hvac", { sheets: 1 }, "hvac:p1:A1"), false, "a second surface of the same run is not a second start");
  assert.deepEqual(sent, [["model_run_started", { sheets: 1, price_usd: 1.5, free_sheet: false, model: "hvac" }]]);
  await advance(42_000);
  assert.equal(runs.observe("hvac", { state: "done", items: 17 }, "hvac:p1:A1"), true);
  assert.equal(runs.observe("hvac", { state: "done", items: 17 }, "hvac:p1:A1"), false, "finished once");
  assert.deepEqual(sent[1], ["model_run_finished", { model: "hvac", seconds: 42, items_found: 17 }]);
  assert.equal(runs.finish("hvac", {}, "hvac:p1:A1"), false, "a cached answer read on open is not a run");
}

// 2. a run with no answer ends as a timeout
{
  const { runs, sent, advance } = rig();
  runs.start("hvac", {}, "k");
  await advance(R.RUN_TIMEOUT_MS + 1);
  assert.deepEqual(sent[1], ["model_run_failed", { model: "hvac", reason_code: "timeout" }]);
  assert.equal(runs.isOpen("hvac", "k"), false);
}

// 3. the panel went away: the run is followed in the background until its status answers
{
  const { runs, sent, advance } = rig();
  runs.start("floors", {}, "f");
  const answers = [null, { state: "running" }, { state: "done", items: 9 }];
  let asked = 0;
  assert.equal(runs.follow("floors", () => answers[asked++], "f"), true);
  assert.equal(runs.follow("floors", () => null, "f"), false, "followed once");
  await advance(R.FOLLOW_EVERY_MS); await advance(R.FOLLOW_EVERY_MS); await advance(R.FOLLOW_EVERY_MS);
  assert.equal(asked, 3);
  assert.deepEqual(sent.at(-1), ["model_run_finished", { model: "floors", seconds: 15, items_found: 9 }]);
  await advance(R.FOLLOW_EVERY_MS);
  assert.equal(asked, 3, "no more asking once it ended");
}

// 4. a followed run whose status refuses ends with that reason; a failed model ends as model_failed
{
  const { runs, sent, advance } = rig();
  runs.start("hvac", {}, "a");
  runs.follow("hvac", () => Promise.reject(Object.assign(new Error("x"), { status: 403, paidFeature: { code: "paid_feature_locked", reason: "card_required" } })), "a");
  await advance(R.FOLLOW_EVERY_MS);
  assert.deepEqual(sent.at(-1), ["model_run_failed", { model: "hvac", reason_code: "locked_card_required" }]);
  runs.start("hvac", {}, "b");
  runs.observe("hvac", { state: "failed", reason: "model_failed" }, "b");
  assert.deepEqual(sent.at(-1), ["model_run_failed", { model: "hvac", reason_code: "model_failed" }]);
}

// 4b. follow() tolerates transient network/5xx errors, fails after FOLLOW_MAX_ERRORS consecutive ones, and ends cleanly on not_started
{
  const { runs, sent, advance } = rig();
  runs.start("hvac", {}, "flaky");
  let n = 0;
  runs.follow("hvac", () => {
    n += 1;
    if (n <= 2) return Promise.reject(new TypeError("Failed to fetch"));
    return { state: "done", items: 11 };
  }, "flaky");
  await advance(R.FOLLOW_EVERY_MS);
  assert.equal(runs.isOpen("hvac", "flaky"), true, "1st transient network error tolerated");
  await advance(R.FOLLOW_EVERY_MS);
  assert.equal(runs.isOpen("hvac", "flaky"), true, "2nd transient network error tolerated");
  await advance(R.FOLLOW_EVERY_MS);
  assert.deepEqual(sent.at(-1), ["model_run_finished", { model: "hvac", seconds: 15, items_found: 11 }]);

  runs.start("hvac", {}, "down");
  runs.follow("hvac", () => Promise.reject(Object.assign(new Error("502"), { status: 502 })), "down");
  await advance(R.FOLLOW_EVERY_MS);
  await advance(R.FOLLOW_EVERY_MS);
  assert.equal(runs.isOpen("hvac", "down"), true, "still open before 3rd consecutive 502");
  await advance(R.FOLLOW_EVERY_MS);
  assert.equal(runs.isOpen("hvac", "down"), false, "fails on 3rd consecutive 502");
  assert.deepEqual(sent.at(-1), ["model_run_failed", { model: "hvac", reason_code: "http_502" }]);

  runs.start("hvac", {}, "vanished");
  runs.follow("hvac", () => ({ state: "not_started" }), "vanished");
  await advance(R.FOLLOW_EVERY_MS);
  assert.equal(runs.isOpen("hvac", "vanished"), false, "vanished 404 job ends cleanly instead of hanging 20 min");
  assert.deepEqual(sent.at(-1), ["model_run_failed", { model: "hvac", reason_code: "job_not_found" }]);
}

// 5. the app closing ends every open run; reason codes are always valid codes
{
  const { runs, sent } = rig();
  runs.start("walls", {}, "walls:A1"); runs.start("walls", {}, "walls:A2"); runs.start("hvac", {}, "h");
  runs.closeAll("app_closed");
  assert.deepEqual(sent.filter(([n]) => n === "model_run_failed").map(([, p]) => p.reason_code), ["app_closed", "app_closed", "app_closed"]);
  assert.deepEqual(runs.open(), []);
  runs.start("doors"); runs.fail("doors", "Weird Status!!");
  assert.match(sent.at(-1)[1].reason_code, /^[a-z0-9][a-z0-9_.:-]{0,39}$/);
}

// 6. reasons from errors
assert.equal(R.reasonOf({ paidFeature: { code: "paid_feature_locked" } }), "paid_feature_locked");
assert.equal(R.reasonOf({ status: 402 }), "paid_feature_locked");
assert.equal(R.reasonOf({ timeout: true }), "timeout");
assert.equal(R.reasonOf({ status: 422, message: "Set the sheet scale first; the HVAC model measures in feet." }), "scale_missing");
assert.equal(R.reasonOf({ status: 500 }), "http_500");
assert.equal(R.reasonOf(new TypeError("Failed to fetch")), "network");
assert.equal(R.reasonOf({ status: 409, detail: { status: "not_added" } }), "model_not_added");

// 7. a passive read (the Doors panel's per-sheet read) is a run only when Run models asked for it
{
  const { runs, sent, advance } = rig();
  assert.equal(runs.startIfIntended("doors"), false);
  runs.intend("doors", { sheets: 1, price_usd: 0.5, free_sheet: true });
  assert.equal(runs.startIfIntended("doors"), true);
  assert.equal(sent[0][1].price_usd, 0.5);
  runs.finish("doors", { items_found: 4 });
  runs.intend("doors", {});
  await advance(3 * 60_000);
  assert.equal(runs.startIfIntended("doors"), false, "an old click is not a run");
}

// 8. model_added once per model per run of the app
{
  const { runs, sent } = rig();
  assert.equal(runs.added("hvac"), true);
  assert.equal(runs.added("hvac"), false);
  assert.equal(runs.added("walls"), true);
  assert.deepEqual(sent, [["model_added", { model: "hvac" }], ["model_added", { model: "walls" }]]);
}

// 9. which refusals are the lock: every model, not only HVAC
const lock402 = { status: 402, paidFeature: { code: "paid_feature_locked", feature: "hosted_models", reason: "payment_required" } };
assert.equal(L.modelLockOf(lock402), lock402.paidFeature);
assert.equal(L.modelLockOf({ status: 402, detail: "credits used up" }).feature, "hosted_models", "a raw 402 is the lock");
assert.equal(L.modelLockOf({ status: 402, detail: "credits used up" }).message, "credits used up");
assert.equal(L.modelLockOf({ status: 403, detail: { code: "model_not_added", message: "Add it" } }).reason, "model_not_added");
const notAllowed = L.modelLockOf({ status: 403, detail: { reason: "not_allowed", message: "Ask Dana", owner_name: "Dana", action: "ask_owner", title: "Owner required" } });
assert.equal(notAllowed.reason, "not_allowed");
assert.equal(notAllowed.owner_name, "Dana");
assert.equal(notAllowed.action, "ask_owner");
assert.equal(notAllowed.title, "Owner required");
const spendLimit = L.modelLockOf({ status: 402, detail: { reason: "spend_limit", message: "Limit hit", action: "raise_limit", action_url: "/ka/billing/" } });
assert.equal(spendLimit.reason, "spend_limit");
assert.equal(spendLimit.action, "raise_limit");
assert.equal(spendLimit.action_url, "/ka/billing/");
assert.equal(L.modelLockOf({ status: 403, detail: "project editing permission required to run the HVAC model" }), null, "a project permission stays an error");
assert.match(L.modelLockOf({ status: 409, detail: { status: "not_added", message: "Add the window model" } }).title, /Marketplace/);
// the floor model's 404 "not on this company's Kentucky AI account": the model is not added, not an outage
assert.equal(L.modelLockOf({ status: 404, detail: "the floor model is not on this company's Kentucky AI account (add it from the Marketplace); rooms are drawn by hand" }).reason, "not_added");
assert.equal(L.modelLockOf({ status: 404, detail: "job not found" }), null);
assert.equal(L.modelLockOf({ status: 500 }), null);
assert.equal(L.modelLockOf(null), null);
assert.equal(L.needsCardFor(lock402.paidFeature), true, "no card: Add a card");
assert.equal(L.needsCardFor({ code: "card_required" }), true);
assert.equal(L.needsCardFor({ code: "paid_feature_locked", action: "update_card" }), true, "update_card uses AddCardCard");
assert.equal(L.needsCardFor({ code: "paid_feature_locked", action: "add_card" }), true);
assert.equal(L.needsCardFor({ code: "paid_feature_locked", reason: "spend_limit" }), false);
assert.equal(L.needsCardFor({ code: "paid_feature_locked", reason: "not_allowed" }), false);
assert.equal(L.needsCardFor({ code: "paid_feature_locked" }), false);

// 10. the surfaces use them: no raw track() of run events left, the HVAC Run waits for a scale
const src = (p) => fs.readFileSync(path.join(root, "frontend/src", p), "utf8");
for (const f of ["components/HvacModelPanel.jsx", "components/CvSuite.jsx", "components/RunModelsButton.jsx", "components/FloorModelPanel.jsx"]) {
  assert.doesNotMatch(src(f), /track\("model_run_(started|finished|failed)"/, `${f}: run events go through lib/modelRuns.js`);
}
const hv = src("components/HvacModelPanel.jsx");
assert.match(hv, /disabled=\{busy \|\| noScale\}/, "Run is disabled until the sheet has a scale");
assert.match(hv, /data-testid="hvac-set-scale"/, "Set scale is offered right there");
assert.match(src("pages/TakeoffCanvas.jsx"), /<HvacModelPanel projectId=\{id\} sheet=\{sheetKey\} hasScale=\{!needsScale\(sheetKey\)\}/);

// 11. a run that ends asks for the free AI-takeoff count again (QA 2026-12-15: the pill said "2 left" after the server said 1 left)
{
  const ends = [];
  const { runs, advance } = rig({ onEnd: (m, o) => ends.push([m, o]) });
  runs.start("floors", { sheets: 1 }, "floors:p1:A1");
  runs.observe("floors", { state: "done", items: 9 }, "floors:p1:A1");
  assert.deepEqual(ends, [["floors", "finished"]], "a finished run refreshes the count once");
  runs.observe("floors", { state: "done", items: 9 }, "floors:p1:A1");
  assert.equal(ends.length, 1, "a cached answer read again is not a second refresh");
  runs.start("hvac", {}, "hvac:p1:A1");
  runs.follow("hvac", () => ({ state: "failed", reason: "no_result" }), "hvac:p1:A1");
  await advance(R.FOLLOW_EVERY_MS);
  assert.deepEqual(ends[1], ["hvac", "failed"], "a run followed in the background refreshes it when it ends");
  runs.start("walls", {}, "walls:p1:A1");
  runs.closeAll();
  assert.equal(ends.length, 2, "the app closing does not ask");
  const boom = rig({ onEnd: () => { throw new Error("offline"); } });
  boom.runs.start("windows");
  assert.equal(boom.runs.finish("windows", { items_found: 1 }), true, "a refresh that throws never breaks the run");
  // the app's runs announce the end; billing asks again, fresh (an event: a static import would close an import cycle)
  const ev = src("lib/modelRunEvents.js"), bill = src("lib/billing.js");
  assert.match(ev, /createModelRuns\(\{ track, onEnd: announceEnd \}\)/);
  assert.match(ev, /MODEL_RUN_ENDED = "otp:model-run-ended"/);
  assert.doesNotMatch(ev, /from "\.\/billing\.js"/);
  assert.match(bill, /addEventListener\("otp:model-run-ended", \(\) => \{ refreshBilling\(true\)/);
  // and end to end: the app's own instance, ended, sends the event
  const seen = [];
  globalThis.window = { addEventListener: () => {}, dispatchEvent: (e) => { seen.push(e.type); return true; } };
  const E = await import(pathToFileURL(path.join(root, "frontend/src/lib/modelRunEvents.js")).href);
  E.modelRuns.start("floors", {}, "floors:p9:A1");
  E.modelRuns.finish("floors", { items_found: 3 }, "floors:p9:A1");
  assert.deepEqual(seen, ["otp:model-run-ended"]);
  delete globalThis.window;
}

console.log("model runs: ok");
