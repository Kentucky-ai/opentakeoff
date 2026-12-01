// Insulation quantities (twin of backend suites/trade_math.insulation_quantities): wall batts LF x height, roof board plan
// area x the slope factor of the pitch, spray foam area x thickness. Nothing assumed: a missing input is named in `needs`.
import { slopeFactor } from "./suiteMath.js";
import { tx } from "../../i18n/index.js";
const r2 = (n) => Math.round((n + Number.EPSILON) * 100) / 100;
export const INSULATION_KINDS = [["wall_batt", "Wall batts"], ["roof_board", "Roof / deck board"], ["spray_foam", "Spray foam"]];

export function insulationQuantities({ kind, lf, height_ft, area_sf, openings_sf = 0, pitch, thickness_in, r_value, waste_pct }) {
  const needs = [];
  let gross = 0, net = 0;
  if (kind === "wall_batt") {
    if (lf == null) needs.push("wall LF");
    if (height_ft == null) needs.push("wall height (typed, or the wall type's)");
    if (!needs.length) { gross = lf * height_ft; net = Math.max(0, gross - openings_sf); }
  } else {
    if (area_sf == null) needs.push("area");
    if (kind === "roof_board" && pitch == null && area_sf != null) needs.push("pitch (rise per 12)");
    if (kind === "spray_foam" && thickness_in == null) needs.push("thickness (in)");
    if (!needs.length) {
      const f = kind === "roof_board" ? slopeFactor(pitch) : 1;
      gross = area_sf * f; net = Math.max(0, area_sf - openings_sf) * f;
    }
  }
  const waste = waste_pct ?? 10;
  const out = { kind, gross_sf: r2(gross), openings_sf: r2(openings_sf), net_sf: r2(net), waste_pct: waste,
    order_sf: r2(net * (1 + waste / 100)), thickness_in: thickness_in ?? null, r_value: r_value ?? null, needs };
  if (kind === "spray_foam" && thickness_in != null) {
    out.board_feet = r2(net * thickness_in); out.order_board_feet = r2(net * thickness_in * (1 + waste / 100));
  }
  return out;
}

const LABEL = { wall_batt: tx("Batt insulation"), roof_board: tx("Rigid roof insulation board"), spray_foam: tx("Spray foam insulation") };
export function insulationSpec(q) {
  const bits = [];
  if (q.thickness_in != null) bits.push(`${q.thickness_in} in`);
  if (q.r_value != null) bits.push(`R-${q.r_value}`);
  return bits.join(", ");
}
/** The pending rows (same ids and words as backend suites/insulation.rows): R-value and thickness ride in the item text. */
export function insulationRows(q) {
  if (q.needs.length || !q.net_sf) return [];
  const spec = insulationSpec(q), tail = spec ? ` (${spec})` : "", label = LABEL[q.kind];
  const out = [
    { row: "material", item: `${label}${tail}`, role: "finish", unit: "sf", qty: q.order_sf, how: `${q.net_sf} SF net x (1 + ${q.waste_pct}%)` },
    { row: "install", item: `Install ${label.toLowerCase()}${tail}`, role: "labor", unit: "sf", qty: q.net_sf, how: `${q.net_sf} SF installed` },
  ];
  // board feet stay a figure on the card (q.board_feet), not an estimate row: an unpriced row blocks the bid total
  return out;
}
