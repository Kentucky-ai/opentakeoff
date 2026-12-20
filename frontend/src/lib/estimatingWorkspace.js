import { scrollBehavior } from './motion.js';
import { tx } from "../i18n/index.js";
import { lineNeedsQty } from "./estimateGrid.js";
// UI pointers only. The assistant reads prices, scope and authority from backend tools.
export function askEstimatingAssistant(prompt, context = {}) {
  window.dispatchEvent(new CustomEvent('otp:assistant-request', { detail: { prompt, context } }));
}

// "Look up manufacturer coverage" on a container-priced line that needs its coverage (pricing.py coverage_needed): the
// assistant's find_manufacturer_coverage, cited, then an approval card (propose_coverage_edit).
export function coverageLookupPrompt(row) {
  const where = row.finish_tag ? ` on ${row.finish_tag}` : '';
  return `Estimate line "${row.item}"${where} is sold per ${row.unit} and needs its coverage. Look up the manufacturer's published `
    + `coverage with find_manufacturer_coverage, quote the source with its link and the conditions it assumes, say if a range's `
    + `low end is used, and propose it for my approval. If none is published, say so; don't guess.`;
}

export function revealEstimateSection(name, scopeId) {
  const root = document.querySelector('[data-tour="estimate-price"]');
  if (!root) return;
  const target = scopeId ? [...root.querySelectorAll('[data-activity-id]')].find(node => node.dataset.activityId === scopeId)
    : root.querySelector(`[data-estimate-section="${name}"]`);
  const node = target || root.querySelector('[data-estimate-section="details"]');
  for (let p = node; p && p !== root; p = p.parentElement) if (p.tagName === 'DETAILS') p.open = true;
  node?.scrollIntoView({ behavior: scrollBehavior(), block: 'center' });
  node?.querySelector('input,select,button')?.focus({ preventScroll: true });
}

export function estimateRowIssue(row) {
  if (row.responsibility_pending) return tx("Review responsibility");
  if (row.by_others) return tx("By others");
  if (row.by_owner) return tx("Owner furnished");
  if (row.coverage_needed) return tx("Needs coverage");
  if (lineNeedsQty(row) && /measured, but it has no build-up/.test(row.quantity_path?.rationale || row.rationale || '')) return tx("Measured — needs a price");
  if (lineNeedsQty(row)) return tx("Needs quantity");
  if (row.formula_issue) return tx("Review formula");
  if (row.matched_by === 'stub') return tx("Placeholder price");
  if (row.price_tbd || row.unit_price == null || row.extended == null) return tx("Needs price");
  if (row.rate_issue) return tx("Review rate");
  return '';
}

export function filterEstimateRows(rows, { query = '', category = '', issuesOnly = false, packageId = '' } = {}) {
  const q = query.trim().toLowerCase();
  return rows.filter(row => (!q || [row.item, row.finish_tag, row.cost_code, row.package_label].some(v => String(v || '').toLowerCase().includes(q)))
    && (!category || row.cost_category === category)
    && (!packageId || row.package_id === packageId)
    && (!issuesOnly || estimateRowIssue(row) && !row.by_owner && !row.by_others));
}
