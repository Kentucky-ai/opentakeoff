// The Conditions panel grouped by trade (Michael 2026-12-04): a project with framing, flooring, electrical, plumbing and
// door conditions showed one long list. Each condition belongs to one trade group: the trade it names, else Flooring
// when it says it is a floor finish (a flooring type, or floor words in its name / product), else General. The panel
// shows a header per trade with a one-click hide / show for the whole trade on the canvas; the hidden trades are kept per
// viewer in localStorage. Pure: no React.
import { tx } from "../i18n/index.js";

const FLOOR_WORDS = /\b(floor|flooring|resilient|carpet|lvt|lvp|vct|vinyl|tile|terrazzo|epoxy|rubber|base|transition|tread|nosing|wood|sealed concrete|polished concrete)\b/i;
const ORDER = ["flooring", "framing", "drywall", "doors", "electrical", "plumbing", "roofing", "general"];

const norm = (t) => String(t ?? "").toLowerCase().replace(/[_\s]+/g, " ").trim();

/** The trade group key of one condition. */
export function tradeKeyOf(cond) {
  const t = norm(cond?.trade);
  if (t && t !== "general") return t === "floor" || t === "floors" ? "flooring" : t === "door" ? "doors" : t;
  const ft = norm(cond?.flooring_type);
  if (ft && ft !== "unknown") return "flooring";
  const words = [cond?.finish_tag, cond?.name, cond?.label, cond?.product, cond?.description].filter(Boolean).join(" ");
  return FLOOR_WORDS.test(words) ? "flooring" : "general";
}

/** The header a trade key shows. */
export function tradeLabel(key) {
  switch (key) {
    case "flooring": return tx("Flooring");
    case "framing": return tx("Framing");
    case "drywall": return tx("Drywall");
    case "doors": return tx("Doors");
    case "electrical": return tx("Electrical");
    case "plumbing": return tx("Plumbing");
    case "roofing": return tx("Roofing");
    case "general": return tx("General");
    default: return String(key || "").replace(/\b\w/g, (c) => c.toUpperCase());
  }
}

/** [{key, label, items}] in a steady trade order (known trades first, the rest A-Z, General last), each keeping the
 *  conditions' own order. */
export function groupByTrade(conds = []) {
  const by = new Map();
  for (const c of conds) {
    const k = tradeKeyOf(c);
    if (!by.has(k)) by.set(k, []);
    by.get(k).push(c);
  }
  const rank = (k) => (k === "general" ? 1e6 : ORDER.includes(k) ? ORDER.indexOf(k) : 100);
  return [...by.entries()]
    .sort((a, b) => rank(a[0]) - rank(b[0]) || a[0].localeCompare(b[0]))
    .map(([key, items]) => ({ key, label: tradeLabel(key), items }));
}

/** The number of distinct trades among the conditions. */
export function tradeCount(conds = []) {
  return new Set(conds.map(tradeKeyOf)).size;
}

/** The condition ids of one trade. */
export function tradeConditionIds(conds = [], key) {
  return conds.filter((c) => tradeKeyOf(c) === key).map((c) => c.id);
}

const storeKey = (projectId) => `otp.hiddenTrades.${projectId || "_"}`;

/** The viewer's hidden trades for a project (a Set of keys); empty when storage is unavailable. */
export function loadHiddenTrades(projectId, storage = globalThis.localStorage) {
  try {
    const v = JSON.parse(storage?.getItem(storeKey(projectId)) || "[]");
    return new Set(Array.isArray(v) ? v.filter((x) => typeof x === "string") : []);
  } catch {
    return new Set();
  }
}

export function saveHiddenTrades(projectId, keys, storage = globalThis.localStorage) {
  try {
    if (!keys || !keys.size) storage?.removeItem(storeKey(projectId));
    else storage?.setItem(storeKey(projectId), JSON.stringify([...keys].sort()));
  } catch { /* private window / blocked storage: the view still works, it just is not remembered */ }
}

/** hiddenConds with every condition of the hidden trades added (a new Set only when something changes). */
export function withHiddenTrades(hiddenConds, conds, hiddenTrades) {
  if (!hiddenTrades || !hiddenTrades.size) return hiddenConds;
  const add = conds.filter((c) => hiddenTrades.has(tradeKeyOf(c)) && !hiddenConds.has(c.id)).map((c) => c.id);
  return add.length ? new Set([...hiddenConds, ...add]) : hiddenConds;
}
