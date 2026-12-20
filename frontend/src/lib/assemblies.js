// A company assembly fills the existing condition build-up. Quantities are
// calculated by the server's takeoff engine when the condition is committed.
import { unitDimensionClash } from "./totals.js";
import { tx } from "../i18n/index.js";
import { sameFinish } from "./proposalScope.js";
import { conditionHeightFt } from "./conditionHeight.js";

export { assemblyPatch, assemblyPriceWrites } from "./assemblyPatch.js";

/** Has the Library assembly this condition was priced with been changed since it was applied? A condition applied
 *  before versions were kept reads as version 1. `assemblies` is the Library's list (each with its `revision`). */
export function assemblyChanged(condition, assemblies = []) {
  const id = condition?.assembly_id;
  if (!id || String(id).startsWith(LIST_PREFIX)) return null;
  const template = (assemblies || []).find((a) => a.id === id);
  if (!template?.components?.length) return null;
  return (Number(template.revision) || 1) > (Number(condition.assembly_rev) || 1) ? template : null;
}

/** What the Library says after an assembly is saved: "Used in N projects — Update them?" when conditions use an older
 *  version of it (backend/assembly_uses.py uses), else null. */
export function usesPrompt(uses) {
  if (!uses || !(uses.stale > 0)) return null;
  const projects = uses.by_project?.filter((p) => p.stale > 0).length ?? uses.projects;
  const locked = uses.by_project?.filter((p) => p.stale > 0 && p.locked).length ?? 0;
  return {
    title: projects === 1 ? tx("Used in 1 project — update it?") : tx("Used in {{n}} projects — update them?", { n: projects }),
    body: (uses.stale === 1 ? tx("1 condition is priced with the previous version.") : tx("{{n}} conditions are priced with a previous version.", { n: uses.stale }))
      + (locked ? " " + (locked === 1 ? tx("1 is a submitted bid and keeps its numbers.") : tx("{{n}} are submitted bids and keep their numbers.", { n: locked })) : ""),
    open: projects - locked,
  };
}

/** The toast after Update: what moved, what was skipped (a submitted bid) and what could not be applied. */
export function updateSummary(out) {
  const parts = [out.updated_conditions === 1 ? tx("Updated 1 condition") : tx("Updated {{n}} conditions", { n: out.updated_conditions || 0 })];
  if (out.updated_projects) parts[0] += " " + (out.updated_projects === 1 ? tx("in 1 project") : tx("in {{n}} projects", { n: out.updated_projects }));
  if (out.skipped?.length) parts.push(tx("skipped {{n}} submitted: {{names}}", { n: out.skipped.length, names: out.skipped.map((s) => s.name).join(", ") }));
  if (out.failed?.length) parts.push(tx("{{n}} not updated: {{why}}", { n: out.failed.length, why: out.failed.map((f) => `${f.condition} (${f.message})`).join("; ") }));
  return parts.join(" · ");
}

/** The build-up rows applying `assembly` replaces on `condition` — everything but the rows a trade card measured
 *  (kept by assemblyPatch). The picker confirms with this list before it applies (owner decision 2026-11-21). */
export function replacedRows(condition, assembly) {
  const own = new Set((assembly?.components || []).map((c) => String(c.item || "").trim().toLowerCase()));
  return (condition?.buildup || []).filter((r) => r && !(r.source?.suite && !own.has(String(r.item || "").trim().toLowerCase())))
    .map((r) => r.item || r.role || "row");
}

// ── pricing a condition straight from the price list (trade check 2026-10-30) ─────────────────────────────────────
// A trade estimator with a 300-line price list should not have to build 300 assemblies. A price-list item stands in for
// an assembly: its material item at 1 unit per measured unit (with the item's own waste), plus the labor item of the same
// code or name. The result has the assembly shape, so the preview, Apply and the estimate treat it exactly like one.
export const LIST_PREFIX = "list:";
const UNIT_FAMILY = { sf: "area", sy: "area", sq: "area", m2: "area", lf: "linear", m: "linear", ea: "count", each: "count", cy: "volume", cf: "volume", m3: "volume" };
const same = (a, b) => String(a || "").trim().toLowerCase() === String(b || "").trim().toLowerCase();

