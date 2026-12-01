// The Library's items grid (docs/ui-rewrite/redesign-v2.md §3.1), pure so scripts/test_library_items.mjs pins it:
// one row per product (a material item with its labor twin — one price-list row imports as two costbook items, audit
// #10), facets, saved views, search, staged edits → reviewed grid changes, and the impact of a change.

const lower = (v) => String(v ?? "").trim().toLowerCase();
const DAY = 86400000;
import { normalizeAmountText, parseAmountText } from "./numericInput.js";
import { tx, appLocale } from "../i18n/index.js";

export const RECENT_DAYS = 14;

const TYPE_LABEL = { material: tx("Material"), labor: tx("Labor"), equipment: tx("Equipment"), subcontract: tx("Subcontract"), other: tx("Other"), travel: tx("Travel") };
export const typeLabel = (row) => (row.primary?.category === "labor" ? "Labor"
  : row.labor ? `${TYPE_LABEL[row.primary?.category] || "Material"} + labor` : TYPE_LABEL[row.primary?.category] || "Material");

/** The trade an item's cost code names (Library → Cost codes), else "". */
export function itemTrade(item, codes = []) {
  const ref = item?.cost_code;
  if (!ref) return "";
  const code = codes.find((c) => c.id === ref || (c.code && lower(c.code) === lower(ref)));
  return code?.trade || "";
}

/** Status words for a product row: needs price, sample, changed (recently), priced. */
export function rowStatuses(row, now = Date.now()) {
  const out = [];
  // a labor part priced from hours × its class's loaded rate is priced (hour_rate, from the library summary)
  const priced = (it) => it && ((it.unit_cost != null && it.unit_cost !== "") || it.hour_rate != null);
  if (!priced(row.primary) || (row.labor && !priced(row.labor))) out.push("needs");
  if (row.tags.includes("sample")) out.push("sample");
  if (row.updated && now - Date.parse(row.updated) < RECENT_DAYS * DAY) out.push("changed");
  if (!out.includes("needs") && !out.includes("sample")) out.push("priced");
  return out;
}
export const STATUS_LABEL = { priced: tx("Priced"), needs: tx("Needs price"), sample: tx("Sample price"), changed: tx("Changed recently") };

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
export function productRows(items = [], { tags = {}, codes = [], now = Date.now() } = {}) {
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
      cost_code: item.cost_code || labor?.cost_code || "", trade: itemTrade(item, codes) || itemTrade(labor, codes),
      waste: item.category === "labor" ? null : item.suggested_waste ?? null,
      hours: (labor || (item.category === "labor" ? item : null))?.hours_per_unit ?? null,
      updated, tags: [...new Set(both.flatMap((x) => tags[x.id] || []))], ids: both.map((x) => x.id),
    };
    row.type = typeLabel(row);
    row.statuses = rowStatuses(row, now);
    rows.push(row);
  }
  return rows.sort((a, b) => (a.code || "￿").localeCompare(b.code || "￿") || a.name.localeCompare(b.name));
}

export const material = (row) => (row.primary?.category === "labor" ? null : row.primary?.unit_cost ?? null);
export const laborCost = (row) => (row.primary?.category === "labor" ? row.primary.unit_cost ?? null : row.labor?.unit_cost ?? null);
/** A labor part priced from hours × its labor class's (or crew's) loaded rate: that derived rate, else null. */
export const hourRate = (row) => ((row.primary?.category === "labor" ? row.primary : row.labor)?.hour_rate ?? null);

// ── facets and search ──────────────────────────────────────────────────────────────────────────────────────────────
export const FACETS = [["trade", "Trade"], ["type", "Cost type"], ["cost_code", "Cost code"], ["vendor", "Supplier"], ["status", "Status"], ["tag", "Tags"]];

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

// ── saved views (folders are not a thing here) ─────────────────────────────────────────────────────────────────────
export const DEFAULT_VIEWS = [
  { id: "all", name: "All items", facets: {} },
  { id: "needs", name: "Needs price", facets: { status: ["needs"] } },
  { id: "sample", name: "Sample prices", facets: { status: ["sample"] } },
  { id: "changed", name: "Changed recently", facets: { status: ["changed"] } },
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
/** Client-side checks a staged cell gets before review (the server validates again). "" = fine. */
export function cellProblem(column, value) {
  const text = String(value ?? "").trim();
  if (column === "name" && !text) return tx("A name is required.");
  if (["material", "labor", "waste", "hours"].includes(column) && text !== "") {
    const n = parseAmountText(text);
    if (!Number.isFinite(n) || n < 0) return tx("Enter a number of 0 or more.");
    if (column === "waste" && n > 100) return tx("Waste is a percentage between 0 and 100.");
  }
  return "";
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
