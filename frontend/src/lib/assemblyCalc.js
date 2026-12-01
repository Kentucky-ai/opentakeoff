// The assembly editor's simple forms and live test calculator (docs/ui-rewrite/redesign-v2.md §3.4). Pure, so
// scripts/test_assembly_calc.mjs pins it. The engine (backend formulas / engines/takeoff.py) stays the authority on a
// project's quantities; this mirrors its arithmetic so the editor can show "what 100 SF of this costs" as you type.
import { evalFormula } from "./assemblies.js";
import { tx } from "../i18n/index.js";

export const MEASURE_OF = { area: "area_sf", linear: "perimeter_lf", count: "count", each: "count", volume: "volume_cy" };
export const MEASURE_WORD = { area_sf: "SF", wall_sf: "wall SF", perimeter_lf: "LF", count: "EA", volume_cy: "CY", joint_lf: "joint LF" };
export const MEASURE_LABEL = { area_sf: tx("Measured area"), wall_sf: tx("Wall area"), perimeter_lf: tx("Measured length"), count: tx("Count"), volume_cy: tx("Volume"), joint_lf: tx("Joint length") };
// bought as whole things: a partial one can't be ordered, so the order rounds up (engines/takeoff.py _DISCRETE_UNITS)
export const DISCRETE = new Set(["ea", "bag", "box", "pail", "roll", "tube", "carton", "sheet", "pc"]);

// ── the simple forms, read back from a component ───────────────────────────────────────────────────────────────────
// per unit   qty = measure × factor                    (basis = the measure, or formula "area_sf * 1.05")
// wall       qty = length × height × sides × layers   ("perimeter_lf * height_ft * sides * layers")
// spacing    qty = length × 12 ÷ spacing (in)          ("perimeter_lf * 12 / spacing_in")
// fixed      a fixed quantity per condition (basis manual)
// custom     any other formula
const NUM = "(\\d+(?:\\.\\d+)?)";
export function formOf(component, measure) {
  const f = String(component?.qty_formula || "").replace(/\s+/g, " ").trim();
  if (component?.basis === "manual") return { form: "fixed" };
  if (component?.basis !== "formula") return { form: "per", measure: component?.basis || measure, factor: 1 };
  let m = f.match(new RegExp(`^([a-z_]+) \\* ${NUM}$`));
  if (m && MEASURE_WORD[m[1]]) return { form: "per", measure: m[1], factor: Number(m[2]) };
  if (/^perimeter_lf \* height_ft( \* sides)?( \* layers)?$/.test(f)) return { form: "wall", sides: f.includes("sides"), layers: f.includes("layers") };
  m = f.match(/^perimeter_lf \* 12 \/ ([a-z_]+)$/);
  if (m) return { form: "spacing", param: m[1] };
  return { form: "custom" };
}

/** The component fields a simple form writes. */
export function applyForm(form, { measure, factor = 1, sides = false, layers = false, param = "spacing" } = {}) {
  if (form === "fixed") return { basis: "manual", qty_formula: "", formula_unit: null, formula_dimension: null };
  if (form === "per") {
    const f = Number(factor);
    return Number.isFinite(f) && f !== 1 && f > 0
      ? { basis: "formula", qty_formula: `${measure} * ${f}`, formula_unit: null, formula_dimension: null }
      : { basis: measure, qty_formula: "", formula_unit: null, formula_dimension: null };
  }
  if (form === "wall") return { basis: "formula", qty_formula: ["perimeter_lf", "height_ft", sides && "sides", layers && "layers"].filter(Boolean).join(" * "), formula_unit: "ft2", formula_dimension: "area" };
  // The spacing is a plain number of inches (a scalar input — the estimate refuses a length typed in inches, so a "…_in"
  // length input never priced: "needs quantity"), and one piece per spacing is a whole-piece count, so it rounds up
  // (coverage 1, which also tells the dimension check the result is a count of pieces).
  if (form === "spacing") return { basis: "formula", qty_formula: `perimeter_lf * 12 / ${param}`, formula_unit: null, formula_dimension: null, coverage: 1 };
  return { basis: "formula" };
}
/** The fields a formula the person types writes. The dimension a recipe (or the wall form) stated describes ITS formula
 * and goes with it: kept, a recipe's area formula retyped as a length ("perimeter_lf * 7.5") tested fine in the editor and
 * its save was refused "quantity formula result has an incompatible dimension" (drywall trade check 2026-11-21). */
