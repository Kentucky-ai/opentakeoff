import assert from 'node:assert/strict';
import { manualMetrics, measureSpan, requireSimpleRunCut, validateManualGeometry, uniformScaleFromReference, MIN_REFERENCE_PX, copyManualShape, placeManualCopy } from '../frontend/src/lib/manualTakeoff.js';
import { AXES_SCHEMA, REGION_SCHEMA } from '../frontend/src/lib/calibration.js';

const dims = { w: 1200, h: 800 };
const ring = [[.1,.1],[.3,.1],[.3,.3],[.1,.3]];
const line = [[.1,.1],[.3,.3]];
// full precision in a shape (6 places, shedding float noise); only a display rounds to 2 (sweep 09)
const round = n => +n.toFixed(6);
assert.equal(uniformScaleFromReference(20,400),.05);
assert.equal(uniformScaleFromReference(20,800,2),.05);
for(const args of [[Infinity,1],[1,0],[1,1,NaN],[Number.MAX_VALUE,.1],[Number.MIN_VALUE,Number.MAX_VALUE]]) assert.throws(()=>uniformScaleFromReference(...args));
// two clicks on one spot (a double click) are no reference: 40 ft across 0.3 px was 38.6 ft per pixel, ~1,400x too large
assert.throws(()=>uniformScaleFromReference(40,.3),/too close together/);
assert.throws(()=>uniformScaleFromReference(40,MIN_REFERENCE_PX-.01),/too close together/);
assert.throws(()=>uniformScaleFromReference(40,2*MIN_REFERENCE_PX-.02,2),/too close together/);   // hi-res raster: judged in baseline pixels
assert.equal(uniformScaleFromReference(1,36),1/36);                                              // a 1 ft bar at 1/4" = 1'-0" (36 px) is a fine reference
assert.equal(uniformScaleFromReference(40,MIN_REFERENCE_PX),2);
for (const upp of [1 / 144, 1 / 18, 50 / 1728, .125, 200 / 144]) {
  const sheet = { units_per_px: upp, scale_origin: { confirmed: true } };
  const w = 240 * upp, h = 160 * upp, length = Math.hypot(w, h);
  assert.deepEqual(manualMetrics({ measure_role: 'floor_area', verts_norm: ring }, dims, upp, {}, sheet),
    { area_sf: round(w * h), perimeter_lf: round(2 * (w + h)) });
  assert.deepEqual(manualMetrics({ measure_role: 'linear', verts_norm: line }, dims, upp, { thickness_in: 6 }, sheet),
    { area_sf: round(length / 2), perimeter_lf: round(length) });
  assert.deepEqual(manualMetrics({ measure_role: 'surface_area', verts_norm: line, height_ft: 8.375 }, dims, upp, {}, sheet),
    { area_sf: round(length * 8.375), perimeter_lf: round(length) });
  assert(Math.abs(measureSpan(line, dims, sheet).feet - length) < 1e-9);
}
const axes = { calibration_axes: { schema_version: AXES_SCHEMA, confirmed: true, units_per_px_x: .05, units_per_px_y: .1 } };
assert(Math.abs(measureSpan(line, dims, axes).feet - 20) < 1e-9);
assert.equal(manualMetrics({ measure_role: 'floor_area', verts_norm: ring }, dims, 999, {}, axes).area_sf, 192);
const regions = { units_per_px: 999, calibration_regions: [
  { schema_version: REGION_SCHEMA, id: 'left', confirmed: true, bounds_norm: [0,0,.45,1], units_per_px: .05 },
  { schema_version: REGION_SCHEMA, id: 'right', confirmed: true, bounds_norm: [.55,0,1,1], units_per_px: .1 },
] };
assert(Math.abs(measureSpan(line, dims, regions).feet - Math.hypot(12,8)) < 1e-9);
assert.equal(measureSpan([[.3,.1],[.7,.1]], dims, regions).status, 'unsupported');
assert.equal(measureSpan(line, dims, { units_per_px: .05, scale_origin: { confirmed: false } }).status, 'unconfirmed');
assert.equal(measureSpan([[0,0],[Infinity,0]], dims, { units_per_px: .05 }).status, 'unsupported');
assert.equal(measureSpan(line, { w: Infinity, h: 800 }, { units_per_px: .05 }).status, 'missing');
for (const verts_norm of [[[0,0],[1,1],[0,1],[1,0]], [[0,0],[.1,0],[.2,0]], [[0,0],[NaN,0],[0,1]], [[0,0],[1.1,0],[0,1]]]) {
  assert.throws(() => validateManualGeometry({ measure_role: 'floor_area', verts_norm }));
}
assert.throws(() => validateManualGeometry({ measure_role: 'linear', verts_norm: [[.1,.1],[.1,.1]] }));
validateManualGeometry({ measure_role: 'floor_area', verts_norm: [...ring, ring[0]] });
validateManualGeometry({ measure_role: 'floor_area', verts_norm: [[.1,.1],[.4,.1],[.4,.2],[.2,.2],[.2,.4],[.1,.4]] });
for (const shape of [{ origin: { derived: { openings_lf: 3 } } }, { drywall_openings: [{}] }, { wall: { top: 'sloped' } }]) assert.throws(() => requireSimpleRunCut(shape), /openings or a wall profile/);
requireSimpleRunCut({});
assert.deepEqual(manualMetrics({measure_role:'count',verts_norm:[[.5,.5]]},null,0,{},{}),{count:1});
assert.throws(()=>manualMetrics({measure_role:'count',verts_norm:[[1.1,.5]]},null,0,{},{}));
assert.throws(()=>manualMetrics({measure_role:'count',verts_norm:[[.1,.5],[.2,.5]]},null,0,{},{}));
const source = { id:'old', gid:'source', sheet_id:'s', condition_id:'c', measure_role:'floor_area',
  verts_norm:[[.8,.8],[.99,.8],[.99,.99],[.8,.99]], verts_norm_holes:[[[.85,.85],[.9,.85],[.9,.9],[.85,.9]]],
  computed:{area_sf:999}, quantity_metadata:{source:'stale'}, origin:{method:'old',derived:{openings_lf:0}},
  stair:{kind:'landing'},wall:{base_aff_ft:2},drywall_openings:[] };
