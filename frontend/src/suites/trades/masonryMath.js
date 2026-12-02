// The masonry trade card's math (ported from OpenTakeoff #663, masonry_takeoff, by Asish Kumar): pure, no React. Unit
// masonry from the net wall face. A unit's face is its nominal size, the joint included (16 x 8 in for a standard block):
// that face sets units per SF, shown rather than hidden. Mortar, grout and the reinforcing each come from a value the
// drawings or the product data state; nothing is figured from a missing one.
//   units per SF = 144 / (length_in x height_in)                  16 x 8 -> 1.125
//   mortar CF    = units / 100 x stated CF per 100 units
//   joint reinforcement LF = run length x (ceil(height x 12 / spacing) - 1): the bed joints strictly below the wall top
//   vertical bar LF        = wall face SF / (spacing_in / 12)
//   grout CF     = wall face SF x (12 / cell spacing_in) x cell area_in² / 144
// MIRRORS backend/suites/masonry/__init__.py: the same numbers for the same inputs.

const r2 = (n) => Math.round(n * 100) / 100;
const r3 = (n) => Math.round(n * 1000) / 1000;
const r4 = (n) => Math.round(n * 10000) / 10000;
const ceil = (n) => Math.ceil(n - 1e-9);

export const WASTE_ALLOWANCE_PCT = 5;
export const MM_PER_IN = 25.4;
export const M_PER_FT = 0.3048;
export const M2_PER_SF = M_PER_FT ** 2;
export const M3_PER_CF = M_PER_FT ** 3;
/** The feeder tags (OpenTakeoff #663): openings, lintels, bond beams and control joints feed the wall condition's rows. */
export const FEEDER_PREFIXES = ["M-OPEN", "M-LINTEL", "M-BB", "M-CJ"];

const NUM = String.raw`(\d+(?:\.\d+)?(?:[\s-]+\d+\/\d+)?|\d+\/\d+)`;
const UNIT_RE = new RegExp(String.raw`^\s*${NUM}\s*("|in|mm)?\s*[x×]\s*${NUM}\s*("|in|mm)?\s*$`, "i");
const LEN_RE = new RegExp(String.raw`^\s*${NUM}\s*("|in|mm)?\s*$`, "i");

/** 12, 2.5, 2-2/3, 2 2/3, 3/8 -> a number. */
function readNum(text) {
  const t = String(text).trim();
  let m = /^(\d+(?:\.\d+)?)[\s-]+(\d+)\/(\d+)$/.exec(t);
  if (m) return Number(m[3]) ? Number(m[1]) + Number(m[2]) / Number(m[3]) : NaN;
  m = /^(\d+)\/(\d+)$/.exec(t);
  if (m) return Number(m[2]) ? Number(m[1]) / Number(m[2]) : NaN;
  return Number(t);
}

/** A unit's face as the plans print it: "16x8", '8" x 16"', "7-5/8 x 2-1/4 in", "400x200mm"; a bare "400x200" is mm on a
 *  metric project. Inches, length >= height. Null when unreadable, a side is 0, or the sides name different units. */
export function parseMasonryUnit(text, metric = false) {
  const m = UNIT_RE.exec(String(text ?? ""));
  if (!m) return null;
  const named = [m[2], m[4]].filter(Boolean).map((u) => (u.toLowerCase() === "mm" ? "mm" : "in"));
  if (new Set(named).size > 1) return null;
  const mm = named.includes("mm") || (!named.length && metric);
  let a = readNum(m[1]), b = readNum(m[3]);
  if (mm) { a /= MM_PER_IN; b /= MM_PER_IN; }
  if (!(a > 0 && b > 0)) return null;
  return { length_in: Math.max(a, b), height_in: Math.min(a, b), mm };
}

