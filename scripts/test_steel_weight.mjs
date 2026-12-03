// Steel by weight (frontend twin of backend steel_weight / main._weight_row): lb/ft x LF and lb each x count feed ton and lb
// rows; no weight means no quantity, never LF or EA read as tons.
import { weighed, weightRow, weightSummary, weightUnit, positiveWeight } from "../frontend/src/lib/steelWeight.js";
import { buildupRowQty } from "../frontend/src/lib/totals.js";

let failed = 0;
const ok = (cond, msg, extra = "") => { console.log(`  ${cond ? "✓" : "✗"} ${msg}${cond ? "" : " " + extra}`); if (!cond) failed++; };

console.log("weightUnit");
ok(weightUnit("ton") === "ton" && weightUnit("TONS") === "ton" && weightUnit("lbs") === "lb" && weightUnit("lb.") === "lb", "ton and lb spellings");
ok(weightUnit("lf") === null && weightUnit("ea") === null && weightUnit("") === null, "LF, EA and blank are not weights");
ok(positiveWeight("30") === 30 && positiveWeight(0) === null && positiveWeight("") === null && positiveWeight(null) === null, "a weight is positive or nothing");

console.log("weightRow");
const beam = { weight_lb_per_ft: 30, measure_kind: "linear" };
ok(weightRow({ unit: "ton", basis: "perimeter_lf" }, beam, { lf: 484.43 }).base === 7.27, "484.43 LF x 30 lb/ft = 7.27 ton");
ok(weightRow({ unit: "lb", basis: "perimeter_lf" }, beam, { lf: 100 }).base === 3000, "100 LF x 30 = 3,000 lb");
const noWeight = weightRow({ unit: "ton", basis: "perimeter_lf" }, { measure_kind: "linear" }, { lf: 484.43 });
ok(noWeight.is && noWeight.base === null, "no weight: a weight row with NO quantity (not 484 tons)");
ok(weightRow({ unit: "ton", basis: "count" }, { each_lb: 62.5 }, { ea: 8 }).base === 0.25, "8 plates x 62.5 lb = 0.25 ton");
ok(!weightRow({ unit: "lf", basis: "perimeter_lf" }, beam, { lf: 10 }).is, "an LF row is not a weight row");
ok(!weightRow({ unit: "ton", basis: "area_sf" }, beam, { lf: 10 }).is, "only LF and count bases are weighed");

console.log("buildupRowQty (the estimate and condition card)");
{
  const q = buildupRowQty({ unit: "ton", basis: "perimeter_lf" }, { lf: 484.43, cond: beam });
  ok(q.qty === 7.27, "beam row = 7.27 ton", JSON.stringify(q));
  const none = buildupRowQty({ unit: "ton", basis: "perimeter_lf" }, { lf: 484.43, cond: { measure_kind: "linear" } });
  ok(none.qty === null, "no weight: no quantity", JSON.stringify(none));
}

console.log("weightSummary");
ok(weightSummary(beam, { lf: 484.43 }).text === "484.43 LF × 30 lb/ft = 14,533 lb = 7.27 ton", "the condition card line", weightSummary(beam, { lf: 484.43 }).text);
ok(weightSummary({ measure_kind: "linear" }, { lf: 10 }).text === "Needs weight (lb/ft)", "NWD / no weight says so");
ok(weightSummary({ measure_kind: "count", each_lb: 62.5 }, { ea: 8 }).text === "8 EA × 62.5 lb = 500 lb = 0.25 ton", "counts");
ok(weightSummary(beam, { lf: 0 }).text === "", "nothing measured, nothing said");

console.log("weighed");
ok(!weighed({ measure_kind: "linear", trade: "drywall & framing" }) && !weighed({ measure_kind: "linear", trade: "flooring" }), "a stud wall or a base run asks no member weight");
ok(!weighed({ measure_kind: "linear", trade: "metal stud framing" }), "metal studs are framing, not steel by weight");
ok(weighed({ measure_kind: "linear", trade: "structural steel" }) && weighed({ measure_kind: "linear", trade: "miscellaneous metals" }), "steel and metals trades do");
ok(weighed({ measure_kind: "linear", buildup: [{ unit: "ton" }] }) && weighed({ measure_kind: "linear", weight_lb_per_ft: 30 }), "a ton row or a weight already entered does");

if (failed) { console.log(`${failed} FAILED`); process.exit(1); }
console.log("all steel weight tests passed");
