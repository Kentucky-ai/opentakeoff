import { wallSurface } from "../../lib/wallSurface.js";
import { conditionHeightFt } from "../../lib/conditionHeight.js";

export const METHOD = Object.freeze({ id: "drywall.authored_wall", version: "1" });
export const SCHEMA = "opentakeoff.assisted_drywall.v1";
const number = (s, name, min = 0, integer = false) => {
  const v = s[name];
  if (typeof v !== "number" || !Number.isFinite(v) || v < min || (integer && !Number.isInteger(v))) throw Error(`Enter an explicit ${name.replaceAll("_", " ")}.`);
  return v;
};
export function validateSpec(spec) {
  if (!spec || spec.schema_version !== SCHEMA || typeof spec.wall_type !== "string" || !spec.wall_type.trim() || spec.wall_type.length > 120) throw Error("Choose an attributed wall type for assisted Drywall.");
  number(spec, "sides", 1, true); number(spec, "layers", 1, true);
  if (spec.sides > 2 || spec.layers > 20) throw Error("Use one or two matching sides, and at most 20 layers; split conditions for different side configurations.");
  number(spec, "sheet_width_ft", Number.MIN_VALUE); number(spec, "sheet_length_ft", Number.MIN_VALUE);
  number(spec, "opening_min_sf"); number(spec, "insulation_layers", 0, true); number(spec, "waste_pct");
  if (spec.waste_pct > 1 || spec.insulation_layers > 20) throw Error("Enter waste as a fraction between zero and one and at most 20 insulation layers.");
  return spec;
}
export function drywallMetrics(shape, dims, upp, heightFt, input) {
  const s = validateSpec(input);
  const measured = wallSurface(shape, dims, upp, heightFt, shape.drywall_openings || [], s.opening_min_sf);
  const board = measured.net_sf * s.sides * s.layers;
  const insulation = measured.net_sf * s.insulation_layers;
  const sheets = board / (s.sheet_width_ft * s.sheet_length_ft);
  if (![board, insulation, sheets].every(Number.isFinite)) throw Error("Wall inputs exceed the supported numeric range.");
  const r = n => +n.toFixed(6);
  return { area_sf: r(measured.net_sf), perimeter_lf: r(measured.length_ft),
    drywall_gross_sf: r(measured.gross_sf), drywall_deduction_sf: r(measured.deduction_sf),
    drywall_board_sf: r(board), drywall_insulation_sf: r(insulation), drywall_framing_lf: r(measured.length_ft),
    drywall_fractional_sheets: r(sheets) };
}
export function conditionPatch(spec, condition, heightFt) {
  validateSpec(spec);
  if (heightFt !== undefined && (typeof heightFt !== "number" || !Number.isFinite(heightFt) || heightFt <= 0))
    throw Error("Enter a positive default wall height in feet.");
  const params = { ...(condition.params || {}), sides: spec.sides, layers: spec.layers,
    sheet_width_ft: spec.sheet_width_ft, sheet_length_ft: spec.sheet_length_ft, insulation_layers: spec.insulation_layers };
  if (heightFt !== undefined && Object.hasOwn(params, "height_ft")) params.height_ft = heightFt;
  const parameter_metadata = { ...(condition.parameter_metadata || {}) };
  for (const name of ["sides", "layers", "sheet_width_ft", "sheet_length_ft", "insulation_layers"]) {
    const length = name.endsWith("_ft");
    const previous = condition.parameter_metadata?.[name];
    parameter_metadata[name] = { dimension: length ? "length" : "scalar", unit: length ? "ft" : "1", origin: "user",
      ...(condition.params?.[name] === params[name] && previous?.source_refs?.length ? { source_refs: previous.source_refs } : {}) };
  }
  if (heightFt !== undefined) {
    const previous = condition.parameter_metadata?.height_ft;
    const unchanged = conditionHeightFt(condition) === heightFt;
    parameter_metadata.height_ft = { dimension: "length", unit: "ft", origin: "user", state: "resolved",
      ...(unchanged && previous?.source_refs?.length ? { source_refs: previous.source_refs } : {}) };
  }
  // Existing company rows and their cost bindings remain authoritative. The
  // purchase starter deliberately identifies its own sheet formula.
  const buildup = (condition.buildup || []).map(row => row.qty_formula === "wall_sf * sides * layers / (sheet_width_ft * sheet_length_ft)"
    ? { ...row, waste_pct: spec.waste_pct, waste_src: "estimator" } : row);
  return { trade: "drywall", measure_kind: "area", drywall: { ...spec }, params, parameter_metadata, buildup,
    ...(heightFt !== undefined ? { height_ft: heightFt } : {}) };
}
