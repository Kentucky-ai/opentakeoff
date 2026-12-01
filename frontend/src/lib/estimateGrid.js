// The estimate grid's arithmetic and words (UI rewrite 2026-10-30, audit #30, #34, #35, #36, #65, #68). Pure — no
// React, no fetches — so scripts/test_estimate_grid.mjs pins every number the Estimate tab shows. Every dollar here
// comes from the priced estimate (backend pricing.price_model); nothing is re-priced in the browser.

import { formatUnitMoney } from "./displayFormat.js";
import { tx } from "../i18n/index.js";

const CATEGORIES = ["material", "labor", "equipment", "subcontract", "other", "travel"];

// ── line state, in plain words (#68) ───────────────────────────────────────────────────────────────────────────────
// { label, tone, attention }: tone "warn" needs the estimator, "muted" is informational, "" is fine. `pending` is the
// line's waiting-suggestions entry (lib/estimateReviewQueue.js), when it has one.
export function lineStatus(row, { pending = null, current = true } = {}) {
  if (row.responsibility_pending) return { label: tx("Who supplies? — choose"), tone: "warn", attention: true };
  if (row.by_others) return { label: tx("Supplied by others"), tone: "muted", attention: false };
  if (row.by_owner) return { label: tx("Owner supplies"), tone: "muted", attention: false };
  if ((row.needs_qty || row.qty == null) && pending?.count) return { label: tx("Waiting for review"), tone: "warn", attention: true, review: true };
  // measured on the canvas but its condition prices nothing yet: the quantity is there, the build-up is not (trade check
  // 2026-11-21: a measured 194.67 SF accent wall read "Needs quantity" and offered "Add qty")
  if ((row.needs_qty || row.qty == null) && /measured, but it has no build-up/.test(row.quantity_path?.rationale || row.rationale || ""))
    return { label: tx("Measured — choose Price with on the canvas"), tone: "warn", attention: true };
  if (row.needs_qty || row.qty == null) return { label: tx("Needs quantity"), tone: "warn", attention: true };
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
    const key = row.finish_tag || (row.addon ? "Add-ons" : String(row.id || "").startsWith("SUB") ? "Subcontracts" : "Project costs");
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
/** A unit cost in a grid cell, grouped like every other figure: 1,850.00, 0.125 (a typed "1,850" reads back the same). */
export const rateCellText = (v) => (v == null || v === "" || !Number.isFinite(Number(v)) ? ""
  : shownRate(v).toLocaleString("en-US", { minimumFractionDigits: ratePlaces(v), maximumFractionDigits: ratePlaces(v) }));
// q (2 dp) × r (the unit cost at full precision) to the cent, rounded once: the engine's line_amount (backend markup.py).
// The unit cost the grid prints (2 to 4 places) is display only; the amount is not figured from it.
function productCents(q, r) {
  return roundHalf(roundHalf(q * 100) * r);
}
/**
 * A line as printed: { qty, rate, amount } — amount = the printed qty × the rate at full precision, to the cent; null when the line carries no
 * money (supplied by others or the owner, or unpriced). A line with no quantity or rate keeps the engine's amount.
 */
export function shownLine(row) {
  const qty = shownQty(row?.qty), rate = shownRate(row?.unit_price);
  if (row?.extended == null || isFurnishedByOthers(row)) return { qty, rate, amount: null };
  if (qty == null || rate == null) return { qty, rate, amount: toCents(row.extended) / 100 };
  return { qty, rate, amount: productCents(qty, Number(row.unit_price)) / 100 };   // the rate as it is, not as it prints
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

/** The library's items matching `q` (code, name, vendor), best first. `items` are libraryItems(). */
export function libraryMatches(items = [], q = "", limit = 8) {
  const s = q.trim().toLowerCase();
  if (!s) return [];
  const scored = [];
  for (const it of items || []) {
    const name = String(it.name || "").toLowerCase();
    if (!name) continue;
    const code = String(it.code || "").toLowerCase();
    const at = name.indexOf(s);
    const hay = `${code} ${name} ${it.vendor || ""}`.toLowerCase();
    if (at < 0 && !(code && code.startsWith(s)) && !s.split(/\s+/).every((w) => hay.includes(w))) continue;
    scored.push([code && code === s ? 0 : at === 0 || (code && code.startsWith(s)) ? 1 : at > 0 ? 2 : 3, name.length, it]);
  }
  return scored.sort((a, b) => a[0] - b[0] || a[1] - b[1]).slice(0, limit).map((x) => x[2]);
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
 */
export function outlierLines(amounts) {
  const list = [...(amounts || [])].filter(([, a]) => Number(a) > 0);
  const out = new Map();
  if (list.length < 3) return out;
  const sum = list.reduce((n, [, a]) => n + Number(a), 0);
  for (const [id, a] of list) {
    const rest = sum - Number(a);
    if (rest > 0 && Number(a) > 5 * rest) out.set(id, Number(a) / rest);
  }
  return out;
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
