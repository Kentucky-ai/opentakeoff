// My conditions (backend/condition_library.py): the company's reusable conditions, added to a job in one click.
// Pure — no React, no DOM, no fetch (scripts/test_condition_library.mjs).
//
// An entry is { id, tag, name, trade, measure_kind, look: {color, fill, hatch}, params, pitch_rise, rise_ft, drop_ft, flooring_type,
// pricing: { kind: "none" | "list" | "assembly" | "buildup", item_id, labor_item_id, waste_pct (a FRACTION),
// assembly_id, assembly_name, rows } }. Flooring is the trade "flooring" here; on a job a flooring condition has no
// trade (the flooring suite's conditions).
import { assemblyPatch, laborTwin, listAssembly, LIST_PREFIX } from "./assemblies.js";
import { defaultAppearance, normalizeMeasure } from "./conditionDefaults.js";
import { normTag } from "./tags.js";
import { inferFlooringType } from "./buildup.js";
import { tx } from "../i18n/index.js";

// A job condition's trade in the library: its own trade, else flooring.
export const libraryTrade = (condition) => String(condition?.trade || "").trim().toLowerCase() || "flooring";
// Dedupe identity, as the server keys it: trade + the tag's identity (RF-1 == rf 1).
export const libraryKey = (trade, tag) => `${String(trade || "").trim().toLowerCase()}|${normTag(tag)}`;
// The trade a work package's conditions are filed under.
export function packageTrade(pkg) {
  if (!pkg) return "";
  return pkg.trade === "flooring" || pkg.suite_id === "flooring" ? "flooring" : String(pkg.trade || "").trim().toLowerCase();
}

// The unit an item is priced in → what a condition measures (mirrors condition_library.UNIT_MEASURE). null = a
// package unit (gal, roll, box): the estimator picks.
const UNIT_MEASURE = { sf: "area", sy: "area", sq: "area", m2: "area", lf: "linear", m: "linear", ea: "count", each: "count",
  ls: "count", pr: "count", set: "count", cy: "volume", cf: "volume", m3: "volume" };
export const measureForUnit = (unit) => UNIT_MEASURE[String(unit || "").trim().toLowerCase().replace(/\.$/, "")] || null;
// A lump-sum item (a pump day, a mobilization) is priced once, not measured on the plans: "Make conditions" starts it
// unticked, as its own note says (concrete trade check 2026-11-21: a "Concrete pump (half day) · LS" came up ticked
// as a Count condition).
export const isLumpSum = (unit) => ["ls", "lump sum", "lumpsum", "lot"].includes(String(unit || "").trim().toLowerCase().replace(/\.$/, ""));
// What the price-list sheet says an item measures: a lump sum is "Lump sum", priced once on the estimate, never a Count
// condition (coordinator decision 2026-11-21: "ls"/"LS"/"lump sum" items default to Lump sum, not Count). `label` is
// MEASURES[kind].label and `unit` its unit, for everything else.
export function measureWords(item, kind, label, unit) {
  if (isLumpSum(item?.unit) && !item?.chosen) return tx("Lump sum (priced once, not measured)");
  return `${label || kind} (${unit})`;
}

// Entries of one trade, each marked `onJob` (this job already has it: same trade + tag) or `tagTakenBy` (another
// trade's condition on this job already uses the tag — the estimate groups by tag, so it is not added twice).
export function entriesForTrade(entries = [], trade = "", conditions = []) {
  const want = String(trade || "").trim().toLowerCase();
  const onJob = new Set((conditions || []).map((c) => libraryKey(libraryTrade(c), c.finish_tag)));
  const tagTrade = new Map((conditions || []).map((c) => [normTag(c.finish_tag), libraryTrade(c)]));
  return (entries || []).filter((e) => e.trade === want).map((e) => {
    const mine = onJob.has(libraryKey(e.trade, e.tag));
    return { ...e, onJob: mine, tagTakenBy: mine ? "" : tagTrade.get(normTag(e.tag)) || "" };
  });
}

// The rows the dialog shows: the ones you can still add first, then those already on the job (or whose tag is taken),
// each group in its saved order; collapsed, the first `limit`. With half a trade already on the job the collapsed list
// used to fill with greyed "on this job" rows and hide the ones left to add (doors trade check 2026-11-21).
export function shownLibraryRows(rows = [], { showAll = false, limit = 8 } = {}) {
  const blocked = (e) => e.onJob || !!e.tagTakenBy;
  const ordered = [...(rows || []).filter((e) => !blocked(e)), ...(rows || []).filter(blocked)];
  return showAll ? ordered : ordered.slice(0, limit);
}

