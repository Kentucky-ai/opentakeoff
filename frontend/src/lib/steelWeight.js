// Steel is bought by weight (twin of backend main._weight_row / steel_weight.py). A ton or lb row on a run (LF) or a count
// (EA) reads the condition's weight: lb/ft x LF, or lb each x count. No weight = no quantity (the line says it needs one):
// LF or EA is never read as tons or pounds.
const TON = new Set(["ton", "tons", "tn"]);
const LB = new Set(["lb", "lbs", "pound", "pounds"]);

export const weightUnit = (unit) => { const u = String(unit || "").trim().toLowerCase().replace(/\./g, ""); return TON.has(u) ? "ton" : LB.has(u) ? "lb" : null; };
export const positiveWeight = (v) => { const n = Number(v); return Number.isFinite(n) && n > 0 ? n : null; };

/** A condition bought by weight: the steel trade, a metals trade, a ton / lb build-up row, or a weight already entered.
 * A stud wall or a base run is linear too, and never asks for a member weight (E2E 2026-12-03: every framing condition
 * showed "Member designation W14X30" and "Needs weight"). */
export function weighed(cond) {
  const trade = String(cond?.trade || "").toLowerCase();
  return trade === "structural steel" || /\bmetals?\b|\bsteel\b/.test(trade) && !/\bstud|framing|drywall/.test(trade)
    || (cond?.buildup || []).some((r) => weightUnit(r?.unit))
    || positiveWeight(cond?.weight_lb_per_ft) != null || positiveWeight(cond?.each_lb) != null || !!cond?.weight_designation;
}

/** {is, base} for a build-up row. is: the row is a weight row (ton / lb on LF or EA). base: its quantity in the row's
 * unit (rounded to the hundredth like the engine's carrier quantity), or null when the weight (or the measure) is missing. */
export function weightRow(row, cond, { lf = 0, ea = 0 } = {}) {
  const kind = weightUnit(row?.unit);
  const basis = row?.basis || "area_sf";
  if (!kind || (basis !== "perimeter_lf" && basis !== "count")) return { is: false, base: null };
  const weight = positiveWeight(basis === "perimeter_lf" ? cond?.weight_lb_per_ft : cond?.each_lb);
  const measured = basis === "perimeter_lf" ? lf : ea;
  if (weight == null || !(measured > 0)) return { is: true, base: null };
  const pounds = measured * weight;
  return { is: true, base: Math.round((kind === "ton" ? pounds / 2000 : pounds) * 100) / 100 };
}

/** The condition card's weight line: "484.43 LF × 30 lb/ft = 14,533 lb = 7.27 ton", or what is missing. */
export function weightSummary(cond, { lf = 0, ea = 0 } = {}) {
  const f = (n, d = 2) => n.toLocaleString("en-US", { maximumFractionDigits: d });
  const w = positiveWeight(cond?.weight_lb_per_ft), each = positiveWeight(cond?.each_lb);
  if (lf > 0 && cond?.measure_kind === "linear") {
    if (w == null) return { text: "Needs weight (lb/ft)", missing: true };
    const lb = lf * w;
    return { text: `${f(lf)} LF × ${f(w, 3)} lb/ft = ${f(lb, 0)} lb = ${f(lb / 2000)} ton`, lb, ton: lb / 2000 };
  }
  if (ea > 0 && (cond?.measure_kind === "count" || cond?.measure_kind === "each") && each != null) {
    const lb = ea * each;
    return { text: `${f(ea, 0)} EA × ${f(each, 3)} lb = ${f(lb, 0)} lb = ${f(lb / 2000)} ton`, lb, ton: lb / 2000 };
  }
  return { text: "", missing: false };
}
