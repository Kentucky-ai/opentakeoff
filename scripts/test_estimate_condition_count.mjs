// The Estimate's "N lines · M conditions" counts conditions, never add-ons (tester 2026-12-15, item 11a: a bid with two
// conditions and two add-ons said "4 conditions"). Fictional lines.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { conditionCountOf } from "../frontend/src/lib/estimateGrid.js";

const rows = [
  { id: "L1", finish_tag: "CPT-1", scope_item_ref: "s1", role: "finish" },
  { id: "L2", finish_tag: "CPT-1", scope_item_ref: "s1", role: "labor" },
  { id: "L3", finish_tag: "LVT-1", scope_item_ref: "s2", role: "finish" },
  { id: "ADD-sup", finish_tag: "", scope_item_ref: null, addon: true, item: "Supervision" },
  { id: "ADD-mob-labor", finish_tag: "", scope_item_ref: null, addon: true, item: "Mobilization" },
  { id: "ADD-coded", finish_tag: "", scope_item_ref: null, addon: true, code: "R-900", item: "Crane" },
];
assert.equal(conditionCountOf(rows), 2);
assert.equal(conditionCountOf(rows.filter((r) => r.addon)), 0);
assert.equal(conditionCountOf([]), 0);
const wb = readFileSync(new URL("../frontend/src/components/EstimateWorkbench.jsx", import.meta.url), "utf8");
assert.match(wb, /const conditionCount = conditionCountOf\(view\.rows\);/);
console.log("estimate condition count ok");
