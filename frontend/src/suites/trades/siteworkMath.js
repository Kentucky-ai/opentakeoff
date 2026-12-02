// The Sitework card's math (ported from open-source PR #671, "sitework/earthwork suite + section-view UI"): pure, no React.
// Average end area over cross-section stations with cut and fill kept apart, the area between a traced existing-ground
// line and a proposed-grade line on a section's own horizontal and vertical scales, and the plan-view helpers (trench,
// slab / paving, footing). MIRRORS backend/suites/sitework/__init__.py: the same numbers for the same inputs.
// Nothing is figured from a missing or impossible input: it comes back as an error to name.

const r2 = (n) => Math.round(n * 100) / 100;
const fmt = (n) => String(r2(n));

export const DEFAULT_MAX_GAP_FT = 500;
export const EG_TAG = "EW-EG";
export const FG_TAG = "EW-FG";
const FEEDER_TRADES = new Set(["", "general", "sitework", "earthwork", "site", "civil", "grading"]);
/** EW-EG / EW-FG: section lines measured only to feed the sections card (no bid line of their own). */
export const isSiteworkFeeder = (c) => [EG_TAG, FG_TAG].includes(String(c?.finish_tag || "").toUpperCase().split(/\s+/).filter(Boolean).join(" "))
  && FEEDER_TRADES.has(String(c?.trade || "").trim().toLowerCase());

/** "14+50.00", "14+50", "STA 0+00", "1450", 1450 -> feet along the alignment; anything else (and "14+150") null. */
export function parseStation(raw) {
  if (typeof raw === "number") return Number.isFinite(raw) && raw >= 0 ? raw : null;
  if (typeof raw !== "string") return null;
  let m = /^\s*(?:sta\.?\s*)?(\d+)\s*\+\s*(\d{1,2}(?:\.\d+)?)\s*$/i.exec(raw);
  if (m) { const rest = Number(m[2]); return rest < 100 ? Number(m[1]) * 100 + rest : null; }
  m = /^\s*(?:sta\.?\s*)?(\d+(?:\.\d+)?)\s*$/i.exec(raw);
  return m ? Number(m[1]) : null;
}

/** Feet along the alignment as a station: 1450 -> "14+50.00". */
export function formatStation(feet) {
  if (!Number.isFinite(feet) || feet < 0) return "0+00.00";
  const rounded = Math.round(feet * 100) / 100;
  const sta = Math.floor(rounded / 100);
  return `${sta}+${(rounded - sta * 100).toFixed(2).padStart(5, "0")}`;
}

const SCALE_NUM = String.raw`(\d+(?:\.\d+)?(?:\s*-\s*\d+\/\d+|\s*\/\s*\d+)?)`;
const SCALE_EQ = new RegExp(String.raw`^\s*${SCALE_NUM}\s*(?:"|''|in(?:ch(?:es)?)?\.?)?\s*=\s*${SCALE_NUM}\s*(?:'|ft\.?|feet|foot)?\s*(?:-\s*0\s*(?:"|in\.?)?)?\s*$`, "i");
const numOf = (t) => {
  const s = t.replace(/\s+/g, "");
  if (s.includes("-")) { const [w, f] = s.split("-"); const [a, b] = f.split("/"); return Number(w) + Number(a) / Number(b); }
  if (s.includes("/")) { const [a, b] = s.split("/"); return Number(a) / Number(b); }
  return Number(s);
};
/** A printed scale as feet of drawing per paper inch: 1"=10' -> 10, 1/4" = 1'-0" -> 4, 1:120 -> 10; else null. */
export function parseScaleFtPerIn(text) {
  const s = String(text ?? "").trim();
  let m = /^\s*1\s*:\s*(\d+(?:\.\d+)?)\s*$/.exec(s);
  if (m) { const n = Number(m[1]); return n > 0 ? n / 12 : null; }
  m = SCALE_EQ.exec(s);
  if (!m) return null;
  const paper = numOf(m[1]), real = numOf(m[2]);
  return Number.isFinite(paper) && Number.isFinite(real) && paper > 0 && real > 0 ? real / paper : null;
}

function sortedLine(points) {
  const pts = (points || []).map(([x, y]) => [Number(x), Number(y)]);
  if (pts.length < 2) return "has fewer than two points";
  if (pts[0][0] > pts[pts.length - 1][0]) pts.reverse();
  const tol = 1e-6 * Math.max(1, Math.abs(pts[pts.length - 1][0] - pts[0][0]));
  for (let i = 1; i < pts.length; i++) if (pts[i][0] < pts[i - 1][0] - tol) return "doubles back on itself (a ground line runs left to right across the section)";
  if (pts[pts.length - 1][0] - pts[0][0] <= tol) return "has no horizontal width";
  return pts;
}
function at(line, x, side) {
  for (let i = 1; i < line.length; i++) {
    const [x0, y0] = line[i - 1], [x1, y1] = line[i];
    if (x1 <= x0) continue;
    if ((side === "r" && x0 <= x && x < x1) || (side === "l" && x0 < x && x <= x1)) return y0 + (y1 - y0) * (x - x0) / (x1 - x0);
  }
  return side === "l" ? line[line.length - 1][1] : line[0][1];
}

