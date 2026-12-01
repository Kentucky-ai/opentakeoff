// Read-only component views. Filtering does not allocate bid-level markups.
import { tx } from "../i18n/index.js";
export function costResponsibility(line) {
  if (line.responsibility_pending) return tx("Resolve responsibility");
  if (line.by_others) return tx("By others");
  if (line.by_owner) return tx("Owner supplies");
  return null;
}

export function estimateView(priced, model, project, filters = {}) {
  const scopes = new Map((model.scope_items || []).map(s => [s.id, s]));
  const packages = new Map((project.work_packages || []).map(p => [p.id, p]));
  const rows = (priced.lines || []).map(line => {
    const scope = scopes.get(line.scope_item_ref);
    // Exact references only: a missing scope must not borrow a same-tag trade.
    const id = line.work_package_id ?? scope?.work_package_id ?? "";
    const packageId = id || "__unassigned";
    return { ...line, package_id: packageId, package_label: packages.get(id)?.label || id || "Unassigned / project costs",
      scope_ownership: line.scope_ownership || packages.get(id)?.scope_ownership || (line.by_owner ? "owner_furnished" : !scope && !line.addon ? "unresolved" : "contractor") };
  });
  const selected = rows.filter(row => (!filters.packageId || row.package_id === filters.packageId)
    && (!filters.category || row.cost_category === filters.category)
    && (!filters.costCode || (row.cost_code || "Unassigned") === filters.costCode));
  const byCategory = {}, byCode = {};
  let directCost = 0, unpriced = 0, missingQuantity = 0;
  for (const row of selected) {
    if (row.needs_qty) missingQuantity++;
    else if (row.extended == null && !row.by_owner && !row.by_others) unpriced++;
    if (row.extended == null || row.by_owner || row.by_others) continue;
    directCost += row.extended;
    byCategory[row.cost_category || "other"] = (byCategory[row.cost_category || "other"] || 0) + row.extended;
    const code = row.cost_code || "Unassigned";
    byCode[code] = (byCode[code] || 0) + row.extended;
  }
  return { rows: selected, totalRows: rows.length, directCost, unpriced, missingQuantity, byCategory, byCode,
    packages: [...new Map(rows.map(row => [row.package_id, { id: row.package_id, label: row.package_label }])).values()],
    costCodes: [...new Set(rows.map(row => row.cost_code || "Unassigned"))] };
}

/** The condition tag an estimate line shows beside its item: the WHOLE tag. Only its first word was shown, so four
 *  conditions "EP-1 L1" … "EP-1 L4" read as four identical "EP-1" lines (trade check 2026-11-21). null when the line
 *  has no tag, or when the tag is the item's own name (nothing to add). */
export function lineTagLabel(row) {
  const tag = String(row?.finish_tag || "").trim();
  if (!tag || tag === String(row?.description || row?.item || "").trim()) return null;
  return tag;
}