// The labor item that goes with a material item: same code, else same name (or "<name> labor").
function exactLaborTwin(item, items = []) {
  if (!item || item.category === "labor") return null;
  return items.find((x) => x.category === "labor" && x.id !== item.id && item.code && same(x.code, item.code))
    || items.find((x) => x.category === "labor" && x.id !== item.id && (same(x.name, item.name) || same(x.name, `${item.name} labor`)))
    || items.find((x) => x.category === "labor" && x.id !== item.id && item.code && same(x.code, `${item.code}-L`))
    || null;
}
// The labor items that could go with a material: a labor $/unit sheet imported beside a material list names its tasks
// ("Paint walls 2 coats", SF), not the products, so nothing matched and every condition priced material only (trade
// check 2026-11-21). Candidates are the labor items sold in the same unit, those sharing words with the material first.
const words = (s) => new Set(String(s || "").toLowerCase().match(/[a-z]{3,}/g) || []);
export function laborChoices(item, items = []) {
  if (!item || item.category === "labor") return [];
  const exact = exactLaborTwin(item, items);
  if (exact) return [exact];
  const unit = String(item.unit || "").trim().toLowerCase();
  const mine = words(`${item.name} ${item.code || ""} ${item.description || ""}`);
  return items.filter((x) => x.category === "labor" && x.id !== item.id && unit && String(x.unit || "").trim().toLowerCase() === unit)
    .map((x, i) => ({ x, i, score: [...words(x.name)].filter((w) => mine.has(w)).length }))
    .sort((a, b) => b.score - a.score || a.i - b.i).map((r) => r.x);
}
// The labor that goes with a material without asking: its own twin only, linked explicitly (same code, same name,
// "<name> labor" or "<code>-L", as the Library drop pairs them: backend library_drop.with_labor_twins). A labor item that
// is merely the only one in the material's unit is an offer (laborChoices), never attached by itself: picking CPT-1 for
// CT brought LVT-1's install labor (time-to-value 2026-12-15; founder rule: labor is offered, never applied by itself).
export function laborTwin(item, items = []) {
  return exactLaborTwin(item, items);
}

/** What a Library item costs per unit as pricing reads it: its stated price, else — a labor item priced from hours —
 *  its hours × its labor class's (or crew's) loaded rate (the summary's hour_rate, backend costbook.with_hour_rates).
 *  null when it has neither. "Price with" read the stated price only, so a labor twin given a worker's rate read
 *  "+ labor no price" and priced labor at $0 there while the estimate priced it (tester W18). */
export function itemUnitCost(item) {
  const stated = item?.unit_cost ?? item?.rate;
  if (stated != null && stated !== "" && Number.isFinite(Number(stated))) return Number(stated);
  const derived = item?.hour_rate;
  return derived != null && derived !== "" && Number.isFinite(Number(derived)) ? Number(derived) : null;
}

// The items a condition can price from: every material item, and every labor item no material item already carries
// (by its exact twin: a labor item linked only by its unit stays on the list to price on its own).
export function listChoices(items = []) {
  const carried = new Set(items.map((x) => exactLaborTwin(x, items)?.id).filter(Boolean));
  return items.filter((x) => x.category !== "labor" || !carried.has(x.id));
}

// The basis a price-list item takes off on this condition: the condition's own measure, except an area-priced item on
// a linear run with a height, which is that run's wall surface.
function listMeasureKind(condition, item) {
  if (condition?.measure_kind) return condition.measure_kind;
  // Older schedule finishes can omit measure_kind. A list item cannot change their drawing tool.
  if (["base", "transition"].includes(condition?.flooring_type)) return "linear";
  if (condition?.flooring_type === "lvt" || (condition?.flooring_type && condition?.schedule_row)) return "area";
  return UNIT_FAMILY[String(item?.unit || "").toLowerCase()] || "area";
}

