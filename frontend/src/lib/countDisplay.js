// Count display — an optional paper-space ring per condition (count_diameter_pt), ported from OpenTakeoff #660.
// A ring is drawn at a printed size (PDF points, 72 to the inch) so it sits over the symbol it counts at every zoom,
// on the canvas and in the marked set alike. Display only: the counted point, the quantity, the scale and the
// review state never read it. Unset (or anything that is not a usable size) keeps the standard screen-sized pin.

export const COUNT_DIAMETER_MIN_PT = 1;      // smaller than this is not a ring anyone could see on a print
export const COUNT_DIAMETER_MAX_PT = 288;    // 4 inches on the sheet: bigger than any printed count symbol

/** The condition's ring diameter in points, or null for the standard pin. */
export function countDiameterPt(cond) {
  const v = cond?.count_diameter_pt;
  return typeof v === "number" && Number.isFinite(v) && v >= COUNT_DIAMETER_MIN_PT && v <= COUNT_DIAMETER_MAX_PT ? v : null;
}

/** Radius in stage units: the pin stays 7 screen px at any zoom; a ring is paper-sized (pxPerPt = sheets.RENDER_SCALE). */
export function countRadiusPx(cond, zoom, pxPerPt) {
  const d = countDiameterPt(cond);
  return d === null ? 7 / zoom : (d * pxPerPt) / 2;
}

/** What the settings box's text means: { value } to store (undefined clears it), or { error } and nothing is stored. */
export function parseCountDiameter(raw) {
  const t = String(raw ?? "").trim().replace(",", ".");
  if (!t) return { value: undefined };
  const n = Number(t);
  if (!Number.isFinite(n) || n < COUNT_DIAMETER_MIN_PT || n > COUNT_DIAMETER_MAX_PT) return { error: true };
  return { value: Math.round(n * 10) / 10 };
}
