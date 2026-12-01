import assert from "node:assert/strict";
import { resolveCalibration, calibrationExtras } from "../frontend/src/lib/calibration.js";
import { computeShapeMetrics } from "../frontend/src/lib/shapeMetrics.js";
import { wallRunsFromShapes, runSegments } from "../frontend/src/lib/wallGeometry.js";
import { wallRunsFromShapes as legacyRuns } from "../frontend/src/lib/wallModel.js";
import { quantityPreview } from "../frontend/src/lib/quantityPreview.js";
const deps = { dims: { w: 200, h: 200 }, upp: .5, scale_origin: { confirmed: true } };
const wall = { id: "w", sheet_id: "s", condition_id: "c", measure_role: "surface_area", height_ft: 8, verts_norm: [[0,0],[.2,0]], computed: { area_sf: 160 } };
const condition = { id: "c", trade: "drywall", measure_kind: "area", multiplier: 1 };
assert.equal(resolveCalibration(deps).confirmation, "confirmed");
assert.deepEqual(computeShapeMetrics(wall, deps.dims, deps.upp, condition, deps), { area_sf: 160, perimeter_lf: 20 });
assert.deepEqual(quantityPreview([{ shape: wall, dependencies: deps }], [condition]).quantities[0], { area_sf: 160, perimeter_lf: 20 });
const geo = { s: { w: 200, h: 200, upp: .5, scale_origin: { confirmed: true } } };
const runs = wallRunsFromShapes([wall], [condition], geo);
assert.equal(runs[0].heightFt, 8);
assert.equal(runSegments(runs[0])[0].len, 20);
assert.equal(runSegments(runs[0])[0].h * runSegments(runs[0])[0].len, 160);
assert.deepEqual(legacyRuns([wall], [condition], geo), runs);
for (const extra of [{ scale_origin: { confirmed: false } }, { scale_origin: { confirmed: "true" } },
  { scale_origin: [] }, { calibration_regions: [{ id: "detail" }] }, { calibration_axes: { x: .5, y: .8 } }]) {
  assert.throws(() => computeShapeMetrics(wall, deps.dims, deps.upp, condition, { ...deps, ...extra }));
  assert.equal(wallRunsFromShapes([wall], [condition], { s: { ...geo.s, ...extra } }).length, 0);
  assert.deepEqual(computeShapeMetrics({ measure_role: "count" }, null, 0, null, extra), { count: 1 });
}
const unsupported = { units_per_px: 0, calibration_regions: [{ id: "detail", scale: 1 }], calibration_axes: null };
assert.deepEqual(calibrationExtras(unsupported), { calibration_regions: unsupported.calibration_regions, calibration_axes: null });
assert.equal(resolveCalibration({ upp: 0 }).status, "missing");
assert.equal(resolveCalibration({ upp: .5 }).confirmation, "legacy_unrecorded");
console.log("Shared uniform ruler matches canvas/agent/MCP arithmetic and wall runs; counts bypass physical calibration; unsupported metadata is preserved.");

const unresolved = { ...condition, height_ft: 8, parameter_metadata: { height_ft: { dimension: 'length', unit: 'm', origin: 'user' } } };
assert.throws(() => computeShapeMetrics({ ...wall, height_ft: undefined }, deps.dims, deps.upp, unresolved, deps), /resolved parameter in feet/);
assert.deepEqual(computeShapeMetrics(wall, deps.dims, deps.upp, unresolved, deps), { area_sf: 160, perimeter_lf: 20 }); // Saved drawn height is already feet.
const { conditionSurfaceHeight } = await import('../frontend/src/lib/genericConditions.js');
assert.equal(conditionSurfaceHeight({ params: { height_ft: 8 }, parameter_metadata: { height_ft: { dimension: 'length', unit: 'ft', origin: 'user' } } }), 8);
assert.equal(conditionSurfaceHeight(unresolved), null);
