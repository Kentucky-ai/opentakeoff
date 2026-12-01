// The assistant's pending estimate changes (backend collab/proposals_api.py: GET /estimate-proposals, POST
// /estimate-proposals/<id>/review) as the Keep / Dismiss card shows them, in the chat reply and in the project's review
// list (components/EstimateChangesCard.jsx). The project page's own proposal panel was removed (owner, 2026-10-31);
// without a card the agent's changes were saved and could be neither kept nor dismissed. Pure; scripts/test_estimate_changes.mjs.

const FIELD = { rate: "rate", price: "price", value: "value", qty: "quantity", unit_cost: "unit cost", waste_pct: "waste", reviewed: "reviewed",
  excluded: "excluded", labor_margin_pct: "labor margin %", material_margin_pct: "material margin %", tax_rate_pct: "tax %", profit_pct: "profit %",
  overhead_pct: "overhead %", label: "name", description: "description", area_sf: "area", perimeter_lf: "perimeter", joint_lf: "joints" };
export const fieldName = (k) => FIELD[String(k).split(".").pop()] || String(k).split(".").pop().replaceAll("_", " ");
export const showValue = (v) => (v == null || v === "" ? "none" : typeof v === "number" ? v.toLocaleString("en-US", { maximumFractionDigits: 4 })
  : typeof v === "object" ? (Array.isArray(v) ? `${v.length} item${v.length === 1 ? "" : "s"}` : "details") : String(v));

// A "decision" row is the decision-log entry of the change beside it (what a reparse replays), not a change of its own:
// the card does not list it, and it is kept or dismissed with the change it records (its record.id is that change's id).
const isLog = (row) => row?.command?.kind === "decision";
const logOf = (row) => row?.command?.fields?.record?.id;

/**
 * The pending changes grouped by the agent turn that made them ([{ id, rows, all }]): `rows` are the changes to show,
 * `all` every pending proposal of the turn (log entries included). `ids` (a reply's own proposal ids) narrows to the
 * turns those ids belong to. A turn is kept or dismissed whole, or row by row (partial).
 */
export function pendingGroups(rows = [], ids = null) {
  const want = ids && ids.length ? new Set(ids) : null;
  const groups = new Map();
  for (const row of rows || []) {
    if (!row || row.status !== "pending") continue;
    const id = row.group_id || row.id;
    if (!groups.has(id)) groups.set(id, { id, rows: [], all: [] });
    const g = groups.get(id);
    g.all.push(row);
    if (!isLog(row)) g.rows.push(row);
  }
  const out = [...groups.values()];
  for (const g of out) if (!g.rows.length) g.rows = [...g.all];   // a turn of log entries only: show them
  return want ? out.filter((g) => g.all.some((r) => want.has(r.id))) : out;
}

/** One row's changes in words: [{ name, before, after }] from its command fields and the values they replace. */
export function changeLines(row) {
  const fields = row?.command?.fields || {};
  const before = row?.before_data || {};
  // a field is a dotted path into the record ("measure.area_sf"), as the server reads it (proposals_api._get)
  const at = (obj, path) => String(path).split(".").reduce((o, key) => (o && typeof o === "object" ? o[key] : undefined), obj);
  return Object.entries(fields).map(([k, v]) => ({ name: fieldName(k), before: showValue(at(before, k)), after: showValue(v) }));
}

/**
 * The review call for a whole turn, or for some of its rows: [representative id, proposal ids, partial]. A whole turn
 * sends every proposal of it (the server refuses a turn reviewed from a stale list); some rows send their own log
 * entries with them.
 */
export function reviewArgs(group, rows = group.rows) {
  const all = group.all || group.rows;
  if (rows.length === group.rows.length) return [rows[0].id, all.map((r) => r.id), false];
  const picked = new Set(rows.map((r) => r.command?.id).filter(Boolean));
  const logs = all.filter((r) => isLog(r) && !rows.includes(r) && picked.has(logOf(r)));
  return [rows[0].id, [...rows, ...logs].map((r) => r.id), true];
}