/** A mortar joint: 3/8, 0.375, 3/8", 10mm (a bare number is mm on a metric project). Inches; null if unreadable. */
export function parseJoint(text, metric = false) {
  if (typeof text === "number") return text >= 0 ? text : null;
  const m = LEN_RE.exec(String(text ?? ""));
  if (!m) return null;
  let v = readNum(m[1]);
  const unit = (m[2] || "").toLowerCase();
  if (unit === "mm" || (!unit && metric)) v /= MM_PER_IN;
  return v >= 0 ? v : null;
}

/** Joint reinforcement lines up one wall: 10 ft at 16 in -> 7 (16 … 112 in), 8 ft at 16 in -> 5. Never negative. */
export function jointReinforcementLines(height_ft, spacing_in) {
  if (!(height_ft > 0 && spacing_in > 0)) return 0;
  return Math.max(0, ceil(height_ft * 12 / spacing_in) - 1);
}

/** An opening's width along the view's ground line (0 = an upright elevation, 90 = one drawn on its side). */
export function openingWidth(ring, viewRotationDeg = 0) {
  if (!ring?.length) return 0;
  const a = (viewRotationDeg * Math.PI) / 180, ux = Math.cos(a), uy = Math.sin(a);
  let lo = Infinity, hi = -Infinity;
  for (const [x, y] of ring) { const d = x * ux + y * uy; if (d < lo) lo = d; if (d > hi) hi = d; }
  return hi - lo;
}

/** Whether an opening runs up to the top of the traced face it sits in (no masonry over it: no lintel). Undefined when no
 *  face spans it: the lintel stays counted rather than dropped on a guess. Rings in feet, y down. */
export function openingReachesWallTop(opening, faces, viewRotationDeg = 0, tol = 0.1) {
  if (!opening?.length) return undefined;
  const a = (viewRotationDeg * Math.PI) / 180, gx = Math.cos(a), gy = Math.sin(a), ux = Math.sin(a), uy = -Math.cos(a);
  const along = (p) => p[0] * gx + p[1] * gy, up = (p) => p[0] * ux + p[1] * uy;
  const lo = Math.min(...opening.map(along)), hi = Math.max(...opening.map(along));
  const c = (lo + hi) / 2;
  let top = -Infinity;
  for (const f of faces || []) {
    for (let i = 0; i < f.length; i++) {
      const p = f[i], q = f[(i + 1) % f.length];
      const d1 = along(p), d2 = along(q);
      if (d1 === d2 || c < Math.min(d1, d2) || c > Math.max(d1, d2)) continue;
      top = Math.max(top, up(p) + (up(q) - up(p)) * ((c - d1) / (d2 - d1)));
    }
  }
  if (top === -Infinity) return undefined;
  return Math.max(...opening.map(up)) >= top - tol;
}

/** The wall's masonry quantities.
 *  @param q {gross_sf, openings_sf, unit_length_in, unit_height_in, waste_pct?, mortar_cf_per_100_units?, runs?: [{length_lf, height_ft}],
 *            joint_reinf_spacing_in?, vertical_bar_spacing_in?, grout_spacing_in?, grout_cell_area_in2?, opening_widths_ft?,
 *            full_height_openings?, lintel_bearing_in?} */
