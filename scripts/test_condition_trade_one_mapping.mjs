// One condition → trade mapping for the canvas and the Estimate (live test 2026-12-14 #57: a Flooring-type Area condition
// was filed under GENERAL in the Estimate, by the General work package it sat in, while the canvas read Flooring).
import assert from "node:assert/strict";
import { groupByTrade, tradeKeyOf } from "../frontend/src/lib/conditionTrades.js";
import { estimateView } from "../frontend/src/lib/estimateView.js";
import { groupRows, lineTrade } from "../frontend/src/lib/projectWorkspace.js";

const withFlooring = [{ id: "general", label: "General", trade: "general" }, { id: "flooring", label: "Flooring", trade: "flooring" }];
const generalOnly = [{ id: "general", label: "General", trade: "general" }];
const scope = [
  { id: "s1", finish_tag: "LVT-A", measure_kind: "area", flooring_type: "lvt", trade: "", work_package_id: "general" },   // the bug
  { id: "s2", finish_tag: "PT-1", trade: "painting", work_package_id: "general" },                                        // its own trade
  { id: "s3", finish_tag: "MISC", trade: "", work_package_id: "general", flooring_type: "unknown" },                       // nothing says: General
  { id: "s4", finish_tag: "FL-1", trade: "", work_package_id: "flooring" },                                                // its package
];
const priced = { lines: scope.map((s) => ({ id: `L-${s.id}`, scope_item_ref: s.id, finish_tag: s.finish_tag, item: "x" })) };

for (const packages of [withFlooring, generalOnly]) {
  const here = scope.filter((s) => packages.some((p) => p.id === s.work_package_id));   // conditions of this project's packages
  const rows = estimateView({ lines: priced.lines.filter((l) => here.some((s) => s.id === l.scope_item_ref)) }, { scope_items: here }, { work_packages: packages }).rows;
  const rail = new Map(groupByTrade(here, packages).flatMap((g) => g.items.map((c) => [c.finish_tag, g.label])));
  const est = new Map(rows.map((r) => [r.finish_tag, lineTrade(r)]));
  assert.equal(est.get("LVT-A"), "Flooring", "a Flooring-type condition is Flooring in the Estimate");
  assert.equal(rail.get("LVT-A"), "Flooring", "and on the canvas");
  for (const [tag, label] of rail) assert.equal(est.get(tag), label, `${tag}: canvas and Estimate agree (${packages.length} packages)`);
  assert.equal(est.get("MISC"), "General");
  assert.equal(est.get("PT-1"), "Painting");
  // grouping by trade and the trade tabs read the same
  assert.deepEqual(groupRows(rows, "trade").find((g) => g.rows.some((r) => r.finish_tag === "LVT-A")).rows.map((r) => r.finish_tag).sort(),
    packages === withFlooring ? ["FL-1", "LVT-A"] : ["LVT-A"]);
}
// with a Flooring package the line joins it (its tab), else a Flooring group of its own
assert.equal(estimateView(priced, { scope_items: scope }, { work_packages: withFlooring }).rows[0].package_id, "flooring");
assert.equal(estimateView(priced, { scope_items: scope }, { work_packages: generalOnly }).rows[0].package_id, "trade:flooring");
// the mapping's order: the condition's trade, then its flooring type, then its package, then its words
assert.equal(tradeKeyOf({ trade: "framing", flooring_type: "lvt", work_package_id: "flooring" }, withFlooring), "framing");
assert.equal(tradeKeyOf({ flooring_type: "carpet", work_package_id: "general" }, withFlooring), "flooring");
// a hand-added line (no condition) keeps the trade it was added under
const addon = estimateView({ lines: [{ id: "ADD-1", addon: true, item: "Crane", work_package_id: "general" }] }, { scope_items: [] }, { work_packages: withFlooring }).rows[0];
assert.equal(addon.package_id, "general");
console.log("condition trade, one mapping: ok");
