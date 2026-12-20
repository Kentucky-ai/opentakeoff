// The assembly editor's simple forms and live test calculator (docs/ui-rewrite/redesign-v2.md §3.4). Pure, so
// scripts/test_assembly_calc.mjs pins it. The engine (backend formulas / engines/takeoff.py) stays the authority on a
// project's quantities; this mirrors its arithmetic so the editor can show "what 100 SF of this costs" as you type.
import { componentCost } from "./assemblies.js";
import { tx } from "../i18n/index.js";

export const MEASURE_OF = { area: "area_sf", linear: "perimeter_lf", count: "count", each: "count", volume: "volume_cy" };
export const MEASURE_WORD = { area_sf: "SF", wall_sf: "wall SF", perimeter_lf: "LF", count: "EA", volume_cy: "CY", joint_lf: "joint LF" };
export const MEASURE_LABEL = { area_sf: tx("Measured area"), wall_sf: tx("Wall area"), perimeter_lf: tx("Measured length"), count: tx("Count"), volume_cy: tx("Volume"), joint_lf: tx("Joint length") };
// What a condition of each measure measures, so the bases its components can read (an area carries its outline's
// perimeter, and its walls with a height; a run with a height is a wall surface; a volume is a slab of an area).
export const MEASURE_BASES = { area: ["area_sf", "perimeter_lf", "wall_sf", "joint_lf"], linear: ["perimeter_lf", "wall_sf", "joint_lf"],
  count: ["count"], each: ["count"], volume: ["volume_cy", "area_sf", "perimeter_lf"] };
const MEASURE_NAMES = new Set(Object.keys(MEASURE_WORD));
/** The measured quantities a component reads (its basis, or the measure names in its formula). */
export function basesOf(c) {
  if (!c || c.basis === "manual") return [];
  if (c.basis === "formula") return namesIn(c.qty_formula).filter((n) => MEASURE_NAMES.has(n));
  return MEASURE_NAMES.has(c.basis) ? [c.basis] : [];
}
/** The measured quantities a component reads that an assembly measured as `kind` does not measure: on a condition they
 *  are 0, so the component needs a new basis (bug R5: Area → Length left "of the measured area (SF)" components on a
 *  length, said "Complete." and priced them at 0). [] when it fits. */
export function basisMismatch(c, kind) {
  const have = MEASURE_BASES[kind || "area"] || MEASURE_BASES.area;
  return basesOf(c).filter((b) => !have.includes(b));
}
/** A changed "Measured as" → the draft's fields. A component per unit of the old measure (per SF of the area, per LF
 *  of the run, per EA, per CY) has no per-unit equivalent in another measure without a dimension nobody stated (a per-SF
 *  factor needs a height to become per-LF), so it keeps its basis and is flagged by basisMismatch / draftProblems as
 *  needing a new basis: never re-based by a guess, and never left to price at 0. A basis both measures carry (an area's
 *  perimeter on a length) is kept, count and each are one measure, and a blank component nobody has filled in yet (no
 *  name, no cost linked: the new draft's first line) simply follows the new measure. */
export function remeasure(draft, kind) {
  const was = MEASURE_OF[draft?.measure_kind || "area"] || "area_sf";
  const now = MEASURE_OF[kind] || "area_sf";
  const unitOf = (m) => (m === "wall_sf" ? "sf" : String(MEASURE_WORD[m] || "ea").toLowerCase());
  const components = (draft?.components || []).map((c) => {
    const blank = !String(c.item || "").trim() && !c.cost_item_ref && !c.productivity_ref && c.unit_cost == null;
    if (!blank || c.basis !== was || !basisMismatch(c, kind).length) return c;
    return { ...c, basis: now, unit: !c.unit || c.unit === unitOf(was) ? unitOf(now) : c.unit };
  });
  return { measure_kind: kind, components };
}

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

/** One component on a test: { qty, net, waste, order, orderUnit, unitCost, extended, fixed, problem } — the estimate's
 *  arithmetic, shared with the condition panel (lib/assemblies.js componentCost). */
export function testComponent(c, env, book) {
  const r = componentCost(c, env, book);
  if (r.net == null) {
    if (c.basis === "manual") return { net: null, fixed: true, problem: tx("needs its fixed quantity") };
    const missing = c.basis === "formula" ? namesIn(c.qty_formula).filter((n) => env[n] === "" || env[n] == null) : [c.basis];
    return { net: null, problem: missing.length ? `needs ${missing.map((n) => MEASURE_LABEL[n]?.toLowerCase() || n.replaceAll("_", " ")).join(", ")}` : "formula cannot be read" };
  }
  const source = r.from === "item" ? r.item.name : r.from === "productivity" ? `crew rate ÷ ${r.prod.units_per_hour}/hr` : r.from === "typed" ? "typed on the assembly" : "no cost linked";
  return { net: r.net, qty: r.qty, order: r.order, exactOrder: r.exactOrder, rounded: r.rounded, orderUnit: r.orderUnit, unitCost: r.unitCost, source,
    extended: r.extended, fixed: r.fixed };
}

