// Changing a condition's H seeds NEW wall traces only: walls already drawn keep the height they were drawn at, so a
// 4-ft wainscot stays 4 ft. When the H was simply wrong, the estimator re-heights them in one step instead of one wall
// at a time (trade check 2026-11-21). Walls given their own height (height_override) are never offered.
import { tx } from "../i18n/index.js";
export function wallsAtOtherHeight(shapes, conditionId, heightFt) {
  const h = Number(heightFt);
  if (!conditionId || !(h > 0)) return [];
  return (shapes || []).filter((s) => s.condition_id === conditionId && s.measure_role === 'surface_area'
    && s.height_override !== true && Math.abs((Number(s.height_ft) || 0) - h) > 1e-6);
}

export function heightOfferLabel(count, heightLabel) {
  return tx("Apply {{heightLabel}} to the {{countN}} wall{{v1}} already drawn", { heightLabel, countN: count, v1: count === 1 ? '' : 's' });
}