export function listBasis(condition, item) {
  const kind = listMeasureKind(condition, item);
  const [measure] = MEASURE[kind] || MEASURE.area;
  if (measure === "perimeter_lf" && UNIT_FAMILY[String(item?.unit || "").toLowerCase()] === "area" && conditionHeightFt(condition) > 0) return "wall_sf";
  return measure;
}

// One assembly matched several sizes of a schedule's unit (FCU-1 … FCU-4): its labor prices each, but one material price
// would be wrong for all but one size. Each material row is kept, named for the size and with no cost, so the estimate
// asks for that size's price (and a price typed there is saved under the model, for the next job).
export function perSizeAssembly(assembly, size, items = []) {
  if (!assembly?.components?.length || !size) return assembly;
  const labor = (c) => c.role === "labor" || c.cost_category === "labor" || c.productivity_ref;
  const key = (x) => String(x || "").toLowerCase().replace(/\s+/g, " ").trim();
  // a size priced on an earlier job (its typed price was saved to the Library under this very name) prices itself here
  const priced = new Map((items || []).filter((i) => i.category !== "labor").map((i) => [key(i.name), i]));
  return { ...assembly, components: assembly.components.map((c) => {
    if (labor(c)) return c;
    const item = `${c.item} – ${size}`.slice(0, 200);    // backend/schedule_assemblies.sized_name names it the same
    const hit = priced.get(key(item));
    return { ...c, item, cost_item_ref: hit?.id || "", unit_cost: null, cost_category: c.cost_category || "material" };
  }) };
}

export function listAssembly(item, items = [], condition = {}, { laborId } = {}) {
  if (!item) return null;
  const basis = listBasis(condition, item);
  const row = (x, role) => ({ item: x.name, role, unit: x.unit || "ea", basis, cost_item_ref: x.id, cost_category: x.category || (role === "labor" ? "labor" : "material"),
    // a price list states waste in percent (10 = 10 %); a build-up row's waste_pct is a fraction (0.1), as the assembly
    // editor stores it — taking the percent as-is ordered 11 SF of membrane per SF (walkthrough 2026-10-31)
    waste_pct: role === "labor" ? 0 : (Number(x.suggested_waste) || 0) / 100 });
  // laborId: the estimator's pick ("" = no labor); otherwise the labor that goes with it without asking
  const labor = laborId === undefined ? laborTwin(item, items) : laborId ? items.find((x) => x.id === laborId && x.category === "labor") || null : null;
  const components = item.category === "labor" ? [row(item, "labor")] : [row(item, "finish"), ...(labor ? [row(labor, "labor")] : [])];
  // A price-list item has no trade of its own: it keeps the condition's. On a job a flooring condition has no trade, and
  // "general" here turned it into a General condition and reset its finish type (flooring trade check 2026-11-21).
  return { id: `${LIST_PREFIX}${item.id}`, name: item.code ? `${item.code} ${item.name}` : item.name, trade: condition.trade || "",
    measure_kind: listMeasureKind(condition, item), params: {}, components, fromList: true };
}

// The assembly as this condition prices it NOW: once the condition was priced with it (assembly_id), its own build-up
// rows, with the purchase setup and labor the estimator added since (decision g, flooring trade check 2026-11-21: CT-1's
// "Price with" still read the list item's "$5.85 / SF … labor $0.00" after a carton setup and a labor row). Before it is
// applied, or with no build-up, the assembly as chosen.
export function appliedAssembly(assembly, condition = {}) {
  if (!assembly || !condition?.assembly_id || condition.assembly_id !== assembly.id) return assembly;
  const rows = (condition.buildup || []).filter((r) => r && !r.alternate && (r.item || r.role));
  return rows.length ? { ...assembly, components: rows, applied: true } : assembly;
}

