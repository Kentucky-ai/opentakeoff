import assert from "node:assert/strict";
import { costResponsibility, estimateView } from "../frontend/src/lib/estimateView.js";
const model = { scope_items: [{ id: "f", finish_tag: "A-1", work_package_id: "floors" },
  { id: "d", finish_tag: "A-1", work_package_id: "walls" }] };
const project = { work_packages: [{ id: "floors", label: "Floor finishes", scope_ownership: "contractor" },
  { id: "walls", label: "Walls", scope_ownership: "contractor" }] };
const priced = { lines: [
  { id: "floor", scope_item_ref: "f", cost_category: "material", cost_code: "floor", extended: 10 },
  { id: "labor", scope_item_ref: "d", cost_category: "labor", cost_code: "wall", extended: 40 },
  { id: "equipment", scope_item_ref: "d", cost_category: "equipment", cost_code: "wall", extended: 20 },
  { id: "unpriced", scope_item_ref: "d", cost_category: "material", extended: null },
  { id: "owner", scope_item_ref: "d", cost_category: "material", by_owner: true, extended: null },
  { id: "project", addon: true, cost_category: "other", extended: 5 },
  { id: "broken", scope_item_ref: "missing", finish_tag: "A-1", cost_category: "material", extended: 7 },
] };
const before = structuredClone({ model, project, priced });
const all = estimateView(priced, model, project);
assert.equal(all.directCost, 82);
assert.equal(all.unpriced, 1);
const walls = estimateView(priced, model, project, { packageId: "walls" });
assert.equal(walls.directCost, 60);
assert.deepEqual(walls.rows.map(r => r.id), ["labor", "equipment", "unpriced", "owner"]);
assert.equal(estimateView(priced, model, project, { packageId: "walls", category: "labor", costCode: "wall" }).directCost, 40);
const unassigned = estimateView(priced, model, project, { packageId: "__unassigned" });
assert.equal(unassigned.directCost, 12);
assert.equal(unassigned.rows.find(r => r.id === "broken").scope_ownership, "unresolved");
assert.deepEqual({ model, project, priced }, before);
const captured = { lines: [
  { id: "kept", scope_item_ref: "d", scope_ownership: "contractor", extended: 200 },
  { id: "others", scope_item_ref: "d", scope_ownership: "by_others", by_others: true, extended: null },
  { id: "pending", scope_item_ref: "d", scope_ownership: "unresolved", responsibility_pending: true, extended: null },
] };
const changedProject = { work_packages: [{ id: "walls", label: "Walls", scope_ownership: "owner_furnished" }] };
const capturedView = estimateView(captured, model, changedProject);
assert.equal(capturedView.rows[0].scope_ownership, "contractor");
assert.equal(capturedView.directCost, 200);
assert.equal(capturedView.unpriced, 1);
assert.equal(costResponsibility(captured.lines[0]), null);
assert.equal(costResponsibility(captured.lines[1]), "By others");
assert.equal(costResponsibility(captured.lines[2]), "Resolve responsibility");
assert.equal(costResponsibility({ by_owner: true }), "Owner supplies");
console.log("Mixed same-tag package/category/cost-code filters, unpriced/owner costs, unresolved scope isolation and immutable views passed.");
