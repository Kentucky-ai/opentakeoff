import assert from "node:assert/strict";
import { axesFromReferences, resolveCalibration, AXES_SCHEMA } from "../frontend/src/lib/calibration.js";
import { computeShapeMetrics } from "../frontend/src/lib/shapeMetrics.js";
import { restoreRevisionShapes } from "../frontend/src/lib/revisionRestore.mjs";
const axes = { schema_version: AXES_SCHEMA, units_per_px_x: .1, units_per_px_y: .2, confirmed: true };
const dims = { w: 100, h: 100 }, sheet = { upp: 99, calibration_axes: axes };
assert.deepEqual(axesFromReferences(5, 10, .5, .5, dims), axes);
const square = { sheet_id: "source", measure_role: "floor_area", verts_norm: [[.1,.1],[.3,.1],[.3,.3],[.1,.3]] };
assert.deepEqual(computeShapeMetrics(square, dims, 99, {}, sheet), { area_sf: 8, perimeter_lf: 12 });
const diagonal = { ...square, measure_role: "linear", verts_norm: [[.1,.1],[.3,.3]] };
assert.equal(computeShapeMetrics(diagonal, dims, 99, {}, sheet).perimeter_lf, 4.472136);   // full precision, not 4.47
assert.deepEqual(computeShapeMetrics({ ...diagonal, measure_role: "surface_area", height_ft: 8 }, dims, 99, {}, sheet), { area_sf: 35.777088, perimeter_lf: 4.472136 });
assert.equal(resolveCalibration(sheet).status, "unsupported");
for (const bad of [{ ...axes, confirmed: 1 }, { ...axes, units_per_px_y: 0 }, { ...axes, units_per_px_x: "0.1" },
  { ...axes, units_per_px_x: Infinity }, { ...axes, schema_version: "unknown" }, { ...axes, extra: true }]) {
  assert.equal(resolveCalibration({ ...sheet, calibration_axes: bad }, "floor_area", square).status, "unsupported");
}
const cutout = { ...square, verts_norm_holes: [[[.15,.15],[.2,.15],[.2,.2],[.15,.2]]] };
assert.deepEqual(computeShapeMetrics(cutout, dims, 99, {}, sheet), { area_sf: 7.5, perimeter_lf: 15 });
for (const bad of [{ ...square, curved: true }, { ...square, stair: {} },
  { ...square, verts_norm: [[-1,.1],[.3,.1]] }]) assert.throws(() => computeShapeMetrics(bad, dims, 99, {}, sheet));
assert.throws(() => computeShapeMetrics(square, dims, 99, {}, { ...sheet, calibration_regions: [{}] }));
assert.throws(() => computeShapeMetrics(square, dims, 99, { drywall: {} }, sheet));
assert.throws(() => computeShapeMetrics(square, dims, 99, {}, { calibration_axes: { ...axes, units_per_px_x: 1e-300, units_per_px_y: 1e300 } }));
assert.deepEqual(computeShapeMetrics({ measure_role: "count" }, null, 0, null, { calibration_axes: { invalid: true } }), { count: 1 });
const restored = await restoreRevisionShapes({ shapes: [{ ...square, computed: { area_sf: 999 } }] }, async () => ({ dims, upp: 99, calibration: sheet }));
assert.equal(restored[0].computed.area_sf, 8);
const enlarged = { ...axes, units_per_px_y: .4 };
const changed = await restoreRevisionShapes({ shapes: restored }, async () => ({ dims, upp: 99, calibration: { calibration_axes: enlarged } }));
assert.equal(changed[0].computed.area_sf, 16);
console.log("Independent orthogonal area, diagonal length, wall surface, current-axis restore and conservative refusals passed; global 99 was withheld.");
