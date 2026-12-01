// The concrete trade card's math (concrete trade check 2026-11-21): pure, no React. It turns what the canvas measured on a
// concrete condition (a slab's plan area and edge, a footing's run, a pad count) and what the documents state (thickness,
// bar size and spacing, lap) into the pour's order quantities. Nothing is figured from a missing input: it is named instead.

const r2 = (n) => Math.round(n * 100) / 100;
const r3 = (n) => Math.round(n * 1000) / 1000;

// ASTM A615 nominal weights, lb per foot of bar (#3 to #11): a published standard table, not a price.
export const BAR_LB_PER_FT = Object.freeze({ 3: 0.376, 4: 0.668, 5: 1.043, 6: 1.502, 7: 2.044, 8: 2.67, 9: 3.4, 10: 4.303, 11: 5.313 });

/** "#4", "4", "No. 5" -> 4; anything else -> null (never a guessed size). */
export function parseBarSize(text) {
  const m = /^\s*(?:#|no\.?\s*)?\s*(\d{1,2})\s*$/i.exec(String(text ?? ""));
  const n = m ? Number(m[1]) : null;
  return n != null && BAR_LB_PER_FT[n] ? n : null;
}

/** Rebar LF for a mat on an area: one bar every `spacing` each way, plus one edge bar along each side (perimeter / 2),
 *  then lap. For a W x H rectangle this is exactly (H/sy + 1)·W + (W/sx + 1)·H.
 *  @returns {{ lf, lf_each_way: [number, number], lap_lf }} */
export function matRebarLf({ area_sf, perimeter_lf, spacing_x_in, spacing_y_in, lap_pct = 0 }) {
  const ax = area_sf / (spacing_x_in / 12), ay = area_sf / (spacing_y_in / 12);
  const edge = perimeter_lf / 2;
  const net = ax + ay + edge;
  const lap = net * (lap_pct / 100);
  return { lf: r2(net + lap), lf_each_way: [r2(ax + edge / 2), r2(ay + edge / 2)], lap_lf: r2(lap) };
}

/** A pour's quantities.
 *  kind "slab"    : area_sf, perimeter_lf, thickness_in -> CY, edge forms LF, vapor retarder SF, finish SF, mat rebar
 *  kind "footing" : run_lf, width_in, depth_in        -> CY, forms SFCA (both sides), longitudinal bars (bars x run)
 *  kind "pad"     : count, length_ft, width_ft, depth_ft -> CY, forms SFCA (4 sides), mat rebar per pad
 *  Rebar is figured only when a bar size and spacing (or bar count for a footing) are given; weight when the size reads. */
export function concreteQuantities(q) {
  const waste = Number(q.waste_pct) || 0;
  const out = { kind: q.kind, waste_pct: waste, not_figured: [] };
  let cf = 0;
  if (q.kind === "slab") {
    cf = q.area_sf * (q.thickness_in / 12);
    out.area_sf = r2(q.area_sf); out.perimeter_lf = r2(q.perimeter_lf);
    out.edge_forms_lf = r2(q.perimeter_lf);
    out.vapor_retarder_sf = r2(q.area_sf);
    out.finish_sf = r2(q.area_sf);
    out.forms_rule = "one face (the slab edge)";
  } else if (q.kind === "placement") {
    // a footing, strip, wall or pad drawn as an AREA x depth. Forms touch every edge of the outline, outer and inner: a strip
    // (a ring with a hole) is formed on both faces, an isolated pad on all four sides. (Pass 2 sitework, ATCT S100: this kind had
    // no branch here, so its ready-mix row was 0 and dropped, and the forms counted the outer face only.)
    cf = q.area_sf * (q.thickness_in / 12);
    out.area_sf = r2(q.area_sf); out.perimeter_lf = r2(q.perimeter_lf);
    const edges = Number.isFinite(q.form_perimeter_lf) ? q.form_perimeter_lf : q.perimeter_lf;
    out.forms_sfca = r2(edges * (q.thickness_in / 12));
    out.forms_rule = "every edge, outer and inner: both faces of a strip or wall, all four sides of a pad";
  } else if (q.kind === "footing") {
    cf = q.run_lf * (q.width_in / 12) * (q.depth_in / 12);
    out.run_lf = r2(q.run_lf);
    out.forms_sfca = r2((2 * q.run_lf + 2 * (q.width_in / 12)) * (q.depth_in / 12));
    out.forms_rule = "both faces of the run plus the two ends";
  } else if (q.kind === "pad") {
    cf = q.count * q.length_ft * q.width_ft * q.depth_ft;
    out.count = q.count;
    out.forms_sfca = r2(q.count * 2 * (q.length_ft + q.width_ft) * q.depth_ft);
    out.forms_rule = "all four sides";
  }
  out.net_cy = r3(cf / 27);
  out.order_cy = r2((cf / 27) * (1 + waste / 100));
  const size = q.bar_size != null ? parseBarSize(q.bar_size) : null;
  if (q.bar_size != null && q.bar_size !== "" && size == null) out.not_figured.push(`Bar size "${q.bar_size}" is not one this card reads (#3 to #11).`);
  const lap = Number(q.lap_pct) || 0;
  if (q.kind === "footing" && q.bars) {
    const net = q.run_lf * q.bars;
    out.rebar = { lf: r2(net * (1 + lap / 100)), lap_lf: r2(net * lap / 100), how: `${q.bars} continuous bar(s) × ${r2(q.run_lf)} LF` };
  } else if (q.kind !== "footing" && q.spacing_x_in && q.spacing_y_in) {
    const areal = q.kind === "slab" || q.kind === "placement";
    const area = areal ? q.area_sf : q.count * q.length_ft * q.width_ft;
    const perim = areal ? q.perimeter_lf : q.count * 2 * (q.length_ft + q.width_ft);
    const m = matRebarLf({ area_sf: area, perimeter_lf: perim, spacing_x_in: q.spacing_x_in, spacing_y_in: q.spacing_y_in, lap_pct: lap });
    out.rebar = { ...m, how: `${r2(area)} SF at ${q.spacing_x_in}" × ${q.spacing_y_in}" each way + edge bars` };
  }
  if (out.rebar && size != null) {
    out.rebar.bar_size = size;
    out.rebar.lb = r2(out.rebar.lf * BAR_LB_PER_FT[size]);
  }
  if (out.rebar) out.rebar.lap_pct = lap;
  return out;
}
