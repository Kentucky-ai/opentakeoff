// Add condition → From the plans said "Every parsed finish is already a condition" while five parsed finishes were not
// conditions (tester W14). The empty list was read as "all adopted" whatever emptied it: a filter that matched nothing
// (the filter box then vanished, so it could not be cleared), or finishes filed under another package. The list and its
// empty line now count the finishes that are really waiting, apart from the filter.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { parsedFinishes } from "../frontend/src/lib/addConditionScopes.js";
import { normTag } from "../frontend/src/lib/tags.js";

const scopes = [
  { id: "s1", finish_tag: "LVT-1", flooring_type: "lvt", work_package_id: "fl" },
  { id: "s2", finish_tag: "CPT-1", flooring_type: "carpet", work_package_id: "fl" },
  { id: "s3", finish_tag: "RB-1", flooring_type: "base", work_package_id: "fl" },
  { id: "s4", finish_tag: "PT-1", trade: "paint", work_package_id: "fl" },        // another trade's: never a flooring pick
  { id: "s5", finish_tag: "ST-1", flooring_type: "stone", work_package_id: "other" },
  { id: "s6", finish_tag: "", flooring_type: "tile" },                               // no tag: nothing to adopt
];
const base = { taken: new Set([normTag("LVT-1")]), linked: new Set(["s2"]), packageId: "fl" };
let r = parsedFinishes(scopes, { ...base, q: "" });
assert.deepEqual(r.available.map((s) => s.id), ["s3"]);
assert.equal(r.waiting, 1);
assert.equal(r.elsewhere, 1, "ST-1 is filed under another package: waiting, just not here");

// a filter that matches nothing leaves the finishes waiting: never "all adopted", and the filter stays
r = parsedFinishes(scopes, { ...base, q: "zzz" });
assert.deepEqual(r.available, []);
assert.equal(r.waiting, 1);
assert.equal(r.filtered, true);

// every finish adopted
r = parsedFinishes(scopes.slice(0, 2), { ...base, q: "" });
assert.deepEqual([r.available.length, r.waiting, r.elsewhere], [0, 0, 0]);

const src = readFileSync(new URL("../frontend/src/components/AddConditionDialog.jsx", import.meta.url), "utf8");
assert.ok(src.includes("parsedFinishes(scopes"), "the dialog reads the one count");
assert.ok(/finishes\.waiting > 6 \|\| q/.test(src), "the filter box stays while it holds text");
console.log("add condition parsed finishes: ok");
