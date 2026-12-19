// Framing wall quantities (twin of backend suites/trade_math.framing_wall_quantities): studs, plate LF and wall sheathing
// sheets for one wall run. Same keys, same messages, same numbers; scripts/test_framing_wall_math.mjs and
// backend/tests/test_framing_wall_math.py pin the same cases. Change both together.
//
// It counts members; it does not size them. Every rule (spacing, plates, studs per corner and per opening, sheet size) is
// an argument: a missing one throws naming it, never a default. No waste, cripples or headers: named in not_figured.
const r2 = (n) => Math.round(n * 100) / 100;
const ceil = (n) => Math.ceil(n - 1e-9);
const missing = (v) => v === undefined || v === null;

function number(name, v, positive) {
  if (missing(v)) throw new Error(`${name} is required`);
  if (typeof v !== "number" || !Number.isFinite(v)) throw new Error(`${name} must be a number`);
  if (positive && v <= 0) throw new Error(`${name} must be greater than 0`);
  if (!positive && v < 0) throw new Error(`${name} must be 0 or more`);
  return v;
}

function count(name, v, minimum) {
  if (missing(v)) throw new Error(`${name} is required`);
  if (typeof v !== "number" || !Number.isInteger(v) || v < minimum) throw new Error(`${name} must be a whole number of at least ${minimum}`);
  return v;
}

export function framingWallQuantities({
  length_ft, height_ft, spacing_in, plates, corners = 0, studs_per_corner, openings = 0, studs_per_opening,
  opening_area_sf, sheathe_over_openings = false, sheet_width_ft, sheet_height_ft,
} = {}) {
  length_ft = number("length_ft", length_ft, true);
  height_ft = number("height_ft", height_ft, true);
  spacing_in = number("spacing_in", spacing_in, true);
  plates = count("plates", plates, 1);
  corners = count("corners", corners, 0);
  if (corners > 0 || !missing(studs_per_corner)) studs_per_corner = count("studs_per_corner", studs_per_corner, 0);
  else studs_per_corner = null;
  openings = count("openings", openings, 0);
  if (openings > 0 || !missing(studs_per_opening)) studs_per_opening = count("studs_per_opening", studs_per_opening, 0);
  else studs_per_opening = null;
  const sheatheOver = Boolean(sheathe_over_openings);
  if ((openings > 0 && !sheatheOver) || !missing(opening_area_sf)) opening_area_sf = number("opening_area_sf", opening_area_sf, false);
  else opening_area_sf = null;
  sheet_width_ft = number("sheet_width_ft", sheet_width_ft, true);
  sheet_height_ft = number("sheet_height_ft", sheet_height_ft, true);

  const common = ceil((length_ft * 12) / spacing_in) + 1;
  const corner_studs = corners * (studs_per_corner ?? 0);
  const opening_studs = openings * (studs_per_opening ?? 0);
  const gross = length_ft * height_ft;
  const net = Math.max(0, gross - (sheatheOver || opening_area_sf === null ? 0 : opening_area_sf));
  const sheet_sf = sheet_width_ft * sheet_height_ft;
  return {
    length_ft, height_ft, spacing_in,
    studs: {
      common,
      corners, studs_per_corner, corner_studs,
      openings, studs_per_opening, opening_studs,
      total: common + corner_studs + opening_studs,
    },
    plates: { count: plates, lf: r2(length_ft * plates) },
    sheathing: {
      gross_sf: r2(gross),
      opening_area_sf: opening_area_sf === null ? null : r2(opening_area_sf),
      net_sf: r2(net), sheathe_over_openings: sheatheOver,
      sheet_width_ft, sheet_height_ft, sheet_sf: r2(sheet_sf),
      sheets: ceil(net / sheet_sf),
    },
    not_figured: ["waste", "cripples", "headers", "buy list"],
  };
}
