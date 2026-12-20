// The Conditions panel's trade lens (frontend/src/lib/conditionLens.js): opens on All; a picked trade is strict, and work
// waiting in another trade is counted on the filter ("3 new in Doors & windows"). Fictional data.
import assert from "node:assert/strict";
import { DEFAULT_COND_SCOPE, arrivalConditions, hiddenWork, hiddenWorkText, lensConditions, lensEmptiedScope, listedUnderLens } from "../frontend/src/lib/conditionLens.js";

const conds = [
  { id: "dr1", finish_tag: "DR-1", work_package_id: "general" },
  { id: "p1", finish_tag: "P-1", work_package_id: "plumbing" },
  { id: "e1", finish_tag: "E-1", work_package_id: "electrical" },
  { id: "chk", finish_tag: "DR-CHECK", work_package_id: "doors-windows" },
  { id: "dr30", finish_tag: "DR 3-0", work_package_id: "doors-windows" },
  { id: "old", finish_tag: "LVT-1" },                       // a project from before packages
];
const packages = [{ id: "general", label: "General" }, { id: "plumbing", label: "Plumbing" },
  { id: "electrical", label: "Electrical" }, { id: "doors-windows", label: "Doors & windows" }];
const pencil = (id, cid) => ({ id, condition_id: cid, label: "check", origin: { reviewed: false } });
const checks = [pencil("s1", "chk"), pencil("s2", "chk"), pencil("s3", "dr30")];
const kept = { id: "k1", condition_id: "e1", origin: { reviewed: true } };
const ids = (list) => list.map((c) => c.id);
const general = { lensOn: true, activePackageId: "general" };

// the default shows every trade the project uses (General used to hide plumbing, electrical and doors)
assert.equal(DEFAULT_COND_SCOPE, "all");
assert.deepEqual(ids(lensConditions(conds, { lensOn: false, activePackageId: "general" })), ids(conds));
assert.deepEqual(hiddenWork(conds, checks, { lensOn: false, packages }), []);

// a picked trade is strict (owner 2026-10-31): not another trade's conditions, not its waiting suggestions
assert.deepEqual(ids(lensConditions(conds, general)), ["dr1", "old"]);
assert.deepEqual(ids(lensConditions(conds, { lensOn: true, activePackageId: "plumbing" })), ["p1", "old"]);

// ... but nothing is hidden silently: the filter counts the work waiting in each other trade
let hidden = hiddenWork(conds, [...checks, kept], { ...general, packages });
assert.deepEqual(hidden[0], { packageId: "doors-windows", label: "Doors & windows", count: 3, kept: 0 });
assert.equal(hiddenWorkText(hidden[0]), "3 new in Doors & windows");
// kept takeoff in another trade is said too, with a switch (demo 2026-11-21: 18 kept door counts nobody could find)
assert.deepEqual(hidden.slice(1).map(hiddenWorkText), ["1 condition in Electrical — switch"]);
// a condition the Assistant just created or filled there counts too, once (its suggestions already count it)
hidden = hiddenWork(conds, checks, { ...general, packages, arrived: new Set(["chk", "p1"]) });
assert.deepEqual(hidden.filter((w) => w.count).map(hiddenWorkText), ["3 new in Doors & windows", "1 new in Plumbing"]);
// work in the trade being shown is listed, not counted; accepted work is not waiting
assert.deepEqual(hiddenWork(conds, checks, { lensOn: true, activePackageId: "doors-windows", packages }).filter((w) => w.count), []);
assert.deepEqual(hiddenWork(conds, [kept], { ...general, packages }).filter((w) => w.count), []);

// the server merge selects an arrival's condition only when the panel lists it
assert.equal(listedUnderLens(conds[3], general), false);
assert.equal(listedUnderLens(conds[3], { lensOn: false }), true);
assert.equal(listedUnderLens(conds[5], general), true);

// arrival: the newest suggestion's condition is selected; created and filled conditions are touched
let a = arrivalConditions({ conditions: conds, seenConditionIds: new Set(["dr1", "p1", "e1", "dr30", "old"]),
  freshShapes: [{ id: "x", condition_id: "e1", origin: { reviewed: false } }, pencil("s1", "chk")] });
assert.deepEqual(a.touched.sort(), ["chk", "e1"]);
assert.equal(a.select, "chk");
// a bare new condition (no suggestion yet) is touched and is the one to select
a = arrivalConditions({ conditions: conds, seenConditionIds: new Set(["dr1", "p1", "e1", "chk", "dr30"]), freshShapes: [] });
assert.deepEqual(a.touched, ["old"]); assert.equal(a.select, "old");
// nothing new: nothing touched, nothing selected
a = arrivalConditions({ conditions: conds, seenConditionIds: new Set(ids(conds)), freshShapes: [] });
assert.deepEqual(a, { touched: [], select: "" });

// The picked trade's last condition is deleted (final walk 2026-12-15): its list falls back to All instead of sitting
// empty; picking a trade that has nothing yet keeps its empty view.
{
  const fl = (listed, total, extra = {}) => ({ scope: "suite", packageId: "flooring", listed, total, ...extra });
  assert.equal(lensEmptiedScope(fl(1, 4), fl(0, 3)), "all", "the trade's last condition went: All");
  assert.equal(lensEmptiedScope(fl(2, 4), fl(1, 3)), null, "one is left: the trade stays");
  assert.equal(lensEmptiedScope(fl(1, 1), fl(0, 0)), null, "the job has none at all: nothing to show under All either");
  assert.equal(lensEmptiedScope(fl(3, 5, { packageId: "general" }), fl(0, 5)), null, "switched to a trade with nothing yet: its own empty view");
  assert.equal(lensEmptiedScope({ scope: "all", packageId: "flooring", listed: 5, total: 5 }, fl(0, 5)), null, "picked the trade just now");
  assert.equal(lensEmptiedScope(fl(1, 4, { scope: "all" }), fl(0, 3, { scope: "all" })), null, "All already");
  assert.equal(lensEmptiedScope(null, fl(0, 3)), null, "first look");
}

console.log("condition lens: ok");