/** Cut and fill SF between an existing-ground line and a proposed-grade line, each [[x_ft, elevation_ft], ...] (y UP).
 *  Cut where existing lies above proposed, fill where below, exact at a crossing. Only where both lines are drawn: the
 *  width one runs past the other is reported (unpaired_ft), never extrapolated.
 *  @returns {{cut_sf, fill_sf, width_ft, unpaired_ft} | {error: string}} */
export function sectionAreas(existing, proposed) {
  const eg = sortedLine(existing), fg = sortedLine(proposed);
  if (typeof eg === "string") return { error: `The existing-ground line ${eg}.` };
  if (typeof fg === "string") return { error: `The proposed-grade line ${fg}.` };
  const lo = Math.max(eg[0][0], fg[0][0]), hi = Math.min(eg[eg.length - 1][0], fg[fg.length - 1][0]);
  if (!(hi > lo)) return { error: "The existing-ground and proposed-grade lines do not overlap across the section." };
  const xs = [...new Set([lo, hi, ...[...eg, ...fg].map(([x]) => x).filter((x) => x > lo && x < hi)])].sort((a, b) => a - b);
  let cut = 0, fill = 0;
  for (let i = 1; i < xs.length; i++) {
    const a = xs[i - 1], b = xs[i], w = b - a;
    if (!(w > 0)) continue;
    const d0 = at(eg, a, "r") - at(fg, a, "r"), d1 = at(eg, b, "l") - at(fg, b, "l");
    if (d0 >= 0 && d1 >= 0) cut += (d0 + d1) / 2 * w;
    else if (d0 <= 0 && d1 <= 0) fill += -(d0 + d1) / 2 * w;
    else {
      const t = d0 / (d0 - d1);
      if (d0 > 0) { cut += d0 * t * w / 2; fill += -d1 * (1 - t) * w / 2; }
      else { fill += -d0 * t * w / 2; cut += d1 * (1 - t) * w / 2; }
    }
  }
  const unpaired = (eg[eg.length - 1][0] - eg[0][0]) + (fg[fg.length - 1][0] - fg[0][0]) - 2 * (hi - lo);
  return { cut_sf: r2(cut), fill_sf: r2(fill), width_ft: r2(hi - lo), unpaired_ft: r2(Math.max(0, unpaired)) };
}

/** PR #671 averageEndArea: per station pair (A1 + A2) / 2 x L / 27, cut and fill apart (never netted). A station that does
 *  not read, one given twice or a negative area is an error (nothing figured); a gap longer than max_gap_ft is a skipped
 *  segment (two separate runs of sections), reported. printed_*_cy (the sheet's own CY) is checked within 1 CY. */
