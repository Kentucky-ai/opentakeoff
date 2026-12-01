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
