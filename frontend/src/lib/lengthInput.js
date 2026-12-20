// One parser for the length boxes on a condition: wall height, thickness, rise, drop, depth. Estimators type 9'-6",
// 9' 6", 9-6, 9ft 6in, 9.5, 114" and 9 1/2"; in a metric job metres (2.9, 2.9m, 290cm, 2900mm). Everything is stored
// the way it always was — feet for heights, legs and depths, inches for thickness — and what was understood is shown
// back ("= 9.5 ft"). Pure (scripts/test_length_input.mjs); the box is components/LengthInput.jsx.
import { M_PER_FT, parsePlanLength } from "./units.js";
import { tx } from "../i18n/index.js";

export const MAX_LENGTH_FT = 1000;
const FRACTION = /^(?:\d+\s+)?\d+\/\d+$/;
const PLAIN = /^(?:\d+(?:\.\d+)?|(?:\d+\s+)?\d+\/\d+)$/;

// "2.9", "2.9m", "290 cm", "2900mm" → metres, or NaN.
function metres(text) {
  const m = String(text).trim().toLowerCase().match(/^(\d+(?:\.\d+)?)\s*(mm|cm|m)?$/);
  if (!m) return NaN;
  const n = Number(m[1]);
  return m[2] === "mm" ? n / 1000 : m[2] === "cm" ? n / 100 : n;
}

/** Parse what was typed. field: "ft" (stored in feet) or "in" (stored in inches, a thickness).
 *  → { value } (null when the box is blank) or { error }. A bare number is in the box's own unit: feet, inches, or in a
 *  metric job metres / millimetres (a thickness). */
export function parseLength(raw, { units = "imperial", field = "ft", max = MAX_LENGTH_FT } = {}) {
  const text = String(raw ?? "").trim();
  if (!text) return { value: null };
  let feet;
  if (/\d\s*e[+-]?\d/i.test(text) || /^[+-]/.test(text)) feet = NaN;   // no exponents, no signs
  else
  if (units === "metric") {
    const bare = /^\d+(?:\.\d+)?$/.test(text);
    const m = field === "in" && bare ? Number(text) / 1000 : metres(text);   // a thickness typed bare is millimetres
    // a metric box also takes feet-and-inches when it is plainly written that way (9'-6")
    feet = Number.isFinite(m) ? m / M_PER_FT : /['′"″]|\d\s*-\s*\d|\bft\b|\bin\b/i.test(text) ? parsePlanLength(text, "imperial") : NaN;
  } else if (field === "in" && PLAIN.test(text)) {
    feet = (FRACTION.test(text) ? parsePlanLength(`${text}"`, "imperial") : Number(text) / 12);   // a thickness typed bare is inches
  } else {
    feet = parsePlanLength(text, "imperial");
  }
  if (!Number.isFinite(feet) || feet < 0) return { error: field === "in" ? tx("Type inches (1/2\") or millimetres in a metric job") : units === "metric" ? tx("Type metres (2.9) or feet and inches (9'-6\")") : tx("Type feet (9.5) or feet and inches (9'-6\", 9-6, 114\")") };
  if (feet > max) return { error: tx("That is over {{max}} ft", { max }) };
  // kept to 10 places (only float noise trimmed): 4 places stored a 4" slab as 0.3333 ft, 0.01 % short of its concrete
  // (concrete trade check 2026-11-21); the box still shows 3 places (formatLength)
  return { value: field === "in" ? +(feet * 12).toFixed(10) : +feet.toFixed(10) };
}

// W4: one rule per kind of length, each with its reason in words. Every height box (the condition's H, a trade's H, the
// Add-condition dialog) reads parseHeight; every calibration's known length (Calibrate, the check's Recalibrate, a
// viewport) reads parseCalibrationLength. The server counts a height only above 0 (main.py _linear_wall_height).

/** A height in feet: blank is none (null); otherwise above 0 and at most MAX_LENGTH_FT. */
export function parseHeight(raw, { units = "imperial" } = {}) {
  const r = parseLength(raw, { units, field: "ft" });
  if (!r.error && r.value === 0) return { error: tx("A height is more than 0. Leave the box blank for none.") };
  return r;
}

// A known dimension to calibrate from: 1/8" (a millwork detail at full size) to 10,000 ft (a site plan). Typed 1e9 ft made
// a sheet read 1.25e17 SF; 1e-9 ft did nothing and said nothing (W4).
export const CALIBRATION_MIN_FT = 1 / 96;
export const CALIBRATION_MAX_FT = 10000;
/** A calibration's known length in feet, or { error } (bounds: true when it reads but is out of range). Blank is an error
 *  here: a calibration needs a length. */
export function parseCalibrationLength(raw, { units = "imperial" } = {}) {
  const r = parseLength(raw, { units, field: "ft", max: Infinity });
  if (r.error) return r;
  if (r.value == null || r.value < CALIBRATION_MIN_FT - 1e-12) return { error: tx("A known length is at least 1/8\" (3 mm)."), bounds: true };
  if (r.value > CALIBRATION_MAX_FT) return { error: tx("A known length is at most 10,000 ft (3,048 m)."), bounds: true };
  return r;
}

/** What a length box does when it is left: text it cannot read goes back to the saved value with the reason shown
 *  ("Not saved: …"; before, it went back without a word), or, with keepInvalid (a dialog that holds the text until
 *  Create), stays with its hint. → { draft, refused } (draft null: the box shows the saved value). */
export function lengthBoxLeave(draft, { parse = parseLength, keepInvalid = false, ...opts } = {}) {
  if (draft == null) return { draft: null, refused: "" };
  const r = parse(draft, opts);
  if (!r.error) return { draft: null, refused: "" };
  return keepInvalid ? { draft, refused: "" } : { draft: null, refused: tx("Not saved: {{why}}", { why: r.error }) };
}

const trim = (n) => String(+Number(n).toFixed(3));
/** The stored value as the box shows it: feet (or metres), inches (or millimetres). */
export function formatLength(value, { units = "imperial", field = "ft" } = {}) {
  if (value == null || value === "" || !Number.isFinite(Number(value))) return "";
  const v = Number(value);
  if (units === "metric") return field === "in" ? trim(v * 25.4) : trim(v * M_PER_FT);
  return trim(v);
}

/** What was understood, in words, when the text is not already a plain number of the box's unit: "= 9.5 ft". "" otherwise. */
export function understood(raw, opts = {}) {
  const { units = "imperial", field = "ft" } = opts;
  const text = String(raw ?? "").trim();
  const r = parseLength(text, opts);
  if (r.error || r.value == null) return "";
  const plain = /^\d+(?:\.\d+)?$/.test(text);
  if (plain) return "";
  if (field === "in") return units === "metric" ? `= ${trim(r.value * 25.4)} mm` : `= ${trim(r.value)} in`;
  return units === "metric" ? tx("= {{v12}} m ({{v22}} ft)", { v12: trim(r.value * M_PER_FT), v22: trim(r.value) }) : `= ${trim(r.value)} ft`;
}

export const lengthUnitWord = (units, field) => (field === "in" ? (units === "metric" ? "mm" : "in") : units === "metric" ? "m" : "ft");
