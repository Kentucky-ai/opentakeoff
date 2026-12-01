import assert from "node:assert/strict";
import { resolveCalibration, regionFromReference, REGION_SCHEMA } from "../frontend/src/lib/calibration.js";
import { computeShapeMetrics } from "../frontend/src/lib/shapeMetrics.js";
const regions = [
  { schema_version: REGION_SCHEMA, id: "plan", bounds_norm: [0,0,.45,1], units_per_px: .1, confirmed: true },
  { schema_version: REGION_SCHEMA, id: "detail", bounds_norm: [.55,0,1,1], units_per_px: .2, confirmed: true },
];
const sheet = { upp: 99, calibration_regions: regions }; // Never use this unrelated global ruler.
assert.deepEqual(regionFromReference("plan", [0,0,.45,1],4.5,{w:100,h:100}), regions[0]);
assert.throws(() => regionFromReference("plan",[0,0,.45,1],0,{w:100,h:100}));
const a = { measure_role: "floor_area", verts_norm: [[.1,.1],[.3,.1],[.3,.3],[.1,.3]] };
const b = { ...a, verts_norm: [[.6,.1],[.8,.1],[.8,.3],[.6,.3]] };
assert.equal(computeShapeMetrics(a, {w:100,h:100}, 99, {}, sheet).area_sf, 4);
assert.equal(computeShapeMetrics(b, {w:100,h:100}, 99, {}, sheet).area_sf, 16);
assert.equal(resolveCalibration(sheet, "floor_area", a).region_id, "plan");
assert.equal(resolveCalibration(sheet).status, "unsupported");
for (const shape of [{...a, verts_norm:[[.3,.2],[.7,.2]]}, {...a, curved:true}, {...a, verts_norm:[[.46,.1],[.54,.1]]}]) {
  assert.equal(resolveCalibration(sheet, "linear", shape).status, "unsupported");
}
const overlap = {...sheet,calibration_regions:[...regions,{...regions[0],id:"overlap",bounds_norm:[.2,.2,.4,.4]}]};
assert.equal(resolveCalibration(overlap,"floor_area",a).status,"unsupported");
assert.equal(resolveCalibration({...sheet,calibration_axes:{x:.1,y:.2}},"floor_area",a).status,"unsupported");
assert.equal(resolveCalibration({...sheet,calibration_regions:[{...regions[0],confirmed:1}]},"floor_area",a).status,"unsupported");
assert.deepEqual(computeShapeMetrics({measure_role:"count"},null,0,null,sheet),{count:1});
console.log("Contained regional areas use independent scales; crossing, overlap, unsupported topology and axes refuse; counts bypass scale.");
// the trade cards (siding, glazing) read outlines through ringFeet: a viewport scale where the sheet has one
import { ringFeet } from "../frontend/src/lib/calibration.js";
const dims = { w: 100, h: 100 };
const wall = { verts_norm: [[.1, .1], [.3, .1], [.3, .3], [.1, .3]] };                    // inside "plan" (.1 ft/px)
assert.deepEqual(ringFeet(wall, dims, sheet).map(p => p.map(v => Math.round(v * 100) / 100)), [[1, 1], [3, 1], [3, 3], [1, 3]]);
assert.equal(ringFeet({ verts_norm: [[.3, .2], [.7, .2], [.7, .4]] }, dims, sheet), null);   // crosses a box edge: no scale, never the sheet's
assert.equal(ringFeet({ verts_norm: [[.47, .2], [.5, .2], [.5, .4]] }, dims, { ...sheet, units_per_px: .5 })[1][0], 25);   // clear of every viewport: the sheet's own scale
assert.equal(ringFeet(wall, dims, { units_per_px: .5 })[1][0], 15);                          // no viewports: the sheet scale
assert.equal(ringFeet(wall, dims, {}), null);
console.log("Trade-card outlines use the viewport scale that holds them; crossing outlines have none.");
