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

export const BAR_STOCK_FT = 20;
export const M3_PER_CY = 0.764554857984;
export const KG_PER_LB = 0.45359237;
export const M2_PER_SF = 0.09290304;

/** A splice length on a bar stock length as the lap % (OpenTakeoff #662): every piece after the first in a run gives up one
 *  lap, so the LF ordered is net x stock / (stock - lap). 24 in on 20 ft bars -> 11.11%. Throws on a lap not shorter than the bar. */
export function lapPctFromSplice(lap_in, stock_ft) {
  const lapFt = lap_in / 12;
  if (!(lapFt >= 0 && lapFt < stock_ft)) throw new Error(`a ${lap_in} in lap is not shorter than the ${stock_ft} ft bar`);
  return (stock_ft / (stock_ft - lapFt) - 1) * 100;
}

/** A pour's quantities.
 *  kind "slab"    : area_sf, perimeter_lf, thickness_in -> CY, edge forms LF, vapor retarder SF, finish SF, mat rebar
 *  kind "footing" : run_lf, width_in, depth_in        -> CY, forms SFCA (both sides), longitudinal bars (bars x run)
 *  kind "pad"     : count, length_ft, width_ft, depth_ft -> CY, forms SFCA (4 sides), mat rebar per pad
 *  kind "wall"    : area_sf (face), rebar_perimeter_lf, thickness_in, curtains -> CY, forms SFCA (both faces), bars each way
 *  A slab also takes mesh_roll_width_ft + mesh_lap_in (welded wire SF) and base_depth_in (base course CY); lap_in (+ stock_ft)
 *  states the lap as a splice length instead of a %.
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
  } else if (q.kind === "wall") {
    // a cast-in-place wall (OpenTakeoff #662 C-WALL): face area x thickness, formed on both faces (SFCA)
    cf = q.area_sf * (q.thickness_in / 12);
    out.area_sf = r2(q.area_sf); out.perimeter_lf = r2(q.perimeter_lf);
    out.forms_sfca = r2(2 * q.area_sf);
    out.forms_rule = "both faces of the wall (ends, bulkheads at openings and brick ledges not added)";
  }
  out.net_cy = r3(cf / 27);
  out.order_cy = r2((cf / 27) * (1 + waste / 100));
  const size = q.bar_size != null ? parseBarSize(q.bar_size) : null;
  if (q.bar_size != null && q.bar_size !== "" && size == null) out.not_figured.push(`Bar size "${q.bar_size}" is not one this card reads (#3 to #11).`);
  let lap = Number(q.lap_pct) || 0;
  if (q.lap_in != null) {
    const stock = Number(q.stock_ft) || BAR_STOCK_FT;
    lap = lapPctFromSplice(Number(q.lap_in), stock);
    out.lap_splice = { lap_in: q.lap_in, stock_ft: stock, stock_source: q.stock_ft ? "stated" : "20 ft bar stock (suite allowance)" };
  }
  if (q.kind === "footing" && q.bars) {
    const net = q.run_lf * q.bars;
    out.rebar = { lf: r2(net * (1 + lap / 100)), lap_lf: r2(net * lap / 100), how: `${q.bars} continuous bar(s) × ${r2(q.run_lf)} LF` };
  } else if (q.kind !== "footing" && q.spacing_x_in && q.spacing_y_in) {
    const areal = q.kind === "slab" || q.kind === "placement" || q.kind === "wall";
    const area = areal ? q.area_sf : q.count * q.length_ft * q.width_ft;
    const perim = q.kind === "wall" ? q.rebar_perimeter_lf : areal ? q.perimeter_lf : q.count * 2 * (q.length_ft + q.width_ft);
    const curtains = q.kind === "wall" ? Number(q.curtains) || 1 : 1;
    const m = matRebarLf({ area_sf: area, perimeter_lf: perim, spacing_x_in: q.spacing_x_in, spacing_y_in: q.spacing_y_in, lap_pct: lap });
    out.rebar = { lf: r2(m.lf * curtains), lf_each_way: m.lf_each_way.map((x) => r2(x * curtains)), lap_lf: r2(m.lap_lf * curtains),
      how: `${r2(area)} SF at ${q.spacing_x_in}" × ${q.spacing_y_in}" each way + edge bars${curtains > 1 ? ` × ${curtains} curtains` : ""}` };
  }
  if (out.rebar && size != null) {
    out.rebar.bar_size = size;
    out.rebar.lb = r2(out.rebar.lf * BAR_LB_PER_FT[size]);
  }
  if (out.rebar) {
    out.rebar.lap_pct = r2(lap);
    if (out.lap_splice) out.rebar.pieces = Math.ceil(out.rebar.lf / out.lap_splice.stock_ft - 1e-9);
  }
  if (q.kind === "slab") {
    // under and in the slab (OpenTakeoff #662): welded wire by area with its side lap, a base course by depth
    const w = q.mesh_roll_width_ft, ml = q.mesh_lap_in;
    if (w != null && ml != null) {
      if (!(w > 0 && ml / 12 >= 0 && ml / 12 < w)) throw new Error("welded wire needs a roll width wider than its side lap");
      out.mesh_sf = r2(q.area_sf * w / (w - ml / 12));
      out.mesh_rule = `${w} ft rolls, ${ml} in side lap (end laps not added)`;
    }
    if (q.base_depth_in) { out.base_cy = r2(q.area_sf * q.base_depth_in / 12 / 27); out.base_depth_in = q.base_depth_in; }
    out.edge_form_sfca = r2(q.perimeter_lf * q.thickness_in / 12);
  }
  return out;
}

/** The pour in metric (m³, kg, m²) for a metric project's card; the rows stay in the estimate's units. */
export function concreteMetric(q) {
  const out = { net_m3: r2(q.net_cy * M3_PER_CY), order_m3: r2(q.order_cy * M3_PER_CY) };
  if (q.forms_sfca) out.forms_m2 = r2(q.forms_sfca * M2_PER_SF);
  if (q.base_cy) out.base_m3 = r2(q.base_cy * M3_PER_CY);
  if (q.mesh_sf) out.mesh_m2 = r2(q.mesh_sf * M2_PER_SF);
  if (q.rebar?.lb != null) out.rebar_kg = r2(q.rebar.lb * KG_PER_LB);
  return out;
}
