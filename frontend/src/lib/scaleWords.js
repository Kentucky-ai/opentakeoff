// How Documents prints a sheet's scale. A scale the estimator set by hand (calibrated or picked on the canvas, shown
// without an account: backend plan_index._hand_scales) says so, so it is never taken for one read off the sheet
// (coordinator decision 2026-11-21: "Scale set by hand"). Pure: scripts/test_scale_words.mjs.
import { tx } from "../i18n/index.js";
export function scaleWords(scale) {
  if (!scale?.label) return "";
  return `${scale.label}${scale.multi ? " +" : ""}${scale.set_by === "hand" ? " " + tx("· set by hand") : ""}`;
}