export function typedFormula(qty_formula) {
  return { basis: "formula", qty_formula, formula_dimension: null, formula_unit: null };
}
/** The typed inputs a form needs (parameter_definitions entries; no default is ever guessed). */
export function inputsFor(form, opts = {}) {
  if (form === "wall") return { height_ft: { label: tx("Wall height"), dimension: "length", unit: "ft", required: true },
    ...(opts.sides ? { sides: { label: tx("Sides"), dimension: "scalar", unit: "1", required: true } } : {}),
    ...(opts.layers ? { layers: { label: tx("Layers"), dimension: "scalar", unit: "1", required: true } } : {}) };
  if (form === "spacing") return { [opts.param || "spacing"]: { label: tx("Spacing (inches)"), dimension: "scalar", unit: "1", required: true } };
  return {};
}

/** Every measure and input name a formula reads. */
export function namesIn(formula) {
  return [...new Set(String(formula || "").match(/[A-Za-z_][A-Za-z0-9_]*/g) || [])].filter((n) => !["ceil", "floor", "round", "min", "max"].includes(n));
}

/** One component on a test: { qty, net, waste, order, orderUnit, unitCost, extended, problem }. */
export function testComponent(c, env, book) {
  let net;
  if (c.basis === "manual") net = c.manual_qty != null ? Number(c.manual_qty) : null;
  else if (c.basis === "formula") net = evalFormula(c.qty_formula, env);
  else net = Number.isFinite(Number(env[c.basis])) && env[c.basis] !== "" && env[c.basis] != null ? Number(env[c.basis]) : null;
  if (net == null) {
    const missing = c.basis === "formula" ? namesIn(c.qty_formula).filter((n) => env[n] === "" || env[n] == null) : [c.basis];
    return { net: null, problem: missing.length ? `needs ${missing.map((n) => MEASURE_LABEL[n]?.toLowerCase() || n.replaceAll("_", " ")).join(", ")}` : "formula cannot be read" };
  }
  const waste = Number(c.waste_pct) || 0;
  let qty = net * (1 + waste);
  const unit = String(c.unit || "").toLowerCase();
  let order = qty;
  if (Number(c.coverage) > 0) order = qty / Number(c.coverage);
  else if (["area_sf", "wall_sf"].includes(c.basis) && ({ sy: 9, sq: 100 })[unit]) order = qty / ({ sy: 9, sq: 100 })[unit];
  const rounded = Number(c.coverage) > 0 || DISCRETE.has(unit) ? Math.ceil(order - 1e-9) : order;
  const items = new Map([...(book?.items || []), ...(book?.equipment || [])].map((r) => [r.id, r]));
  const crews = new Map((book?.crews || []).map((r) => [r.id, r]));
  const prod = (book?.productivity || []).find((p) => p.id === c.productivity_ref);
  const item = items.get(c.cost_item_ref);
  let unitCost = null, source = "no cost linked";
  if (item && (item.unit_cost ?? item.rate) != null) { unitCost = Number(item.unit_cost ?? item.rate); source = item.name; }
  else if (prod && crews.get(prod.crew_id)?.hourly_rate && Number(prod.units_per_hour) > 0) { unitCost = crews.get(prod.crew_id).hourly_rate / Number(prod.units_per_hour); source = `crew rate ÷ ${prod.units_per_hour}/hr`; }
  else if (c.unit_cost != null && c.unit_cost !== "") { unitCost = Number(c.unit_cost); source = "typed on the assembly"; }
  return { net, qty, order: rounded, exactOrder: order, rounded: rounded !== order, orderUnit: unit, unitCost, source,
    extended: unitCost != null ? rounded * unitCost : null };
}

