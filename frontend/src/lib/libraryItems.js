// The Library's items grid (docs/ui-rewrite/redesign-v2.md §3.1), pure so scripts/test_library_items.mjs pins it:
// one row per product (a material item with its labor twin — one price-list row imports as two costbook items, audit
// #10), facets, saved views, search, staged edits → reviewed grid changes, and the impact of a change.

const lower = (v) => String(v ?? "").trim().toLowerCase();
const DAY = 86400000;
import { normalizeAmountText, parseAmountText } from "./numericInput.js";
import { tx, appLocale } from "../i18n/index.js";
import { priceAge } from "./priceAge.js";
import { priceSanity, rateSanity } from "./estimateGrid.js";

/** An item's unit as its labels print it ("Material / SF", "1 SF covers"); an item with no unit says "unit", never
 *  "UNIT" (tester: "Material / UNIT", "1 UNIT covers"). */
export const unitWord = (unit) => (String(unit || "").trim() ? String(unit).trim().toUpperCase() : tx("unit"));

export const RECENT_DAYS = 14;

const TYPE_LABEL = { material: tx("Material"), labor: tx("Labor"), equipment: tx("Equipment"), subcontract: tx("Subcontract"), other: tx("Other"), travel: tx("Travel") };
// the Cost type a row files under, in the app's language ("Material + labor" / "Material + Lohnkosten")
export const typeLabel = (row) => (row.primary?.category === "labor" ? TYPE_LABEL.labor
  : row.labor ? tx("{{type}} + labor", { type: TYPE_LABEL[row.primary?.category] || TYPE_LABEL.material }) : TYPE_LABEL[row.primary?.category] || TYPE_LABEL.material);

/** The cost code row an item names (by id, or by its code as an older import wrote it), else null. */
export function itemCode(item, codes = []) {
  const ref = item?.cost_code;
  if (!ref) return null;
  return (codes || []).find((c) => c.id === ref) || (codes || []).find((c) => c.code && lower(c.code) === lower(ref)) || null;
}

/** The trade an item belongs to, as the Library shows it: the server's answer (costbook.item_trade: its cost code's
 *  trade, else the trade stored on it), else its cost code's trade, else the trade stored on the item (a catalog id,
 *  shown as its label when the catalog is known). A Library drop saves the trade on the item, often with no cost code:
 *  reading the cost code alone showed "None" for doors, mechanical and flooring items (R7). */
export function itemTrade(item, codes = [], trades = []) {
  if (!item) return "";
  if (item.trade_label) return item.trade_label;
  const code = itemCode(item, codes);
  if (code?.trade) return code.trade;
  const stored = String(item.trade || "").trim();
  if (!stored) return "";
  const hit = (trades || []).find((t) => [t.id, t.label, ...(t.aliases || [])].some((v) => lower(v) === lower(stored)));
  return hit?.label || stored.charAt(0).toUpperCase() + stored.slice(1);
}

/** Status words for a product row: needs price, sample, changed (recently), priced. */
// A price under one cent ($0.00, or $0.004) is not a price until someone says it is (W9: "All priced" over $0.00 items).
// The import asks the same thing ("Price is zero: It really is free", backend library_drop zero_price; an imported 0 is
// "intentionally free", costbook). The answer is kept as this tag on the item (backend costbook_review.CONFIRMED_TAG):
// an import's explicit 0 gets it, the Library's own "It really is free" / "The price is right" gives it, and any later
// change of the price takes it away.
export const CONFIRMED_TAG = "price confirmed";
/** A typed price the Library asks about before saving: "free" for 0, "subcent" for more than 0 and under a cent, else
 *  null (a real price, or a blank: no price at all). */
export function needsConfirming(value) {
  if (value == null || String(value).trim() === "") return null;
  const n = typeof value === "number" ? value : parseAmountText(value);
  if (n == null || !Number.isFinite(n)) return null;
  return n === 0 ? "free" : n > 0 && n < 0.01 ? "subcent" : null;
}

