// The estimate's condition group header says the condition's own measured quantity and unit (live test 2026-12, #74):
// a 591 SF drywall area condition read "59.13 EA measured" — its first line's (the studs') quantity and unit.
import assert from "node:assert/strict";
import fs from "node:fs";
import { conditionMeasured } from "../frontend/src/lib/estimateGrid.js";

const wall = { id: "si1", finish_tag: "GWB-1", measure: { area_sf: 591, perimeter_lf: 98.5, source: "canvas" } };
assert.deepEqual(conditionMeasured(wall, "area"), { qty: 591, unit: "SF", field: "area_sf" }, "an area condition reads its SF");
assert.deepEqual(conditionMeasured(wall), { qty: 591, unit: "SF", field: "area_sf" }, "kind unknown: the area, not the outline");
const run = { measure: { perimeter_lf: 120, wall_sf: 1080 } };
assert.deepEqual(conditionMeasured(run, "linear"), { qty: 120, unit: "LF", field: "perimeter_lf" }, "a linear wall reads its LF");
assert.equal(conditionMeasured(run).unit, "SF", "without its kind a wall run reads its surface, as the engine prices it");
assert.deepEqual(conditionMeasured({ measure: { count: 14 } }, "count"), { qty: 14, unit: "EA", field: "count" });
assert.deepEqual(conditionMeasured({ measure: { volume_cy: 8.89, area_sf: 240 } }), { qty: 8.89, unit: "CY", field: "volume_cy" });
assert.equal(conditionMeasured({ measure: {} }, "area"), null, "nothing measured yet: no quantity is made up");
assert.equal(conditionMeasured({ measure: { area_sf: 0 } }), null);
assert.equal(conditionMeasured(null), null);
console.log("a condition group reads the condition's own measured quantity and unit");

// the header reads it, never the first line's quantity
const wb = fs.readFileSync(new URL("../frontend/src/components/EstimateWorkbench.jsx", import.meta.url), "utf8");
assert.match(wb, /const gm = gsi \? (?:metricMeasured\()?conditionMeasured\(gsi, conditionKinds\?\.get\?\./);
assert.doesNotMatch(wb, /gfirst\.takeoff_qty \?\? gfirst\.qty/, "the first line's qty is not the condition's");
const tab = fs.readFileSync(new URL("../frontend/src/pages/project/EstimateTab.jsx", import.meta.url), "utf8");
assert.match(tab, /conditionKinds=\{conditionKinds\}/, "the Estimate tab passes each condition's measure kind");
console.log("the group header shows it");
