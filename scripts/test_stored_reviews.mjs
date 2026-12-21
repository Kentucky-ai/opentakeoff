// Run models keeps "Review doors (N left)" / "Review walls (N left)" across a page reload (bug 2026-12-15: the counts
// lived only in the open suite's memory, so a reload dropped the entries while the reviews still waited). The counts
// come back from what the server keeps: lib/storedReviews.js over the walls / windows models' stored reads and the saved
// answers, and the Doors suite's saved Keep / Dismiss with its reads of the sheet. Fictional fixtures.
// Run: node scripts/test_stored_reviews.mjs   — exits non-zero on any failure.
import assert from "node:assert/strict";
import fs from "node:fs";
import { doorsSuite, doorsView, dismissId, keepId, modelView } from "../frontend/src/lib/cvSuite.js";
import { doorsReviewedOn, liveReview, loadStoredReviews, mergeReviews, modelReadOn, reviewWaiting, storedReviewLeft }
  from "../frontend/src/lib/storedReviews.js";

// ── fixtures: a wall model's stored read of a.pdf (three runs), and a sheet's door read (three drawn doors) ─────────────
const walls = { kind: "walls", linking: "no_index", sheets: ["a.pdf"], totals: {}, questions: [], types: [],
  walls: [0, 1, 2].map((i) => ({ id: `wall:a.pdf:${i}`, sheet: "a.pdf", points: [[0.1, 0.1 * (i + 1)], [0.5, 0.1 * (i + 1)]], kind: "interior", type: null, score: 0.9, length_ft: 20 })) };
const leaf = (x, y) => ({ hinge: [x, y], radiusPt: 36, tip: [x, y + 36], drawn: "curve", sweepDeg: 90, misfitPt: 0, jambFt: 0.4, strike: true, leaf: "drawn" });
const door = (x) => ({ box: [x, 0, x + 36, 36], jambLine: [[x, 0], [x + 36, 0]], pair: false, stall: false, dashed: false, confidence: 1, doubts: [], leaves: [leaf(x, 0)] });
const doors = [door(0), door(200), door(400)];
const doorRead = { sheet: "a.pdf", doors, withheld: [false, false, false], tone: [null, null, null], marks: [null, null, null], ambiguous: {},
  fpp: 1 / 9, rot: 0, w0: 1000, h0: 500, points: doors.map((d) => ({ frame: [d.box[0] + 5, 5], hardware: [d.box[0] + 8, 8], leaves: [[d.box[0] + 4, 10]] })) };
const docs = { schedule: null, sets: [], setsKey: "" };

// ── the count is the open suite's own count, from the stored state ─────────────────────────────────────────────────────
{
  const answers = { "wall:a.pdf:0": "Count it", "wall:a.pdf:1": "Not a wall, leave out" };
  const live = modelView({ kind: "walls", suite: walls, sheet: "a.pdf", sheetLabel: "A101", answers });
  assert.equal(reviewWaiting(live), 1, "one wall run still waits (one kept, one left out)");
  assert.equal(storedReviewLeft({ kind: "walls", sheet: "a.pdf", suite: walls, answers }), 1, "the stored count is the live one");
  assert.equal(storedReviewLeft({ kind: "walls", sheet: "a.pdf#1", suite: walls, answers }), 1, "page 1's key reads the same sheet");
  assert.equal(storedReviewLeft({ kind: "walls", sheet: "b.pdf", suite: walls, answers }), 0, "a sheet the model never read waits on nothing");
  assert.equal(modelReadOn("walls", walls, "a.pdf"), true);
  assert.equal(modelReadOn("walls", { ...walls, sheets: [], walls: [] }, "a.pdf"), false);
}
{
  const s = "a.pdf";
  const answers = { [keepId(s, 0)]: "Kept", [dismissId(s, 1)]: "Dismissed" };
  const rd = { ...doorRead, status: "done" };
  const v = doorsView({ view: doorsSuite({ docs: { status: "done", ...docs }, read: rd, answers, sheetLabel: "A101" }), docs: { status: "done", ...docs }, read: rd, answers, sheetLabel: "A101", status: {} });
  assert.equal(reviewWaiting(v), 1, "one door still waits (one kept, one dismissed)");
  assert.equal(storedReviewLeft({ kind: "doors", sheet: s, docs, read: doorRead, answers }), 1, "the stored doors count is the live one");
  assert.equal(doorsReviewedOn(answers, s), true, "a Keep or Dismiss saved for the sheet: its review was started");
  assert.equal(doorsReviewedOn(answers, "b.pdf"), false, "another sheet's answers do not start this sheet's review");
  assert.equal(doorsReviewedOn({ [keepId(s, 0)]: "" }, s), false, "an undone answer is no review");
}