export function rowStatuses(row, now = Date.now()) {
  const out = [];
  const confirmed = new Set(row.confirmed || []);
  // a labor part priced from hours × its class's loaded rate is priced (hour_rate, from the library summary); a price
  // under a cent only once confirmed
  const priced = (it) => it && ((it.unit_cost != null && it.unit_cost !== "" && (!needsConfirming(it.unit_cost) || confirmed.has(it.id)))
    || it.hour_rate != null);
  // a priced material whose labor twin has no rate yet needs a labor rate, not a price (tester 2026-12-15: a drop's 26
  // doors with install hours read "26 to price" although every door had its price; the rate is the person's to choose)
  if (!priced(row.primary)) out.push("needs");
  else if (row.labor && !priced(row.labor)) out.push("labor_rate");
  if (row.tags.includes("sample")) out.push("sample");
  if (row.updated && now - Date.parse(row.updated) < RECENT_DAYS * DAY) out.push("changed");
  if (!out.some((s) => s === "needs" || s === "sample" || s === "labor_rate")) out.push("priced");
  return out;
}
export const STATUS_LABEL = { priced: tx("Priced"), needs: tx("Needs price"), labor_rate: tx("Needs a labor rate"), sample: tx("Sample price"), changed: tx("Changed recently") };

/** laborTwin (lib/assemblies.js) over an index, so a 20,000-row library groups in one pass: same code, else the same
 *  name or "<name> labor". */
export function twinIndex(items = []) {
  const byCode = new Map(), byName = new Map();
  for (const x of items) {
    if (x.category !== "labor") continue;
    if (x.code && !byCode.has(lower(x.code))) byCode.set(lower(x.code), x);
    if (!byName.has(lower(x.name))) byName.set(lower(x.name), x);
  }
  return (item) => {
    if (!item || item.category === "labor") return null;
    const hit = (item.code && byCode.get(lower(item.code))) || byName.get(lower(item.name)) || byName.get(lower(`${item.name} labor`));
    return hit && hit.id !== item.id ? hit : null;
  };
}

/**
 * Cost items → product rows: every non-labor item with the labor item that goes with it (same code, else name), and
 * every labor item no material item carries on its own row.
 * { key, primary, labor, code, name, unit, aliases, vendor, cost_code, trade, waste, hours, updated, tags, statuses, ids }
 */
export function productRows(items = [], { tags = {}, codes = [], trades = [], now = Date.now() } = {}) {
  const twins = twinIndex(items);
  const carried = new Set(), twinOf = new Map();
  for (const item of items) {
    const twin = twins(item);
    if (twin && !carried.has(twin.id)) { carried.add(twin.id); twinOf.set(item.id, twin); }
  }
  const rows = [];
  for (const item of items) {
    if (item.category === "labor" && carried.has(item.id)) continue;
    const labor = twinOf.get(item.id) || null;
    const both = [item, labor].filter(Boolean);
    const updated = both.map((x) => x.price_updated_at).filter(Boolean).sort().at(-1) || "";
    const row = {
      key: item.id, primary: item, labor, code: item.code || "", name: item.name || "", unit: item.unit || "",
      aliases: [...new Set(both.flatMap((x) => x.aliases || []))], vendor: item.vendor || labor?.vendor || "",
      cost_code: item.cost_code || labor?.cost_code || "", trade: itemTrade(item, codes, trades) || itemTrade(labor, codes, trades),
      waste: item.category === "labor" ? null : item.suggested_waste ?? null,
      hours: itemHours(item, labor),
      updated, tags: [...new Set(both.flatMap((x) => tags[x.id] || []))], ids: both.map((x) => x.id),
      confirmed: both.filter((x) => (tags[x.id] || []).includes(CONFIRMED_TAG)).map((x) => x.id),
    };
    row.type = typeLabel(row);
    // where the price came from and how old it is (items imported or typed since the drop box carry a source)
    row.age = priceAge(item.source || !labor?.source ? item : labor, now);
    row.statuses = rowStatuses(row, now);
    rows.push(row);
  }
  return rows.sort((a, b) => (a.code || "￿").localeCompare(b.code || "￿") || a.name.localeCompare(b.name));
}

