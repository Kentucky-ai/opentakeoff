// How Documents prints a sheet's scale. A scale the estimator set by hand (calibrated or picked on the canvas, shown
// without an account: backend plan_index._hand_scales) says so, so it is never taken for one read off the sheet
// (coordinator decision 2026-11-21: "Scale set by hand"). A scale a person has not confirmed on the canvas (read off the
// sheet, set by an agent, carried or same-size: the plan-index route's scale.confirmed false) is only a suggestion and
// says "unconfirmed", as the canvas's scale chip does (live 2026-12-14). Pure: scripts/test_scale_words.mjs.
import { tx } from "../i18n/index.js";

/** Is this scale only a suggestion? Only when the route says so (confirmed: false), never guessed. */
export function scaleUnconfirmed(scale) {
  return !!scale?.label && scale.confirmed === false;
}

export function scaleWords(scale) {
  if (!scale?.label) return "";
  // "set by hand" only for a scale a person stands behind; an unconfirmed one wears the chip's "unconfirmed" instead
  return `${scale.label}${scale.multi ? " +" : ""}${scale.set_by === "hand" && !scaleUnconfirmed(scale) ? " " + tx("· set by hand") : ""}`;
}

/** The scale cell: its words, and the canvas chip's "unconfirmed" mark and tooltip when it is only a suggestion. */
export function scaleCell(scale) {
  const unconfirmed = scaleUnconfirmed(scale);
  return { text: scaleWords(scale), unconfirmed, mark: unconfirmed ? tx("unconfirmed") : "",
    title: unconfirmed ? tx("Scale not confirmed — open Scale to confirm it") : "" };
}