// The picker's note under a price-list choice. An item sold in another unit than the measure (shingles by the SQ on an
// SF area) is converted, so it is never "one sq per measured SF" (roofing trade check 2026-11-21).
// A one-click price must not replace the old build-up with a price for another dimension.
// An explicit coverage or a wall area computed from a height already resolves the mismatch.
export function listUnitWarning(assembly) {
  if (!assembly?.fromList) return "";
  const row = assembly.components.find(c => !(Number(c.coverage) > 0) &&
    ["area_sf", "wall_sf", "perimeter_lf"].includes(c.basis) &&
    ["area", "linear"].includes(UNIT_FAMILY[String(c.unit).trim().toLowerCase()]) && unitDimensionClash(c.basis, c.unit));
  if (!row) return "";
  return tx("{{item}} is priced per {{sold}}. This condition measures {{measured}}. Choose a matching item or use an assembly with a conversion.", {
    item: row.item, sold: row.unit.toUpperCase(), measured: row.basis === "perimeter_lf" ? "LF" : "SF",
  });
}

export function listPriceNote(assembly, measuredUnit) {
  const unit = assembly?.components?.[0]?.unit || "unit", per = measuredUnit || "unit";
  const how = unit.toLowerCase() === per.toLowerCase() ? `one ${unit} per measured ${per}` : `each measured ${per} priced in ${unit}, your list's unit`;
  return tx("Prices straight from your list — {{how}}{{v1}}. No assembly needed.", { how, v1: assembly?.components?.length > 1 ? tx(", with its labor item") : "" });
}

// ── what an assembly costs per measured unit (audit #37) ─────────────────────────────────────────────────────────────
// The measure an assembly's measure kind takes off, and its unit word.
const MEASURE = { area: ["area_sf", "SF"], linear: ["perimeter_lf", "LF"], count: ["count", "EA"], each: ["count", "EA"], volume: ["volume_cy", "CY"] };
const MEASURES = ["area_sf", "wall_sf", "perimeter_lf", "count", "volume_cy", "joint_lf"];

// A small arithmetic evaluator for quantity formulas (+ − × ÷, parentheses, names) — never eval. Unknown names and
// malformed input return null, so a formula the preview cannot read shows "per formula" instead of a number.
export function evalFormula(expr, env) {
  const tokens = String(expr || "").match(/\d+(?:\.\d+)?(?:e[+-]?\d+)?|[A-Za-z_][A-Za-z0-9_]*|[-+*/()]/gi);
  if (!tokens || tokens.join("") !== String(expr).replace(/\s+/g, "")) return null;
  let i = 0;
  const peek = () => tokens[i], take = () => tokens[i++];
  function factor() {
    const t = take();
    if (t === "-") { const v = factor(); return v == null ? null : -v; }
    if (t === "(") { const v = sum(); return take() === ")" ? v : null; }
    if (/^\d/.test(t || "")) return Number(t);
    if (/^[A-Za-z_]/.test(t || "")) return Number.isFinite(Number(env[t])) ? Number(env[t]) : null;
    return null;
  }
  function product() {
    let v = factor();
    while (v != null && (peek() === "*" || peek() === "/")) { const op = take(), r = factor(); v = r == null ? null : op === "*" ? v * r : r === 0 ? null : v / r; }
    return v;
  }
  function sum() {
    let v = product();
    while (v != null && (peek() === "+" || peek() === "-")) { const op = take(), r = product(); v = r == null ? null : op === "+" ? v + r : v - r; }
    return v;
  }
  const out = sum();
  return i === tokens.length && Number.isFinite(out) ? out : null;
}

const category = (c) => {
  const k = c.cost_category || (c.role === "labor" ? "labor" : c.role === "equipment" ? "equipment" : "material");
  return k === "material" || k === "labor" ? k : "other";
};

// bought as whole things: a partial one can't be ordered, so the order rounds up (engines/takeoff.py _DISCRETE_UNITS)
export const DISCRETE = new Set(["ea", "bag", "box", "pail", "roll", "tube", "carton", "sheet", "pc"]);

