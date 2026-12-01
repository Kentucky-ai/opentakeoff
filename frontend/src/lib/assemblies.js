// A company assembly fills the existing condition build-up. Quantities are
// calculated by the server's takeoff engine when the condition is committed.
import { tx } from "../i18n/index.js";
const key = () => `bu_${crypto.randomUUID().replaceAll("-", "").slice(0, 12)}`;

export function assemblyPatch(condition, assembly, makeKey = key, inputParams = {}) {
  if (!assembly?.components?.length) throw new Error("Choose an assembly with build-up rows.");
  const params = {};
  for (const [name, fallback] of Object.entries(assembly.params || {})) {
    const value = inputParams[name] ?? condition?.params?.[name] ?? fallback;
    if (!Number.isFinite(Number(value)) || Number(value) < 0) throw new Error(`Enter a valid ${name} before applying the assembly.`);
    params[name] = Number(value);
  }
  const metadata = {};
  for (const [name, definition] of Object.entries(assembly.parameter_definitions || {})) {
    const value = inputParams[name] ?? condition?.params?.[name] ?? assembly.params?.[name];
    if (value == null || value === "") {
      if (definition.required) throw new Error(`Enter ${definition.label || name} before applying the assembly.`);
      continue;
    }
    if (!Number.isFinite(Number(value)) || Number(value) < 0) throw new Error(`Enter a valid ${name} before applying the assembly.`);
    params[name] = Number(value);
    const previous = condition?.parameter_metadata?.[name];
    metadata[name] = Number(condition?.params?.[name]) === params[name] && previous?.dimension === definition.dimension && previous?.unit === definition.unit
      ? structuredClone(previous)
      : { dimension: definition.dimension, unit: definition.unit, origin: "user", state: "resolved" };
  }
  for (const name of Object.keys(params)) if (!metadata[name] && (condition?.parameter_metadata?.[name] || assembly.parameter_metadata?.[name])) {
    const previous = Number(condition?.params?.[name]) === params[name] ? condition?.parameter_metadata?.[name] : null;
    if (previous || assembly.parameter_metadata?.[name]) metadata[name] = structuredClone(previous || assembly.parameter_metadata[name]);
  }
  // The measurement inputs the canvas itself reads — a roof's pitch, a linear or area condition's height, a volume's
  // depth — are the condition's, not the template's: applying an assembly that does not set them keeps them (trade
  // checks 2026-10-30: a 4/12 roof dropped to its plan area, and a CMU wall's 12 ft height and a footing's depth were
  // wiped, the moment their assembly was applied).
  for (const name of ["pitch_rise", "height_ft", "depth_ft"]) {
    const own = condition?.params?.[name];
    if (params[name] != null || own == null || !Number.isFinite(Number(own)) || Number(own) < 0) continue;
    params[name] = Number(own);
    if (!metadata[name] && condition?.parameter_metadata?.[name]) metadata[name] = structuredClone(condition.parameter_metadata[name]);
  }
  // A wall's drawn height is outside template parameters and is not changed
  // by applying its assembly. Keep that input's evidence with the same trade.
  if (assembly.trade === condition.trade && condition.height_ft != null && condition.parameter_metadata?.height_ft && !metadata.height_ft)
    metadata.height_ft = structuredClone(condition.parameter_metadata.height_ft);
  const trade = assembly.trade || "";
  // rows a trade card wrote from this condition's measurements (wire, couplings, boxes, whips: source.suite) are kept:
  // applying a price replaced the build-up and dropped them silently (trade check, electrical). An assembly row of the
  // same name wins, so nothing is carried twice.
  const own = new Set(assembly.components.map((c) => String(c.item || "").trim().toLowerCase()));
  const suiteRows = (condition?.buildup || []).filter((r) => r?.source?.suite && !own.has(String(r.item || "").trim().toLowerCase()))
    .map((r) => structuredClone(r));
  const patch = {
    trade, measure_kind: assembly.measure_kind || "area", params,
    assembly_id: assembly.id, assembly_name: assembly.name,
    ...(Object.keys(metadata).length ? { parameter_metadata: metadata } : {}),
    buildup: assembly.components.map((component) => {
      const row = structuredClone(component);
      delete row.basis_qty;
      delete row.basis_from;
      delete row.formula_inputs;
      // the waste typed on this condition stays when the assembly prices the same item, on any row (electrical: 5 % on EMT
      // went back to 0 when its own price-list item was applied; doors: the same for a glass item re-picked)
      // A component's own typed unit cost stays on the row (audit #37: applying stripped it): the picker previews it
      // and records it as this condition's price. The estimate never reads a price from the canvas row itself.
      // a waste typed for THIS condition on the same item stays (doors trade check 2026-11-21: re-picking the glass item
      // to bring in its new labor reset the glass's 5 % condition waste to the item's 0 %, with nothing said)
      const kept = (condition?.buildup || []).find((old) => old?.waste_src === "condition" && row.cost_item_ref && old.cost_item_ref === row.cost_item_ref);
      const waste = kept ? { waste_pct: kept.waste_pct, waste_src: "condition", waste_by: kept.waste_by || "" } : {};
      // A waste the assembly states — 0 % included — is this condition's own: the company default fills only a row with
      // none (drywall trade check 2026-11-21: studs and control joints stated at 0 % were re-stamped to the company 10 %).
      if (!kept && Number.isFinite(Number(row.waste_pct)) && row.waste_pct !== null && row.waste_pct !== "" && !row.waste_src) row.waste_src = "condition";
      return { ...row, ...waste, key: makeKey(), origin: { method: "company_assembly_v1", assembly_id: assembly.id, reviewed: true } };
    }).concat(suiteRows),
  };
  // a flooring condition re-priced to another trade is cleared of its flooring choices; a condition that never had any
  // (an AHU, a diffuser) gets none written (HVAC pass 2 2026-11-21: every list-priced HVAC condition carried flooring_type "unknown")
  const hadFlooring = !!condition && ((condition.flooring_type && condition.flooring_type !== "unknown") || condition.labor_class || condition.roll_setup || condition.tile_setup || condition.committed_roll_setup);
  if (trade && hadFlooring) Object.assign(patch, { flooring_type: "unknown", labor_class: "", roll_setup: null, tile_setup: null });
  return patch;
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
// The labor that goes with a material without asking: its exact twin (same code, same name), else the one labor item in
// its unit. Several candidates are a choice for the estimator (one click), never a guess.
export function laborTwin(item, items = []) {
  const choices = laborChoices(item, items);
  return choices.length === 1 ? choices[0] : null;
}

// The items a condition can price from: every material item, and every labor item no material item already carries
// (by its exact twin: a labor item linked only by its unit stays on the list to price on its own).
export function listChoices(items = []) {
  const carried = new Set(items.map((x) => exactLaborTwin(x, items)?.id).filter(Boolean));
  return items.filter((x) => x.category !== "labor" || !carried.has(x.id));
}

// The basis a price-list item takes off on this condition: the condition's own measure, except an area-priced item on
// a linear run with a height, which is that run's wall surface.
export function listBasis(condition, item) {
  const kind = condition?.measure_kind || UNIT_FAMILY[String(item?.unit || "").toLowerCase()] || "area";
  const [measure] = MEASURE[kind] || MEASURE.area;
  if (measure === "perimeter_lf" && UNIT_FAMILY[String(item?.unit || "").toLowerCase()] === "area" && Number(condition?.params?.height_ft ?? condition?.height_ft) > 0) return "wall_sf";
  return measure;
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
    measure_kind: condition.measure_kind || UNIT_FAMILY[String(item.unit || "").toLowerCase()] || "area", params: {}, components, fromList: true };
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

/**
 * One measured unit of the assembly, priced from the company costbook: each component's quantity per measured unit
 * (its basis or formula, waste and coverage), its unit cost (the linked cost item, the linked production rate's crew
 * cost per unit, or the component's own typed cost) and their product.
 * { unit, rows: [{ item, category, qty, unit, unitCost, perUnit, source }], material, labor, other, total, missing,
 *   needsHeight } — needsHeight: a linear assembly prices wall surface but no height_ft is known yet
 */
export function assemblyRollup(assembly, book, params = {}) {
  const [measure, unitWord] = MEASURE[assembly?.measure_kind || "area"] || MEASURE.area;
  const env = { ...Object.fromEntries(MEASURES.map((m) => [m, m === measure ? 1 : 0])), ...(assembly?.params || {}), ...params };
  // A linear run's wall surface is its length × the wall height (shapeMetrics): per LF that is the height, unknown until
  // the condition or the assembly states one — never a measured 0 (paint, wallcovering, drywall, insulation).
  if (measure === "perimeter_lf") env.wall_sf = Number(env.height_ft) > 0 ? Number(env.height_ft) : null;
  const items = new Map((book?.items || []).map((r) => [r.id, r]));
  const equipment = new Map((book?.equipment || []).map((r) => [r.id, r]));
  const crews = new Map((book?.crews || []).map((r) => [r.id, r]));
  const productivity = new Map((book?.productivity || []).map((r) => [r.id, r]));
  const out = { unit: unitWord, rows: [], material: 0, labor: 0, other: 0, total: 0, missing: 0,
    needsHeight: env.wall_sf === null && (assembly?.components || []).some((c) => c.basis === "wall_sf") };
  for (const c of assembly?.components || []) {
    let qty = c.basis === "formula" ? evalFormula(c.qty_formula, env) : c.basis === "manual" ? null : c.basis === measure ? 1 : (env[c.basis] ?? null);
    if (qty != null) {
      qty *= 1 + (Number(c.waste_pct) || 0);
      if (Number(c.coverage) > 0) qty /= Number(c.coverage);
      // priced per SY (9 SF) or per roofing square (100 SF) off a measured area or wall surface — engines/takeoff.py
      // _UNIT_PER_BASE (wallcovering by the SY off a linear wall run)
      const per = { sy: 9, sq: 100 }[String(c.unit || "").trim().toLowerCase()];
      if (["area_sf", "wall_sf"].includes(c.basis) && !(Number(c.coverage) > 0) && per) qty /= per;
    }
    let unitCost = null, source = "no cost linked";
    const item = items.get(c.cost_item_ref) || equipment.get(c.cost_item_ref);
    const prod = productivity.get(c.productivity_ref);
    if (item && (item.unit_cost ?? item.rate) != null) { unitCost = Number(item.unit_cost ?? item.rate); source = `cost item “${item.name}”`; }
    else if (prod && crews.get(prod.crew_id)?.hourly_rate && Number(prod.units_per_hour) > 0) {
      unitCost = crews.get(prod.crew_id).hourly_rate / Number(prod.units_per_hour); source = `production rate “${prod.name}”`;
    } else if (c.unit_cost != null && c.unit_cost !== "") { unitCost = Number(c.unit_cost); source = "typed on the assembly"; }
    const perUnit = qty != null && unitCost != null ? qty * unitCost : null;
    const cat = category(c);
    if (perUnit == null) out.missing++;
    else { out[cat] += perUnit; out.total += perUnit; }
    out.rows.push({ item: c.item || "(unnamed)", category: cat, qty, unit: c.unit || "", unitCost, perUnit, source, basis: c.basis });
  }
  return out;
}
