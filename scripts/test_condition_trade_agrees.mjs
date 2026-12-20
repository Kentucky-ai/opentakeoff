// The canvas's Conditions rail and the Estimate file a condition under the same trade (live test 2026-12-14 #36: FL-1
// and WALL-1 read "General" on the canvas — no trade named, no floor words — while the Estimate put their lines under
// the Flooring work package they were filed in). Both now read the condition's work package first.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { groupByTrade, tradeConditionIds, tradeCount, tradeKeyOf, withHiddenTrades } from "../frontend/src/lib/conditionTrades.js";
import { estimateView } from "../frontend/src/lib/estimateView.js";
import { lineTrade } from "../frontend/src/lib/projectWorkspace.js";

const packages = [{ id: "flooring", label: "Flooring", trade: "flooring" }, { id: "general", label: "General", trade: "general" },
  { id: "pt", label: "Painting & coatings", trade: "painting" }];
const conds = [
  { id: "c1", finish_tag: "FL-1", trade: "", work_package_id: "flooring" },
  { id: "c2", finish_tag: "WALL-1", trade: "general", work_package_id: "flooring" },
  { id: "c3", finish_tag: "PT-1", trade: "", work_package_id: "pt" },
  { id: "c4", finish_tag: "MISC", trade: "", work_package_id: "general" },
  { id: "c5", finish_tag: "CPT-2", name: "Carpet tile" },   // no package: its own words still decide
];
// the canvas rail
const g = groupByTrade(conds, packages);
assert.deepEqual(g.map((x) => [x.label, x.items.map((c) => c.finish_tag)]),
  [["Flooring", ["FL-1", "WALL-1", "CPT-2"]], ["Painting & coatings", ["PT-1"]], ["General", ["MISC"]]],
  "one Flooring header: the package's conditions and the one that only says it is a floor; packages by their own label");
assert.equal(tradeKeyOf(conds[0], packages), "flooring");
assert.equal(tradeKeyOf(conds[1], packages), "flooring", "WALL-1 is filed in Flooring: the rail says so");
assert.equal(tradeKeyOf(conds[3], packages), "general");
assert.equal(tradeKeyOf(conds[4], packages), "flooring", "no package: its words");
assert.equal(tradeKeyOf(conds[0]), "general", "without packages the old reading stands (the bug's General)");
assert.deepEqual(tradeConditionIds(conds, "flooring", packages), ["c1", "c2", "c5"]);
assert.equal(tradeCount(conds, packages), 3);
assert.equal(tradeKeyOf({ work_package_id: "x" }, [{ id: "x", label: "Misc work" }]), "pkg:x", "a package with no trade is its own group");
assert.equal(groupByTrade([{ id: "z", work_package_id: "x" }], [{ id: "x", label: "Misc work" }])[0].label, "Misc work");
assert.deepEqual([...withHiddenTrades(new Set(), conds, new Set(["painting"]), packages)].sort(), ["c3"]);
assert.equal(g.at(-1).key, "general", "General last");
// the Estimate, for the lines of FL-1, WALL-1 and PT-1: the same words
const model = { scope_items: conds.slice(0, 4).map((c) => ({ id: `s-${c.id}`, finish_tag: c.finish_tag, work_package_id: c.work_package_id })) };
const priced = { lines: conds.slice(0, 4).map((c) => ({ id: `L-${c.id}`, scope_item_ref: `s-${c.id}`, finish_tag: c.finish_tag, item: "x", trade: c.trade })) };
const rows = estimateView(priced, model, { work_packages: packages }).rows;
const rail = new Map(g.flatMap((grp) => grp.items.map((c) => [c.finish_tag, grp.label])));
for (const r of rows) assert.equal(lineTrade(r), rail.get(r.finish_tag), `${r.finish_tag}: canvas and Estimate agree`);
// the canvas passes its packages
const src = readFileSync(new URL("../frontend/src/pages/TakeoffCanvas.jsx", import.meta.url), "latin1");
assert.match(src, /groupByTrade\(railConds, railPackages\)/);
assert.match(src, /tradeConditionIds\(conditions, key, capabilities\?\.work_packages\)/);
assert.match(src, /withHiddenTrades\(prev, conditions\.filter\(\(c\) => c\.id !== activeCond\), hiddenTrades, capabilities\?\.work_packages\)/);
console.log("condition trade agrees: ok");
