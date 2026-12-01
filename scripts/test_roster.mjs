import assert from "node:assert/strict";
import { blendViewport, byPerson, fitViewport, followCheck, followNotice, followStopMessage, followersOf, peopleBySheet, rosterGroups, spotlightInvites, toolWords } from "../frontend/src/lib/roster.js";

const p = (user_id, name, where, extra = {}) => ({ user_id, name, where, ...extra });
const people = [
  p("dana", "Dana Estimator", { page: "canvas", sheet_id: "A102", label: "A102 Second floor" }, { activity: { tool: "area", trade: "Flooring" } }),
  p("sam", "Sam Lee", { page: "estimate" }),
  p("sam", "Sam Lee", { page: "canvas", sheet_id: "A101" }, { activity: { tool: "count", trade: "Electrical" } }),   // two tabs: plans win
  p("ann", "Ann Park", { page: "canvas", sheet_id: "A101" }, { idle: true }),
  p("lee", "Lee Lead", { page: "sheets", sheet_id: "A103" }),
  p("me", "Me Myself", { page: "canvas", sheet_id: "A101" }),
  p("ola", "Ola Ng", { page: "documents" }),
];

// one entry per person; the plans beat another page
const one = byPerson(people);
assert.equal(one.length, 6);
assert.equal(one.find((x) => x.user_id === "sam").where.page, "canvas");
assert.equal(byPerson([p("x", "X", { page: "canvas", sheet_id: "A" }), p("x", "X", { page: "estimate" })])[0].where.sheet_id, "A");

// sheet avatars: canvas only, gallery on request
const bySheet = peopleBySheet(people);
assert.deepEqual(bySheet.get("A101").map((x) => x.user_id), ["ann", "me", "sam"]);
assert.ok(!bySheet.has("A103"));
assert.ok(peopleBySheet(people, { gallery: true }).has("A103"));

// grouped roster: your sheet first, then sheets by name, gallery, then elsewhere; yourself excluded
const groups = rosterGroups(people, { selfId: "me", selfSheet: "A101", sheetName: (k) => (k === "A101" ? "A101 Floor plan" : "") });
assert.deepEqual(groups.map((g) => g.key), ["sheet:A101", "sheet:A102", "gallery", "elsewhere"]);
assert.equal(groups[0].label, "A101 Floor plan");
assert.equal(groups[0].mine, true);
assert.deepEqual(groups[0].people.map((x) => x.user_id), ["ann", "sam"]);
assert.equal(groups[0].people[1].doing, "Electrical · Counting");
assert.equal(groups[0].people[0].idle, true);
assert.equal(groups[1].label, "A102 Second floor", "falls back to the label the person published");
assert.equal(groups[3].people[0].doing, "Documents");
assert.equal(rosterGroups(people, { selfId: "me", pageName: (pg) => (pg === "documents" ? "Docs stage" : "") }).at(-1).people[0].doing, "Docs stage");
assert.deepEqual(rosterGroups([], {}), []);
assert.equal(toolWords("linear"), "Measuring runs");
assert.equal(toolWords("nope"), "");

// follow notice — the followed person is always told, by name
const followers = followersOf([
  p("sam", "Sam Lee", { page: "canvas" }, { following: "me" }),
  p("sam", "Sam Lee", { page: "canvas" }, { following: "me" }),
  p("ann", "Ann Park", { page: "canvas" }, { following: "me" }),
  p("lee", "Lee Lead", { page: "canvas" }, { following: "dana" }),
  p("me", "Me", { page: "canvas" }, { following: "me" }),
], "me");
assert.deepEqual(followers.map((f) => f.user_id), ["ann", "sam"]);
assert.equal(followNotice([]), "");
assert.equal(followNotice(followers.slice(0, 1)), "Ann is viewing your screen");
assert.equal(followNotice(followers), "Ann and Sam are viewing your screen");
assert.equal(followNotice([...followers, { name: "Ola Ng" }]), "Ann and 2 others are viewing your screen");

