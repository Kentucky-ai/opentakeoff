// The estimate grid's arithmetic and words (UI rewrite 2026-10-30, audit #30, #34, #35, #36, #65, #68). Pure — no
// React, no fetches — so scripts/test_estimate_grid.mjs pins every number the Estimate tab shows. Every dollar here
// comes from the priced estimate (backend pricing.price_model); nothing is re-priced in the browser.

import { formatUnitMoney } from "./displayFormat.js";
import { tx, appLocale } from "../i18n/index.js";
import { parseAmountText } from "./numericInput.js";
import { packageKey, tradeKeyOf, tradeLabel } from "./conditionTrades.js";

const CATEGORIES = ["material", "labor", "equipment", "subcontract", "other", "travel"];

// ── what a condition measured (#74) ──────────────────────────────────────────────────────────────────────────────
// A condition group's header says the condition's OWN measured quantity, in its unit — never its first line's: a 591 SF
// drywall area read "59.13 EA measured" from its stud line (live test 2026-12). `kind` is the canvas condition's
// measure_kind when known; without it the scope item's one measured quantity is read the way the takeoff engine does.
const MEASURED = { area: [["area_sf", "SF"], ["wall_sf", "SF"]], linear: [["perimeter_lf", "LF"]], count: [["count", "EA"]], each: [["count", "EA"]], volume: [["volume_cy", "CY"]] };
const MEASURED_ANY = [["count", "EA"], ["volume_cy", "CY"], ["area_sf", "SF"], ["wall_sf", "SF"], ["perimeter_lf", "LF"]];
// a count the schedule gave (backend schedule_counts.SCHEDULE_COUNT_METHODS): not measured, so never said to be
const COUNT_FROM = { "schedule.count": "schedule", "schedule.plan_tags": "plans" };
export function conditionMeasured(scopeItem, kind = "") {
  const m = scopeItem?.measure || {};
  for (const [field, unit] of MEASURED[kind] || MEASURED_ANY) {
    const qty = Number(m[field]);
    const from = COUNT_FROM[m.quantity_metadata?.[field]?.method?.id] || "";
    if (m[field] != null && Number.isFinite(qty) && qty > 0) return { qty, unit, field, ...(from ? { from } : {}) };
  }
  return null;
}

/** A condition group's header: what it measured and where ("3 EA measured on A-101"), or where a schedule count came
 *  from ("3 EA from the schedule") until it is counted on the plans. */
export function measuredWords(gm, sheet = "", fmt = (n) => String(n)) {
  if (!gm) return "";
  const v = { qty: fmt(gm.qty), unit: gm.unit, sheet };
  if (gm.from === "schedule") return tx("{{qty}} {{unit}} from the schedule", v);
  if (gm.from === "plans") return tx("{{qty}} {{unit}} from the tags on the plans", v);
  return sheet ? tx("{{qty}} {{unit}} measured on {{sheet}}", v) : tx("{{qty}} {{unit}} measured", v);
}

/** Where each condition was measured on the canvas: { tag (lower case) → [sheet id, …] }, the sheet with the most of it
 *  first. Kept shapes only (a suggestion not kept is not measured), deductions left out. The group header used the scope
 *  item's source sheet, which is where it was first read or first traced, so a condition measured on A1-111 read
 *  "1,177.31 SF measured on A1-101" (retest 2026-12-16). `ann`: the canvas document ({ conditions, shapes }). */