/**
 * One component's quantity and cost for a measure `env` ({ area_sf, perimeter_lf, …, and the inputs }), the arithmetic
 * the estimate does (engines/takeoff.py _component_qty_need): its basis or formula, waste, coverage (or SY / square off a
 * measured area), whole pieces rounded up; priced from its linked cost item, its production rate's crew cost per unit,
 * or the cost typed on it. A fixed part (basis manual) is its stated quantity once per condition, whatever is measured:
 * `fixed` says so, and a stated quantity that is not above 0 is no quantity (the estimate flags it). The one
 * computation Test it (lib/assemblyCalc testAssembly) and the condition panel (assemblyRollup) read.
 * → { fixed, net, qty, exactOrder, order, rounded, orderUnit, unitCost, item, prod, extended } — net null when the
 *   quantity cannot be read (`missing`: the names it needs)
 */
export function componentCost(c, env = {}, book = {}) {
  const fixed = c?.basis === "manual";
  let net;
  if (fixed) net = Number(c.manual_qty) > 0 ? Number(c.manual_qty) : null;
  else if (c?.basis === "formula") net = evalFormula(c.qty_formula, env);
  else net = env[c?.basis] !== "" && env[c?.basis] != null && Number.isFinite(Number(env[c?.basis])) ? Number(env[c.basis]) : null;
  const items = new Map([...(book?.items || []), ...(book?.equipment || [])].map((r) => [r.id, r]));
  const crews = new Map((book?.crews || []).map((r) => [r.id, r]));
  const prod = (book?.productivity || []).find((p) => p.id === c?.productivity_ref) || null;
  const item = items.get(c?.cost_item_ref) || null;
  let unitCost = null, from = null;
  if (item && itemUnitCost(item) != null) { unitCost = itemUnitCost(item); from = "item"; }
  else if (prod && crews.get(prod.crew_id)?.hourly_rate && Number(prod.units_per_hour) > 0) { unitCost = crews.get(prod.crew_id).hourly_rate / Number(prod.units_per_hour); from = "productivity"; }
  else if (c?.unit_cost != null && c.unit_cost !== "") { unitCost = Number(c.unit_cost); from = "typed"; }
  const out = { fixed, net, unitCost, from, item: from === "item" ? item : null, prod: from === "productivity" ? prod : null };
  if (net == null) return { ...out, qty: null, exactOrder: null, order: null, rounded: false, orderUnit: String(c?.unit || "").toLowerCase(), extended: null };
  const qty = net * (1 + (Number(c.waste_pct) || 0));
  const unit = String(c.unit || "").trim().toLowerCase();
  let order = qty;
  if (Number(c.coverage) > 0) order = qty / Number(c.coverage);
  else if (["area_sf", "wall_sf"].includes(c.basis) && ({ sy: 9, sq: 100 })[unit]) order = qty / ({ sy: 9, sq: 100 })[unit];
  const rounded = Number(c.coverage) > 0 || DISCRETE.has(unit) ? Math.ceil(order - 1e-9) : order;
  return { ...out, qty, exactOrder: order, order: rounded, rounded: rounded !== order, orderUnit: unit,
    extended: unitCost != null ? rounded * unitCost : null };
}

/**
 * One measured unit of the assembly, priced from the company costbook: each component's quantity per measured unit
 * (its basis or formula, waste and coverage), its unit cost (the linked cost item, the linked production rate's crew
 * cost per unit, or the component's own typed cost) and their product. A fixed part (basis manual) is priced once per
 * condition (`fixed`), never per measured unit (W3: the panel called a priced transition strip "no cost yet").
 * { unit, rows: [{ item, category, qty, unit, unitCost, perUnit, fixed, cost, source }], material, labor, other, total,
 *   fixed, missing, needsHeight } — total: per measured unit; fixed: per condition; needsHeight: a linear assembly
 *   prices wall surface but no height_ft is known yet
 */
