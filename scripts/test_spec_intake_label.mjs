// The Specifications tab's word for each intake state: a locked account's book says it needs the Plan Indexer, not "Queued".
import assert from "node:assert/strict";
import { specIntakeLabel } from "../frontend/src/lib/specIntakeLabel.js";
assert.equal(specIntakeLabel("locked"), "Needs the Plan Indexer");
assert.equal(specIntakeLabel("ready"), "Ready for cited lookup");
assert.equal(specIntakeLabel("error"), "Indexing stopped");
assert.equal(specIntakeLabel("queued"), "Queued for local indexing");
assert.equal(specIntakeLabel("waiting"), "Queued for local indexing");
console.log("spec intake label: ok");