// The trades the add-condition dialog may offer: the project's work-package trades, then the company's selected trades
// (GET /company/trade-packages company_packages). Flooring only when this project has it. No fixed catalog.
export function selectedTrades(packageTrades = [], companyTrades = [], flooringOn = false) {
  const norm = (t) => String(t || "").trim().toLowerCase();
  return [...new Set([...(packageTrades || []), ...(companyTrades || [])].map(norm).filter(Boolean))].filter((t) => flooringOn || t !== "flooring");
}

// How many entries each trade has, the job's own trades first: [{ trade, count }].
export function tradeCounts(entries = [], firstTrades = []) {
  const counts = new Map();
  for (const e of entries || []) counts.set(e.trade, (counts.get(e.trade) || 0) + 1);
  const first = [...new Set((firstTrades || []).map((t) => String(t || "").toLowerCase()).filter((t) => counts.has(t)))];
  const rest = [...counts.keys()].filter((t) => !first.includes(t)).sort();
  return [...first, ...rest].map((trade) => ({ trade, count: counts.get(trade) }));
}

// One line saying what an entry is priced with.
export function pricingLabel(entry, book = null) {
  const p = entry?.pricing || {};
  if (p.kind === "list") {
    const item = (book?.items || []).find((x) => x.id === p.item_id);
    const waste = Number(p.waste_pct) > 0 ? ` · ${+(Number(p.waste_pct) * 100).toFixed(2)}% waste` : "";
    return `${item ? `${item.code ? `${item.code} ` : ""}${item.name}` : tx("price-list item")}${p.labor_item_id ? " " + tx("+ labor") : ""}${waste}`;
  }
  if (p.kind === "assembly") return `assembly ${p.assembly_name || ""}`.trim();
  if (p.kind === "buildup") return `${p.rows?.length || 0} build-up line${p.rows?.length === 1 ? "" : "s"}`;
  return tx("not priced yet");
}

// What an entry prices with right now (backend condition_library.price_status, sent as `price_status`): "priced",
// "needs" (an item it uses has no price — a placeholder imported as needs price), "sample", "missing" (its item is
// gone) or "none". Without the server's word, the cost library decides; an unknown state never reads "priced".
// read when shown (getters), so a label follows the app's language even when it changes after this module loaded
export const PRICE_STATUS_LABEL = {
  get priced() { return tx("priced"); }, get needs() { return tx("needs price"); }, get sample() { return tx("sample price"); },
  get missing() { return tx("item missing"); }, get none() { return tx("no price"); },
};
export function entryPriceStatus(entry, book = null) {
  if (entry?.price_status && PRICE_STATUS_LABEL[entry.price_status]) return entry.price_status;
  const p = entry?.pricing || {};
  if (!p.kind || p.kind === "none") return "none";
  const items = book?.items;
  if (!items) return "needs";
  const refs = [p.item_id, p.labor_item_id, ...(p.rows || []).map((r) => r.cost_item_ref)].filter(Boolean);
  const rows = [...new Set(refs)].map((id) => items.find((x) => x.id === id));
  if (rows.some((r) => !r)) return "missing";
  if (rows.some((r) => r.unit_cost == null || r.unit_cost === "")) return "needs";
  if (rows.some((r) => r.sample)) return "sample";
  return "priced";
}

const rowFor = (item, role, basis) => ({ item: item.name, role, unit: item.unit || "ea", basis, cost_item_ref: item.id,
  cost_category: item.category || (role === "labor" ? "labor" : "material"), waste_pct: 0 });

// The assembly-shaped recipe an entry prices with, from the current cost library and assemblies; or { warning }.
function recipeFor(entry, base, book, assemblies) {
  const p = entry.pricing || { kind: "none" };
  const items = book?.items || [];
  if (p.kind === "none" || !p.kind) return {};
  if (p.rows?.length) {
    return { recipe: { id: p.kind === "list" ? `${LIST_PREFIX}${p.item_id}` : p.assembly_id || `library:${entry.id}`, name: p.assembly_name || entry.name || entry.tag,
      trade: base.trade, measure_kind: base.measure_kind, params: {}, components: p.rows } };
  }
  if (p.kind === "list") {
    const item = items.find((x) => x.id === p.item_id);
    if (!item) return { warning: tx("{{tag}}: its price-list item is no longer in your cost library — price it after adding.", { tag: entry.tag }) };
    const recipe = listAssembly(item, items, base);
    // the waste saved with the condition (a fraction), and the labor item it was saved with
    if (p.waste_pct != null) recipe.components = recipe.components.map((c) => (c.role === "labor" ? c : { ...c, waste_pct: Number(p.waste_pct) || 0 }));
    const labor = p.labor_item_id ? items.find((x) => x.id === p.labor_item_id) : null;
    if (labor && !recipe.components.some((c) => c.cost_item_ref === labor.id)) {
      recipe.components = [...recipe.components.filter((c) => c.role !== "labor"), rowFor(labor, "labor", recipe.components[0]?.basis || "area_sf")];
    }
    return { recipe };
  }
  if (p.kind === "assembly") {
    const recipe = (assemblies || []).find((a) => a.id === p.assembly_id);
    if (!recipe?.components?.length) return { warning: tx("{{tag}}: its assembly {{v1}} is no longer in your library — price it after adding.", { tag: entry.tag, v1: p.assembly_name || "" }) };
    return { recipe };
  }
  return {};
}

