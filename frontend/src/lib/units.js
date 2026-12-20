// Unit-system display layer. ALL takeoff math stays in feet internally (shapes,
// scales, totals) — these helpers convert at the edges only: readouts, chips,
// panels, exports, and the calibration input. Toggling systems never rewrites
// stored data. units is "imperial" | "metric".

export const M_PER_FT = 0.3048;
export const M2_PER_SF = 0.09290304;
export const M3_PER_CY = 0.764554857984;
export const volumeVal = (cy, units) => (units === "metric" ? cy * M3_PER_CY : cy);
export const volumeUnit = (units) => (units === "metric" ? "m³" : "CY");
export const volumeInputToCy = (v, units) => (units === "metric" ? v / M3_PER_CY : v);
export function measureVal(value, field, units) {
  if (value == null) return value;
  return field === "area_sf" || field === "wall_sf" ? areaVal(value, units)
    : field === "volume_cy" ? volumeVal(value, units)
      : ["perimeter_lf", "joint_lf", "seam_lf", "nosing_lf", "stringer_lf"].includes(field) ? lenVal(value, units) : value;
}
export function measureInput(value, field, units) {
  if (value == null || units !== "metric") return value;
  if (!["area_sf", "wall_sf", "volume_cy", "perimeter_lf", "joint_lf", "seam_lf", "nosing_lf", "stringer_lf"].includes(field)) return value;
  return value / (field === "area_sf" || field === "wall_sf" ? M2_PER_SF : field === "volume_cy" ? M3_PER_CY : M_PER_FT);
}


/** area for display: SF in, SF or m² out */
export const areaVal = (sf, units) => (units === "metric" ? sf * M2_PER_SF : sf);
export const areaUnit = (units) => (units === "metric" ? "m²" : "SF");

/** length for display: LF in, LF or m out */
export const lenVal = (lf, units) => (units === "metric" ? lf * M_PER_FT : lf);
export const lenUnit = (units) => (units === "metric" ? "m" : "LF");
// decimals a canvas quantity shows: whole SF / LF, but a metre is 3.3 ft and a m² 10.8 SF, so two in metric (W16)
export const qtyDigits = (units) => (units === "metric" ? 2 : 0);

/** calibration input → internal feet (metric users type meters) */
export const calInputToFeet = (v, units) => (units === "metric" ? v / M_PER_FT : v);

/** Feet → drawing-style feet-and-inches: 12.51 → "12′ 6″". Rounds to the
 *  nearest inch; 12″ rolls up to the next foot. */
export function ftIn(feet) {
  if (!Number.isFinite(feet)) return "";
  const sign = feet < 0 ? "-" : "";
  let ft = Math.floor(Math.abs(feet) + 1e-9);
  let inch = Math.round((Math.abs(feet) - ft) * 12);
  if (inch === 12) { ft += 1; inch = 0; }
  return `${sign}${ft}′ ${inch}″`;
}

/** length readout for cursor chips / the check tool: ft-in in imperial, meters in metric */
export const fmtCheckLen = (feet, units) =>
  units === "metric" ? `${(feet * M_PER_FT).toFixed(2)} m` : ftIn(feet);

/** Architectural dimension label in ASCII: 12.51 → `12'-6"`, metric → "3.81 m".
 *  ASCII deliberately, unlike ftIn — the marked set embeds helv (WinAnsi),
 *  where the primes ′/″ print as `?`. One string serves canvas and PDF. */
export function dimLabel(feet, units = "imperial") {
  if (!Number.isFinite(feet)) return "";
  if (units === "metric") return `${(feet * M_PER_FT).toFixed(2)} m`;
  const sign = feet < 0 ? "-" : "";
  let ft = Math.floor(Math.abs(feet) + 1e-9);
  let inch = Math.round((Math.abs(feet) - ft) * 12);
  if (inch === 12) { ft += 1; inch = 0; }
  return `${sign}${ft}'-${inch}"`;
}

/** A dimension string's length (the Dimension line tool: its live readout, its label, the markup list and the marked
 *  set's PDF, backend/canvas_export.py): feet-inches to the nearest quarter inch, 13.7917 → `13'-9½"` (live test r30,
 *  item 17c: it read 13'-9"). The fractions ¼ ½ ¾ are in WinAnsi, so the marked set's helv prints them; metric as dimLabel. */
