// A condition group's header names the sheets its shapes are on, not the sheet its scope item was first read or traced
// on (retest 2026-12-16: "1,177.31 SF measured on A1-101" for a condition measured on A1-111).
import assert from "node:assert/strict";
import fs from "node:fs";
import { measuredSheetsByTag, measuredOnText, measuredWords } from "../frontend/src/lib/estimateGrid.js";

const ann = {
  conditions: [{ id: "c1", finish_tag: "LVT-Living" }, { id: "c2", finish_tag: "CPT" }],
  shapes: [
    { id: "a", condition_id: "c1", sheet_id: "set.pdf#11", computed: { area_sf: 294 }, origin: { reviewed: true } },
    { id: "b", condition_id: "c1", sheet_id: "set.pdf#11", measure_role: "deduct", computed: { area_sf: 40 } },
    { id: "c", condition_id: "c1", sheet_id: "set.pdf#2", computed: { area_sf: 100 }, origin: { reviewed: false } },
    { id: "d", condition_id: "c2", sheet_id: "set.pdf#2", computed: { area_sf: 50 } },
    { id: "e", condition_id: "c2", sheet_id: "set.pdf", computed: { area_sf: 500 } },
    { id: "f", condition_id: "c2", sheet_id: "set.pdf#1", computed: { area_sf: 10 } },
  ],
};
const by = measuredSheetsByTag(ann);
assert.deepEqual(by.get("lvt-living"), ["set.pdf#11"], "kept shapes only, no deduction: A1-111 alone");
assert.deepEqual(by.get("cpt"), ["set.pdf", "set.pdf#2"], "most measured first; page 1 is the bare file");
const names = new Map([["set.pdf#11", "A1-111"], ["set.pdf#2", "A1-101"], ["set.pdf", "A0-001"]]);
const label = (k) => names.get(k) || k;
assert.equal(measuredWords({ qty: 294, unit: "SF" }, measuredOnText(by.get("lvt-living"), label)), "294 SF measured on A1-111");
assert.equal(measuredOnText(by.get("cpt"), label), "A0-001 and A1-101");
assert.equal(measuredOnText(["a", "b", "c"], label), "3 sheets");
assert.equal(measuredOnText([], label), "");

const wb = fs.readFileSync(new URL("../frontend/src/components/EstimateWorkbench.jsx", import.meta.url), "utf8");
assert.ok(/const gkeys = gsi \? conditionSheets\?\.get\?\.\(/.test(wb) && /gkeys\.length \? measuredOnText\(gkeys/.test(wb),
  "the header reads where the condition's shapes are, the source sheet only when the canvas has none");
const tab = fs.readFileSync(new URL("../frontend/src/pages/project/EstimateTab.jsx", import.meta.url), "utf8");
assert.ok(/setConditionSheets\(measuredSheetsByTag\(ann\)\)/.test(tab) && /conditionSheets=\{conditionSheets\}/.test(tab));
console.log("estimate measured on sheets: ok");