/**
 * What adding a library entry to a job hands the canvas's add-condition path:
 *   { tag, generic, meta: { via: "library", measure, color, patch }, warning }
 * `generic` is the trade condition spec (a flooring entry adopts the flooring suite instead); `patch` is laid over the
 * minted condition: its look, inputs, its link to the entry and its build-up, priced exactly as the condition panel's
 * "Price with" would (lib/assemblies.js listAssembly / assemblyPatch — waste a fraction, the labor twin attached).
 */
// The flooring type a library entry IS, read from what it says it is — its name and notes, and the cost item it is priced
// from — before its tag. A tag is a code ("NG-CT-2424" reads "-CT-" as ceramic even on a carpet tile) and only a fallback.
// The tag's own text is taken out of the name first so a code never types the finish. "" when the words say nothing.
export function flooringTypeFromWords(entry, book = null) {
  const tag = String(entry?.tag || "").trim();
  const strip = (t) => (tag ? String(t || "").split(tag).join(" ") : String(t || ""));
  const item = (book?.items || []).find((x) => x.id === entry?.pricing?.item_id);
  for (const text of [strip(entry?.name), item?.name, entry?.notes]) { const ft = inferFlooringType(text); if (ft) return ft; }
  return "";
}

export function libraryAddition(entry, { book = null, assemblies = [], conditions = [], makeKey } = {}) {
  const measure = normalizeMeasure(entry.measure_kind);
  const flooring = entry.trade === "flooring";
  const params = Object.fromEntries(Object.entries(entry.params || {}).filter(([, v]) => Number.isFinite(Number(v)) && Number(v) >= 0).map(([k, v]) => [k, Number(v)]));
  const parameter_metadata = {};
  for (const name of ["height_ft", "depth_ft"]) if (params[name] != null) parameter_metadata[name] = { dimension: "length", unit: "ft", origin: "user" };
  const look = { ...defaultAppearance(conditions, measure), ...(entry.look || {}) };
  const base = { trade: flooring ? "" : entry.trade, measure_kind: measure, params, parameter_metadata };
  // a saved type stands; else the words (name, notes, price-list item) before the tag
  const named = flooring && !entry.flooring_type ? flooringTypeFromWords(entry, book) : "";
  const byTag = named ? inferFlooringType(entry.tag) : "";
  const typeNote = named && byTag && byTag !== named ? tx("{{tag}}: typed as {{replaceN}} from its name — its tag reads {{replaceN2}}. Change the type if that is wrong.", { tag: entry.tag, replaceN: named.replace(/_/g, " "), replaceN2: byTag.replace(/_/g, " ") }) : "";
  const { recipe, warning: priceWarning } = recipeFor(entry, base, book, assemblies);
  const warning = [priceWarning, typeNote].filter(Boolean).join(" ");
  const patch = { fill: look.fill, hatch: look.hatch, library_id: entry.id,
    ...(Number(entry.pitch_rise) > 0 ? { pitch_rise: Number(entry.pitch_rise) } : {}),
    // a linear condition's vertical legs (rise / drop, ft): the job's runs take them as their defaults (lib/shapeMetrics.js)
    ...(Number(entry.rise_ft) > 0 ? { rise_ft: Number(entry.rise_ft) } : {}),
    ...(Number(entry.drop_ft) > 0 ? { drop_ft: Number(entry.drop_ft) } : {}),
    ...(flooring && (entry.flooring_type || named) ? { flooring_type: entry.flooring_type || named } : {}) };
  if (recipe) {
    const priced = assemblyPatch(base, recipe, makeKey, params);
    Object.assign(patch, { buildup: priced.buildup, assembly_id: priced.assembly_id, assembly_name: priced.assembly_name, assembly_rev: priced.assembly_rev });
    if (Object.keys(priced.params || {}).length) patch.params = { ...params, ...priced.params };
    if (priced.parameter_metadata) patch.parameter_metadata = { ...parameter_metadata, ...priced.parameter_metadata };
  }
  const generic = flooring ? { suite_id: "flooring" } : { trade: entry.trade, measure_kind: measure, params, parameter_metadata, buildup: [] };
  return { tag: entry.tag, generic, meta: { via: "library", measure, color: look.color, patch }, warning: warning || "" };
}