export function averageEndArea(stations, { max_gap_ft, swell_pct, shrink_pct } = {}) {
  const maxGap = max_gap_ft == null ? DEFAULT_MAX_GAP_FT : Number(max_gap_ft);
  const errors = [], parsed = [];
  for (const s of stations || []) {
    const ft = parseStation(s.station);
    if (ft == null) { errors.push(`Station "${s.station ?? ""}" does not read as a station (14+50, 14+50.00 or 1450).`); continue; }
    if (["cut_sf", "fill_sf"].some((k) => s[k] != null && !(Number.isFinite(Number(s[k])) && Number(s[k]) >= 0))) { errors.push(`Station ${s.station}: an end area must be 0 or more.`); continue; }
    parsed.push({ ...s, feet: ft });
  }
  const seen = new Map();
  for (const p of parsed) {
    const key = Math.round(p.feet * 100) / 100;
    if (seen.has(key)) errors.push(`Station ${formatStation(p.feet)} is given twice (${seen.get(key)} and ${p.station}).`);
    seen.set(key, String(p.station));
  }
  if (errors.length) return { errors };
  parsed.sort((a, b) => a.feet - b.feet);
  const label = (p) => (typeof p.station === "string" && p.station.includes("+") ? p.station : formatStation(p.feet));
  const segments = [], skipped = [], rows = [];
  let totCut = 0, totFill = 0, matching = 0, printedCut = 0, printedFill = 0;
  parsed.forEach((cur, i) => {
    const prev = i ? parsed[i - 1] : null;
    const ac = Number(cur.cut_sf) || 0, af = Number(cur.fill_sf) || 0;
    let vc = 0, vf = 0;
    const L = prev ? cur.feet - prev.feet : 0;
    const pc = cur.printed_cut_cy, pf = cur.printed_fill_cy;
    if (prev && L <= maxGap) {
      vc = ((Number(prev.cut_sf) || 0) + ac) / 2 * L / 27;
      vf = ((Number(prev.fill_sf) || 0) + af) / 2 * L / 27;
      segments.push({ from_station: label(prev), to_station: label(cur), distance_ft: r2(L), cut_cy: r2(vc), fill_cy: r2(vf) });
    } else if (prev) {
      skipped.push({ from_station: label(prev), to_station: label(cur), distance_ft: r2(L), reason: `gap ${fmt(L)} ft is longer than ${fmt(maxGap)} ft between stations` });
    }
    const okC = pc == null || Math.abs(Math.round(vc) - Number(pc)) <= 1, okF = pf == null || Math.abs(Math.round(vf) - Number(pf)) <= 1;
    if (okC && okF) matching++;
    totCut += vc; totFill += vf; printedCut += Number(pc) || 0; printedFill += Number(pf) || 0;
    rows.push({ station: label(cur), feet: cur.feet, cut_sf: ac, fill_sf: af, cut_cy: r2(vc), fill_cy: r2(vf),
      ...(cur.source ? { source: cur.source } : {}),
      ...(pc != null || pf != null ? { printed_cut_cy: pc ?? null, printed_fill_cy: pf ?? null, differs: !(okC && okF) } : {}) });
  });
  const swell = Math.max(0, Number(swell_pct) || 0), shrink = Math.max(0, Number(shrink_pct) || 0);
  const fillBank = totFill * (1 + shrink / 100), balance = totCut - fillBank;
  const totals = { cut_bcy: r2(totCut), fill_ccy: r2(totFill), swell_pct: swell, shrink_pct: shrink, fill_bank_bcy: r2(fillBank),
    balance_bcy: r2(balance), export_bcy: balance > 0 ? r2(balance) : 0, import_bcy: balance < 0 ? r2(-balance) : 0 };
  totals.export_lcy = r2(totals.export_bcy * (1 + swell / 100));
  const checks = { total_stations: parsed.length, matching_stations: matching,
    ...(printedCut || printedFill ? { printed_cut_total_cy: r2(printedCut), printed_fill_total_cy: r2(printedFill) } : {}) };
  return { stations: rows, segments, skipped_segments: skipped, totals, checks };
}

/** PR #671 trenchQuantities; a pipe wider than the trench, or bedding + pipe deeper than it, is refused (never clamped). */
export function trenchQuantities({ length_lf, width_ft, depth_ft, bedding_in = 0, pipe_od_in = 0, swell_pct = 0 }) {
  if (pipe_od_in / 12 > width_ft) return { error: `The pipe (${pipe_od_in}" OD) is wider than the trench (${width_ft} ft).` };
  if ((bedding_in + pipe_od_in) / 12 > depth_ft) return { error: `Bedding (${bedding_in}") and pipe (${pipe_od_in}") are deeper than the trench (${depth_ft} ft).` };
  const trench = length_lf * width_ft * depth_ft / 27;
  const bedding = length_lf * width_ft * (bedding_in / 12) / 27;
  const pipe = Math.PI * (pipe_od_in / 24) ** 2 * length_lf / 27;
  const backfill = trench - bedding - pipe, spoil = trench - backfill;
  return { length_lf: r2(length_lf), trench_cy: r2(trench), bedding_cy: r2(bedding), pipe_displacement_cy: r2(pipe),
    backfill_cy: r2(backfill), spoil_bcy: r2(spoil), swell_pct, spoil_lcy: r2(spoil * (1 + swell_pct / 100)) };
}

export function slabPavingQuantities({ area_sf, perimeter_lf, thickness_in, base_thickness_in, tons_per_cy }) {
  const out = { area_sf: r2(area_sf), surface_sy: r2(area_sf / 9), perimeter_lf: r2(perimeter_lf) };
  if (thickness_in) { out.paving_cy = r2(area_sf * thickness_in / 12 / 27); out.edge_forms_sfca = r2(perimeter_lf * thickness_in / 12); }
  if (base_thickness_in) {
    const base = area_sf * base_thickness_in / 12 / 27;
    out.subbase_cy = r2(base);
    if (tons_per_cy) out.subbase_tons = r2(base * tons_per_cy);
  }
  return out;
}

/** A continuous footing: excavation (width + working space each side x excavation depth), concrete, forms on both faces
 *  (PR #671) and backfill (excavation less the footing). */
export function footingQuantities({ run_lf, width_ft, depth_ft, working_space_ft = 0, excavation_depth_ft }) {
  const excD = excavation_depth_ft == null ? depth_ft : excavation_depth_ft;
  if (excD < depth_ft) return { error: `The excavation (${excD} ft) is shallower than the footing (${depth_ft} ft).` };
  const concrete = run_lf * width_ft * depth_ft / 27, exc = run_lf * (width_ft + 2 * working_space_ft) * excD / 27;
  return { run_lf: r2(run_lf), excavation_cy: r2(exc), concrete_cy: r2(concrete), forms_sfca: r2(2 * run_lf * depth_ft), backfill_cy: r2(exc - concrete) };
}
