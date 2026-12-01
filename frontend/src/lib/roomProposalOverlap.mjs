import { polygon, featureCollection } from '@turf/helpers';
import difference from '@turf/difference';
import { closedMetrics, openLen, distToSeg } from './geometry.js';
import { normTag } from './tags.js';

const role = s => s.measure_role || 'floor_area';
const close = ring => ring.length ? [...ring, ring[0]] : ring;
function polygonArea(geometry) {
  if (!geometry) return 0;
  const polygons = geometry.type === 'Polygon' ? [geometry.coordinates] : geometry.coordinates;
  return polygons.reduce((total, rings) => total + closedMetrics(rings[0]).area - rings.slice(1).reduce((n, ring) => n + closedMetrics(ring).area, 0), 0);
}
function overlap(a, b) {
  if (role(a) === 'linear') {
    const ap = a.verts_norm || [], bp = b.verts_norm || [];
    const samePath = (points, path) => points.every(p => path.slice(1).some((q, i) => distToSeg(...p, ...path[i], ...q) <= 0.0005));
    return Math.abs(openLen(ap) - openLen(bp)) <= 0.02 * Math.max(openLen(ap), openLen(bp)) && samePath(ap, bp) && samePath(bp, ap) ? 'duplicate' : null;
  }
  const rings = s => [s.verts_norm, ...(s.verts_norm_holes || [])].map(close);
  const pa = polygon(rings(a)), pb = polygon(rings(b));
  const areaA = polygonArea(pa.geometry), areaB = polygonArea(pb.geometry);
  if (!(areaA > 0 && areaB > 0)) return null;
  const remaining = difference(featureCollection([pa, pb]));
  const shared = Math.max(0, areaA - polygonArea(remaining?.geometry));
  if (shared / areaA >= 0.98 && shared / areaB >= 0.98) return 'duplicate';
  return shared > 1e-8 && shared / Math.min(areaA, areaB) > 0.01 ? 'conflict' : null;
}

// A binder proposes only missing geometry. Compare manual, one-click and earlier
// proposals by sheet, measurement role and resolved scope; distinct finishes stay.
export function filterRoomProposals(proposed, existing, conditions) {
  const byId = new Map(conditions.map(c => [c.id, c]));
  const sameScope = (a, b) => {
    if (a.condition_id === b.condition_id) return true;
    const ca = byId.get(a.condition_id), cb = byId.get(b.condition_id);
    if (!ca || !cb) return false;
    if ((ca.work_package_id || '') !== (cb.work_package_id || '')) return false;
    if (ca.assembly_id && cb.assembly_id && ca.assembly_id !== cb.assembly_id) return false;
    if ((ca.trade || "") !== (cb.trade || "")) return false;
    return ca.scope_item_id && cb.scope_item_id ? ca.scope_item_id === cb.scope_item_id : !!normTag(ca.finish_tag) && normTag(ca.finish_tag) === normTag(cb.finish_tag);
  };
  const kept = [], duplicates = [], conflicts = [], bounds = new Map();
  const box = shape => {
    if (!bounds.has(shape)) {
      const points = shape.verts_norm || [];
      bounds.set(shape, [Math.min(...points.map(p => p[0])), Math.min(...points.map(p => p[1])), Math.max(...points.map(p => p[0])), Math.max(...points.map(p => p[1]))]);
    }
    return bounds.get(shape);
  };
  for (const proposal of proposed) {
    let result = null;
    for (const prior of [...existing, ...kept]) {
      if (prior.sheet_id !== proposal.sheet_id || role(prior) !== role(proposal) || !sameScope(prior, proposal)) continue;
      const a = box(proposal), b = box(prior), tolerance = role(proposal) === 'linear' ? 0.0005 : 0;
      if (a[2] + tolerance < b[0] || b[2] + tolerance < a[0] || a[3] + tolerance < b[1] || b[3] + tolerance < a[1]) continue;
      try { result = overlap(proposal, prior); }
      catch { result = 'conflict'; } // Uncheckable geometry requires review, never another automatic quantity.
      if (result) break;
    }
    if (result === 'duplicate') duplicates.push(proposal);
    else if (result === 'conflict') conflicts.push(proposal);
    else kept.push(proposal);
  }
  return { kept, duplicates, conflicts };
}