/** The whole test: per component, the total, and the cost per measured unit. */
/** The inputs the Test it panel asks for: the assembly's measure, the perimeter for an area assembly (a ceiling's wall
 * angle, a floor's base runs per LF of the outline: a project carries it on every area), then each name a component reads. */
export function testInputNames(assembly) {
  const measure = MEASURE_OF[assembly?.measure_kind || "area"] || "area_sf";
  const used = new Set([measure]);
  if (measure === "area_sf") used.add("perimeter_lf");
  for (const c of assembly?.components || []) {
    if (c.basis && c.basis !== "formula" && c.basis !== "manual") used.add(c.basis);
    for (const n of namesIn(c.qty_formula)) used.add(n);
  }
  return [...used];
}

export function testAssembly(assembly, env, book) {
  const measure = MEASURE_OF[assembly?.measure_kind || "area"] || "area_sf";
  const rows = (assembly?.components || []).map((c) => ({ component: c, ...testComponent(c, env, book) }));
  const total = rows.reduce((s, r) => s + (r.extended || 0), 0);
  const q = Number(env[measure]);
  return { rows, total, measure, perUnit: q > 0 ? total / q : null, missing: rows.filter((r) => r.extended == null).length };
}

/** Is a draft complete enough to save? The things a reviewer must see first, as words. */
// A typed input's unit from its role, so a new input never fails the formula's dimension check on a default (a height
// left as a plain number made the labor formula fail, so the line never got a quantity). Name and label are both read:
// height / length / width / depth / thickness / run → ft; area → SF; spacing in inches ("…_in", "spacing") → in; a
// count, factor, ratio or number of coats → number. null when nothing says what it is (a bare "Input 2"): the form
// asks ("Choose a unit"), it is never guessed, and the assembly cannot be saved until it is chosen.
const UNIT_ROLES = [
  [/\b(area|sf|sq\.? ?ft|square feet)\b|_sf$|_area$/, ["ft2", "area"]],
  [/_in$|\binches?\b|\bspacing\b|\bo\.?c\.?\b/, ["in", "length"]],
  [/\b(height|heights|length|width|depth|thickness|run|rise|drop|perimeter)\b|_ft$|_(height|length|width|depth|thickness)/, ["ft", "length"]],
  [/\b(count|number|qty|quantity|each|coats?|layers?|sides?|pieces?|factor|ratio|percent|pct|multiplier|waste|rate)\b|_count$|_pct$|_factor$|^n_/, ["1", "scalar"]],
];
export function inputUnitFor(name = "", label = "") {
  const text = `${String(name).toLowerCase().replace(/_/g, " ")} ${String(label).toLowerCase()}`.trim();
  const raw = `${String(name).toLowerCase()}`;
  for (const [re, [unit, dimension]] of UNIT_ROLES) if (re.test(text) || re.test(raw)) return { unit, dimension };
  return null;
}

export function draftProblems(draft) {
  const out = [];
  for (const [n, d] of Object.entries(draft?.parameter_definitions || {}))
    if (d && !String(d.unit || "").trim()) out.push(`Choose a unit for ${d.label || n}.`);
  for (const [n, d] of Object.entries(draft?.parameter_definitions || {}))
    if (d && d.dimension === "length" && ["in", "m", "mm", "cm"].includes(String(d.unit || "").trim().toLowerCase()))
      out.push(`${d.label || n} is a length (${d.unit}): an estimate reads lengths in feet, so a condition could never price it. State it in feet, or make it a plain number (a spacing in inches) in the formula.`);
  if (!String(draft?.name || "").trim()) out.push("Name the assembly.");
  if (!String(draft?.trade || "").trim()) out.push("Choose its trade.");
  if (!(draft?.components || []).length) out.push("Add at least one component.");
  (draft?.components || []).forEach((c, i) => {
    if (!String(c.item || "").trim()) out.push(`Component ${i + 1} needs a name.`);
    if (!String(c.unit || "").trim()) out.push(`Component ${i + 1} needs a unit.`);
    if (c.basis === "formula" && !String(c.qty_formula || "").trim()) out.push(`Component ${i + 1} needs its formula.`);
  });
  return out;
}