/** The whole test: per component, the total, and the cost per measured unit. */
/** The inputs the Test it panel asks for: the assembly's measure, the perimeter for an area assembly (a ceiling's wall
 * angle, a floor's base runs per LF of the outline: a project carries it on every area), then each name a component reads. */
export function testInputNames(assembly) {
  const measure = MEASURE_OF[assembly?.measure_kind || "area"] || "area_sf";
  const used = new Set([measure]);
  if (measure === "area_sf") used.add("perimeter_lf");
  for (const c of assembly?.components || []) {
    if (basisMismatch(c, assembly?.measure_kind).length) continue;   // named "needs a new basis", not asked for
    if (c.basis && c.basis !== "formula" && c.basis !== "manual") used.add(c.basis);
    for (const n of namesIn(c.qty_formula)) used.add(n);
  }
  return [...used];
}

export function testAssembly(assembly, env, book) {
  const measure = MEASURE_OF[assembly?.measure_kind || "area"] || "area_sf";
  const rows = (assembly?.components || []).map((c) => (basisMismatch(c, assembly?.measure_kind).length
    ? { component: c, net: null, problem: tx("needs a new basis") }
    : { component: c, ...testComponent(c, env, book) }));
  const total = rows.reduce((s, r) => s + (r.extended || 0), 0);
  // a fixed part is once per condition (the estimate's line), so the rate per measured unit leaves it out (W3)
  const fixed = rows.reduce((s, r) => s + (r.fixed ? r.extended || 0 : 0), 0);
  const q = Number(env[measure]);
  return { rows, total, fixed, measure, perUnit: q > 0 ? (total - fixed) / q : null, missing: rows.filter((r) => r.extended == null).length };
}

/** How many parts have no cost: nothing linked, or a link to a Library item or production rate that no longer prices
 *  anything (deleted, or waiting for its price). The footer's "Complete." and the list's "without a cost" both read it
 *  (W3: a priced item deleted from the Library left its part linked to nothing and the footer said "Complete."). With
 *  the Library not loaded yet, only what is linked is read. */
export function unpricedParts(components = [], book = null) {
  return (components || []).filter((c) => (book ? componentCost(c, {}, book).unitCost == null
    : !c.cost_item_ref && !c.productivity_ref && (c.unit_cost == null || c.unit_cost === ""))).length;
}

/** Test it's values belong to the assembly they were typed on (W3: opening another assembly kept the last one's): the
 *  assembly's id, or an unsaved draft's own first component key. */
export function testDraftKey(draft) {
  return draft?.id ? `id:${draft.id}` : `draft:${draft?.components?.[0]?._k || ""}`;
}
/** The test values to show: those typed on this assembly, else a fresh 100 of its measure. `held`: { key, values }. */
export function heldTestValues(held, draft) {
  if (held && held.key === testDraftKey(draft)) return held.values;
  return { [MEASURE_OF[draft?.measure_kind || "area"] || "area_sf"]: "100" };
}

const kindWord = (kind) => (kind === "linear" ? tx("a length (LF)") : kind === "count" || kind === "each" ? tx("a count (EA)")
  : kind === "volume" ? tx("a volume (CY)") : tx("an area (SF)"));
/** "Component 2 needs a new basis: it reads the measured area (SF), and the assembly is measured as a length (LF)." */
export function basisWords(i, off, kind) {
  return tx("Component {{n}} needs a new basis: it reads the {{what}}, and the assembly is measured as {{kind}}.", {
    n: i + 1, what: off.map((b) => `${String(MEASURE_LABEL[b] || b).toLowerCase()} (${MEASURE_WORD[b] || b})`).join(", "),
    kind: kindWord(kind) });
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

// ── a component's cost type and the Library entry it is priced from (retest 16) ───────────────────────────────────
/** A component's cost type: material, labor, equipment, subcontract or other. */
export const costTypeOf = (c) => c?.cost_category || (c?.role === "labor" ? "labor" : "material");
/** A Library entry's cost type: an item's category; an equipment rate (no category, a rate per period) is equipment. */
export const entryTypeOf = (x) => x?.category || (x && (x.rate != null || x.period) ? "equipment" : "material");
/** The Library entries "Priced from" offers a component: those of its own cost type (a Labor line lists labor items),
 *  and the one it links now whatever its type, so nothing linked disappears from the list. */
export function pricedFromChoices(c, priceable = []) {
  const want = costTypeOf(c);
  return priceable.filter((x) => entryTypeOf(x) === want || x.id === c?.cost_item_ref);
}
/** The components priced from an entry of another cost type (a Labor line linked to a material-only item): it prices
 *  that item's material price as labor, so the assembly is not complete. → [{ i, type, other }] */
export function typeMismatches(components = [], priceable = []) {
  const byId = new Map(priceable.map((x) => [x.id, x]));
  const out = [];
  components.forEach((c, i) => {
    const x = c?.cost_item_ref ? byId.get(c.cost_item_ref) : null;
    if (x && entryTypeOf(x) !== costTypeOf(c)) out.push({ i, type: costTypeOf(c), other: entryTypeOf(x) });
  });
  return out;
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
    const off = basisMismatch(c, draft?.measure_kind);
    if (off.length) out.push(basisWords(i, off, draft?.measure_kind));
  });
  return out;
}
