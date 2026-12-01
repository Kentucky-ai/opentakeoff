// The elevation and the saved takeoff use the same developed faces. This
// computes one authored run before multipliers/waste; pricing stays downstream.
import { wallModelFromDoc, isTileCondition } from './wallModel.js';

export function hasFlooringSurface(shape, condition) {
  return shape.measure_role === 'surface_area' && !condition?.drywall
    && isTileCondition(condition) && !!shape.wall
    && ['openings', 'niches', 'benches', 'curbs', 'ponies', 'seg_heights'].some(key => shape.wall[key]?.length);
}

export function flooringSurfaceMetrics(shape, dims, upp, condition) {
  const sheet = shape.sheet_id || 'surface';
  const cond = { ...condition, id: shape.condition_id || 'condition', multiplier: 1 };
  const run = { ...shape, id: shape.id || 'run', sheet_id: sheet, condition_id: cond.id };
  const model = wallModelFromDoc({ shapes: [run], conditions: [cond], sheetGeo: { [sheet]: { ...dims, upp } } });
  if (!model.walls.length) throw Error('Load this wall with a supported scale and positive height before measuring its features.');
  const { grossSf, openingsSf, tiledSf } = model.totals;
  if (![grossSf, openingsSf, tiledSf].every(v => Number.isFinite(v) && v >= 0)) throw Error('Wall features must produce finite, nonnegative quantities.');
  return { area_sf: tiledSf, gross_area_sf: grossSf, deduction_sf: openingsSf };
}