export function masonryQuantities(q) {
  const l = q.unit_length_in, h = q.unit_height_in;
  if (!(l > 0 && h > 0)) throw new Error("the unit face must have a positive length and height");
  const gross = Math.max(0, Number(q.gross_sf) || 0);
  const openings = Math.max(0, Math.min(gross, Number(q.openings_sf) || 0));
  const net = gross - openings;
  const perSf = 144 / (l * h);
  const waste = q.waste_pct ?? WASTE_ALLOWANCE_PCT;
  const runs = q.runs || [];
  const notFigured = [];
  const out = {
    gross_sf: r2(gross), openings_sf: r2(openings), net_sf: r2(net), unit_length_in: r3(l), unit_height_in: r3(h),
    units_per_sf: r4(perSf), unit_count: ceil(net * perSf), waste_pct: waste,
    waste_source: q.waste_pct == null ? "suite allowance (5%): override with your standard" : "stated",
    unit_count_order: ceil(net * perSf * (1 + waste / 100)),
  };
  if (q.mortar_cf_per_100_units != null) {
    out.mortar_cf = r2(out.unit_count / 100 * q.mortar_cf_per_100_units);
    out.mortar_cf_per_100_units = q.mortar_cf_per_100_units;
  } else notFigured.push("mortar (the mortar rate per 100 units, from the spec or the product data)");
  const faceSf = runs.reduce((n, r) => n + Math.max(0, r.length_lf) * Math.max(0, r.height_ft), 0);
  if (runs.length) out.wall_length_lf = r2(runs.reduce((n, r) => n + Math.max(0, r.length_lf), 0));
  if (q.joint_reinf_spacing_in != null) {
    const s = q.joint_reinf_spacing_in;
    if (!(s > 0)) throw new Error("the joint reinforcement spacing must be positive");
    out.joint_reinforcement_lf = r2(runs.reduce((n, r) => n + Math.max(0, r.length_lf) * jointReinforcementLines(r.height_ft, s), 0));
    out.joint_reinforcement_spacing_in = s;
  } else notFigured.push("joint reinforcement (its vertical spacing, from the structural notes)");
  if (q.vertical_bar_spacing_in != null) {
    const s = q.vertical_bar_spacing_in;
    if (!(s > 0)) throw new Error("the vertical bar spacing must be positive");
    out.vertical_bar_lf = r2(faceSf / (s / 12));
    out.vertical_bar_spacing_in = s;
  } else notFigured.push("vertical bars (their spacing, from the structural notes)");
  if (q.grout_spacing_in != null && q.grout_cell_area_in2 != null) {
    const s = q.grout_spacing_in, a = q.grout_cell_area_in2;
    if (!(s > 0 && a > 0)) throw new Error("grout needs a positive cell spacing and cell area");
    out.grout_cf = r2(faceSf * (12 / s) * a / 144);
    out.grout_spacing_in = s;
  } else notFigured.push("grout (the grouted cell spacing and each cell's area, from the structural notes and the unit data)");
  const widths = q.opening_widths_ft || [];
  const full = Number(q.full_height_openings) || 0;
  if (widths.length || full) {
    if (q.lintel_bearing_in != null) {
      const bearing = q.lintel_bearing_in / 12;
      const lens = widths.map((w) => r2(w + 2 * bearing));
      out.lintels = { count: lens.length, lengths_ft: lens, total_lf: r2(lens.reduce((n, x) => n + x, 0)), bearing_in: q.lintel_bearing_in };
      if (full) out.full_height_openings = { count: full, note: "full-height: no lintel" };
    } else notFigured.push("lintels (the bearing each side of an opening)");
  }
  notFigured.push("cut units at corners, jambs and the top course; reinforcement and grout at jambs, corners and bond beams");
  out.not_figured = notFigured;
  return out;
}

/** The same quantities in metric (m², m³, m, mm) for a metric project's card; the rows stay in the estimate's units. */
export function masonryMetric(q) {
  const out = { net_m2: r2(q.net_sf * M2_PER_SF), gross_m2: r2(q.gross_sf * M2_PER_SF), openings_m2: r2(q.openings_sf * M2_PER_SF),
    unit_length_mm: r2(q.unit_length_in * MM_PER_IN), unit_height_mm: r2(q.unit_height_in * MM_PER_IN), units_per_m2: r2(q.units_per_sf / M2_PER_SF) };
  for (const [k, mk, f] of [["mortar_cf", "mortar_m3", M3_PER_CF], ["grout_cf", "grout_m3", M3_PER_CF], ["joint_reinforcement_lf", "joint_reinforcement_m", M_PER_FT],
    ["vertical_bar_lf", "vertical_bar_m", M_PER_FT], ["wall_length_lf", "wall_length_m", M_PER_FT]]) if (q[k] != null) out[mk] = r2(q[k] * f);
  if (q.lintels) out.lintel_lengths_m = q.lintels.lengths_ft.map((x) => r2(x * M_PER_FT));
  return out;
}