/** An item's labor hours per unit: its labor twin's (where the Library keeps install hours, and what prices them),
 *  else a labor item's own. A material item with no twin that still carries hours from an older import shows them too
 *  (bug 38: "Labor hours / EA: not set" over a stored 1.5 h); saving it in the inspector moves them onto a labor twin. */
export function itemHours(item, labor = null) {
  const own = (labor || (item?.category === "labor" ? item : null))?.hours_per_unit;
  if (own != null && own !== "") return own;
  return !labor && item && item.category !== "labor" && item.hours_per_unit != null && item.hours_per_unit !== "" ? item.hours_per_unit : null;
}

/** The item inspector's form over a product row (its material item and labor twin edited together). */
export function inspectorDraft(row, codes = []) {
  const p = row?.primary || {}, l = row?.labor || (p.category === "labor" ? p : null);
  const hours = row ? itemHours(p, row.labor || null) : null;
  return {
    name: p.name || "", code: p.code || "", unit: p.unit || "", category: p.category || "material",
    material: p.category === "labor" ? "" : p.unit_cost ?? "", labor: l?.unit_cost ?? "", hours: hours ?? "",
    waste: p.category === "labor" ? "" : p.suggested_waste ?? "", vendor: p.vendor || "", cost_code: itemCode(p, codes)?.id || p.cost_code || "", trade: row?.trade || "",
    coverage: p.coverage ?? "", aliases: (p.aliases || []).join(", "), taxable: p.taxable !== false,
  };
}

export const material = (row) => (row.primary?.category === "labor" ? null : row.primary?.unit_cost ?? null);
export const laborCost = (row) => (row.primary?.category === "labor" ? row.primary.unit_cost ?? null : row.labor?.unit_cost ?? null);
/** A labor part priced from hours × its labor class's (or crew's) loaded rate: that derived rate, else null. */
export const hourRate = (row) => ((row.primary?.category === "labor" ? row.primary : row.labor)?.hour_rate ?? null);
/** The labor rate a row's labor part prices at when it has no typed price: hours × its class's loaded rate, else null.
 *  The grid and the inspector both say it ("$63.22 from hours"), never "no labor" (retest 5). */
export const laborFromHours = (row) => (row && laborCost(row) == null ? hourRate(row) : null);

// ── facets and search ──────────────────────────────────────────────────────────────────────────────────────────────
export const FACETS = [["trade", tx("Trade")], ["type", tx("Cost type")], ["cost_code", tx("Cost code")], ["vendor", tx("Supplier")], ["status", tx("Status")], ["tag", tx("Tags")]];

function facetValues(row, facet) {
  if (facet === "status") return row.statuses;
  if (facet === "tag") return row.tags;
  if (facet === "type") return [row.type];
  return [row[facet] || ""];
}

/** For each facet: [[value, count]] over `rows`, values sorted, the blank value last (shown as "None"). */
export function facetCounts(rows) {
  const out = {};
  for (const [facet] of FACETS) {
    const counts = new Map();
    for (const row of rows) for (const v of facetValues(row, facet)) counts.set(v, (counts.get(v) || 0) + 1);
    out[facet] = [...counts].sort((a, b) => (a[0] === "") - (b[0] === "") || String(a[0]).localeCompare(String(b[0])));
  }
  return out;
}

/** Search code, name, aliases and supplier; facets AND across facets, OR within one. */
export function filterRows(rows, { query = "", facets = {} } = {}) {
  const words = lower(query).split(/\s+/).filter(Boolean);
  return rows.filter((row) => {
    for (const [facet, picked] of Object.entries(facets)) {
      const want = picked instanceof Set ? picked : new Set(picked || []);
      if (want.size && !facetValues(row, facet).some((v) => want.has(v))) return false;
    }
    if (!words.length) return true;
    const hay = lower([row.code, row.name, row.vendor, ...row.aliases].join(" "));
    return words.every((w) => hay.includes(w));
  });
}