// A condition's look after a new colour is picked in the Library: the line takes it and so does the fill, unless the
// condition is outline-only ("none"); the hatch stays. (The editor used to recolour the fill of lines and counts only, so
// an area's outline changed colour and its fill kept the old one.)
export function recoloredLook(look = {}, color = "") {
  if (!color) return { ...(look || {}) };
  return { ...(look || {}), color, fill: look?.fill === "none" ? "none" : color };
}

// The price-list import's rows grouped by code prefix (RF-1, RF-2 → "RF"), so a list holding roofing and electrical
// takes one trade per group instead of one per row. [{ key, label, rows }] in the list's order.
export function groupSuggestions(suggestions = []) {
  const groups = new Map();
  for (const s of suggestions || []) {
    const key = (/^[A-Za-z]+/.exec(String(s.tag || "")) || [""])[0].toUpperCase() || "—";
    if (!groups.has(key)) groups.set(key, { key, label: key === "—" ? tx("Other items") : key, rows: [] });
    groups.get(key).rows.push(s);
  }
  return [...groups.values()];
}

// The request body for POST /library/conditions/from-items: the checked rows, each with its trade (its own, its
// group's, else the import's) and its measure.
export function importPicks(suggestions = [], { checked = new Set(), groupTrade = {}, rowTrade = {}, rowMeasure = {}, rowLabor = {}, trade = "" } = {}) {
  const groupOf = new Map(groupSuggestions(suggestions).flatMap((g) => g.rows.map((r) => [r.item_id, g.key])));
  return (suggestions || []).filter((s) => checked.has(s.item_id)).map((s) => {
    const t = String(rowTrade[s.item_id] || groupTrade[groupOf.get(s.item_id)] || s.trade || trade || "").trim().toLowerCase();
    return { item_id: s.item_id, ...(t ? { trade: t } : {}), measure_kind: rowMeasure[s.item_id] || s.measure_kind,
      ...(rowLabor[s.item_id] ? { labor_item_id: rowLabor[s.item_id] } : {}) };
  });
}

// ── labor rates in the condition's labor picker ──────────────────────────────────────────────────────────────────
// A labor-rates file (Library drop) saves labor classes ($/hr), not labor items, so the picker, which lists labor items,
// offered only "No labor". Each labor class is offered too: picked, it becomes the material's labor item priced from
// hours ("<material> labor", the material's hours per unit x the class's loaded rate; backend costbook.hour_rate), the
// twin condition_library and lib/assemblies.js already find by that name.
export const CLASS_PREFIX = "class:";
const _same = (a, b) => String(a || "").trim().toLowerCase() === String(b || "").trim().toLowerCase();
// A material's install hours: its own (an older import), else its labor twin's, where a price book's hours are kept
// (library_drop.with_labor_twins, bug 38)
export function materialHours(material, items = []) {
  const own = material?.hours_per_unit;
  const hours = own != null && own !== "" ? own : laborTwin(material, items)?.hours_per_unit;
  const n = Number(hours);
  return hours != null && hours !== "" && Number.isFinite(n) && n > 0 ? n : null;
}
export function laborRateChoices(material, book) {
  if (!material || material.category === "labor") return [];
  const hours = materialHours(material, book?.items || []);
  const timed = hours != null;
  return (book?.labor_classes || []).filter((c) => c?.id).map((c) => {
    const rate = c.loaded_rate ?? c.base_wage ?? null;
    return { id: `${CLASS_PREFIX}${c.id}`, class_id: c.id, name: c.name || "", rate, hours: timed ? hours : null,
      unit: material.unit || "ea", unit_cost: timed && rate != null ? Math.round(hours * Number(rate) * 10000) / 10000 : null };
  });
}
// The labor item a picked labor class makes for a material (stated fields only; its price comes from the hours)
export const laborItemFor = (material, laborClass, items = []) => ({
  name: `${material.name} labor`, category: "labor", unit: material.unit || "ea", unit_cost: null,
  hours_per_unit: materialHours(material, items) ?? material.hours_per_unit, labor_class_id: laborClass.id,
  ...(material.code ? { code: `${material.code}-L` } : {}), ...(material.trade ? { trade: material.trade } : {}) });
// The material's own labor twin, unpriced, holding the price book's hours: a picked labor class prices that twin (one
// labor item per material, never a second "<material> labor" beside it). Its saved row with the class, else null.
export function twinWithClass(material, laborClass, items = []) {
  const twin = laborTwin(material, items);
  if (!twin || (twin.unit_cost != null && twin.unit_cost !== "") || twin.hours_per_unit == null || twin.hours_per_unit === "") return null;
  const { hour_rate: _rate, rate_from_hours: _from, ...row } = twin;
  return { ...row, labor_class_id: laborClass.id };
}
// An hour-priced labor item already made for this material and class (picking the same class twice makes one)
export const laborItemOf = (items, material, laborClass) => (items || []).find((x) => x.category === "labor"
  && x.labor_class_id === laborClass.id && _same(x.name, `${material.name} labor`)) || null;