const QUARTERS = ["", "¼", "½", "¾"];
export function dimReadout(feet, units = "imperial") {
  if (!Number.isFinite(feet)) return "";
  if (units === "metric") return `${(feet * M_PER_FT).toFixed(2)} m`;
  const q = Math.round(Math.abs(feet) * 48);   // quarter inches
  const ft = Math.floor(q / 48), rem = q - ft * 48;
  return `${feet < 0 && q ? "-" : ""}${ft}'-${Math.floor(rem / 4)}${QUARTERS[rem % 4]}"`;
}

/** Parse a typed dimension into internal feet. Imperial accepts decimal feet
 *  ("12.5") and feet-inches forms ("12'6", "12' 6\"", "12-6", "12ft 6in");
 *  metric users type meters. Returns NaN when it can't read the input. */
export function parseLenInput(raw, units = "imperial") {
  const s = (raw || "").trim();
  if (!s) return NaN;
  if (units === "metric") {
    // a metric plan's decimal comma ("12,5 m") is a decimal; a thousands comma ("1,200") has no place in a length typed in meters
    const body = s.replace(/m$/i, "").trim();
    const m = Number(/^\d+,\d{1,2}$/.test(body) ? body.replace(",", ".") : body);
    return m > 0 || m === 0 ? m / M_PER_FT : NaN;
  }
  // feet-inches: 12'6, 12' 6", 12-6, 12-6", 12ft 6in. The hyphen form takes the same optional inch mark as the
  // foot-mark form (OpenTakeoff #568): typing 12-6" used to read as nothing.
  const fi = s.match(/^(\d+(?:\.\d+)?)\s*(?:'|′|ft)\s*(?:-|\s)?\s*(\d+(?:\.\d+)?)?\s*(?:"|″|in)?$/i)
    || s.match(/^(\d+)\s*-\s*(\d+(?:\.\d+)?)\s*(?:"|″|in)?$/i);
  if (fi) {
    const ft = Number(fi[1]);
    const inch = fi[2] != null ? Number(fi[2]) : 0;
    if (!Number.isFinite(ft) || !Number.isFinite(inch) || inch >= 12) return NaN;
    return ft + inch / 12;
  }
  const v = Number(s);
  return Number.isFinite(v) ? v : NaN;
}

/** Manual plan dimensions: full-string parsing, including fractional inches.
 * Bare values follow the chosen unit system; an inch suffix is explicit. */
export function parsePlanLength(raw, units = "imperial") {
  const finite = value => Number.isFinite(value) ? value : NaN;
  const text = String(raw ?? "").trim().replace(/[‘’]/g, "'").replace(/[“”]/g, '"')
    .replace(/[¼½¾⅛⅜⅝⅞]/g, c => " " + ({"¼":"1/4","½":"1/2","¾":"3/4","⅛":"1/8","⅜":"3/8","⅝":"5/8","⅞":"7/8"}[c]));
  if (units === "metric") return finite(parseLenInput(text, units));
  const amount = value => {
    const m = value.trim().match(/^(?:(\d+)\s+)?(\d+)\/(\d+)$/);
    if (m) return Number(m[3]) > 0 && Number(m[2]) < Number(m[3]) ? Number(m[1] || 0) + Number(m[2]) / Number(m[3]) : NaN;
    return /^\d+(?:\.\d+)?$/.test(value.trim()) ? Number(value) : NaN;
  };
  const feet = text.match(/^(\d+(?:\.\d+)?)\s*(?:'|′|ft)\s*-?\s*(.*?)\s*(?:"|″|in)?$/i)
    || text.match(/^(\d+)\s*-\s*(.+)$/);
  if (feet) {
    const inches = feet[2] ? amount(feet[2]) : 0;
    return Number.isFinite(inches) && inches < 12 ? finite(Number(feet[1]) + inches / 12) : NaN;
  }
  const inches = text.match(/^(.*?)\s*(?:"|″|in)$/i);
  return finite(inches ? amount(inches[1]) / 12 : parseLenInput(text, units));
}

/** A percentage to one decimal with its sign ("+0.2", "-1.5"). A difference that rounds to nothing is "0.0", never "-0.0"
 *  (the Check tool read "Matches (-0.0%)" for a dimension that measured 0.003 % short). */
export function signedPct(p) {
  const r = Math.round(p * 10) / 10;
  return `${r > 0 ? "+" : ""}${(r === 0 ? 0 : r).toFixed(1)}`;
}

// ── the Estimate in the project's units (tester W6: a metric company's grid read "1,210.17 SF" while the canvas and
// the proposal read m²) ────────────────────────────────────────────────────────────────────────────────────────────
/** "metric" or "imperial" for the Estimate, decided as the exports decide it (backend/export_units.py system): the
 *  estimate's own units, else the canvas's choice, else the company's. */
export function estimateUnits({ model = null, canvas = "", company = "" } = {}) {
  if (String(model?.units_system || "").toLowerCase() === "metric") return "metric";
  if (canvas === "metric" || canvas === "imperial") return canvas;
  return company === "metric" ? "metric" : "imperial";
}
// imperial unit (lower case) -> [metric per one, metric label]: backend/export_units.py _UNITS
const TO_METRIC = {
  sf: [M2_PER_SF, "m²"], sqft: [M2_PER_SF, "m²"], "sq ft": [M2_PER_SF, "m²"], ft2: [M2_PER_SF, "m²"],
  sy: [9 * M2_PER_SF, "m²"], yd2: [9 * M2_PER_SF, "m²"], "sq yd": [9 * M2_PER_SF, "m²"], sq: [100 * M2_PER_SF, "m²"],
  lf: [M_PER_FT, "m"], ft: [M_PER_FT, "m"], cy: [M3_PER_CY, "m³"], cf: [M_PER_FT ** 3, "m³"],
};
const metricOf = (unit) => TO_METRIC[String(unit ?? "").trim().toLowerCase()] || null;
const times = (v, f) => (v == null || v === "" || !Number.isFinite(Number(v)) ? v : Number(v) * f);
/** An estimate line as a metric Estimate shows it, as the proposal prints it (export_units.qty / price): its quantities
 *  in m / m² / m³ and its unit prices per that unit, so its amount (the engine's, priced on the stored quantity) is the
 *  same dollars. `stored` keeps what the line is saved in, for toStoredQty / toStoredRate. A count, an hour or a lump sum,
 *  and every line of an imperial estimate, is the line as it is. */
export function metricLine(row, units) {
  const hit = units === "metric" ? metricOf(row?.unit) : null;
  if (!hit) return row;
  const [f, unit] = hit;
  return { ...row, unit, qty: times(row.qty, f), base_qty: times(row.base_qty, f), takeoff_qty: times(row.takeoff_qty, f),
    unit_price: times(row.unit_price, 1 / f), library_price: times(row.library_price, 1 / f), stored: { row, f } };
}
/** A quantity typed on a line metricLine shows, in the unit the line is saved in (an imperial line's as typed), to the 2
 *  decimals the estimate prints and prices it at (backend markup.line_amount): 50 m is 164.04 lf, never 164.0419947… lf,
 *  which read "164.041995 lf" once the Estimate was back in imperial. */
export const toStoredQty = (row, v) => (row?.stored && v != null && Number.isFinite(v) ? Math.round((v / row.stored.f) * 100) / 100
  : row?.stored && v != null ? v / row.stored.f : v);
/** A unit price typed on a line metricLine shows, per the unit the line is saved in. */
export const toStoredRate = (row, v) => (row?.stored && v != null ? v * row.stored.f : v);
/** A condition's measured quantity ({ qty, unit }) for its group header, in the Estimate's units. */
export function metricMeasured(gm, units) {
  const hit = gm && units === "metric" ? metricOf(gm.unit) : null;
  return hit ? { ...gm, qty: Math.round(gm.qty * hit[0] * 100) / 100, unit: hit[1] } : gm;
}
/** A unit price per the stored unit (a Library item's, a crew's) as a line metricLine shows it: per its metric unit. */
export const toShownRate = (row, v) => (row?.stored && v != null ? v / row.stored.f : v);
/** The line as it is saved (imperial), for what compares it with the Library or asks the server about it. */
export const storedLine = (row) => row?.stored?.row || row;
