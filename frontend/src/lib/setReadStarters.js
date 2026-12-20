// What the Assistant opens with once the Plan Indexer has read a set (new-user walk 2026-12-18: almost nobody asks a question
// unprompted, and the starters were generic). Built from the set's own schedules (GET /projects/{id}/scope-tables): what was
// read, shown without a question, and up to three questions about this set. Nothing runs or is charged until one is clicked.
// Pure, for scripts/test_set_read_starters.mjs.
import { tx } from "../i18n/index.js";

const rowsOf = (t) => (Array.isArray(t?.rows) ? t.rows.length : 0);

/** {facts: [string], starters: [{title, prompt}]} from a scope-tables answer; empty when the set is not read. */
export function setReadStarters(data) {
  const trades = Array.isArray(data?.trades) ? data.trades : [];
  const tables = trades.flatMap((tr) => (tr.tables || []).map((t) => ({ ...t, trade: tr.label || tr.trade, bid: !!tr.bid })));
  if (!tables.length) return { facts: [], starters: [] };
  const ranked = [...tables].sort((a, b) => (b.bid - a.bid) || (rowsOf(b) - rowsOf(a)));
  const where = (t) => (t.sheet_number ? ` (${t.sheet_number})` : "");
  const n = Number(data?.tables_read) || tables.length;
  const facts = [n === 1 ? tx("1 schedule read from your plans") : tx("{{n}} schedules read from your plans", { n }),
    ...ranked.slice(0, 4).map((t) => tx("{{title}}{{where}}: {{rows}} rows", { title: t.title, where: where(t), rows: rowsOf(t) }))];
  const starters = ranked.slice(0, 2).map((t) => ({
    title: tx("Check the {{title}}", { title: t.title }),
    prompt: `Read the ${t.title}${t.sheet_number ? ` on sheet ${t.sheet_number}` : ""}. List every mark with its quantity and size, `
      + "say which marks are not in my takeoff yet, and cite the sheet.",
  }));
  const trade = ranked.find((t) => t.bid)?.trade || ranked[0].trade;
  if (trade) starters.push({
    title: tx("Scope flags for {{trade}}", { trade }),
    prompt: `Read the general notes and specifications in this set and list anything that changes my scope or price for ${trade}, `
      + "with the sheet or section for each. Don't change anything.",
  });
  return { facts, starters };
}
