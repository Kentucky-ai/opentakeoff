// Add condition → From the plans: the parsed finishes the dialog offers, and how many are really waiting (tester W14: the
// empty list read "Every parsed finish is already a condition" while five were not, because a filter that matched
// nothing, or a finish filed under another package, emptied it too). Pure: no React.
import { normTag } from "./tags.js";

/** { available, waiting, elsewhere, filtered } for the parsed scope rows `scopes`:
 *  - waiting: the flooring finishes with a tag in this package that are not a condition yet (linked or same tag)
 *  - available: those of them the filter `q` matches
 *  - elsewhere: flooring finishes with a tag, not a condition yet, filed under another package
 *  - filtered: the filter hid every waiting finish */
export function parsedFinishes(scopes = [], { taken = new Set(), linked = new Set(), packageId = "", q = "" } = {}) {
  const open = (scopes || []).filter((s) => s && !s.trade && s.finish_tag && !linked.has(s.id) && !taken.has(normTag(s.finish_tag)));
  const here = open.filter((s) => !s.work_package_id || s.work_package_id === packageId);
  const needle = String(q || "").trim().toLowerCase();
  const available = here.filter((s) => !needle || `${s.finish_tag} ${s.flooring_type || ""}`.toLowerCase().includes(needle));
  return { available, waiting: here.length, elsewhere: open.length - here.length, filtered: !!needle && here.length > 0 && !available.length };
}
