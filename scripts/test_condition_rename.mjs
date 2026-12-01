// Renaming a condition to a tag another condition of the same work package and trade already uses is refused, as the
// Add condition dialog refuses it (trade check 2026-11-21: BC-WL-EP renamed to BC-WL-EG made two BC-WL-EG conditions).
import assert from "node:assert/strict";
import { renameTaken } from "../frontend/src/lib/tags.js";

const conds = [
  { id: "eg", finish_tag: "BC-WL-EG", trade: "paint", work_package_id: "paint" },
  { id: "ep", finish_tag: "BC-WL-EP", trade: "paint", work_package_id: "paint" },
  { id: "fl", finish_tag: "CPT-1", trade: "flooring", work_package_id: "flooring" },
];
const ep = conds[1];
assert.equal(renameTaken(conds, ep, "BC-WL-EG")?.id, "eg", "an exact clash");
assert.equal(renameTaken(conds, ep, "bc wl eg")?.id, "eg", "the same finish written another way");
assert.equal(renameTaken(conds, ep, "BC-WL-EP"), null, "its own tag is not a clash");
assert.equal(renameTaken(conds, ep, "BC-WL-EP2"), null, "a new tag is free");
assert.equal(renameTaken(conds, ep, "CPT-1"), null, "another trade's tag is not this trade's finish");
assert.equal(renameTaken([], ep, "X"), null);
console.log("condition rename ok");