// ── sorting by a column header (retest 8) ──────────────────────────────────────────────────────────────────────────
export const SORTABLE = ["code", "name", "unit", "material", "labor", "waste", "vendor", "updated", "used"];
/** "material:desc" → { by: "material", dir: "desc" }; anything else → null (the Library's own order). */
export function parseSort(text) {
  const [by, dir = "asc"] = String(text || "").split(":");
  return SORTABLE.includes(by) && (dir === "asc" || dir === "desc") ? { by, dir } : null;
}
/** The next sort a header click asks for: ascending, then descending, then back to the Library's own order. */
export function nextSort(sort, by) {
  if (sort?.by !== by) return `${by}:asc`;
  return sort.dir === "asc" ? `${by}:desc` : "";
}
/** The aria-sort a column's header carries. */
export const ariaSort = (sort, by) => (sort?.by === by ? (sort.dir === "asc" ? "ascending" : "descending") : "none");
function sortValue(row, by, usedCount) {
  if (by === "labor") return laborCost(row) ?? hourRate(row);
  if (by === "updated") return row.age?.asOf || null;
  if (by === "used") return usedCount ? usedCount(row) : null;
  const v = cellValue(row, by);
  return v === "" ? null : v;
}
/** Rows ordered by one column; blanks last in either direction, ties in the Library's own order. */
export function sortRows(rows, sort, { usedCount } = {}) {
  if (!sort) return rows;
  const sign = sort.dir === "desc" ? -1 : 1;
  const keyed = rows.map((row, i) => ({ row, i, v: sortValue(row, sort.by, usedCount) }));
  keyed.sort((a, b) => {
    const blankA = a.v == null || a.v === "", blankB = b.v == null || b.v === "";
    if (blankA || blankB) return blankA === blankB ? a.i - b.i : blankA ? 1 : -1;
    const c = typeof a.v === "number" && typeof b.v === "number" ? a.v - b.v
      : String(a.v).localeCompare(String(b.v), undefined, { numeric: true, sensitivity: "base" });
    return c ? c * sign : a.i - b.i;
  });
  return keyed.map((k) => k.row);
}

// ── saved views (folders are not a thing here) ─────────────────────────────────────────────────────────────────────
export const DEFAULT_VIEWS = [
  { id: "all", name: tx("All items"), facets: {} },
  { id: "needs", name: tx("Needs price"), facets: { status: ["needs"] } },
  { id: "labor_rate", name: tx("Needs a labor rate"), facets: { status: ["labor_rate"] } },
  { id: "sample", name: tx("Sample prices"), facets: { status: ["sample"] } },
  { id: "changed", name: tx("Changed recently"), facets: { status: ["changed"] } },
];
const VIEWS_KEY = "otp.library.views.v1";
export function loadViews(storage) {
  try { const v = JSON.parse(storage?.getItem(VIEWS_KEY) || "[]"); return Array.isArray(v) ? v.filter((x) => x && x.id && x.name) : []; }
  catch { return []; }
}
export function saveViews(storage, views) {
  try { storage?.setItem(VIEWS_KEY, JSON.stringify(views)); } catch { /* per-viewer convenience only */ }
}
export const facetsToJSON = (facets) => Object.fromEntries(Object.entries(facets).map(([k, v]) => [k, [...v]]).filter(([, v]) => v.length));
export const facetsFromJSON = (facets = {}) => Object.fromEntries(Object.entries(facets).map(([k, v]) => [k, new Set(v)]));

// ── staged edits → the reviewed grid's changes ─────────────────────────────────────────────────────────────────────
// Editable columns of a product row. name / code / unit are kept the same on the labor twin, or the twin stops
// matching its material (same code, else name).
export const EDITABLE = ["code", "name", "unit", "material", "labor", "waste", "vendor", "hours"];
const SHARED = new Set(["code", "name", "unit", "cost_code"]);
const FIELD = { code: "code", name: "name", unit: "unit", vendor: "vendor", waste: "suggested_waste", hours: "hours_per_unit", cost_code: "cost_code" };

