// The Takeoffs panel rows count accepted takeoff, as the Conditions list and the estimate do (frontend/src/lib/totals.js
// conditionRows): a revision's carried 219 SF suggestion beside the kept 219 SF read 438 SF there (doors trade check
// 2026-11-21). The waiting suggestions are counted apart.
import assert from "node:assert/strict";
import { conditionRows } from "../frontend/src/lib/totals.js";

const conds = [{ id: "g", finish_tag: "GL-IGU-01" }, { id: "d", finish_tag: "HM-DR-3070", multiplier: 2 }];
const shapes = [
  { id: "a", condition_id: "g", sheet_id: "A401", measure_role: "floor_area", computed: { area_sf: 219 } },
  { id: "b", condition_id: "g", sheet_id: "A401-rev1", measure_role: "floor_area", computed: { area_sf: 219 }, origin: { reviewed: false } },
  { id: "c", condition_id: "d", sheet_id: "A131", measure_role: "count", computed: { count: 1 } },
];
const all = conditionRows(conds, shapes);
assert.equal(all.get("g").floor_sf, 219);
assert.equal(all.get("g").pending, 1);
assert.equal(all.get("d").ea, 2);
const rev = conditionRows(conds, shapes, ["A401-rev1"]);
assert.equal(rev.get("g").floor_sf, 0);
assert.equal(rev.get("g").pending, 1);
console.log("condition rows accepted ok");
