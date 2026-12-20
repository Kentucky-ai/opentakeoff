// The ruler shown on the plan after a scale is set (TakeoffCanvas showScaleGuide): a round length, long enough to read
// (at least 160 screen px), in the job's units (tester W16: a metric job read "20′ at 1:100"). Pure apart from tx.
import { tx } from "../i18n/index.js";
import { M_PER_FT } from "./units.js";

const FEET = [2, 5, 10, 20, 50, 100, 200];
const METRES = [1, 2, 5, 10, 20, 50, 100];

/** { n, unit, feet }: the ruler is `n` of `unit` ("ft" or "m"), `feet` long. uppBitmap: feet per bitmap px; zoom: screen px
 *  per bitmap px. */
export function guideSpan(uppBitmap, zoom = 1, units = "imperial") {
  const metric = units === "metric";
  const per = metric ? 1 / M_PER_FT : 1;
  const list = metric ? METRES : FEET;
  const n = list.find((c) => ((c * per) / uppBitmap) * zoom >= 160) ?? list[list.length - 1];
  return { n, unit: metric ? "m" : "ft", feet: n * per };
}

export const guideCaption = (span, label, units = "imperial") => (units === "metric"
  ? tx("{{n}} m at {{label}}", { n: span.n, label })
  : tx("{{feet}}′ at {{label}}", { feet: span.n, label }));

export const guideHint = (units = "imperial") => (units === "metric"
  ? tx("a door opening is about 0.9 m — if this bar looks wildly off, the scale is wrong")
  : tx("a door opening is about 3′ — if this bar looks wildly off, the scale is wrong"));