/** The value a staged cell started from. */
export function cellValue(row, column) {
  if (column === "material") return material(row);
  if (column === "labor") return laborCost(row);
  if (column === "waste") return row.waste;
  if (column === "hours") return row.hours;
  return row[column];
}

const asText = (v) => (v == null ? "" : String(v));
const NUMERIC_FIELDS = new Set(["unit_cost", "hours_per_unit", "waste", "suggested_waste"]);
// The largest figure the Library stores (backend costbook._number): a price past it is refused here, in words, before
// the server would (live test 81).
export const LIBRARY_MAX_NUMBER = 1e12;
/** Client-side checks a staged cell gets before review (the server validates again). "" = fine. */
export function cellProblem(column, value) {
  const text = String(value ?? "").trim();
  if (column === "name" && !text) return tx("A name is required.");
  if (["material", "labor", "waste", "hours"].includes(column) && text !== "") {
    const n = parseAmountText(text);
    if (!Number.isFinite(n) || n < 0) return tx("Enter a number of 0 or more.");
    if (column === "waste" && n > 100) return tx("Waste is a percentage between 0 and 100.");
    if (n > LIBRARY_MAX_NUMBER) return tx("That number is too large: the most it can be is {{max}}.", { max: LIBRARY_MAX_NUMBER.toLocaleString(appLocale()) });
  }
  return "";
}

// A Library refusal from the server in the person's words (live test 81: a huge price read "unit_cost must be a finite
// non-negative number"). The server says it plainly now (costbook._number); this keeps an older server's words readable.
const SERVER_FIELDS = { unit_cost: "Unit cost", hours_per_unit: "Labor hours per unit", suggested_waste: "Waste",
  units_per_hour: "Units per hour", hours_per_period: "Hours per period", overtime_multiplier: "Overtime multiplier",
  burden_pct: "Burden", rate_pct: "Rate", coverage: "Coverage" };
export function plainLibraryError(message) {
  const text = String(message ?? "").trim();
  const m = /^([a-z][a-z0-9_]*) must be a finite (non-negative|positive) number\.?$/i.exec(text);
  const field = (f) => SERVER_FIELDS[f] || (f.charAt(0).toUpperCase() + f.slice(1)).replace(/_/g, " ");
  if (m) {
    return m[2] === "positive"
      ? tx("{{field}} must be a number more than 0, and at most {{max}}.", { field: tx(field(m[1])), max: LIBRARY_MAX_NUMBER.toLocaleString(appLocale()) })
      : tx("{{field}} must be a number of 0 or more, and at most {{max}}.", { field: tx(field(m[1])), max: LIBRARY_MAX_NUMBER.toLocaleString(appLocale()) });
  }
  // any other refusal that leads with a field's code name reads it as words
  const lead = /^([a-z]+(?:_[a-z]+)+)\b/.exec(text);
  return lead && SERVER_FIELDS[lead[1]] ? tx(SERVER_FIELDS[lead[1]]) + text.slice(lead[1].length) : text;
}
/** "Did you mean 10 %?" for a waste typed as a fraction. */
export const wasteHint = (value) => { const n = Number(value); return Number.isFinite(n) && n > 0 && n < 1 ? +(n * 100).toFixed(4) : null; };

/**
 * staged: Map(rowKey → {column: value}) → [{id, fields, create?}] for api.costbookGridPreview, plus `created`
 * labor twins (a labor price typed on a row that had none). Values go as text, as the grid sends them.
 */
