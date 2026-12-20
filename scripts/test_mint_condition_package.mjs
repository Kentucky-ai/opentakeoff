// The package a condition made in the Add condition dialog is filed in, from the dialog's own spec through the canvas's
// mint (lib/mintCondition.js). Coordinator check of 16d16de23 (real clicks, fresh account, Flooring and Doors, no General
// trade, picker on Doors): "Another trade…" → General, G-1, was saved with work_package_id "doors" while the toast said a
// General package was added; Paint and Flooring typed there landed in Doors too. The dialog put the active package's id
// into its spec and the mint spread the spec over the package it had chosen.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { genericConditionSpec } from "../frontend/src/lib/genericConditions.js";
import { conditionInput } from "../frontend/src/lib/projectPackages.js";
import { mintedCondition } from "../frontend/src/lib/mintCondition.js";

const caps = { work_packages: [{ id: "flooring", label: "Flooring", trade: "flooring", suite_id: "flooring" },
  { id: "doors", label: "Doors", trade: "doors" }], active_work_package_id: "doors" };
// what the dialog hands over for "Another trade…": the spec, as built in AddConditionDialog (the active package's id
// included, as an older dialog or another caller may still send)
const fromDialog = (trade) => ({ ...genericConditionSpec(trade, "area", ""), parameter_metadata: {}, work_package_id: "doors" });
const mint = (generic, extra = {}) => mintedCondition({ id: "c", tag: "X-1", capabilities: caps, generic: conditionInput(caps, generic), look: {}, ...extra });

assert.equal(mint(fromDialog("general")).work_package_id, "general", "G-1: General, never the trade on screen");
assert.equal(mint(fromDialog("paint")).work_package_id, "general", "a trade the project lacks: General owns it");
assert.equal(mint(fromDialog("flooring")).work_package_id, "flooring", "Flooring typed as a trade: the Flooring package");
assert.equal(mint(fromDialog("doors")).work_package_id, "doors", "the active trade's own condition stays there");
assert.equal(mint({ suite_id: "flooring" }).work_package_id, "flooring", "the dialog's Flooring kind");
// an explicit package is kept only when it is that trade's own (the active Doors package for a doors count, a second
// Flooring package for a flooring condition made "like" one of it)
const two = { ...caps, work_packages: [...caps.work_packages, { id: "flooring-east", label: "Flooring east", trade: "flooring", suite_id: "flooring" }] };
assert.equal(mintedCondition({ id: "c", tag: "X", capabilities: two, generic: { trade: "flooring", measure_kind: "linear", work_package_id: "flooring-east" } }).work_package_id, "flooring-east");
assert.equal(mintedCondition({ id: "c", tag: "X", capabilities: two, generic: { trade: "general", work_package_id: "flooring-east" } }).work_package_id, "general");
// the dialog no longer sends the active package's id, and the canvas mints through the helper
const dialog = readFileSync(new URL("../frontend/src/components/AddConditionDialog.jsx", import.meta.url), "utf8");
assert.doesNotMatch(dialog, /work_package_id: workPackageId/);
const canvas = readFileSync(new URL("../frontend/src/pages/TakeoffCanvas.jsx", import.meta.url), "latin1");
assert.match(canvas, /const c = mintedCondition\(\{/);
console.log("mint condition package: ok");