// follow fit: the follower sees at least the leader's rectangle, centred
const remote = { x: -1000, y: -500, scale: 2, width: 1600, height: 900 };   // leader shows sheet px 500..1300 × 250..700
const same = fitViewport(remote, { width: 1600, height: 900 });
assert.deepEqual(same, { x: -1000, y: -500, scale: 2 }, "same screen: same view");
const small = fitViewport(remote, { width: 800, height: 900 });
assert.equal(small.scale, 1);
const visible = (v, w, h) => ({ l: -v.x / v.scale, t: -v.y / v.scale, r: (w - v.x) / v.scale, b: (h - v.y) / v.scale });
const seen = visible(small, 800, 900);
assert.ok(seen.l <= 500 + 1e-9 && seen.r >= 1300 - 1e-9 && seen.t <= 250 && seen.b >= 700, JSON.stringify(seen));
assert.ok(Math.abs((seen.l + seen.r) / 2 - 900) < 1e-9 && Math.abs((seen.t + seen.b) / 2 - 475) < 1e-9, "centred");
assert.equal(fitViewport(null, { width: 1, height: 1 }), null);
assert.equal(fitViewport({ ...remote, scale: 0 }, { width: 800, height: 600 }), null);
assert.equal(fitViewport(remote, { width: 0, height: 600 }), null);

// animated follow: eases from start to end, zoom evenly in log space
const a = { x: 0, y: 0, scale: 1 }, b = { x: 100, y: 50, scale: 4 };
assert.deepEqual(blendViewport(a, b, 0), a);
assert.deepEqual(blendViewport(a, b, 1), b);
const half = blendViewport(a, b, 0.5);
assert.ok(half.x > 50 && half.scale > 2 && half.scale < 4, JSON.stringify(half));
assert.deepEqual(blendViewport(a, b, 7), b, "clamped");
// follow lifecycle (pure): every way a follow ends says why
{
  const lead = (extra = {}) => ({ user_id: "dana", name: "Dana Estimator", session_id: "d1", where: { page: "canvas", sheet_id: "A101" }, follow_ok: true, ...extra });
  const me = (extra = {}) => ({ user_id: "me", name: "Me", session_id: "m1", where: { page: "canvas", sheet_id: "A101" }, ...extra });
  const base = { target: "dana", selfId: "me", sessionId: "m1" };
  assert.deepEqual(followCheck({ ...base, everyone: [lead(), me()] }), { stop: false, confirmed: false }, "not yet echoed: keep");
  assert.deepEqual(followCheck({ ...base, everyone: [lead(), me({ following: "dana" })] }), { stop: false, confirmed: true });
  assert.equal(followCheck({ ...base, confirmed: true, everyone: [lead(), me()] }).reason, "refused", "server stripped it");
  assert.equal(followCheck({ ...base, everyone: [me()] }).reason, "left");
  assert.equal(followCheck({ ...base, everyone: [lead({ follow_ok: false }), me()] }).reason, "opted_out");
  assert.equal(followCheck({ ...base, epoch: 0, everyone: [lead({ followers_reset: 1 }), me()] }).reason, "reset");
  assert.equal(followCheck({ ...base, epoch: 1, everyone: [lead({ followers_reset: 1 }), me({ following: "dana" })] }).stop, false, "re-followed after a reset");
  assert.equal(followCheck({ ...base, via: "s1", everyone: [lead(), me()] }).reason, "presenting_ended");
  assert.equal(followCheck({ ...base, via: "s1", everyone: [lead({ spotlight: "s1" }), me()] }).stop, false);
  assert.equal(followCheck({ ...base, everyone: [lead({ where: { page: "estimate" } }), me()] }).reason, "left_plans");
  assert.equal(followCheck({ ...base, everyone: [lead({ where: { page: "sheets" } }), me()] }).stop, false, "the gallery pauses, it doesn't end");
  assert.equal(followCheck({ ...base, target: null }).stop, true);
  assert.equal(followStopMessage("opted_out", "Dana Estimator"), "Dana has turned off following.");
  assert.equal(followStopMessage("unknown", "Dana"), "");
  const invites = spotlightInvites([lead({ spotlight: "s1" }), lead({ spotlight: "s1" }), { ...lead({ spotlight: "s2" }), user_id: "sam" },
    { ...lead({ spotlight: "s3", follow_ok: false }), user_id: "lee" }, me({ spotlight: "s9" })], { selfId: "me", dismissed: new Set(["s2"]) });
  assert.deepEqual(invites.map((row) => row.user_id), ["dana"], "one per presenter; declined, opted-out and your own excluded");
  assert.deepEqual(spotlightInvites([lead({ spotlight: "s1" })], { selfId: "me", following: "dana" }), [], "already following");
}
console.log("Roster: follow lifecycle (echo, server refusal, leave, opt-out, reset, spotlight end, invites), one entry per person, sheet avatars, grouping by sheet with trade/tool, follow notice wording, follow fit and easing passed");