export function stagedToChanges(rows, staged, newId) {
  const byKey = new Map(rows.map((r) => [r.key, r]));
  const out = new Map();
  const put = (id, field, value, create = false) => {
    const entry = out.get(id) || { id, fields: {}, ...(create ? { create: true } : {}) };
    // a figure goes to the server as a plain decimal: "12,5" or "1.250,50" typed in the grid is read here (the server
    // keeps refusing a decimal comma it cannot tell from a slip); text that is not one number goes as typed, refused there
    entry.fields[field] = NUMERIC_FIELDS.has(field) && asText(value) !== "" ? normalizeAmountText(value) : asText(value);
    out.set(id, entry);
  };
  for (const [key, cells] of staged) {
    const row = byKey.get(key);
    if (!row) continue;
    const isLabor = row.primary.category === "labor";
    for (const [column, value] of Object.entries(cells)) {
      if (asText(value) === asText(cellValue(row, column))) continue;
      if (column === "waste" && isLabor) continue;   // labor installs the net quantity: no waste
      if (column === "material") put(row.primary.id, "unit_cost", value);
      else if (column === "labor" || column === "hours") {
        const field = column === "labor" ? "unit_cost" : "hours_per_unit";
        const target = isLabor ? row.primary : row.labor;
        if (target) put(target.id, field, value);
        else if (asText(value) !== "") {
          const id = row._newLabor || (row._newLabor = newId());
          const base = { name: cells.name ?? row.name, code: cells.code ?? row.code, unit: cells.unit ?? row.unit, category: "labor" };
          for (const [f, v] of Object.entries(base)) if (asText(v) !== "") put(id, f, v, true);
          put(id, field, value, true);
        }
      } else {
        put(row.primary.id, FIELD[column], value);
        if (SHARED.has(column) && row.labor) put(row.labor.id, FIELD[column], value);
        if (column === "vendor" && row.labor && asText(row.labor.vendor) === asText(row.vendor)) put(row.labor.id, "vendor", value);
      }
    }
  }
  return [...out.values()];
}

/** How many staged cells differ from what is saved. */
export function stagedCount(rows, staged) {
  const byKey = new Map(rows.map((r) => [r.key, r]));
  let n = 0;
  for (const [key, cells] of staged) {
    const row = byKey.get(key);
    if (row) for (const [c, v] of Object.entries(cells)) if (asText(v) !== asText(cellValue(row, c))) n++;
  }
  return n;
}

// ── what a change reaches ──────────────────────────────────────────────────────────────────────────────────────────
/** usage = api.costbookUsage().items; ids = cost item ids → the distinct assemblies, conditions and open projects. */
export function impactOf(usage = {}, ids = []) {
  const pick = (kind, keyOf) => {
    const seen = new Map();
    for (const id of ids) for (const u of usage[id]?.[kind] || []) seen.set(keyOf(u), u);
    return [...seen.values()];
  };
  return { assemblies: pick("assemblies", (u) => u.id), conditions: pick("conditions", (u) => u.id), projects: pick("projects", (u) => u.id) };
}
export function impactWords({ assemblies = [], conditions = [], projects = [] } = {}) {
  const parts = [[assemblies.length, "assembly", "assemblies"], [conditions.length, "condition", "conditions"],
    [projects.length, "open estimate", "open estimates"]].filter(([n]) => n).map(([n, one, many]) => `${n} ${n === 1 ? one : many}`);
  return parts.length ? `affects ${parts.join(", ")}` : tx("not used yet");
}

// ── labor productivity, both ways (40 SF/crew-hr = 0.025 crew-hr/SF) ───────────────────────────────────────────────
export function productivityBoth(unitsPerHour, unit = "unit") {
  const u = Number(unitsPerHour);
  const word = String(unit || "unit").toUpperCase();
  if (!Number.isFinite(u) || u <= 0) return "";
  const inverse = 1 / u;
  const fmt = (n) => (n >= 100 ? n.toFixed(0) : n >= 1 ? +n.toFixed(2) : +n.toPrecision(3)).toLocaleString(appLocale());
  return `${fmt(u)} ${word}/crew-hr = ${fmt(inverse)} crew-hr/${word}`;
}
export const unitsPerHourFromHours = (hours) => { const h = Number(hours); return Number.isFinite(h) && h > 0 ? 1 / h : null; };

// ── margin and markup (the estimate prices with gross margin: bid = cost ÷ (1 − m)) ────────────────────────────────
export const marginToMarkup = (marginPct) => { const m = Number(marginPct) / 100; return m >= 1 ? null : +(m / (1 - m) * 100).toFixed(2); };
export const markupToMargin = (markupPct) => { const k = Number(markupPct) / 100; return k <= -1 ? null : +(k / (1 + k) * 100).toFixed(2); };

