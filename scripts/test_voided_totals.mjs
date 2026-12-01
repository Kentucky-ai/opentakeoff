// Voided sheets: the canvas totals leave a voided sheet's takeoff out at once (the same rule as the estimate commit,
// backend/voided.py), and restoring the sheet puts every figure back exactly.
import assert from "node:assert/strict";
import { conditionTotals, sheetTotals, conditionRows, sheetGroupedRows, labelGroupedRows, setVoidedSheets, isVoidedSheet } from "../frontend/src/lib/totals.js";

const conds = [{ id: "c1", name: "EP-1", measure_kind: "area", buildup: [] }, { id: "c2", name: "Door", measure_kind: "count", buildup: [] }];
const shapes = [
  { id: "a", sheet_id: "set.pdf#5", condition_id: "c1", measure_role: "floor_area", computed: { area_sf: 809.01 }, origin: { reviewed: true } },
  { id: "b", sheet_id: "set.pdf#8", condition_id: "c1", measure_role: "floor_area", computed: { area_sf: 3512.47 }, origin: { reviewed: true } },
  { id: "c", sheet_id: "set.pdf", condition_id: "c2", measure_role: "count", computed: { count: 1 }, origin: { reviewed: true } },
  { id: "d", sheet_id: "set.pdf#8", condition_id: "c2", measure_role: "count", computed: { count: 1 }, origin: { reviewed: true } },
];
const sf = (rows, id) => rows.find((r) => r.id === id || r.condition_id === id);
const area = () => conditionTotals(conds, shapes).find((r) => r.id === "c1");
const full = JSON.stringify(conditionTotals(conds, shapes));
const fullArea = area();

setVoidedSheets(["set.pdf#8"]);
assert.ok(isVoidedSheet("set.pdf#8") && !isVoidedSheet("set.pdf#5"));
const dropped = area();
assert.equal(fullArea.total_sf, 4321.48);
assert.equal(dropped.total_sf, 809.01, "the voided sheet's 3,512.47 SF left the total, to the hundredth");
assert.equal(dropped.shape_count, 1);
const rows = conditionRows(conds, shapes);
const c1 = rows.get ? rows.get("c1") : sf(rows, "c1");
assert.ok(c1, "conditionRows has the condition");
assert.equal(JSON.stringify(sheetTotals(conds, shapes)).includes("3512.47"), false, "sheet totals leave it out too");

assert.equal(JSON.stringify(sheetGroupedRows(conds, shapes)).includes("3512.47"), false, "the by-sheet report leaves it out");
assert.equal(JSON.stringify(labelGroupedRows(conds, shapes, [])).includes("3512.47"), false, "the by-label report leaves it out");

setVoidedSheets([]);
assert.equal(JSON.stringify(conditionTotals(conds, shapes)), full, "restore puts every figure back exactly");

// page 1 of a file is "name" or "name#1": one sheet either way
setVoidedSheets(["set.pdf#1"]);
assert.ok(isVoidedSheet("set.pdf") && isVoidedSheet("set.pdf#1"));
setVoidedSheets([]);
console.log("voided totals: ok");
