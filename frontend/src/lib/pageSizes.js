// An upload's page sizes before the Plan Indexer reads it (backend page_sort.size_summary: [{w_in, h_in, pages}]).
// The app reads no page content to sort a file; the sizes are what it can show: "10 pages: 4 at 36 × 24 in, 6 at 8.5 × 11 in".
import { tx } from "../i18n/index.js";
const num = (v) => (Number.isInteger(v) ? String(v) : String(Math.round(v * 10) / 10));

export function pageSizesLabel(sizes) {
  const rows = (Array.isArray(sizes) ? sizes : []).filter((r) => r && r.pages > 0 && r.w_in > 0 && r.h_in > 0);
  if (!rows.length) return "";
  const total = rows.reduce((n, r) => n + r.pages, 0);
  const each = rows.map((r) => `${rows.length > 1 ? `${r.pages} at ` : ""}${num(r.w_in)} × ${num(r.h_in)} in`);
  return tx("{{total}} page{{v1}}: {{each2}}", { total, v1: total === 1 ? "" : "s", each2: each.join(", ") });
}