export function measuredSheetsByTag(ann) {
  const tagOf = new Map((ann?.conditions || []).filter((c) => c?.id).map((c) => [c.id, String(c.finish_tag || c.name || "").trim().toLowerCase().replace(/\s+/g, " ")]));
  const by = new Map();
  for (const sh of ann?.shapes || []) {
    if (!sh?.sheet_id || sh.origin?.reviewed === false || /deduct/.test(String(sh.measure_role || ""))) continue;
    const tag = tagOf.get(sh.condition_id);
    if (!tag) continue;
    const c = sh.computed || {};
    const w = Math.abs(Number(c.area_sf) || Number(c.wall_sf) || Number(c.perimeter_lf) || Number(c.count) || 0) || 1e-9;
    const key = String(sh.sheet_id).replace(/#1$/, "");
    const m = by.get(tag) || new Map();
    m.set(key, (m.get(key) || 0) + w);
    by.set(tag, m);
  }
  return new Map([...by].map(([tag, m]) => [tag, [...m].sort((a, b) => b[1] - a[1]).map(([k]) => k)]));
}

/** The sheets a condition was measured on, for its group header: one sheet by its label, two by their numbers ("A1-111
 *  and A1-101"), more by how many. `label(key)`: a sheet key in words; `short(key)`: its number when it has one. */
export function measuredOnText(keys = [], label = (k) => k, short = label) {
  if (!keys?.length) return "";
  if (keys.length === 1) return label(keys[0]);
  if (keys.length === 2) return tx("{{a}} and {{b}}", { a: short(keys[0]), b: short(keys[1]) });
  return tx("{{n}} sheets", { n: keys.length });
}

/** The takeoff's conditions, as options: { key, label, qty, unit }, ONE per condition, in its own measure
 *  (lib/estimateGrid.js conditionMeasured, by the condition's measure kind: `kindOf(scopeItem)` → "area" | "linear" | …).
 *  Every measured field used to be an option, so a 220 sf floor came with a stray "VF3-LVT · 62 lf" beside it — its
 *  perimeter, which the floor is not bought by (tester 2026-12-15). */
export function takeoffQuantities(scopeItems = [], kindOf = () => "") {
  const out = [];
  for (const si of scopeItems || []) {
    if (si.excluded) continue;
    const m = conditionMeasured(si, kindOf(si) || "");
    if (!m) continue;
    const unit = m.unit.toLowerCase();
    out.push({ key: `${si.id}:${m.field}`, label: `${si.finish_tag || si.id} · ${m.qty.toLocaleString(appLocale(), { maximumFractionDigits: 2 })} ${unit}${m.field === "wall_sf" ? " wall" : ""}`, qty: m.qty, unit });
  }
  return out;
}

// ── line state, in plain words (#68) ───────────────────────────────────────────────────────────────────────────────
// { label, tone, attention }: tone "warn" needs the estimator, "muted" is informational, "" is fine. `pending` is the
// line's waiting-suggestions entry (lib/estimateReviewQueue.js), when it has one.
export function lineStatus(row, { pending = null, current = true } = {}) {
  if (hasUnassignedWork([row])) return { label: tx("Assign a finish"), tone: "warn", attention: true };
  if (row.responsibility_pending) return { label: tx("Who supplies? — choose"), tone: "warn", attention: true };
  if (row.by_others) return { label: tx("Supplied by others"), tone: "muted", attention: false };
  if (row.by_owner) return { label: tx("Owner supplies"), tone: "muted", attention: false };
  if (lineNeedsQty(row) && pending?.count) return { label: tx("Waiting for review"), tone: "warn", attention: true, review: true };
  // measured on the canvas but its condition prices nothing yet: the quantity is there, the build-up is not (trade check
  // 2026-11-21: a measured 194.67 SF accent wall read "Needs quantity" and offered "Add qty")
  if (lineNeedsQty(row) && /measured, but it has no build-up/.test(row.quantity_path?.rationale || row.rationale || ""))
    return { label: tx("Measured — choose Price with on the canvas"), tone: "warn", attention: true };
  if (lineNeedsQty(row)) return { label: tx("Needs quantity"), tone: "warn", attention: true };
  if (row.qty_issue) return { label: tx("Check quantity"), tone: "warn", attention: true };
  if (row.matched_by === "choose_item") return { label: tx("Choose labor item"), tone: "warn", attention: true };
  if (row.formula_issue) return { label: tx("Check formula"), tone: "warn", attention: true };
  if (row.matched_by === "stub") return { label: tx("Placeholder $1 — type a price"), tone: "warn", attention: true };
  if (row.price_tbd) return { label: tx("Waiting on product choice"), tone: "warn", attention: true };
  // only a sample rate exists (setup's "Start from sample prices"): a sample never prices a bid, so say that instead of a bare
  // "Needs price" that reads like the sample prices did not load (novice pass 2026-11-21)
  if ((row.matched_by === "sample_unpriced" || row.sample_price) && (row.unit_price == null || row.extended == null))
    return { label: tx("Sample price — type yours"), tone: "warn", attention: true };
  if (row.unit_price == null || row.extended == null) return { label: tx("Needs price"), tone: "warn", attention: true };
  if (row.match_issue) return { label: tx("Check labor item"), tone: "warn", attention: true };
  if (row.rate_issue) return { label: tx("Check rate"), tone: "warn", attention: true };
  if (!current) return { label: tx("Out of date"), tone: "muted", attention: false };
  if (row.matched_by === "override") return { label: tx("Your price"), tone: "", attention: false };
  return { label: tx("Priced"), tone: "", attention: false };
}

export const isFurnishedByOthers = (row) => !!(row.by_owner || row.by_others);

/** ONE answer to "does this line still need a quantity?", for every place a line's done-ness is read (its status, the
 *  review state, the totals bar's gaps, % priced, the needs count). A line someone else supplies, or whose supplier is
 *  still undecided, never does; any other line does while the engine says so (needs_qty), or it has no quantity or a
 *  quantity of 0 — a priced line at 0 carries $0.00, which is not a priced line (live test R6: "no quantity" was said
 *  beside a line that still read Priced and counted toward 100% priced). */
export function lineNeedsQty(row) {
  if (!row || isFurnishedByOthers(row) || row.responsibility_pending) return false;
  if (row.needs_qty || row.qty == null) return true;
  const q = Number(row.qty);
  return !Number.isFinite(q) || q === 0;
}

// ── filters ────────────────────────────────────────────────────────────────────────────────────────────────────────
// show: "" all · "attention" needs the estimator · "placeholder" lines at $1 · "unreviewed" not marked reviewed
export function filterLines(rows, { query = "", category = "", packageId = "", show = "" } = {}, pendingFor = () => null) {
  const q = query.trim().toLowerCase();
  return rows.filter((row) => (!q || [row.item, row.description, row.finish_tag, row.cost_code, row.package_label, row.match_reason]
    .some((v) => String(v || "").toLowerCase().includes(q)))
    && (!category || (row.cost_category || "other") === category)
    && (!packageId || row.package_id === packageId)
    && (show !== "attention" || lineStatus(row, { pending: pendingFor(row) }).attention)
    && (show !== "placeholder" || row.matched_by === "stub")
    && (show !== "unreviewed" || (!!row.line_key && !row.review?.current)));
}

// ── groups with whole-group subtotals (#65) ────────────────────────────────────────────────────────────────────────
// Groups are formed over every filtered row (never one page), keyed by finish; the subtotal leaves out owner- and
// others-furnished rows exactly as direct cost does (lib/estimateView.js).
export function groupLines(rows) {
  const groups = new Map();
  for (const row of rows) {
    const key = row.finish_tag || (row.addon ? tx("Add-ons") : String(row.id || "").startsWith("SUB") ? tx("Subcontracts") : tx("Project costs"));
    if (!groups.has(key)) groups.set(key, { key, rows: [], cost: 0, priced: 0, unpriced: 0, reviewed: 0, reviewable: 0 });
    const g = groups.get(key);
    g.rows.push(row);
    if (!isFurnishedByOthers(row)) {
      if (row.extended != null) { g.cost += Number(row.extended) || 0; g.priced++; }
      else g.unpriced++;
    }
    if (row.line_key) { g.reviewable++; if (row.review?.current) g.reviewed++; }
  }
  for (const g of groups.values()) g.cost = Math.round(g.cost * 100) / 100;
  return [...groups.values()];
}

/** Split groups into pages of about `size` rows without splitting a group's subtotal: each page lists whole groups,
 *  except a group larger than a page, which continues (its subtotal is still the whole group's). */
export function pageGroups(groups, size = 100) {
  const pages = [];
  let page = [], n = 0;
  for (const g of groups) {
    if (n && n + g.rows.length > size) { pages.push(page); page = []; n = 0; }
    for (let start = 0; start < g.rows.length; start += size) {
      const part = { ...g, rows: g.rows.slice(start, start + size), continued: start > 0, continues: start + size < g.rows.length };
      if (start > 0) { pages.push(page); page = []; n = 0; }
      page.push(part); n += part.rows.length;
    }
  }
  if (page.length) pages.push(page);
  return pages.length ? pages : [[]];
}

// ── the $1 placeholder (#30) ───────────────────────────────────────────────────────────────────────────────────────
// The one count of placeholder-priced lines, hidden supporting rows included. Shared with the readiness checks
// (workstream A): { count, inTotal, lines: [{ id, item, finish_tag, in_total }] }.
export function placeholderSummary(pricing) {
  if (!pricing) return { count: 0, inTotal: 0, lines: [] };
  const lines = pricing.placeholder_lines
    || (pricing.lines || []).filter((l) => l.matched_by === "stub").map((l) => ({ id: l.id, item: l.item, finish_tag: l.finish_tag || "", in_total: l.extended != null }));
  return { count: lines.length, inTotal: lines.filter((l) => l.in_total).length, lines };
}

// ── markup stack, in calculation order (#36) ───────────────────────────────────────────────────────────────────────
// The standard steps' rate fields on the model (estimating_edits RATES): editing a row writes that field.
export const STEP_FIELD = {
  freight: "freight_rate_pct", escalation: "escalation_pct", labor_margin: "labor_margin_pct",
  material_margin: "material_margin_pct", equipment_margin: "equipment_margin_pct", subcontract_margin: "subcontract_margin_pct",
  tax: "tax_rate_pct", overhead: "overhead_pct", contingency: "contingency_pct", profit: "profit_pct", bond: "bond_pct", round: "round_to",
};
const LEGACY_STEPS = (t, model) => [
  { id: "freight", name: "Materials handling", kind: "cost", categories: ["material"], rate_pct: t.freight_rate_pct ?? model?.freight_rate_pct ?? 0, base: t.material_cost, amount: t.freight || 0 },
  { id: "labor_margin", name: "Labor margin", kind: "margin", categories: ["labor"], rate_pct: t.labor_margin_pct ?? 0, base: t.labor_cost, amount: (t.labor_bid || 0) - (t.labor_cost || 0) },
  { id: "material_margin", name: "Material margin", kind: "margin", categories: ["material"], rate_pct: t.material_margin_pct ?? 0, base: t.hard_material_cost ?? t.material_cost, amount: (t.hard_material_bid || 0) - (t.hard_material_cost ?? t.material_cost ?? 0) },
  { id: "tax", name: "Sales tax", kind: "tax", categories: ["material"], basis: "sell", rate_pct: t.tax_rate_pct ?? 0, base: t.hard_material_bid, amount: t.tax || 0 },
  ...["overhead", "contingency", "bond"].map((id) => ({ id, name: id[0].toUpperCase() + id.slice(1), kind: "sell", categories: CATEGORIES,
    rate_pct: t[`${id}_pct`] ?? model?.[`${id}_pct`] ?? 0, base: null, amount: t[id] || 0 })),
  { id: "profit", name: "Profit", kind: "sell", categories: CATEGORIES, rate_pct: model?.profit_pct ?? 0, base: null, amount: t.profit || 0 },
  { id: "round", name: "Round up", kind: "round", categories: CATEGORIES, rate_pct: null, round_to: t.round_to ?? 0, base: null, amount: t.rounding_adj || 0 },
];

/**
 * The bid total built up one step at a time, exactly as the pricing engine ran it:
 * { cost, travel, rows: [{ id, name, kind, rate, field, base, amount, running, categories }], total, markups }.
 * Rows are the engine's own steps (totals.markup_steps) in its order; an older estimate without steps reads the same
 * figures from its totals. Sums reconcile: cost + Σ amounts = total (rounding is a step).
 */
export function markupStack(totals, model = {}) {
  const t = totals || {};
  const cost = Number(t.cost) || 0;
  const raw = t.markup_steps?.length ? t.markup_steps : LEGACY_STEPS(t, model);
  // cost-kind steps (handling, escalation) already sit inside the engine's direct cost
  const costSteps = raw.filter((s) => s.kind === "cost");
  const before = cost - costSteps.reduce((n, s) => n + (Number(s.amount) || 0), 0);
  let running = before;
  const rows = raw.map((s) => {
    const amount = Number(s.amount) || 0;
    running = Number.isFinite(Number(s.total)) && s.total != null ? Number(s.total) : running + amount;   // the engine's own running total
    return { id: s.id, name: s.name, kind: s.kind, rate: s.kind === "round" ? (s.round_to ?? t.round_to ?? 0) : (s.rate_pct ?? 0),
      field: STEP_FIELD[s.id] || null, base: s.base ?? null, basis: s.basis || "", amount, running, categories: s.categories || CATEGORIES };
  });
  const total = Number(t.bid_total) || 0;
  return { direct: before, cost, travel: Number(t.travel_cost) || 0, rows, total, markups: total - cost };
}

// ── tiles (#35) ────────────────────────────────────────────────────────────────────────────────────────────────────
// { material, labor, other, markups, total, hours, hoursMissing }: material, labor and other are the sums of the lines
// as printed (handling is a markup step, never folded into Material); markups = every step, to the cent; the four add
// up to the bid total (reconcileEstimate).
export function costTiles(pricing, model = {}) {
  const t = pricing?.totals || {};
  const r = reconcileEstimate(pricing, model);
  const lines = pricing?.lines || [];
  const laborLines = lines.filter((l) => (l.cost_category || (l.role === "labor" ? "labor" : "")) === "labor" && l.extended != null && !isFurnishedByOthers(l));
  const hoursMissing = laborLines.filter((l) => l.hours == null).length;
  const hoursRaw = t.worker_hours ?? t.labor_hours;
  const hours = laborLines.length && hoursMissing === laborLines.length ? null : (hoursRaw == null ? null : Number(hoursRaw));
  return { material: r.material, labor: r.labor, other: r.other, markups: r.markups, total: r.total, cost: r.direct,
    hours, hoursMissing, laborLines: laborLines.length };
}

// ── what the screen prints, reconciled to the cent (fix round F1, e2e 2026-10-31; per-line pricing, e2e round 4) ───
// A line's amount is its printed quantity × its unit cost at full precision, rounded once to the cent (the printed unit
// cost is display only); a group, Material, Labor and Other are the sums of those amounts; the markup steps are the engine's, each figured from printed figures (backend markup.py), so
// Material + Labor + Other + Markups = the line costs + every step = the Bid total, exactly.
const MAX_RATE_PLACES = 4;
const roundHalf = (x) => Math.sign(x) * Math.round(Math.abs(x) + 1e-9);
/** Dollars → integer cents, half away from zero. */
export const toCents = (v) => roundHalf((Number(v) || 0) * 100);
/** A quantity as the grid prints it (two decimals). */
export const shownQty = (v) => (v == null || v === "" || !Number.isFinite(Number(v)) ? null : toCents(v) / 100);
/** A quantity typed over a line in the Estimate is priced and printed as typed, to at most four decimals (owner, E2;
 *  backend markup.TYPED_QTY_PLACES): 558.354 SF at $2.37 is $1,323.30, so the printed quantity × the printed unit price
 *  is the printed amount. A measured quantity stays on its two decimals (shownQty). */
export const TYPED_QTY_PLACES = 4;
/** A typed quantity as it is priced and printed: half up to four decimals (backend markup.typed_qty). */
export const typedQty = (v) => (v == null || v === "" || !Number.isFinite(Number(v)) ? null
  : roundHalf(Number(v) * 10 ** TYPED_QTY_PLACES) / 10 ** TYPED_QTY_PLACES);
/** The decimals a typed quantity prints with: those typed, 0 to 4, trailing zeros trimmed (backend markup.typed_places). */
export function typedPlaces(v) {
  const q = typedQty(v);
  if (q == null) return 2;
  for (let p = 0; p < TYPED_QTY_PLACES; p++) if (Math.abs(roundHalf(q * 10 ** p) / 10 ** p - q) < 1e-9) return p;
  return TYPED_QTY_PLACES;
}
/** A quantity the estimator typed, as its cell holds it: every decimal typed (up to four, as it is priced), grouped in
 *  the app's language. The grid prints measured quantities to two decimals (shownQty), but a typed 12.345 is kept as
 *  12.345: its cell read "12.35" after the save, so it looked stored as 12.35 (tester 2026-12-15, item 11c), and editing
 *  it again started from the rounded figure. */
export const typedQtyText = (v, locale = appLocale()) =>
  (typedQty(v) == null ? "" : typedQty(v).toLocaleString(locale, { maximumFractionDigits: TYPED_QTY_PLACES }));
/** A line's quantity as printed and priced: a typed one (pricing `qty_typed`) to its typed decimals, else two. */
export const lineQty = (row) => (row?.qty_typed ? typedQty(row?.qty) : shownQty(row?.qty));
/** The decimals a unit cost needs to print as it is (2 to 4). */
export function ratePlaces(v) {
  const n = Number(v);
  if (!Number.isFinite(n)) return 2;
  for (let p = 2; p < MAX_RATE_PLACES; p++) if (Math.abs(roundHalf(n * 10 ** p) / 10 ** p - n) < 1e-9) return p;
  return MAX_RATE_PLACES;
}
/** A unit cost as the grid prints it: 1.85, 0.125, 2.6957. */
export const shownRate = (v) => (v == null || v === "" || !Number.isFinite(Number(v)) ? null : roundHalf(Number(v) * 10 ** ratePlaces(v)) / 10 ** ratePlaces(v));
export const rateText = (v) => (v == null || v === "" || !Number.isFinite(Number(v)) ? "" : shownRate(v).toFixed(ratePlaces(v)));
/** A unit cost in a grid cell, grouped in the app's language like the quantity beside it: 1,850.00 and 0.125 in English,
 *  1.850,00 and 0,125 in German (the cell reads either notation back: lib/numericInput.js). */
/** A grid cell's typed figure against the one it holds: should it be committed? A blank against a figure clears it; any
 *  figure typed into an empty cell is new (live test 2026-12-16: "0" typed into an empty unit cost compared equal to
 *  Number(null) = 0, was never saved, and the cell went blank); letters or "1e9" (not finite) go to the handler, which
 *  refuses them. */
export const cellCommits = (v, value) => (v == null ? value != null
  : value == null || value === "" || !Number.isFinite(v) || v !== Number(value));
/** A figure an add-on's quantity or unit cost may take: blank (cleared) or a finite number. Letters and "1e9" are refused
 *  (live test 2026-12-16: they reached the save as NaN, sent as null, and erased the saved figure). */
export const addonFigureOk = (v) => v == null || Number.isFinite(v);
export const rateCellText = (v) => (v == null || v === "" || !Number.isFinite(Number(v)) ? ""
  : shownRate(v).toLocaleString(appLocale(), { minimumFractionDigits: ratePlaces(v), maximumFractionDigits: ratePlaces(v) }));
// q (2 dp; a typed quantity 4) × r (the unit cost at full precision) to the cent, rounded once: the engine's line_amount
// (backend markup.py). The unit cost the grid prints (2 to 4 places) is display only; the amount is not figured from it.
function productCents(q, r, places = 2) {
  return roundHalf(roundHalf(q * 10 ** places) * r / 10 ** (places - 2));
}
/**
 * A line as printed: { qty, rate, amount } — amount = the printed qty × the rate at full precision, to the cent; null when the line carries no
 * money (supplied by others or the owner, or unpriced). A line with no quantity or rate keeps the engine's amount.
 */
export function shownLine(row) {
  const qty = lineQty(row), rate = shownRate(row?.unit_price);
  if (row?.extended == null || isFurnishedByOthers(row)) return { qty, rate, amount: null };
  if (qty == null || rate == null) return { qty, rate, amount: toCents(row.extended) / 100 };
  // the rate as it is, not as it prints; a typed quantity as typed (owner E2)
  return { qty, rate, amount: productCents(qty, Number(row.unit_price), row.qty_typed ? TYPED_QTY_PLACES : 2) / 100 };
}

/**
 * Where an estimate line stands, in a word, in every grouping (live test 2026-12-14 #77: grouped by condition the lines
 * said nothing until reviewed — the Draft / Needs review / Reviewed status the grid always carried was gone).
 * `state`: lib/projectWorkspace.js lineState ("draft" | "needs" | "reviewed"). `needsQty`: lineNeedsQty(row) — a line with
 * no quantity, or a priced one at 0, says what it needs, not "Needs review" (tester 2026-12-15: a priced line at 0 SF read
 * Needs review beside its $0.00); it is never Reviewed (lineState). → { kind, text }
 */
export function lineStateWord({ state, locked = false, flag = false, changed = false, needsQty = false } = {}) {
  if (locked) return { kind: "sent", text: tx("Sent") };
  if (needsQty) return { kind: "warn", text: tx("Needs a quantity") };
  if (state === "reviewed") return { kind: "ok", text: tx("Reviewed") };
  if (state === "needs") return { kind: "warn", text: flag ? tx("Answer changed") : changed ? tx("Changed") : tx("Needs review") };
  return { kind: "draft", text: tx("Draft") };
}

/** Where a line's quantity came from when it is not a takeoff: a schedule condition priced at the count its schedule
 *  gives (or its tags found on the plans) until someone counts it (backend schedule_counts, pricing ``qty_from``). */
export function qtyFromWord(row) {
  if (!row || row.qty == null || row.qty_override) return "";
  return row.qty_from === "schedule" ? tx("Count from the schedule") : row.qty_from === "plans" ? tx("Count from the tags on the plans") : "";
}

/** The group's review count, said in every grouping: "2/5 reviewed" (nothing when there is nothing to review). */
export function groupReviewWord(reviewed, total, locked = false) {
  return total && !locked ? tx("{{n}}/{{total}} reviewed", { n: reviewed, total }) : "";
}

/**
 * The Bid total card's "Price your first estimate" note: when no company prices are set up yet, or when nothing on the
 * estimate is priced (#77: a company with starter / sample items in its Library never saw it, though nothing was priced).
 */
export function showFirstPricing({ rows = [], book = null, locked = false, canEdit = true } = {}) {
  if (locked || !canEdit || !book || !rows.length) return false;
  // a Library that already holds the company's own prices is never asked to "Import company prices" (retest 2026-12-16:
  // the card said so beside a Library of 26 items); only starter samples, or none, are
  if (companyItemCount(book) > 0) return false;
  const needs = (r) => r.unit_price == null || r.matched_by === "stub" || r.qty == null;
  const priced = (r) => !needs(r) && !r.by_others && !r.by_owner && Number(r.extended) > 0;
  return rows.some(needs) && (!(book.items || []).length || !rows.some(priced));
}

/** The company's own priced items in a Library answer: an item with a unit cost that is not a starter sample (its row's
 *  `sample` flag or the Library's "sample" tag, backend costbook item_tags). */
export function companyItemCount(book) {
  const tags = book?.item_tags || {};
  return (book?.items || []).filter((x) => x && x.unit_cost != null && x.unit_cost !== "" && !x.sample
    && !(tags[x.id] || []).includes("sample")).length;
}

/**
 * The trade a hand-added line is filed under (live test 2026-12-14: "Floor install labor" landed under Windows, the trade
 * last used on the canvas). The condition its quantity is taken from, when that condition has one of the project's
 * trades; else the trade tab (or trade group) it was added from; else the project's only trade; else none ("Project
 * costs", the editor asks). Never the project's last-used trade. `packages`: [{ id }]; `scopeItem`: the linked condition.
 */
export function addLineTrade({ packages = [], tabPackageId = "", scopeItem = null } = {}) {
  const known = (pid) => !!pid && packages.some((p) => p.id === pid);
  if (known(scopeItem?.work_package_id)) return scopeItem.work_package_id;
  // a trade tab with no work package of its own ("trade:doors": the Doors Suite's conditions on a project that never added
  // a Doors package) is a trade all the same — R9: a line added on the Doors tab landed in "Unassigned / project costs"
  if (known(tabPackageId) || isTradeTab(tabPackageId)) return tabPackageId;
  return packages.length === 1 ? packages[0].id : "";
}

/** A grid tab that is a trade with no work package of its own (lib/estimateView.js files those lines as `trade:<key>`). */
export const isTradeTab = (pid) => /^trade:./.test(String(pid || "")) && String(pid) !== "trade:general";

/**
 * The trades Add line's Trade list offers ([{ id, label }]): the project's trades, then the trade tab on screen when it
 * has no work package of its own ("trade:doors"), then the company's trades the project has not got (as `trade:<key>`)
 * (R9: on the Doors tab the list offered only the project's trades, so Doors could not be picked). `packages`: the
 * project's trades [{ id, label }]; `projectPackages`: its work packages with their trade; `tabs`: the grid's trade tabs
 * [{ id, label }]; `companyTrades`: the company's trade keys (GET /company/trade-packages company_packages).
 */
export function addLineTradeOptions({ packages = [], projectPackages = [], tabs = [], tabPackageId = "", companyTrades = [] } = {}) {
  const out = [...packages];
  const have = new Set((projectPackages || []).filter(Boolean).map((p) => packageKey(p)));
  const add = (id, label) => {
    const key = String(id).slice("trade:".length);
    if (!isTradeTab(id) || out.some((p) => p.id === id) || have.has(key)) return;
    out.push({ id, label: label || tradeLabel(key, projectPackages) });
  };
  if (isTradeTab(tabPackageId)) add(tabPackageId, (tabs || []).find((t) => t.id === tabPackageId)?.label);
  for (const t of companyTrades || []) {
    const key = tradeKeyOf({ trade: t });
    if (key && key !== "general") add(`trade:${key}`);
  }
  return out;
}

/** A lump sum ("ls"): one of it, so a blank quantity is 1 (pricing.py prices it so); any other unit needs a quantity. */
export const isLumpSum = (unit) => ["ls", "lump sum", "lot"].includes(String(unit || "ls").trim().toLowerCase());

/** The unit a line's price is per, for words: its own unit, or "ls" for a line with none (a blank unit is a lump sum, as
 *  pricing.py and isLumpSum read it). The price toast's Undo read "$24.50 /" on a line with no unit (live test 2026-12-15). */
export const lineUnit = (unit) => String(unit ?? "").trim() || "ls";
/** "$24.50 / ea": a price per its line's unit, never a dangling slash. */
export const perUnitText = (money, unit) => `${money} / ${lineUnit(unit)}`;

/**
 * The quantity Add line saves for what was typed (R10: a blank quantity on a manual line became 1 and was priced): the
 * number typed, else null — the line then reads "needs a quantity" and prices nothing until one is typed. `parse` is the
 * row's number reader (lib/numericInput.js parseAmountText).
 */
export function addLineQty(text, parse = parseAmountText) {
  const q = String(text ?? "").trim() === "" ? null : parse(text);
  return q == null || !Number.isFinite(q) ? null : q;
}

/**
 * What a line added from the library will price (Estimate › Add line's "= $X"): its material bought with the waste
 * (quantity × (1 + waste), to the hundredth, as the engine prices it) and, when its labor comes along, the labor on the
 * net quantity — EACH line to the cent as the grid prints it (shownLine), then added. So the preview is exactly the sum
 * of the lines it adds (e2e round 3: "= $6,285.02" for two lines of $4,631.06 + $1,653.95).
 */
export function addLineAmount({ qty = 1, waste = 0, unitCost = 0, laborCost = 0 } = {}) {
  const cents = (q, r) => toCents(shownLine({ qty: q, unit_price: r, extended: 0 }).amount);
  const material = Math.round(Number(qty) * (1 + (Number(waste) || 0)) * 100) / 100;
  return (cents(material, Number(unitCost) || 0) + (laborCost ? cents(Number(qty), Number(laborCost)) : 0)) / 100;
}

/**
 * The estimate as the screen prints it, every figure reconciled:
 * { lines: Map(id → shownLine), material, labor, other, travel, direct, rows: [markup step + { amount, running }],
 *   markups, total } — direct = material + labor + other (the line costs, generated travel in other),
 *   markups = Σ rows' amounts, direct + markups = total = the engine's bid total.
 *
 * The pricing engine figures every step from printed figures (backend markup.py, "the cents a contractor can
 * reproduce", e2e round 4): a line costs its printed quantity × its unit cost at full precision, rounded once; it sells at that cost × (1 +
 * handling) ÷ (1 − margin), rounded once; a category sells for the sum of its lines; each tax and markup is its rate ×
 * the printed figure beside it; the bid is the sum of them. So the drawer shows the engine's own bases and amounts and
 * the client document prints the same figures — nothing is restated or moved here. A bid priced before per-line
 * pricing (a sent bid's saved totals) can leave a cent or two between its lines and its steps: that difference is a
 * "Line rounding" row of its own, never tucked inside a step.
 */
export function reconcileEstimate(pricing, model = {}) {
  const t = pricing?.totals || {};
  const all = pricing?.lines || [];
  const lines = new Map();
  const col = { material: 0, labor: 0, other: 0 };
  let travelLines = 0;
  for (const l of all) {
    const s = shownLine(l);
    lines.set(l.id, s);
    if (s.amount == null) continue;
    col[costColumn(l)] += toCents(s.amount);
    if ((l.cost_category || "") === "travel") travelLines += Number(l.extended) || 0;
  }
  // mileage and lodging the engine generates have no line of their own: direct cost, shown in Other
  const travel = Math.max(0, toCents((Number(t.by_category?.travel ?? t.travel_cost) || 0) - travelLines));
  col.other += travel;
  const direct = col.material + col.labor + col.other;
  const total = toCents(t.bid_total);
  const engine = t.bid_total == null ? [] : markupStack(t, model).rows;
  const settleRow = (cents) => ({ id: "cents", name: "Line rounding", kind: "round", rate: null, field: null, base: null, basis: "", categories: CATEGORIES, cents, settle: true });
  // a margin's selling price: its base and what the margin added (the sum of its lines' selling prices)
  const sellsFor = (s) => (s.kind === "margin" && s.base != null ? { sells: (toCents(s.base) + s.cents) / 100 } : {});
  let before = direct;
  const steps = engine.map((r) => {
    const s = { ...r, cents: toCents(r.amount) };
    before += s.cents;
    return { ...s, ...sellsFor(s) };
  });
  const drift = total - before;
  if (drift) steps.push(settleRow(drift));
  let running = direct;
  const rows = steps.map((s) => { running += s.cents; const { cents, ...rest } = s; return { ...rest, amount: cents / 100, running: running / 100 }; });
  return { lines, material: col.material / 100, labor: col.labor / 100, other: col.other / 100, travel: travel / 100,
    direct: direct / 100, rows, markups: (total - direct) / 100, total: total / 100 };
}

// ── a markup step as the Bid total card lists it (live test 2026-12-14) ───────────────────────────────────────────
// Every step that adds money names itself and its rate, as the Markups panel does: the card read the rate from
// `rate_pct`, which reconcileEstimate's rows do not carry (they carry `rate`), so the default materials handling and
// labor and material margins printed as bare amounts beside "Overhead 0%" and "Profit 0%".
/** The percentage a step prints beside its name, or null (a round-up and the line-rounding row have none). */
export function stepRate(row) {
  if (!row || row.kind === "round" || row.settle) return null;
  const r = row.rate ?? row.rate_pct;
  return r == null || !Number.isFinite(Number(r)) ? null : Math.round(Number(r) * 100) / 100;
}
// The pricing engine's own step names (backend markup.py LEGACY_STACK / default_stack), stored and sent in English: they
// print in the app's language. A name the company gave a step (a tax jurisdiction's, a step it added) prints as written.
// i18n: translate values
const STANDARD_STEP_NAMES = {
  "Materials handling": "Materials handling", "Escalation": "Escalation", "Labor margin": "Labor margin",
  "Material margin": "Material margin", "Equipment margin": "Equipment margin", "Subcontract margin": "Subcontract margin",
  "Sales tax": "Sales tax", "Overhead": "Overhead", "Contingency": "Contingency", "Bond": "Bond", "Profit": "Profit",
  "Round up": "Round up", "Line rounding": "Line rounding", "Margin": "Margin", "Tax": "Tax", "Handling": "Handling", "Markup": "Markup",
};
const standardStep = (name) => (Object.hasOwn(STANDARD_STEP_NAMES, name) ? tx(STANDARD_STEP_NAMES[name]) : name);
/** The name a step prints, in the app's language: its own, else what kind of step it is. */
export function stepName(row) {
  const name = String(row?.name || row?.label || "").trim();
  if (name) return standardStep(name);
  return standardStep({ margin: "Margin", tax: "Tax", cost: "Handling", round: "Round up" }[row?.kind] || "Markup");
}

/** How many conditions the estimate's lines price: distinct conditions by tag (else scope item). An add-on (a cost no
 *  measure implies: supervision, a mobilization) and a line added only in the estimate are lines, not conditions
 *  (tester 2026-12-15: "4 conditions" on a bid with two conditions and two add-ons). */
/** The lines a trade tab shows (lib/estimateView.js package_id), or every line on All trades. */
export const tabRows = (rows, packageId = "") => (packageId ? (rows || []).filter((r) => r.package_id === packageId) : rows);
/** What some lines come to before tax and markups: each line's amount as the grid prints it (reconcileEstimate's
 *  `lines`), to the cent, added — a trade tab's foot (tester W8: it read the whole bid's subtotal). */
export const linesSubtotal = (rows, amounts) => (rows || []).reduce((n, r) => n + toCents(amounts?.get?.(r.id)?.amount || 0), 0) / 100;

export function conditionCountOf(rows) {
  return new Set((rows || []).filter((r) => !r.addon && (r.finish_tag || r.scope_item_ref)).map((r) => r.finish_tag || r.scope_item_ref)).size;
}

/** The Bid total card's steps (EstimateWorkbench sideSteps) from the priced totals and reconcileEstimate's rows:
 *  {steps: [{key, label, rate, amount}], noMarkup}. Sales tax always (a rate of nothing still says so); overhead and
 *  profit only when their rate or amount is not zero, like every other step that adds money (handling, margins, bond,
 *  …): tester 2026-12-15, "Overhead 0% $0 · Profit 0% $0" read as no profit on a bid whose markup is in its labor and
 *  material margins. `noMarkup`: nothing is added to the cost but tax (no margin, overhead, profit or other step). */
export function bidCardSteps(totals, reconRows) {
  const t = totals || {}, rows = reconRows || [];
  const byId = new Map(rows.map((r) => [r.id || r.name, r]));
  const amt = (key) => byId.get(key)?.amount;
  const adds = (amount) => Math.abs(Number(amount) || 0) >= 0.005;
  // a tax step's own rate beside its own amount: totals.tax_rate_pct leaves out a tax carried in the marked-up price
  // ("Before markup"), so the card read "Sales tax 0% $174.95" (tester W17)
  const ownRate = (key, fallback) => (byId.get(key) ? stepRate(byId.get(key)) ?? fallback : fallback);
  const fixed = [["tax", tx("Sales tax"), ownRate("tax", t.tax_rate_pct), amt("tax") ?? t.tax], ["overhead", tx("Overhead"), t.overhead_pct, amt("overhead") ?? t.overhead],
    ["profit", tx("Profit"), t.profit_pct, amt("profit") ?? 0]]
    .map(([key, label, rate, amount]) => ({ key, label, rate: rate == null ? null : Math.round(Number(rate) * 100) / 100, amount: amount ?? 0 }))
    .filter((s) => s.key === "tax" || Math.abs(Number(s.rate) || 0) > 0 || adds(s.amount));
  const isFixed = (r) => ["tax", "overhead", "profit"].includes(r.id);
  const keyOf = (r, i) => r.id || `step-${i}`;
  const rest = [...rows.entries()].filter(([, r]) => !isFixed(r) && adds(r.amount))
    .map(([i, r]) => ({ key: keyOf(r, i), label: stepName(r), rate: stepRate(r), amount: r.amount, kind: r.kind, settle: !!r.settle }));
  const markup = [...fixed.filter((s) => s.key !== "tax"), ...rest.filter((s) => !s.settle && !["tax", "round"].includes(s.kind))];
  // in the order the engine figures them (tester W17: tax, overhead and profit printed ahead of the margins they follow):
  // the rows' own order; a fixed step the rows do not carry goes before the bond, the round-up and the line rounding
  const restOf = new Map(rest.map((s) => [s.key, s]));
  const ordered = [];
  for (const [i, r] of rows.entries()) {
    const s = isFixed(r) ? fixed.find((f) => f.key === r.id) : restOf.get(keyOf(r, i));
    if (s && !ordered.includes(s)) ordered.push(s);
  }
  const missing = fixed.filter((s) => !ordered.includes(s));
  const tail = ordered.findIndex((s) => s.key === "bond" || s.kind === "round" || s.settle);
  ordered.splice(tail < 0 ? ordered.length : tail, 0, ...missing);
  return { steps: ordered.map(({ kind, settle, ...s }) => s), noMarkup: !markup.length };
}

// ── cost and sell unit prices (#68) ────────────────────────────────────────────────────────────────────────────────
// Each category's sell factor: its direct cost plus its share of every markup step that applies to it (a step's
// amount split over its categories by their cost), over its direct cost. Σ cost × factor = the bid total, so a
// line's sell price is its cost price times its category's factor. A category with no cost has factor 1.
export function sellFactors(totals, model = {}) {
  const t = totals || {};
  const byCat = { ...Object.fromEntries(CATEGORIES.map((c) => [c, 0])), ...(t.by_category || {}) };
  if (!t.by_category) { byCat.material = Number(t.material_cost) || 0; byCat.labor = Number(t.labor_cost) || 0; }
  const extra = Object.fromEntries(CATEGORIES.map((c) => [c, 0]));
  for (const step of markupStack(t, model).rows) {
    const cats = (step.categories || CATEGORIES).filter((c) => (byCat[c] || 0) > 0);
    const base = cats.reduce((n, c) => n + byCat[c], 0);
    if (!base) continue;
    for (const c of cats) extra[c] += step.amount * byCat[c] / base;
  }
  return Object.fromEntries(CATEGORIES.map((c) => [c, byCat[c] > 0 ? (byCat[c] + extra[c]) / byCat[c] : 1]));
}

export function sellUnitPrice(row, factors) {
  if (row.unit_price == null || isFurnishedByOthers(row)) return null;
  return row.unit_price * (factors[row.cost_category || (row.role === "labor" ? "labor" : "material")] ?? 1);
}

/** The amount column a line's cost sits in: "material" | "labor" | "other". */
export const costColumn = (row) => {
  const c = row.cost_category || (row.role === "labor" ? "labor" : "material");
  return c === "material" || c === "labor" ? c : "other";
};


// ── a library item, picked in the estimate (e2e round 2, P1-4; components/EstimateAddLine.jsx) ─────────────────────
const SECTIONS = ["material", "labor", "equipment", "subcontract", "other"];
/** The add-on section a library row prices in: its own category when it is one, else material. */
export const sectionOf = (item) => {
  const c = String(item?.category || item?.cost_category || "").toLowerCase();
  return SECTIONS.includes(c) ? c : "material";
};

/**
 * One library item as one pick (e2e round 2, P1-4): the cost library keeps an item's material and its labor as two
 * rows with the same code, name and unit; the estimate offers them as ONE hit — "R-110 Fictional drip edge — $1.20
 * material + $0.85 labor / lf" — the way a canvas condition brings its material and its labor together.
 * → [{ key, code, name, unit, vendor, material, labor, other, waste, hours }] (material / labor: the library rows or
 * null; other: an equipment / subcontract / other row; waste: a fraction; hours: the labor's install hours per unit).
 */
export function libraryItems(items = []) {
  const groups = new Map();
  for (const it of items || []) {
    if (!it?.name) continue;   // an unpriced part still comes along, and asks for its price in the grid
    const key = `${String(it.code || "").trim().toLowerCase()}|${String(it.name).trim().toLowerCase()}|${String(it.unit || "").trim().toLowerCase()}`;
    if (!groups.has(key)) groups.set(key, { key, code: String(it.code || "").trim(), name: String(it.name).trim(), unit: it.unit || "ea", vendor: "", material: null, labor: null, other: null });
    const g = groups.get(key);
    const cat = String(it.category || "material").toLowerCase();
    const slot = cat === "labor" ? "labor" : cat === "material" ? "material" : "other";
    if (!g[slot]) g[slot] = it;
    if (it.vendor && !g.vendor) g.vendor = it.vendor;
  }
  return [...groups.values()].map((g) => {
    const main = g.material || g.other;
    const waste = Number(main?.suggested_waste) > 0 ? Number(main.suggested_waste) / 100 : 0;
    const hours = g.labor?.hours_per_unit != null ? Number(g.labor.hours_per_unit) : null;
    return { ...g, waste, hours };
  });
}

/** The parts of a library item in words: "$1.20 material + $0.85 labor / lf". */
export function itemPrice(g, currency = "USD") {
  const part = (row, label) => (row.unit_cost == null ? tx("{{label}}: no price yet", { label }) : `${formatUnitMoney(row.unit_cost, currency, ratePlaces(row.unit_cost))} ${label}`);
  const main = g.material || g.other;
  const parts = [main && part(main, main === g.material ? "material" : main.category || "other"), g.labor && part(g.labor, "labor")].filter(Boolean);
  return `${parts.join(" + ")} / ${g.unit}`;
}

/** The library's items matching `q` (code, name, vendor), best first. `items` are libraryItems(). With `trade` (the
 *  trade the line is added under) and `tradeOf(item)` (an item's trade, "" when not known: the Library's item_trades),
 *  that trade's items come first, then items of no known trade; another trade's items are offered only when nothing
 *  else matches (retest 2026-12-16: the Doors trade's Add a line suggested HVAC items). */
export function libraryMatches(items = [], q = "", limit = 8, { trade = "", tradeOf = null } = {}) {
  const s = q.trim().toLowerCase();
  if (!s) return [];
  const want = String(trade || "").trim().toLowerCase();
  const fit = (it) => {
    if (!want || !tradeOf) return 0;
    const t = String(tradeOf(it) || "").trim().toLowerCase();
    // "doors" and "doors_windows" are one trade's items (condition_library.package_trade files doors and windows as one)
    const parts = new Set(want.split("_"));
    return !t ? 1 : t === want || t.split("_").some((w) => parts.has(w)) ? 0 : 2;
  };
  const scored = [];
  for (const it of items || []) {
    const name = String(it.name || "").toLowerCase();
    if (!name) continue;
    const code = String(it.code || "").toLowerCase();
    const at = name.indexOf(s);
    const hay = `${code} ${name} ${it.vendor || ""}`.toLowerCase();
    if (at < 0 && !(code && code.startsWith(s)) && !s.split(/\s+/).every((w) => hay.includes(w))) continue;
    scored.push([fit(it), code && code === s ? 0 : at === 0 || (code && code.startsWith(s)) ? 1 : at > 0 ? 2 : 3, name.length, it]);
  }
  const own = scored.some((x) => x[0] < 2) ? scored.filter((x) => x[0] < 2) : scored;
  return own.sort((a, b) => a[0] - b[0] || a[1] - b[1] || a[2] - b[2]).slice(0, limit).map((x) => x[3]);
}

/** The trade a Library item (libraryItems() group) is filed under, from the Library's {item id: trade} (GET /costbook
 *  item_trades) by any of its parts, else its own field; "" when not known. */
export function libraryItemTrade(g, itemTrades = {}) {
  for (const row of [g?.material, g?.other, g?.labor]) {
    const t = row && ((itemTrades || {})[row.id] || row.trade);
    if (t) return String(t);
  }
  return "";
}

/** The trade key an Add line row's trade (`pkg`: a project work package id, or "trade:<key>") stands for; "" for none. */
export function packageTradeKey(pkg, projectPackages = []) {
  const id = String(pkg || "");
  if (!id) return "";
  if (id.startsWith("trade:")) return id.slice("trade:".length);
  const p = (projectPackages || []).find((x) => x && x.id === id);
  return String(p?.trade || "");
}

/** What adding a library item writes (an estimate add-on): the item with its code and waste and, unless the
 *  estimator chose one part, its labor as the item's sub-line. `parts`: "both" | "material" | "labor". */
export function libraryFields(g, parts = "both") {
  const main = g.material || g.other;
  const onlyLabor = parts === "labor" || !main;
  const base = { name: g.name, unit: g.unit || "ea", ...(g.code ? { code: g.code } : {}) };
  if (onlyLabor) return { ...base, unit_cost: g.labor?.unit_cost ?? null, section: "labor", ...(g.labor?.id ? { cost_item_ref: g.labor.id } : {}),
    ...(g.hours != null ? { hours_per_unit: g.hours } : {}) };
  const fields = { ...base, unit_cost: main.unit_cost, section: sectionOf(main), ...(main.id ? { cost_item_ref: main.id } : {}), ...(g.waste ? { waste_pct: g.waste } : {}) };
  if (parts === "both" && g.labor) Object.assign(fields, { with_labor: true, labor_unit_cost: g.labor.unit_cost,
    ...(g.labor.id ? { labor_cost_item_ref: g.labor.id } : {}), ...(g.hours != null ? { labor_hours_per_unit: g.hours } : {}) });
  return fields;
}

// ── which project override a typed unit price writes (unchanged from the old grid) ───────────────────────────────
export function rateKind(row, pricingMethod) {
  if (row.addon || row.by_owner || row.by_others || row.responsibility_pending) return null;
  if (row.role === "labor") return "labor";
  return pricingMethod === "installed" && row.role === "finish" ? "installed" : "material";
}

/** Grid keyboard movement (#66): the next editable cell for an arrow key, or null. cells: [[el|null, …], …] by row. */
export function nextCell(rows, r, c, key) {
  const step = { ArrowDown: [1, 0], ArrowUp: [-1, 0], ArrowRight: [0, 1], ArrowLeft: [0, -1], Enter: [1, 0] }[key];
  if (!step) return null;
  const [dr, dc] = step;
  if (dc) {
    for (let cc = c + dc; cc >= 0 && cc < (rows[r] || []).length; cc += dc) if (rows[r][cc]) return [r, cc];
    return null;
  }
  for (let rr = r + dr; rr >= 0 && rr < rows.length; rr += dr) if (rows[rr]?.[c]) return [rr, c];
  return null;
}

// ── a typed price that cannot be right (e2e3 #57: a click appended "129,510" to $1.85/sf and the bid read $905M) ────
/**
 * The question to ask before a typed unit cost lands, or null. Against the line's reference price (its library price,
 * else the price it had): more than 10× or under a tenth of it. Without a reference (a placeholder line): a figure that
 * alone makes the estimate more than 5× what it was.
 * @returns {null | { kind: "ratio" | "jump", ref?: number, refSource?: "library" | "previous", ratio: number, before?: number, after?: number }}
 */
export function priceSanity({ value, library = null, previous = null, qty = null, lineAmount = 0, total = 0 } = {}) {
  const v = Number(value);
  if (!Number.isFinite(v) || v <= 0) return null;
  const lib = library == null ? NaN : Number(library), prev = previous == null ? NaN : Number(previous);
  const ref = lib > 0 ? lib : prev > 0 ? prev : null;
  if (ref != null) {
    const ratio = v / ref;
    if (ratio > 10 || ratio < 0.1) return { kind: "ratio", ref, refSource: ref === lib ? "library" : "previous", ratio };
    return null;
  }
  const q = Number(qty), t = Number(total);
  if (!(q > 0) || !(t > 0)) return null;
  const after = t - (Number(lineAmount) || 0) + q * v;
  return after > 5 * t ? { kind: "jump", ratio: after / t, before: t, after } : null;
}

/**
 * Lines whose own amount is more than 5× everything else on the estimate together — the shape of a mistyped price
 * that slipped through (only with at least three priced lines: a one-line bid is not an outlier). Map id → times.
 * An entry may carry its line ([id, amount, { unit, unit_price }]): then a big line is only flagged when its PRICE is
 * out of line too, like with like (live test #50: a correct LVT line kept "6× the rest" because a flooring bid's floor
 * is most of its money). Against the other lines priced per the same unit, more than 100× their median unit price;
 * with none to compare, a price per sf, lf or cf no one bids (OUTLIER_CEILING). A count has no ceiling: without a
 * same-unit peer, its size alone still asks.
 */
export const OUTLIER_CEILING = { area: 500, length: 500, volume: 200 };   // per sf, lf, cf
const median = (xs) => { const v = [...xs].sort((a, b) => a - b); const m = v.length >> 1; return v.length % 2 ? v[m] : (v[m - 1] + v[m]) / 2; };
export function outlierLines(amounts) {
  const list = [...(amounts || [])].filter(([, a]) => Number(a) > 0);
  const out = new Map();
  if (list.length < 3) return out;
  const sum = list.reduce((n, [, a]) => n + Number(a), 0);
  const unitOf = (row) => String(row?.unit || "").trim().toLowerCase();
  const priceOf = (row) => Number(row?.unit_price);
  const priceOff = (id, row) => {
    const u = unitOf(row), p = priceOf(row);
    if (!(p > 0)) return true;
    const peers = list.filter(([pid, , r]) => pid !== id && r && unitOf(r) === u && priceOf(r) > 0).map(([, , r]) => priceOf(r));
    if (peers.length) return p > 100 * median(peers);
    const ceiling = OUTLIER_CEILING[UNIT_KIND[u]?.[0]];
    return ceiling == null ? true : p / (UNIT_KIND[u]?.[1] || 1) > ceiling;
  };
  for (const [id, a, row] of list) {
    const rest = sum - Number(a);
    if (rest > 0 && Number(a) > 5 * rest && (!row || priceOff(id, row))) out.set(id, Number(a) / rest);
  }
  return out;
}

// ── an absolute plausibility bound (live test 81: 99,999,999,999 SF went in without a word and the bid read $473M) ────
// priceSanity and outlierLines compare a figure with the line's own references and the rest of the estimate; these are
// fixed bounds no one line of a bid passes, so a figure past them asks first even on a line with nothing to compare to.
// In base units of UNIT_KIND (sf, lf, cf, ea); a unit not listed there gets the "other" bound.
export const PLAUSIBLE_QTY = { area: 10_000_000, length: 1_000_000, volume: 27_000_000, count: 1_000_000, other: 10_000_000 };
export const PLAUSIBLE_RATE = { area: 10_000, length: 10_000, volume: 10_000, count: 10_000_000, other: 100_000_000 };
export const PLAUSIBLE_LINE = 100_000_000;   // one line's amount
// a metric Estimate's units (lib/units.js metricLine), in the base units of UNIT_KIND, for these bounds only
const METRIC_KIND = { "m²": ["area", 1 / 0.09290304], m: ["length", 1 / 0.3048], "m³": ["volume", 1 / 0.3048 ** 3] };
const kindOf = (unit) => { const u = String(unit || "").trim().toLowerCase(); return UNIT_KIND[u] || METRIC_KIND[u] || ["other", 1]; };

/**
 * The question to ask before a typed quantity lands, or null: a 0 (the line comes to nothing), more than any one line
 * measures in its unit, or — with the line's unit cost — a line amount past PLAUSIBLE_LINE.
 * @returns {null | { kind: "zero" } | { kind: "huge", limit: number, unit: string } | { kind: "amount", amount: number, limit: number }}
 */
export function quantitySanity({ value, unit = "", price = null } = {}) {
  const v = Number(value);
  if (value == null || value === "" || !Number.isFinite(v) || v < 0) return null;   // blank / refused figures are not asked about
  if (v === 0) return { kind: "zero" };
  const [kind, factor] = kindOf(unit);
  const limit = PLAUSIBLE_QTY[kind] / factor;
  if (v > limit) return { kind: "huge", limit, unit: String(unit || "") };
  const p = Number(price);
  if (price != null && p > 0 && v * p > PLAUSIBLE_LINE) return { kind: "amount", amount: v * p, limit: PLAUSIBLE_LINE };
  return null;
}

/** The one rule a typed quantity follows, in a line's quantity cell and in the Add-a-line row alike (tester W4: "-5",
 *  "abc" or "1e9" stayed in the cell, the add row took what the cell asks about): null (blank, or a finite figure of 0
 *  or more: quantitySanity asks about 0 and huge ones), "negative", or "format" (letters, "1e9": not one clear number). */
export const typedQtyRefusal = (v) => (v == null ? null : !Number.isFinite(v) ? "format" : v < 0 ? "negative" : null);
/** What a refused quantity says under its box. */
export const qtyRefusalText = (kind) => (kind === "format"
  ? tx("Type the quantity with a decimal point (12.5) and commas only for thousands (1,250.5).")
  : tx("Enter a quantity of 0 or more."));
/** What Bid settings › Add-ons says before it saves a typed quantity or unit cost, or null to save it (tester W5: "-4"
 *  went to the server, its own error text came back and the box kept "-4"). The grid's add-on cells' words; a blank
 *  quantity counts as one, and a credit's price may be negative. */
export function addonEntryRefusal(field, text, { credit = false } = {}) {
  const v = String(text ?? "").trim() === "" ? null : parseAmountText(text);
  if (field === "qty") { const kind = typedQtyRefusal(v); return kind ? qtyRefusalText(kind) : null; }
  if (v == null) return null;
  if (!Number.isFinite(v)) return tx("Type the price with a decimal point (12.50) and commas only for thousands (1,250.50).");
  return v < 0 && !credit ? tx("Enter a price of 0 or more.") : null;
}
/** The question asked before a typed quantity lands (quantitySanity), as a confirmDialog's options, or null. The quantity
 *  cell and the Add-a-line row ask the same; the add row (`takeoff: false`) has no takeoff quantity to go back to.
 *  `qty`, `money` and `perUnit(price, unit)` print the figures as the grid does. */
export function quantityQuestion({ value, unit = "", price = null, takeoff = true, qty, money, perUnit }) {
  const q = quantitySanity({ value, unit, price });
  if (!q) return null;
  const what = `${qty(value)} ${unit}`;
  return {
    title: tx("Use {{what}}?", { what }),
    body: q.kind === "zero"
      ? (takeoff ? tx("A quantity of 0 makes this line {{money}}. To go back to the takeoff quantity, clear the cell instead.", { money: money(0) })
        : tx("A quantity of 0 makes this line {{money}}.", { money: money(0) }))
      : q.kind === "huge"
      ? tx("That is more than {{limit}} {{unit}}, more than any one line of a bid measures. Check the figure: a slip of the keyboard adds zeros.", { limit: qty(q.limit), unit })
      : tx("At {{per}} this line alone comes to {{money}}, more than {{limit}}. Check the quantity and the price.", { per: perUnit(price, unit), money: money(q.amount), limit: money(q.limit) }),
    confirmLabel: tx("Use {{what}}", { what }), cancelLabel: tx("Keep the old quantity"),
  };
}

/**
 * The absolute half of a typed unit cost's check, or null: more per unit than anything bought by that unit costs, or —
 * with the line's quantity — a line amount past PLAUSIBLE_LINE. Asked before priceSanity's comparison.
 * @returns {null | { kind: "rate", limit: number, unit: string } | { kind: "amount", amount: number, limit: number }}
 */
export function rateSanity({ value, unit = "", qty = null } = {}) {
  const v = Number(value);
  if (!Number.isFinite(v) || v <= 0) return null;
  const [kind, factor] = kindOf(unit);
  const limit = PLAUSIBLE_RATE[kind] * factor;
  if (v > limit) return { kind: "rate", limit, unit: String(unit || "") };
  const q = Number(qty);
  if (qty != null && q > 0 && v * q > PLAUSIBLE_LINE) return { kind: "amount", amount: v * q, limit: PLAUSIBLE_LINE };
  return null;
}

// A takeoff quantity re-read in another unit of the same kind (roofing trade check 2026-11-21: RF-100's 3,541.93 SF picked
// "from the takeoff", unit then changed to sq, priced 3,541.93 SQUARES — a 100× bid). null when the kinds differ.
export const UNIT_KIND = { sf: ["area", 1], sq: ["area", 100], sy: ["area", 9], lf: ["length", 1], ft: ["length", 1], cf: ["volume", 1], cy: ["volume", 27], ea: ["count", 1] };
export function takeoffQtyInUnit(qty, fromUnit, toUnit) {
  const a = UNIT_KIND[String(fromUnit || "").trim().toLowerCase()], b = UNIT_KIND[String(toUnit || "").trim().toLowerCase()];
  if (!a || !b || a[0] !== b[0] || !Number.isFinite(Number(qty))) return null;
  return Math.round((Number(qty) * a[1] / b[1]) * 100) / 100;
}


/** The units a takeoff quantity in `unit` converts to, in words: "sf, sq or sy". */
export function unitsFor(unit) {
  const kind = UNIT_KIND[String(unit || "").trim().toLowerCase()]?.[0];
  const all = Object.keys(UNIT_KIND).filter((u) => UNIT_KIND[u][0] === kind);
  return all.length > 1 ? `${all.slice(0, -1).join(", ")} or ${all.at(-1)}` : all[0] || String(unit || "");
}

// ── how much of the estimate is priced (docs/library-import/design.md §3) ─────────────────────────────────────────
// A line needs a price unless someone else supplies it (owner or others), who supplies it is still undecided, or its
// quantity is zero. It is priced when it has a unit price that is not the $1 placeholder, a sample rate or a price still
// waiting on a product choice. { priced, total, pct }: pct is a whole number and reads 100 only when every line is priced.
export const needsAPrice = (row) => !isFurnishedByOthers(row) && !row.responsibility_pending && !(row.qty != null && Number(row.qty) === 0);
export const hasRealPrice = (row) => row.unit_price != null && row.matched_by !== "stub" && row.matched_by !== "sample_unpriced"
  && !row.sample_price && !row.price_tbd && row.matched_by !== "choose_item";
// A line with a real price but no quantity (none, or 0) is counted and is not priced yet: it carries no amount (R6).
export const lineDone = (row) => hasRealPrice(row) && !lineNeedsQty(row);
const isLabor = (row) => row.role === "labor" || row.cost_category === "labor";
const laborPriced = (row) => isLabor(row) && (row.matched_by === "override" || (row.extended != null && Number(row.extended) !== 0 && row.matched_by !== "stub"));
// A line left out of the bid because who supplies it is not set (the server's responsibility_pending: its package cannot
// supply its trade) carries no price: it is counted and never priced, `unresolved` says how many (trades tester
// 2026-12-16: F-1 out of the bid beside "100% priced").
export function pricedShare(lines = []) {
  const counted = (lines || []).filter((row) => needsAPrice(row) || row.responsibility_pending || (hasRealPrice(row) && lineNeedsQty(row)));
  const priced = counted.filter((row) => !row.responsibility_pending && lineDone(row)).length;
  const total = counted.length;
  const unresolved = counted.filter((row) => row.responsibility_pending).length;
  const pct = !total ? 0 : priced === total ? 100 : Math.min(99, Math.floor((priced / total) * 100));
  return { priced, total, pct, unresolved };
}

/** The priced material lines whose condition carries no labor cost (no labor line, or one at $0 or unpriced):
 *  { laborMissing, material }. "100% priced" read as a finished bid while 8 of 10 lines had no labor (live test
 *  2026-12-15, item 35b). Installed prices carry their labor; an owner-furnished or others' line is not priced material. */
export function laborShare(lines = []) {
  const key = (row) => row.scope_item_ref || row.finish_tag || "";
  const withLabor = new Set((lines || []).filter(laborPriced).map(key).filter(Boolean));
  const material = (lines || []).filter((row) => !isLabor(row) && lineDone(row) && !row.installed && !isFurnishedByOthers(row)
    && !row.by_owner && key(row));
  return { laborMissing: material.filter((row) => !withLabor.has(key(row))).length, material: material.length };
}

/** The "% priced" chip's words: what is priced, and the labor still missing beside it ("100% priced" with no labor on
 *  8 of 10 lines read as done). */
export function pricedShareWords(share, labor = null) {
  if (!share) return "";
  share = { ...share, ...(labor || {}) };
  const words = share.laborMissing
    ? tx("{{pct}}% priced · labor missing on {{n}} of {{m}} material lines", { pct: share.pct, n: share.laborMissing, m: share.material })
    : tx("{{pct}}% priced", { pct: share.pct });
  return share.unresolved ? `${words} · ${notInBidWords(share.unresolved)}` : words;
}

/** A line left out of the bid because who supplies it is not set, in words: "1 line not in the bid: who supplies it is
 *  not set". */
export function notInBidWords(n = 0) {
  return !n ? "" : n === 1 ? tx("1 line not in the bid: who supplies it is not set") : tx("{{n}} lines not in the bid: who supplies them is not set", { n });
}

// Unassigned work is held out of the bid even when someone typed a rate.
export const hasUnassignedWork = (rows) => rows.some(r => r?.unassigned && !isFurnishedByOthers(r)
  && (r.qty == null || Number(r.qty) !== 0));

/** Why a line carries no money yet, ONE answer for the Estimate totals bar, the proposal pre-flight and the priced pill:
 *  "no_price" (no unit price, or no amount though it has a quantity), "no_qty" (it has a price but nothing measured:
 *  live test #47, WALL-1 at $1.10/lf with no quantity read "still needs a price" beside "100% priced"), "no_owner" (left
 *  out of the bid because who supplies it is not set: trades tester 2026-12-16, "Every line has a quantity and a price"
 *  beside it) or null (it has an amount, is at the $1 placeholder — counted on its own — or someone else supplies it). */
export function lineAmountGap(row) {
  if (row?.responsibility_pending && !isFurnishedByOthers(row)) return "no_owner";
  // floor held under UNASSIGNED FLOOR is in no total and blocks the bid as unassigned (backend pricing.is_unassigned_tag),
  // never "without a price": the readiness check and the Bid total read it the same way (live test 2026-12-15, item 33)
  if (!row || isFurnishedByOthers(row) || row.responsibility_pending || row.unassigned || row.matched_by === "stub") return null;
  // no quantity first, as the line's own status says it (lineStatus "Needs quantity"): the totals bar said "2 lines have
  // no quantity" while the list it opens showed 4 "Needs quantity" lines, two of them also without a price (live test
  // 2026-12-15, item 35b). A price and no quantity is "no quantity" too, whether the amount is empty or $0.00 (R6).
  if (lineNeedsQty(row)) return "no_qty";
  if (row.unit_price == null || row.extended == null) return "no_price";
  return null;
}
/** The lines without an amount, split by why: { noPrice, noQty, noOwner }. */
export function amountGaps(lines = []) {
  let noPrice = 0, noQty = 0, noOwner = 0;
  for (const row of lines || []) {
    const g = lineAmountGap(row);
    if (g === "no_price") noPrice++; else if (g === "no_qty") noQty++; else if (g === "no_owner") noOwner++;
  }
  return { noPrice, noQty, noOwner };
}
/** What the Bid total card shows: "loading" until the priced result for the model on screen has arrived (R3: every
 *  load printed $0.00 for half a second, the empty-estimate figure, before the real total), then "empty" (nothing
 *  measured: $0.00), "draft" (Not priced · draft $X) or "total". A pricing that failed is not loading: its error and
 *  Retry are shown, the figures as "—". `hasRows`: the model holds lines (lib/projectWorkspace.js hasEstimateRows). */
export function bidTotalShows({ rows = 0, needs = 0, current = false, pricedBusy = false, priceError = "", hasRows = false } = {}) {
  if (!current && !priceError && (pricedBusy || hasRows || rows > 0)) return "loading";
  if (!rows) return "empty";
  return needs ? "draft" : "total";
}

/** The words for those counts: "1 line without a price · 1 line has no quantity" ("" when there are none). */
export function amountGapWords({ noPrice = 0, noQty = 0, noOwner = 0 } = {}) {
  return [noPrice && (noPrice === 1 ? tx("1 line without a price") : tx("{{n}} lines without a price", { n: noPrice })),
    noQty && (noQty === 1 ? tx("1 line has no quantity") : tx("{{n}} lines have no quantity", { n: noQty })),
    notInBidWords(noOwner)].filter(Boolean).join(" · ");
}

/** The Estimate totals bar's words for the lines with no amount: those still needing a price ($1 placeholders included)
 *  and those with a price but no quantity, never one said as the other. */
export function needWords(priceN = 0, qtyN = 0, ownerN = 0) {
  return [priceN && (priceN === 1 ? tx("1 line still needs a price") : tx("{{n}} lines still need a price", { n: priceN })),
    qtyN && (qtyN === 1 ? tx("1 line has no quantity") : tx("{{n}} lines have no quantity", { n: qtyN })),
    notInBidWords(ownerN)].filter(Boolean).join(" · ");
}

/** A line with no real price yet, the lines a typed price fills in and remembers. */
export const lineNeedsPrice = (row) => needsAPrice(row) && !hasRealPrice(row);

/** One price per pasted line (a column copied from a spreadsheet): a number, or null for a blank or unreadable line. A
 *  tab-separated line takes its first cell. A single trailing newline is the column's end, not an empty line. */
export function parsePastedPrices(text, parse = parseAmountText) {
  const lines = String(text ?? "").replace(/\r\n?/g, "\n").replace(/\n$/, "").split("\n");
  return lines.map((line) => {
    const cell = line.split("\t")[0].trim();
    if (!cell) return null;
    const n = parse(cell);
    return Number.isFinite(n) && n > 0 ? n : null;
  });
}

/** The body for api.rememberPrice after a price is typed on a line: its label, unit and cost, material or labor. */
export function rememberBody(row, kind, value, projectId = "", label = "") {
  if (!row || !(value > 0)) return null;
  // a line that is only its schedule tag ("E1") is saved under the schedule row's words: a tag names another thing on the
  // next job, the words find the same thing there (backend/schedule_assemblies.py matches rows by them)
  const name = row.schedule_text && row.item === row.finish_tag && !row.cost_item_ref ? row.schedule_text : row.item;
  // a line with no unit prices as a lump sum ("$4.00 / ls"): the Library gets that same unit, never a silent EA (retest 14)
  const body = { name, unit: lineUnit(row.unit), unit_cost: value, category: kind === "labor" ? "labor" : "material" };
  if (projectId) body.project_id = projectId;
  if (row.cost_item_ref) body.item_id = row.cost_item_ref;
  if (label) body.label = label;
  return body;
}

/** Why a price typed on a line is not sent to the Library, or null: the line has no unit of its own (it prices as a lump
 *  sum) while the Library item of its name is priced per a real unit (SF), which a lump sum does not convert to. →
 *  { reason: "no_unit", unit } (retest 14: a red "not saved to the Library (per SF; a price per EA does not convert)"). */
export function rememberSkip(row, kind, book) {
  if (!row || String(row.unit ?? "").trim()) return null;
  const n = (s) => String(s || "").trim().toLowerCase().replace(/\s+/g, " ");
  const labor = kind === "labor";
  const ref = row.cost_item_ref;
  const item = (book?.items || []).find((i) => (ref && (i.id === ref || (i.code && i.code === ref)))
    || (n(i.name) === n(row.item) && (i.category === "labor") === labor));
  const unit = n(item?.unit);
  return unit && unit !== "ls" ? { reason: "no_unit", unit } : null;
}

/** The Library item a line is priced from: by its cost_item_ref (id or code), else the item of the same name and unit
 *  (a labor line to the labor item). null when the book has none. */
export function bookItemFor(row, book) {
  const items = book?.items || [];
  if (!row || !items.length) return null;
  const n = (s) => String(s || "").trim().toLowerCase().replace(/\s+/g, " ");
  const ref = row.cost_item_ref;
  if (ref) { const hit = items.find((i) => i.id === ref || (i.code && i.code === ref)); if (hit) return hit; }
  const labor = row.role === "labor";
  return items.find((i) => n(i.name) === n(row.item) && n(i.unit) === n(row.unit) && ((i.category === "labor") === labor)) || null;
}

// ── where a line's price came from, in words (never a field name) ───────────────────────────────────────────────────
// The server words most sources itself (library_source: backend estimate_matching.match_reason); the rest are its internal
// keys (matched_by), mapped here. A key that is not known says nothing rather than itself.
const SOURCE_WORDS = () => ({
  override: tx("Your price"), addon: tx("Typed or picked on this estimate"), addon_unpriced: tx("Added to this estimate, no price yet"),
  productivity: tx("Company production rate"), costbook_ref: tx("Company cost item"), costbook: tx("Company cost item"), item: tx("Price list row"),
  project_material: tx("Project material price"), stub: tx("Placeholder, no price source has this item"), unmatched: tx("No price source has this item"),
  feed_unit_mismatch: tx("No price source has this item"), tbd: tx("Product not chosen yet"), scope_unresolved: tx("Who supplies this is not set"),
  by_owner: tx("Owner supplies this"), by_others: tx("Supplied by others"), installed: tx("Installed price per unit"), installed_included: tx("Included in the installed price"),
  choose_item: tx("No labor item chosen"), sample_unpriced: tx("Sample prices only, no price of yours"), subcontract_quote: tx("Subcontract quote"),
  subcontract_unselected: tx("Subcontract not chosen yet"),
});
const looksLikeKey = (text) => /^[a-z0-9_:]+$/.test(String(text || ""));
export function priceSourceWords(row) {
  const said = String(row?.library_source || "").trim();
  if (said && !looksLikeKey(said)) return said;
  const key = String(row?.matched_by || said || "");
  if (!key) return "";
  if (key.startsWith("product:")) return tx("Price list row for the specified product");
  if (key.startsWith("equipment")) return tx("Company equipment rate");
  return SOURCE_WORDS()[key] || "";
}
