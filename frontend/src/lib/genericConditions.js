// Typed condition parameters share the backend Measure namespace and internal feet.
const RESERVED = new Set(['area_sf', 'area_sy', 'perimeter_lf', 'wall_sf', 'volume_cy', 'count', 'rooms', 'conditions', 'source', 'params', 'substrate', 'treads', 'stair_sf', 'landing_sf', 'riser_sf', 'joint_lf', 'seam_lf', 'band_lf', 'steps', 'risers', 'nosing_lf', 'stringer_lf', 'roll_order_lf', 'roll_order_sf', 'roll_net_sf', 'roll_plan', 'roll_plan_note', 'roll_pattern_tags', 'tile_order_sf', 'tile_order_pieces', 'tile_net_sf', 'tile_piece_sf', 'tile_pieces', 'tile_plan', 'tile_plan_note', 'membrane_plans']);
export function resolvedFeetParameter(metadata) {
  return !metadata || ((metadata.schema_version == null || metadata.schema_version === 'opentakeoff.measurement_metadata.v1') && (metadata.state || 'resolved') === 'resolved' && ['user', 'source'].includes(metadata.origin) && metadata.dimension === 'length' && metadata.unit === 'ft');
}
export function conditionSurfaceHeight(condition) {
  if (!resolvedFeetParameter(condition?.parameter_metadata?.height_ft)) return null;
  const raw = condition?.height_ft ?? condition?.params?.height_ft;
  if (raw == null || raw === '' || typeof raw === 'boolean') return null;
  const value = Number(raw);
  return Number.isFinite(value) && value >= 0 ? value : null;
}
// An old citation supports its old value. A fresh human edit resolves the
// parameter but must not carry that citation onto a different value.
export function editedParameterMetadata(previous, unchanged) {
  if (!previous) return null;
  if (unchanged) return structuredClone(previous);
  const { source_refs, ...metadata } = previous;
  return { ...metadata, origin: "user", state: "resolved" };
}
export function volumeFromArea(areaSf, depthFt, metadata = null) {
  if (!resolvedFeetParameter(metadata) || typeof areaSf !== "number" || !Number.isFinite(areaSf) || areaSf < 0) return null;
  return typeof depthFt === "number" && Number.isFinite(depthFt) && depthFt >= 0 ? areaSf * depthFt / 27 : null;
}
export function genericConditionSpec(trade, measureKind, text) {
  const name = String(trade || '').trim().toLowerCase();
  if (!name || name.length > 80) throw new Error('Enter a trade name (up to 80 characters).');
  if (!['area', 'linear', 'count', 'volume', 'each'].includes(measureKind)) throw new Error('Choose a measure kind.');
  const params = {};
  for (const line of String(text || '').split('\n').filter((value) => value.trim())) {
    const match = /^\s*([A-Za-z][A-Za-z0-9_]{0,31})\s*=\s*(.+?)\s*$/.exec(line);
    if (!match || RESERVED.has(match[1])) throw new Error('Use name = value, with a unique parameter name such as height_ft.');
    if (Object.hasOwn(params, match[1])) throw new Error('Each parameter name must be unique.');
    const value = Number(match[2]);
    if (!Number.isFinite(value) || value < 0) throw new Error('Parameter values must be finite and non-negative.');
    params[match[1]] = value;
  }
  if (Object.keys(params).length > 32) throw new Error('Use no more than 32 parameters.');
  return { trade: name, measure_kind: measureKind, params, buildup: [] };
}
