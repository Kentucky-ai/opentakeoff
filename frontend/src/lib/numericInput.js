// Numeric estimate fields. `Number("")` is 0, so clearing a profit, margin, tax or waste box and
// tabbing away used to commit 0 — a silent repricing nobody typed. A blank or non-finite entry (or
// one outside bounds a caller passes) now puts the field back to its value and commits nothing (the same rule
// components/ConditionAssemblyPicker.jsx applies to assembly parameters). Pinned by
// scripts/test_numeric_input.mjs.

/** The number typed, or null when the text is blank, not a finite number, or outside [min, max]. */
export function parseNumberField(raw, { min = -Infinity, max = Infinity, grouping = true, decimal } = {}) {
  const r = parseDecimalInput(raw, { grouping, decimal, allowNegative: true, min, max });
  return r.error ? null : r.value;
}

/** onBlur helper: the parsed number, or null after restoring the field to `revertTo`. */
export function blurNumber(event, revertTo, options) {
  const value = parseNumberField(event.target.value, options);
  if (value == null) event.target.value = revertTo == null ? "" : String(revertTo);
  return value;
}

/** The decimal mark of a locale ("." for en-US, "," for es or fr). With no locale: the app's language (i18n/load.js sets
 *  <html lang>), else the browser's, else ".". */
export function decimalMark(locale) {
  const tag = locale || globalThis.document?.documentElement?.lang || globalThis.navigator?.language || "en-US";
  try {
    const part = new Intl.NumberFormat(tag).formatToParts(1.5).find((p) => p.type === "decimal");
    return part?.value === "," ? "," : ".";
  } catch { return "."; }
}

// The sentences a box shows under itself (English here; the box passes them through tx()).
// i18n: translate values
const MSG = {
  invalid: "Enter a number, like 6.5 or 6,5.",
  ambiguous: "Write it without the thousands separator (1250) or with a decimal (1.25).",
  negative: "Enter a number of 0 or more.",
  tooSmall: "That number is too small here.",
  tooBig: "That number is too large here.",
};

/** Read a number typed into a money, percent or quantity box, in either notation: "6.5" and "6,5" are both 6.5,
 *  "1,250.50" and "1.250,50" are both 1250.5, "$ 1,000" and "12 %" are read too. Returns { value, error }: value is
 *  null for a blank box (error ""), and error is a sentence (English; the caller passes it through tx()) for anything
 *  that is not one clear number. Never a silent wrong value: "6,5" is never 65, "4O,500" is never 4500.
 *
 *  A lone separator with exactly three digits after it ("1,250", "1.250") is the one ambiguous shape. It is a thousands
 *  group when it is NOT the locale's decimal mark (en: "1,250" = 1250; es/fr: "1.250" = 1250) and a decimal otherwise.
 *  options.grouping false (a percent: nobody types a thousands separator in a percent) refuses grouped shapes, reads a
 *  lone separator as the decimal, and refuses the ambiguous shape when the separator is not the locale's decimal mark. options.decimal names the locale's mark (default decimalMark()). */
