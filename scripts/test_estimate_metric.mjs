// A metric company's Estimate (tester report W6 on 90d2dcfa9): the grid read "1,210.17 SF" while the canvas and the
// proposal read m². The Estimate takes its units the way the exports do (backend/export_units.py system: the estimate's
// own, else the canvas's, else the company's) and shows a measured line in m / m² / m³ with its price per the metric
// unit, as the proposal does (export_units.qty / price): the amount is the same dollars, priced on the engine's
// quantity. A figure typed in the metric unit is saved in the stored (imperial) unit.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { quantitySanity, rateSanity } from "../frontend/src/lib/estimateGrid.js";
import { estimateUnits, metricLine, metricMeasured, toStoredQty, toStoredRate } from "../frontend/src/lib/units.js";

assert.equal(estimateUnits({ model: { units_system: "metric" } }), "metric");
assert.equal(estimateUnits({ model: { units_system: "imperial" }, canvas: "metric" }), "metric");
assert.equal(estimateUnits({ model: {}, company: "metric" }), "metric");
assert.equal(estimateUnits({ model: {}, canvas: "imperial", company: "metric" }), "imperial", "the canvas's own choice wins over the company's");
assert.equal(estimateUnits({ model: {} }), "imperial");

const sf = { id: "1", qty: 13026.16, base_qty: 12000, takeoff_qty: 13026.16, unit: "SF", unit_price: 2.5, library_price: 2, extended: 32565.9 };
const m = metricLine(sf, "metric");
assert.equal(m.unit, "m²");
assert.ok(Math.abs(m.qty - 1210.17) < 0.005, `13,026.16 SF is 1,210.17 m² (${m.qty})`);
assert.ok(Math.abs(m.unit_price - 2.5 / 0.09290304) < 1e-9, "the price per m²");
assert.ok(Math.abs(m.library_price - 2 / 0.09290304) < 1e-9);
assert.equal(m.extended, sf.extended, "the amount is the same dollars");
assert.equal(metricLine(sf, "imperial"), sf, "imperial: the line as it is");
const ea = { id: "2", qty: 4, unit: "EA", unit_price: 10 };
assert.equal(metricLine(ea, "metric"), ea, "a count does not convert");
assert.equal(metricLine({ id: "3", qty: 100, unit: "lf", unit_price: 3 }, "metric").unit, "m");

// typed in the metric unit, saved in the stored unit
assert.equal(toStoredQty(m, 1210.17), Math.round(1210.17 / 0.09290304 * 100) / 100, "to the 2 decimals the estimate prices (test_estimate_metric_typed_qty)");
assert.ok(Math.abs(toStoredRate(m, 26.91) - 26.91 * 0.09290304) < 1e-9);
assert.equal(toStoredQty(m, null), null);
assert.equal(toStoredQty(ea, 5), 5);
assert.equal(toStoredRate(sf, 3), 3, "an imperial line's figures go as typed");
assert.ok(Number.isNaN(toStoredQty(m, NaN)), "a refused figure stays refused");

// a condition's measured quantity in its group header
assert.deepEqual(metricMeasured({ qty: 100, unit: "LF", field: "perimeter_lf" }, "metric"), { qty: 30.48, unit: "m", field: "perimeter_lf" });
assert.deepEqual(metricMeasured({ qty: 3, unit: "EA" }, "metric"), { qty: 3, unit: "EA" });

// the questions before a typed figure lands know the metric units (a figure past any one line, per m² as per SF)
assert.equal(quantitySanity({ value: 900_000, unit: "m²" }), null);
assert.equal(quantitySanity({ value: 1_000_000, unit: "m²" }).kind, "huge");
assert.equal(rateSanity({ value: 50_000, unit: "m²" }), null, "$50,000/m² is under $10,000/SF");
assert.equal(rateSanity({ value: 200_000, unit: "m²" }).kind, "rate");

// the wiring: the grid's rows are shown in the estimate's units, and what is typed is saved in the stored unit
const wb = readFileSync(new URL("../frontend/src/components/EstimateWorkbench.jsx", import.meta.url), "utf8");
assert.match(wb, /metricLine\(/, "the rows are shown in the estimate's units");
const commitQty = wb.slice(wb.indexOf("async function commitQty"), wb.indexOf("const canAddLabor"));
assert.ok(commitQty.includes("toStoredQty(row, value)") && commitQty.includes("storedLine(row).qty"), "a typed quantity, and its Undo, in the stored unit");
const commitRate = wb.slice(wb.indexOf("async function commitRate"), wb.indexOf("async function priceFromCompanyItem"));
assert.ok((commitRate.match(/toStoredRate\(row, /g) || []).length >= 3, "a typed price, its Undo and its keep in the stored unit");
const tab = readFileSync(new URL("../frontend/src/pages/project/EstimateTab.jsx", import.meta.url), "utf8");
assert.match(tab, /estimateUnits\(/, "the Estimate reads its units as the exports do");
console.log("estimate metric: ok");
