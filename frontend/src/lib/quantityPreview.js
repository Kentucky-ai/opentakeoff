// Preview uses the same shape and condition rulers as the canvas. It never
// alters supplied records or evaluates company prices.
import { computeShapeMetrics } from "./shapeMetrics.js";
import { conditionTotals } from "./totals.js";
import { volumeFromArea } from "./genericConditions.js";

export function quantityPreview(items, conditions) {
  const byId = new Map(conditions.map(c => [c.id, c]));
  const shapes = items.map(({ shape, dependencies }) => ({ ...shape,
    computed: computeShapeMetrics(shape, dependencies.dims, dependencies.upp, byId.get(shape.condition_id), dependencies) }));
  const totals = conditionTotals(conditions, shapes).map(row => {
    const condition = byId.get(row.id);
    const depth = condition.params?.depth_ft;
    return { condition_id: row.id, shape_count: row.shape_count, multiplier: row.multiplier,
      area_sf: row.total_sf, floor_sf: row.floor_sf, wall_sf: row.wall_sf, perimeter_lf: row.lf, count: row.ea,
      volume_cy: condition.trade && condition.measure_kind === "volume"
        ? volumeFromArea(row.floor_sf, depth, condition.parameter_metadata?.depth_ft) : null,
      ...(condition.trade && condition.measure_kind === "volume" && volumeFromArea(row.floor_sf, depth, condition.parameter_metadata?.depth_ft) === null ? { missing: ["depth_ft"] } : {}),
    };
  });
  return { quantities: shapes.map(s => s.computed), condition_totals: totals };
}