/** A cost code as pickers list it: "09 21 · Gypsum board — Drywall". */
export function codeLabel(book, ref) {
  if (!ref) return "None";
  const c = (book?.cost_codes || []).find((x) => x.id === ref || x.code === ref);
  return c ? `${c.code ? `${c.code} · ` : ""}${c.name}${c.trade ? ` — ${c.trade}` : ""}` : ref;
}

/** How far to scroll so a row sits clear above the floating bar that covers it (retest 10: the "1 unsaved change" bar
 *  floated over the edited row's Name cell). row, bar: { top, bottom } rects. 0 when the row is clear of the bar. */
export function clearOfBar(row, bar, gap = 8) {
  if (!row || !bar || bar.bottom <= bar.top) return 0;
  const overlaps = row.bottom > bar.top - gap && row.top < bar.bottom;
  return overlaps ? Math.ceil(row.bottom - (bar.top - gap)) : 0;
}

// ── a code or name another item already has (W9) ─────────────────────────────────────────────────────────────────────
/** The product rows (productRows) that already carry this draft's code or name, other than `self` (the row being edited,
 *  with its labor twin): [{ field: "code" | "name", row }]. Case and surrounding spaces do not make a new name; a labor
 *  item beside a material of its name is its twin, not a duplicate. */
export function duplicatesOf({ name, code, category } = {}, rows = [], self = null) {
  const mine = new Set(self?.ids || (self?.key ? [self.key] : []));
  const n = lower(name), c = lower(code);
  const out = [];
  for (const r of rows) {
    if (mine.has(r.key) || (r.ids || []).some((id) => mine.has(id))) continue;
    // a material and a labor item of one name and code are one product (its labor twin), never a duplicate
    if (category && (category === "labor") !== (r.primary?.category === "labor")) continue;
    if (c && lower(r.code) === c) out.push({ field: "code", row: r });
    if (n && lower(r.name) === n) out.push({ field: "name", row: r });
  }
  return out;
}
/** The confirmDialog options for duplicates (duplicatesOf): "Save anyway" or "Keep editing". */
export function duplicateAsk(list) {
  const what = (d) => (d.field === "code" ? tx("code {{code}}", { code: d.row.code }) : tx("name “{{name}}”", { name: d.row.name }));
  return { title: list.length === 1 ? tx("Another item has this {{what}}", { what: what(list[0]) })
    : tx("Other items have this code and name"),
  body: tx("{{names}} is already in the Library. Two items with one code or name cannot be told apart by an import or a picker.",
    { names: [...new Set(list.map((d) => d.row.code ? `${d.row.code} · ${d.row.name}` : d.row.name))].join(", ") }),
  confirmLabel: tx("Save anyway"), cancelLabel: tx("Keep editing") };
}

// ── a price under one cent, asked about before it saves (W9) ─────────────────────────────────────────────────────────
/** edits: [{ id, name, unit, after }] → those whose price needs confirming, each with its kind ("free" | "subcent"). */
export function pricesToConfirm(edits = []) {
  return (edits || []).map((e) => ({ ...e, kind: needsConfirming(e.after) })).filter((e) => e.kind);
}
/** The confirmDialog options for them, in the import's words: "It really is free" / "The price is right". */
export function confirmPriceAsk(list, money) {
  const unitOf = (e) => String(e.unit || "").toUpperCase() || tx("unit");
  if (list.length === 1 && list[0].kind === "free") {
    return { title: tx("Is {{name}} free?", { name: list[0].name || tx("this item") }),
      body: tx("A $0.00 price: free, or a blank someone filled with 0? Until you say it is free, it counts as needing a price."),
      confirmLabel: tx("It really is free"), cancelLabel: tx("Keep editing") };
  }
  return { title: list.length === 1 ? tx("Use {{per}}?", { per: `${money(Number(list[0].after))}/${unitOf(list[0])}` })
    : tx("{{n}} prices under one cent", { n: list.length }),
  body: [tx("Under one cent: a real price, or a slip? Until you say it is right, it counts as needing a price."),
    ...(list.length > 1 ? [list.map((e) => `${e.name}: ${money(Number(e.after))}/${unitOf(e)}`).join(" · ")] : [])].join(" "),
  confirmLabel: tx("The price is right"), cancelLabel: tx("Keep editing") };
}

