// A metric job's canvas (tester W16): the calibrated ruler read "20′ at 1:100" and "a door opening is about 3′", and the
// condition rail and the drawing strip rounded a run to whole metres ("10 m" for 10.4 m: a whole metre is 3.3 ft, a whole
// m² is 10.8 SF). The ruler now spans round metres and says them in metres; metric quantities keep two decimals.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { guideSpan, guideCaption, guideHint } from "../frontend/src/lib/scaleGuide.js";
import { qtyDigits, M_PER_FT } from "../frontend/src/lib/units.js";

// 1:100 drawn at 72 px per inch: one bitmap px is 100/72 in = 0.1157 ft
const upp = 100 / 72 / 12;
const ft = guideSpan(upp, 1, "imperial");
assert.equal(ft.unit, "ft");
assert.ok([2, 5, 10, 20, 50, 100, 200].includes(ft.n) && ft.feet === ft.n);
assert.ok((ft.feet / upp) >= 160, "legible: at least 160 screen px");
const m = guideSpan(upp, 1, "metric");
assert.equal(m.unit, "m");
assert.ok([1, 2, 5, 10, 20, 50, 100].includes(m.n), `round metres: ${m.n}`);
assert.ok(Math.abs(m.feet - m.n / M_PER_FT) < 1e-9, "the bar's length is that many metres");
assert.ok((m.feet / upp) >= 160);
assert.equal(guideCaption(m, "1:100", "metric"), `${m.n} m at 1:100`);
assert.equal(guideCaption(ft, "1/4\" = 1'-0\"", "imperial"), `${ft.n}′ at 1/4" = 1'-0"`);
assert.ok(!/′/.test(guideHint("metric")) && /0\.9 m/.test(guideHint("metric")));
assert.ok(/3′/.test(guideHint("imperial")));
assert.equal(qtyDigits("metric"), 2);
assert.equal(qtyDigits("imperial"), 0, "imperial stays whole SF / LF");

const canvas = readFileSync(new URL("../frontend/src/pages/TakeoffCanvas.jsx", import.meta.url), "utf8");
assert.ok(canvas.includes("guideCaption(scaleGuide, scaleGuide.label, units)"), "the ruler's caption follows the units");
assert.ok(canvas.includes("num(lenVal(r.lf, units), qtyDigits(units))"), "the rail's run keeps its decimals in metric");
assert.ok(canvas.includes("fl(metrics.perimeter_lf,qtyDigits(units))"), "the drawing strip too");
console.log("metric canvas display: ok");