export function assemblyRollup(assembly, book, params = {}) {
  const [measure, unitWord] = MEASURE[assembly?.measure_kind || "area"] || MEASURE.area;
  const env = { ...Object.fromEntries(MEASURES.map((m) => [m, m === measure ? 1 : 0])), ...(assembly?.params || {}), ...params };
  // A linear run's wall surface is its length × the wall height (shapeMetrics): per LF that is the height, unknown until
  // the condition or the assembly states one — never a measured 0 (paint, wallcovering, drywall, insulation).
  if (measure === "perimeter_lf") env.wall_sf = Number(env.height_ft) > 0 ? Number(env.height_ft) : null;
  const out = { unit: unitWord, rows: [], material: 0, labor: 0, other: 0, total: 0, fixed: 0, missing: 0,
    needsHeight: env.wall_sf === null && (assembly?.components || []).some((c) => c.basis === "wall_sf") };
  for (const c of assembly?.components || []) {
    const r = componentCost(c, env, book);
    const source = r.from === "item" ? `cost item “${r.item.name}”` : r.from === "productivity" ? `production rate “${r.prod.name}”`
      : r.from === "typed" ? "typed on the assembly" : "no cost linked";
    const cat = category(c);
    // per measured unit the order is not rounded (a fraction of a piece per SF); a fixed part is ordered whole, as priced
    const qty = r.fixed ? r.order : r.exactOrder;
    const cost = qty != null && r.unitCost != null ? qty * r.unitCost : null;
    const perUnit = r.fixed ? null : cost;
    if (cost == null) out.missing++;
    else if (r.fixed) out.fixed += cost;
    else { out[cat] += cost; out.total += cost; }
    out.rows.push({ item: c.item || "(unnamed)", category: cat, qty, unit: c.unit || "", unitCost: r.unitCost, perUnit, fixed: r.fixed, cost, source, basis: c.basis });
  }
  return out;
}

// The "Price with" price-list items in two groups: those named for the condition ("FL-1", "FL-1 carpet tile") first, then
// the rest. Each item is listed once: the matches were listed again under "Your price list", so FL-1 read twice (live
// test 2026-12-14). `list`: already ranked (rankForCondition); `tag`: the condition's tag or name.
export function priceWithGroups(list = [], tag = "") {
  const t = String(tag || "").trim().toLowerCase();
  // its own code or name, else its tag family's code (CPT-1 for CPT, LVP-1 for LVT: lib/proposalScope.js sameFinish), so
  // what a schedule code could be priced with is offered first, never applied by a guess (lib/libraryCodePrice.js)
  const named = (x) => [x.code, x.name].some((v) => v && (String(v).toLowerCase() === t || String(v).toLowerCase().startsWith(`${t} `)))
    || (!!x.code && sameFinish(tag, x.code));
  const matches = t ? list.filter(named) : [];
  const shown = new Set(matches.map((x) => x.id));
  return { matches, rest: list.filter((x) => !shown.has(x.id)) };
}

// What the estimator typed into "Price with" before pressing Enter (QA 2026-12-15: TS-01, CPT-1 and DR-WD-3068 typed and
// Enter read in the field and saved nothing). The select's own type-ahead picks the first option whose words START with
// what was typed, so CPT-1 could land on CPT-10; this names the choice exactly: its code, then its name, then code and
// name, then the option text it starts, each case-insensitive and with dashes and spaces as typed. `choices`: the offered
// options in list order, [{ value, code, name, label }]. → the choice, or null when none is named.
export function typedPriceWith(typed, choices = []) {
  const t = String(typed || "").trim().toLowerCase().replace(/\s+/g, " ");
  if (!t) return null;
  const norm = (v) => String(v || "").trim().toLowerCase().replace(/\s+/g, " ");
  const tiers = [(c) => norm(c.code) === t, (c) => norm(c.name) === t, (c) => c.code && norm(`${c.code} ${c.name}`) === t,
    (c) => norm(c.label).startsWith(t)];
  for (const hit of tiers) {
    const found = choices.find((c) => c && hit(c));
    if (found) return found;
  }
  return null;
}