// ── a price typed by hand that looks like a slip (retest 13) ─────────────────────────────────────────────────────────
// The drop's review asked about an implausible price (backend price_sanity) but a hand edit did not: 48.50 → 4,850 in
// the inspector and 52.75 → 5,275 in the grid went in without a word. The same checks the Estimate asks before a typed
// price lands (estimateGrid priceSanity: 10× or a tenth of what it was; rateSanity: more per unit than anything costs)
// ask here before saving. They never block: the person can save it as typed.
const asNumber = (v) => (v == null || v === "" ? null : parseAmountText(v));

/** edits: [{ name, unit, before, after }] (numbers or typed text) → the ones that look off, each with
 *  { why: "ratio", ratio } or { why: "rate", limit }. */
export function implausiblePrices(edits) {
  const out = [];
  for (const e of edits || []) {
    const after = asNumber(e.after), before = asNumber(e.before);
    if (!(after > 0) || (before != null && Math.abs(after - before) < 1e-9)) continue;
    const abs = rateSanity({ value: after, unit: e.unit });
    if (abs) { out.push({ ...e, before, after, why: "rate", limit: abs.limit }); continue; }
    const q = priceSanity({ value: after, previous: before });
    if (q?.kind === "ratio") out.push({ ...e, before, after, why: "ratio", ratio: q.ratio });
  }
  return out;
}

/** The price cells staged in the grid as edits for implausiblePrices: material and labor, with what each was. */
export function stagedPriceEdits(rows, staged) {
  const byKey = new Map(rows.map((r) => [r.key, r]));
  const out = [];
  for (const [key, cells] of staged || []) {
    const row = byKey.get(key);
    if (!row) continue;
    for (const column of ["material", "labor"]) {
      if (!(column in cells) || asText(cells[column]) === asText(cellValue(row, column))) continue;
      out.push({ key, name: cells.name ?? row.name, unit: cells.unit ?? row.unit, part: column, before: cellValue(row, column), after: cells[column] });
    }
  }
  return out;
}

/** The confirmDialog options asking about prices that look off: one price in the Estimate's own words, several as a list.
 *  money: (n) => text. Confirming saves as typed; cancelling goes back to the edit. */
export function implausibleAsk(list, money) {
  const unitOf = (e) => String(e.unit || "").toUpperCase() || tx("unit");
  const per = (v, e) => `${money(v)}/${unitOf(e)}`;
  const times = (r) => (r >= 1 ? `${Math.round(r).toLocaleString(appLocale())}× ` : `1/${Math.round(1 / r).toLocaleString(appLocale())} of `);
  const why = (e) => (e.why === "rate"
    ? tx("That is more than {{limit}} per {{unit}}, more than anything bought by the {{unit}} costs. Check the figure: a slip of the keyboard adds zeros.", { limit: money(e.limit), unit: unitOf(e) })
    : tx("{{v1}} {{per}} — this is {{times}}that.{{v2}}", { v1: tx("It was"), per: per(e.before, e), times: times(e.ratio), v2: "" }));
  if (list.length === 1) {
    const e = list[0];
    return { title: tx("Use {{per}}?", { per: per(e.after, e) }), body: why(e), confirmLabel: tx("Use {{per}}", { per: per(e.after, e) }), cancelLabel: tx("Keep editing") };
  }
  return { title: tx("Save {{n}} prices that look off?", { n: list.length }),
    body: list.map((e) => `${e.name}: ${money(e.before)} → ${money(e.after)}`).join(" · "), confirmLabel: tx("Save anyway"), cancelLabel: tx("Keep editing") };
}
