// Scale sanity (UI rewrite 2026-10-30, audit #12, #13): a calibration that disagrees with the printed scale used to
// apply silently ("Custom scale ✓", 76 takeoffs re-measured), and the "≠ plan says" warning only fired for a scale
// picked from the standard list. These helpers say what a scale is in drawing terms, whether it disagrees with the
// plan, and which sheets can take their detected scale in one pass. Pure (scripts/test_scale_check.mjs).
import { tx } from "../i18n/index.js";

// The standard scale closest to `upp` (relative difference), or null.
export function nearestScale(upp, list = []) {
  if (!(upp > 0)) return null;
  let best = null;
  for (const s of list) {
    const rel = Math.abs(upp / s.upp - 1);
    if (!best || rel < best.rel) best = { label: s.label, upp: s.upp, rel };
  }
  return best;
}

// "1/8″ = 1′-0″" when it is one, "≈ 1/8″ = 1′-0″" when within 6%, else "custom".
export function describeScale(upp, list = []) {
  const n = nearestScale(upp, list);
  if (!n) return tx("not set");
  if (n.rel < 0.005) return n.label;
  if (n.rel < 0.06) return `≈ ${n.label}`;
  return "custom";
}

// The scale chip's face. A scale a person calibrated is seldom exactly a standard one: naming it plainly by the nearest
// standard ("1/4″ = 1′-0″" for 0.3% off) made the chip look unchanged after Calibrate, so a calibrated scale that is not
// exactly standard reads "≈ …" (or "custom").
const CALIBRATED_VIA = new Set(["calibrate", "check_recalibrate"]);
export function chipScaleText(upp, list = [], origin = null) {
  const n = nearestScale(upp, list);
  if (!n) return tx("not set");
  if (n.rel < 1e-9) return n.label;
  if (CALIBRATED_VIA.has(origin?.via)) return n.rel < 0.06 ? `≈ ${n.label}` : "custom";
  return describeScale(upp, list);
}

// True when a set scale and the plan's printed scale differ by more than `tol` (2% ≈ a quarter inch in a foot).
/** How many times a calibration is the printed scale, as the calibration guard prints it ("lengths ×0.25"): two decimals,
 *  but two significant figures under 0.01, which two decimals printed as "0.00" (a 40 ft entry, live check 2026-12). */
export function scaleRatioText(k) {
  const n = Number(k);
  if (!Number.isFinite(n) || n <= 0) return "—";
  return n >= 0.01 ? n.toFixed(2) : String(+n.toPrecision(2));
}

export function scaleDisagrees(upp, detected, tol = 0.02) {
  if (!(upp > 0) || !(detected?.upp > 0)) return false;
  return Math.abs(upp / detected.upp - 1) > tol;
}

// The gallery's "Use detected scales on selected sheets": one row per selected sheet saying what will happen.
// apply=true only for an unscaled sheet with ONE detected scale; a sheet showing several scales (details at their own)
// is listed unticked, and a sheet that already has a scale is left alone.
export function detectedScalePlan(keys = [], { scales = {}, detected = {} } = {}) {
  return keys.map((key) => {
    const det = detected[key];
    if (scales[key] > 0) return { key, apply: false, reason: tx("already scaled"), label: det?.label || "" };
    if (!det?.upp) return { key, apply: false, reason: tx("no printed scale found"), label: "" };
    if (det.multi) return { key, apply: false, reason: tx("several scales on this sheet — check it"), label: det.label, upp: det.upp, ai: !!det.ai, optional: true };
    return { key, apply: true, reason: det.ai ? tx("read by the AI reader") : tx("printed on the sheet"), label: det.label, upp: det.upp, ai: !!det.ai };
  });
}

// "Use this scale on the other N sheets with the same sheet size?" (friction fix 2026-12: scale is per sheet, and people set it
// sheet after sheet, one six times). The sheets the offer covers: every OTHER sheet still without a scale whose page is the same
// size as `key`'s (within `tol`, same orientation), is not marked not-to-scale (`nts`), does not print multiple scales
// (`detected[k].multi`), and whose printed scale, if one was read, does not disagree with `upp` (a sheet printed at another scale
// is left for its own). `sizes`: {sheetKey: {w, h}} in any one unit; `isScaled(k)`: the canvas's own test (a scale, or calibrated regions).
// `printed[k]` (the Plan Indexer's list of the scales a sheet prints): more than one is left for a person too.
export function sameSizeScaleTargets(key, { keys = [], sizes = {}, isScaled = () => false, detected = {}, nts = {}, printed = {}, upp, tol = 0.01 } = {}) {
  const home = sizes[key];
  if (!(upp > 0) || !home || !(home.w > 0) || !(home.h > 0)) return [];
  const close = (a, b) => Math.abs(a / b - 1) <= tol;
  const isNts = (k) => (nts instanceof Set ? nts.has(k) : !!nts?.[k]);
  return keys.filter((k) => {
    if (k === key || isScaled(k) || isNts(k)) return false;
    const det = detected[k];
    if (det?.multi || printed?.[k]?.length > 1) return false;
    const s = sizes[k];
    if (!s || !(s.w > 0) || !(s.h > 0) || !close(s.w, home.w) || !close(s.h, home.h)) return false;
    return !scaleDisagrees(upp, det);
  });
}

/** A same-size target with no printed scale read off it: the scale is a guess from its neighbour, so it is set unconfirmed (it
 *  carries the confirm flag until a person checks it); one whose printed scale agrees is as good as reading it. */
export const sameSizeUnconfirmed = (k, detected = {}) => !(detected[k]?.upp > 0);

/** The offer is made once per project (this computer): the storage key that remembers it. */
export const sameSizeOfferKey = (projectId) => `otp.scale-same-size-offered:${String(projectId || "")}`;