// "Price with" as the estimator types (time-to-value 2026-12-15: the select's type-ahead showed one option at a time and
// the suggestions were gone once typing began): the offered choices that the letters name, best match first. Its code
// whole, then its name whole, then the start of its code, then the start of its name or option text, then a word of it
// that starts so, then anywhere in its text; every typed word must be in it. Dashes and spaces do not count in a code
// ("cpt1" is CPT-1). Ties keep the list's order (named for the condition first). Nothing typed: every choice, in order.
// `choices`: [{ value, code, name, label }] → the same objects.
export function filterPriceWith(typed, choices = []) {
  const norm = (v) => String(v || "").trim().toLowerCase().replace(/\s+/g, " ");
  const bare = (v) => norm(v).replace(/[\s\-._/]+/g, "");
  const t = norm(typed);
  if (!t) return choices.filter(Boolean);
  const tb = bare(t), words = t.split(" ");
  const tier = (c) => {
    const code = norm(c.code), name = norm(c.name), text = norm(`${c.code || ""} ${c.name || ""} ${c.label || ""}`);
    if (code && (code === t || bare(code) === tb)) return 0;
    if (name === t) return 1;
    if (code && (code.startsWith(t) || (tb && bare(code).startsWith(tb)))) return 2;
    if (name.startsWith(t) || norm(c.label).startsWith(t)) return 3;
    if (!words.every((w) => text.includes(w))) return -1;
    return text.split(/[^a-z0-9]+/).some((w) => w && w.startsWith(words[0])) ? 4 : 5;
  };
  return choices.filter(Boolean).map((c, i) => [c, tier(c), i]).filter(([, k]) => k >= 0).sort((a, b) => a[1] - b[1] || a[2] - b[2]).map(([c]) => c);
}

// The "Price with" list in the order an estimator looks for it: items sharing words with the condition (its tag, name
// and schedule row) first, then the condition's own trade, then items with no trade, then the rest.
// Nothing is dropped — an electrical troffer opened on fan coils, carpet tile and metal studs (walk 2026-12-12).
/** The trade a condition prices in: its own, or flooring for a flooring condition (which carries none); "" when unknown. */
export function conditionTrade(condition = {}) {
  return String(condition?.trade || (condition?.flooring_type ? "flooring" : "")).trim().toLowerCase();
}

/** The picker's choices for a condition of a known trade: its trade's and those whose trade is not known; another trade's
 *  are left out (HVAC live test 2026-12-14: a duct condition offered LVT and FL-1). `keep` (the applied one) always stays. */
export function scopeToTrade(list = [], condition = {}, tradeOf = (x) => x.trade, keep = null) {
  const want = conditionTrade(condition);
  if (!want || want === "general") return list;
  return list.filter((x) => {
    const t = String(tradeOf(x) || "").trim().toLowerCase();
    return !t || t === want || t === "general" || (keep != null && keep(x));
  });
}

export function rankForCondition(list = [], condition = {}, tradeOf = (x) => x.trade) {
  // a flooring condition carries no trade: its flooring_type says it is one
  const want = String(condition?.trade || (condition?.flooring_type ? "flooring" : "")).trim().toLowerCase();
  const words = new Set(`${condition?.finish_tag || ""} ${condition?.name || ""} ${condition?.schedule_row?.text || ""} ${condition?.description || ""}`
    .toLowerCase().split(/[^a-z0-9]+/).filter((w) => w.length > 1 && !/^\d+$/.test(w)));
  const score = (x) => {
    const t = String(tradeOf(x) || "").trim().toLowerCase();
    const near = String(`${x.code || ""} ${x.name || ""} ${(x.aliases || []).join(" ")}`).toLowerCase().split(/[^a-z0-9]+/).filter((w) => words.has(w)).length;
    return Math.min(near, 20) * 50 + (want && t === want ? 100 : !t ? 50 : 0);
  };
  return list.map((x, i) => [x, score(x), i]).sort((a, b) => b[1] - a[1] || a[2] - b[2]).map(([x]) => x);
}

/** What a condition's Price with has to offer (retest 15: a Drywall condition read "No assemblies or price list yet" with
 *  32 items in the Library, none of them drywall): "empty" when the Library has no assembly and no item at all,
 *  "none_for_trade" when it has some but none for this condition's trade, else "choices". */
export function pickerState({ assemblies = [], tradeAssemblies = [], items = [], tradeItems = [] } = {}) {
  if (!assemblies.length && !items.length) return "empty";
  if (!tradeAssemblies.length && !tradeItems.length) return "none_for_trade";
  return "choices";
}
