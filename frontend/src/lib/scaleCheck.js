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

// True when a set scale and the plan's printed scale differ by more than `tol` (2% ≈ a quarter inch in a foot).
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