const before=JSON.stringify(source), copied=copyManualShape(source), placed=placeManualCopy(copied,'s');
assert.equal(placed.verts_norm[1][0],1); // All corners translate by .01, none clamp/shrink.
assert.equal(placed.verts_norm_holes.length,1);
const copyDims={w:1000,h:1000}, sheet={units_per_px:.1};
const physicalSource={...source,stair:undefined};
const physicalCopy={...placed,stair:undefined};
assert.deepEqual(manualMetrics(physicalCopy,copyDims,.1,{},sheet),manualMetrics(physicalSource,copyDims,.1,{},sheet));
assert(!Object.hasOwn(copied,'computed') && !Object.hasOwn(copied,'quantity_metadata'));
assert.equal(placed.src_gid,'source');
const cross=placeManualCopy(copied,'other');
assert.deepEqual(cross.verts_norm,source.verts_norm);assert.deepEqual(cross.verts_norm_holes,source.verts_norm_holes);
placed.verts_norm_holes[0][0][0]=0;assert.equal(JSON.stringify(source),before);
const curved=copyManualShape({sheet_id:'s',measure_role:'linear',curved:true,verts_norm:[[0,0],[.1,.1],[.2,0]],origin:{derived:{openings_lf:2}}});
assert.equal(placeManualCopy(curved,'other').curved,true);assert.equal(placeManualCopy(curved,'other').origin.derived.openings_lf,2);
// A cut piece measures 5.0051 LF, not its displayed 5.01. Reusing rounded
// length in an area ratio would give 40.08 SF instead of the exact 40.04.
assert.deepEqual(manualMetrics({ measure_role: 'surface_area', height_ft: 8, verts_norm: [[0,0],[.50051,0]] },
  { w: 100, h: 100 }, .1, {}, { units_per_px: .1 }), { area_sf: 40.0408, perimeter_lf: 5.0051 });
assert.throws(() => manualMetrics({ measure_role: 'surface_area', height_ft: 1e308, verts_norm: line }, dims, 1, {}, { units_per_px: 1 }), /finite/);
console.log('Manual authoring: independent scale/area/diagonal/surface matrix, regional and X/Y spans, invalid boundaries, cut precision and opening/profile refusal passed.');