export function parseDecimalInput(raw, { grouping = true, decimal, allowNegative = false, min = -Infinity, max = Infinity } = {}) {
  let text = String(raw ?? "").replace(/[\u00a0\u202f]/g, " ").trim();
  if (text === "") return { value: null, error: "" };
  let neg = false;
  if (/^[-\u2212]/.test(text)) { neg = true; text = text.slice(1).trim(); }
  text = text.replace(/^(?:US)?\$\s*/i, "").replace(/\s*%$/, "").replace(/\s*(?:USD)$/i, "").trim();
  if (!neg && /^[-\u2212]/.test(text)) { neg = true; text = text.slice(1).trim(); }
  // a space may group thousands ("1 250,50", as fr writes it) only between groups of three
  if (/\s/.test(text)) {
    if (!grouping || !/^\d{1,3}(?: \d{3})+(?:[.,]\d+)?$/.test(text)) return { value: null, error: MSG.invalid };
    text = text.replace(/ /g, "");
    const sep = /[.,]/.exec(text)?.[0];
    return finish(sep ? text.replace(sep, ".") : text, neg, allowNegative, min, max);
  }
  if (!/^[\d.,]+$/.test(text) || !/\d/.test(text)) return { value: null, error: MSG.invalid };
  const dec = decimal === "," ? "," : decimal === "." ? "." : decimalMark();
  const commas = (text.match(/,/g) || []).length, dots = (text.match(/\./g) || []).length;
  let plain;
  if (commas && dots) {
    if (!grouping) return { value: null, error: MSG.invalid };
    // both marks: the last one is the decimal, the other groups thousands, in groups of three
    const decCh = text.lastIndexOf(",") > text.lastIndexOf(".") ? "," : ".";
    const grpCh = decCh === "," ? "." : ",";
    const [int, frac, extra] = text.split(decCh);
    if (extra !== undefined || !frac || !/^\d+$/.test(frac)) return { value: null, error: MSG.invalid };
    if (!new RegExp(`^\\d{1,3}(?:\\${grpCh}\\d{3})+$`).test(int)) return { value: null, error: MSG.invalid };
    plain = `${int.split(grpCh).join("")}.${frac}`;
  } else if (commas + dots === 0) {
    plain = text;
  } else {
    const ch = commas ? "," : ".";
    const parts = text.split(ch);
    if (parts.length > 2) {
      // "1,250,000" / "1.250.000": groups of three only
      if (!grouping || !/^\d{1,3}$/.test(parts[0]) || !parts.slice(1).every((g) => /^\d{3}$/.test(g))) return { value: null, error: MSG.invalid };
      plain = parts.join("");
    } else {
      const [int, frac] = parts;
      if (!/^\d*$/.test(int) || !/^\d*$/.test(frac) || (!int && !frac)) return { value: null, error: MSG.invalid };
      const groupShape = /^[1-9]\d{0,2}$/.test(int) && /^\d{3}$/.test(frac);
      if (groupShape && ch !== dec && !grouping) return { value: null, error: MSG.ambiguous };   // a percent "1,250" in en
      if (groupShape && ch !== dec) plain = int + frac;              // "1,250" in en, "1.250" in es/fr
      else if (!frac) plain = int;                                   // "12." / "12,"
      else plain = `${int || "0"}.${frac}`;                          // "6,5", "6.5", ",5"
    }
  }
  return finish(plain, neg, allowNegative, min, max);
}

function finish(plain, neg, allowNegative, min, max) {
  const value = Number(plain);
  if (!Number.isFinite(value)) return { value: null, error: MSG.invalid };
  const signed = neg ? -value : value;
  if (signed < 0 && !allowNegative) return { value: null, error: MSG.negative };
  if (signed < min) return { value: null, error: MSG.tooSmall };
  if (signed > max) return { value: null, error: MSG.tooBig };
  return { value: signed === 0 ? 0 : signed, error: "" };
}

/** A figure typed into a money or quantity box: "1,250.50", "$45", " 12 ", "12,5", "1.250,50" give the number; blank gives
 *  null; anything else gives NaN (the caller says what it wanted). A negative is returned as typed (the caller's message).
 *  Decimal commas are read (parseDecimalInput), never dropped: "12,5" is 12.5, not 125. */
export function parseAmountText(raw, options = {}) {
  const r = parseDecimalInput(raw, { ...options, allowNegative: true });
  if (r.error) return NaN;
  return r.value;
}

/** A number as the server wants it (a decimal point, no grouping), or the text unchanged when it is not one number (so
 *  the server's own refusal still names what was typed). */
export function normalizeAmountText(raw, options) {
  const n = parseAmountText(raw, options);
  return Number.isFinite(n) ? String(n) : String(raw ?? "").trim();
}

// The most identical units a condition multiplies by: the server's own cap (main.py set_multiplier, 1..500).
export const MAX_MULTIPLIER = 500;
// Why the multiplier box refused (English, like MSG above; the caller passes it through tx() with { max }).
// i18n: translate values
export const MULTIPLIER_MSG = {
  count: "A count multiplies by whole units, 1 to {{max}}.",
  measured: "A multiplier is a number above 0, up to {{max}} (×1.5 is kept).",
};
/** The multiplier box (W4: 1e9 was kept; 0 and -1 stayed on screen with no word). A count is whole units 1..500; a
 *  measured condition takes a number above 0 up to 500, kept to 4 places (×1.5). Blank is ×1 (it clears the count).
 *  Reads "1,25" and "1.25" alike (parseDecimalInput). → { value } or { error } (a MULTIPLIER_MSG sentence). */
export function parseMultiplier(raw, { count = false } = {}) {
  const text = String(raw ?? "").trim();
  if (!text) return { value: 1 };
  const r = parseDecimalInput(text, { grouping: false, allowNegative: true });
  const v = r.error || r.value == null ? NaN : r.value;
  if (count) return Number.isInteger(v) && v >= 1 && v <= MAX_MULTIPLIER ? { value: v } : { error: MULTIPLIER_MSG.count };
  const kept = Math.round(v * 10000) / 10000;
  return Number.isFinite(v) && kept > 0 && v <= MAX_MULTIPLIER ? { value: kept } : { error: MULTIPLIER_MSG.measured };
}
