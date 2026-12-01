import { computeShapeMetrics } from './shapeMetrics.js';
import { requireCalibration } from './calibration.js';

// Revisions restore geometry against the current sheets' calibration. Never
// reintroduce a number frozen at a different ruler, including on closed sheets.
export async function restoreRevisionShapes(payload, resolveFrame) {
  const frames = new Map(), conditions = new Map((payload.conditions || []).map(c => [c.id, c]));
  const restored = [];
  for (const shape of payload.shapes || []) {
    if (shape.measure_role === 'count') {
      restored.push({ ...shape, computed: { count: 1 } });
      continue;
    }
    if (!frames.has(shape.sheet_id)) frames.set(shape.sheet_id, await resolveFrame(shape.sheet_id));
    const frame = frames.get(shape.sheet_id);
    if (!(frame?.dims?.w > 0) || !(frame.dims.h > 0) || !Number.isFinite(frame.dims.w) || !Number.isFinite(frame.dims.h)) {
      throw Error(`Cannot restore quantities for ${shape.sheet_id}: open the source sheet and set its scale first.`);
    }
    const minimum = ['linear', 'surface_area'].includes(shape.measure_role) ? 2 : 3;
    const validRing = (ring, n) => Array.isArray(ring) && ring.length >= n && ring.every(p => Array.isArray(p) && p.length === 2 && p.every(Number.isFinite));
    if (!validRing(shape.verts_norm, minimum) || !Array.isArray(shape.verts_norm_holes || []) || (shape.verts_norm_holes || []).some(ring => !validRing(ring, 3))) {
      throw Error(`Cannot restore malformed geometry on ${shape.sheet_id}.`);
    }
    // #253 owns the restore mechanism. Resolve its current frame per complete
    // shape so a region cannot inherit a whole-sheet scalar during restore.
    const calibration = { ...(frame.calibration || {}), upp: frame.upp };
    requireCalibration(calibration, shape.measure_role || 'floor_area', shape);
    const computed = computeShapeMetrics(shape, frame.dims, frame.upp, conditions.get(shape.condition_id), calibration);
    if (Object.values(computed).some(value => typeof value === 'number' && (!Number.isFinite(value) || value < 0))) throw Error(`Cannot restore invalid quantities on ${shape.sheet_id}.`);
    restored.push({ ...shape, computed });
  }
  return restored;
}