// ── after a reload: the counts come back from the server, without waking a model or reading an unreviewed sheet ───────
function fakeApi({ answers = {}, suites = {}, fail = {} } = {}) {
  const calls = [];
  const reply = (name, v) => { calls.push(name); return fail[name] ? Promise.reject(Object.assign(new Error("no"), { status: 500 })) : Promise.resolve(v); };
  return {
    calls,
    suiteAnswers: (pid, kind) => reply(`answers:${kind}`, { answers: answers[kind] || {} }),
    planModelSuite: (pid, kind, opts) => { calls.push(`warm:${kind}:${opts?.warm}`); return reply(`suite:${kind}`, suites[kind] || { sheets: [], walls: [], windows: [] }); },
    doorSuiteDocs: () => reply("doors:docs", docs),
    doorSuiteSheet: (pid, sheet) => reply(`doors:sheet:${sheet}`, { ...doorRead, sheet }),
  };
}
{
  const api = fakeApi({ suites: { walls }, answers: { walls: { "wall:a.pdf:0": "Count it" }, doors: { [dismissId("a.pdf", 2)]: "Dismissed" } } });
  const cache = {};
  const got = await loadStoredReviews({ api, projectId: "p1", sheet: "a.pdf#1", kinds: ["doors", "walls", "windows"], cache });
  assert.deepEqual(got, { doors: 2, walls: 2 }, "a reload brings back Review doors (2 left) and Review walls (2 left); windows never ran");
  assert.ok(api.calls.includes("warm:walls:false") && !api.calls.some((c) => c.endsWith(":true") || c.endsWith(":undefined")),
    "the models' stored reads are read without waking their services");
  const again = await loadStoredReviews({ api, projectId: "p1", sheet: "b.pdf", kinds: ["doors", "walls", "windows"], cache });
  assert.deepEqual(again, {}, "another sheet with nothing read or reviewed waits on nothing");
  assert.ok(!api.calls.includes("doors:sheet:b.pdf"), "a sheet whose doors were never reviewed is not read on a page load");
  assert.equal(api.calls.filter((c) => c === "suite:walls").length, 1, "the project's stored reads are read once, not per sheet");
}
{
  const api = fakeApi({ suites: { walls }, fail: { "suite:walls": true } });
  assert.deepEqual(await loadStoredReviews({ api, projectId: "p1", sheet: "a.pdf", kinds: ["walls"] }), {}, "a suite that cannot be read counts nothing, never throws");
  assert.deepEqual(await loadStoredReviews({ api: fakeApi(), projectId: "p1", sheet: "a.pdf", kinds: [] }), {}, "no model added: nothing asked");
}

// ── the open suite's live count replaces its kind's once loaded; until then the stored one stands ─────────────────────
{
  const view = modelView({ kind: "walls", suite: walls, sheet: "a.pdf", sheetLabel: "A101" });
  assert.equal(liveReview({ kind: "walls", open: true, view, suite: null }), null, "a suite still loading its reads has no live count");
  assert.equal(liveReview({ kind: "walls", open: true, view: { ...view, status: { busy: true } }, suite: walls }), null, "nor one still running");
  assert.deepEqual(liveReview({ kind: "walls", open: true, view, suite: walls }), { kind: "walls", n: 3 });
  assert.equal(liveReview({ kind: "doors", open: true, view: { kind: "doors", items: [] }, docs: { status: "reading" }, reads: {}, doorKey: "a.pdf" }), null,
    "a Doors suite still reading has no live count");
  assert.deepEqual(mergeReviews({ doors: 2, walls: 5 }, null), { doors: 2, walls: 5 });
  assert.deepEqual(mergeReviews({ doors: 2, walls: 5 }, { kind: "walls", n: 3 }), { doors: 2, walls: 3 }, "the live count wins for its kind");
  assert.deepEqual(mergeReviews({ doors: 2, walls: 5 }, { kind: "walls", n: 0 }), { doors: 2 }, "a review finished live drops its entry");
}

// ── the canvas hands the restored counts to Run models, and its Reopen opens a suite that is not on yet ──────────────
{
  const canvas = fs.readFileSync(new URL("../frontend/src/pages/TakeoffCanvas.jsx", import.meta.url), "utf8");
  assert.match(canvas, /const cvReviews = mergeReviews\(storedReviews, liveReview\(cvSuite\)\);/);
  assert.match(canvas, /<AiTakeoffLauncher dock projectId=\{id\} sheetId=\{sheetKey\} readOnly=\{readOnly\} reviews=\{cvReviews\}/);
  assert.match(canvas, /else cvOpenRef\.current = \{ kind, compare: false, autoRun: false \};/, "Reopen after a reload opens the panel once the suite loads");
}
console.log("stored reviews ok");
