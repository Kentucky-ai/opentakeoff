// What a price-list import batch means in ITEMS, the words people read (components/CostImportWizard.jsx). One
// spreadsheet row is one item even when it brings a material AND a labor price — two library entries (e2e: "20 new
// entries" for a 10-row list). Pure; scripts/test_import_counts.mjs pins it.
import { tx, appLocale } from "../i18n/index.js";

/** The price an import row carries (whatever the costbook kind calls it); null = it has none (needs price). */
export const entryPrice = (row) => (row ? row.unit_cost ?? row.base_wage ?? row.rate ?? row.units_per_hour ?? row.rate_pct ?? null : null);

/**
 * The price the dry run shows for one side of a change: the server's derived rate when it sends one (a labor class's
 * LOADED rate per hour, a crew's loaded rate: costbook._preview_rate, the same math that prices the bid), else the row's
 * own price. Regression: the wizard showed a labor class's base wage ($20.00) as its price, not the $27.00 it bids at.
 * { value, label } — label null for a plain price.
 */
export function dryRunPrice(change, side = "after") {
  const rate = change?.[`${side}_rate`];
  if (rate && rate.value != null) return { value: rate.value, label: rate.label || null };
  return { value: entryPrice(change?.[side]), label: null };
}

const RANK = { changed: 3, added: 2, unchanged: 1 };

/**
 * The dry run's changes counted by item: { added, changed, unchanged, entries, needs: [{ row, code, name }] }. A row
 * with one entry updated and the other unchanged counts as updated. `needs` lists the items of this batch that will
 * price nothing (any entry imported without a price).
 */
export function itemCounts(diff = []) {
  const by = new Map();
  for (const c of diff || []) {
    const key = c.row != null ? `r${c.row}` : `i${c.after?.id}`;
    const was = by.get(key) || { state: "", code: c.after?.code || "", name: c.after?.name || "", needs: false, row: c.row };
    if ((RANK[c.state] || 0) > (RANK[was.state] || 0)) was.state = c.state;
    if (entryPrice(c.after) == null) was.needs = true;
    by.set(key, was);
  }
  const out = { added: 0, changed: 0, unchanged: 0, entries: (diff || []).length, needs: [] };
  for (const v of by.values()) {
    if (v.state in RANK) out[v.state] += 1;
    if (v.needs && v.state !== "unchanged") out.needs.push({ row: v.row, code: v.code, name: v.name });
  }
  return out;
}

const n = (x) => Number(x || 0).toLocaleString(appLocale());
/** "10 items (20 prices)" — the prices said only when they differ from the items. */
export function itemsAndPrices(items, entries) {
  const words = `${n(items)} item${Number(items) === 1 ? "" : "s"}`;
  return entries && entries !== items ? tx("{{words}} ({{n}} price{{v1}})", { words, n: n(entries), v1: entries === 1 ? "" : "s" }) : words;
}

/** A labor-rate import whose columns read like labor UNIT prices ("Task", "Labor $/Unit", "Per"): those are priced per
 *  SF / EA / LF and import as labor items under Items, not as worker rates (trade check, electrical: the Labor
 *  section's Import read none of it and stopped at "Choose the column that names each item"). */
// owner decision 2026-11-21: the Labor import READS such a sheet, as the price list does (each task a labor item at its
// price, carried by the material item of the same code or name) — the kind the columns are read as
export const importKindFor = (kind, headers = []) => (laborUnitSheet(kind, headers) ? "items" : kind);
export function laborUnitSheet(kind, headers = []) {
  if (kind !== "labor_classes") return false;
  const h = headers.map((x) => String(x || "").toLowerCase());
  const perUnit = h.some((x) => /\$\s*\/\s*(unit|sf|ea|lf|sy)|per unit|unit price|labor price|labor \$/.test(x));
  const wage = h.some((x) => /wage|rate\s*\/\s*hr|\$\s*\/\s*hr|hourly|per hour|burden/.test(x));
  return perUnit && !wage;
}
