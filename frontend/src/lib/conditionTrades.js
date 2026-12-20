// The Conditions panel grouped by trade (Michael 2026-12-04): a project with framing, flooring, electrical, plumbing and
// door conditions showed one long list. Each condition belongs to one trade group: the trade it names, else Flooring
// when it says it is a floor finish (a flooring type, or floor words in its name / product), else General. The panel
// shows a header per trade with a one-click hide / show for the whole trade on the canvas; the hidden trades are kept per
// viewer in localStorage. Pure: no React.
import { tx } from "../i18n/index.js";
import { tradeLabelText } from "./tradeWords.js";

const FLOOR_WORDS = /\b(floor|flooring|resilient|carpet|lvt|lvp|vct|vinyl|tile|terrazzo|epoxy|rubber|base|transition|tread|nosing|wood|sealed concrete|polished concrete)\b/i;
// a level's name is not a floor finish: "1st Floor", "Ground floor", "Floor 2" (tester W14: a General condition named
// "1st Floor" was filed under Flooring); the level's words are set aside before the floor words are read
const LEVEL_WORDS = /\b(?:\d+(?:st|nd|rd|th)?|first|second|third|fourth|fifth|sixth|ground|main|upper|lower|top|basement|mezzanine|level\s+\d+)\s+floors?\b|\bfloors?\s+(?:\d+|[a-z])\b(?!\s*(?:x|\/))/gi;
/** Whether text says it is a floor finish (a flooring word), not merely a level ("1st Floor"). */
export const saysFloorFinish = (words) => FLOOR_WORDS.test(String(words ?? "").replace(LEVEL_WORDS, " "));
const ORDER = ["flooring", "framing", "drywall", "doors", "electrical", "plumbing", "roofing", "general"];

const norm = (t) => String(t ?? "").toLowerCase().replace(/[_\s]+/g, " ").trim();

// ONE condition → trade mapping, for the canvas's Conditions rail and the Estimate's trade (lib/estimateView.js): the
// trade the condition names; else its flooring type's (a Flooring-type area condition is Flooring — the Estimate filed
// it under the General package it sat in, live test 2026-12-14 #57); else the work package it is filed in, when that
// package is a trade (FL-1 / WALL-1 with no trade read "General" on the canvas and "Flooring" in the Estimate, #36);
// else floor words in its name; else General. `packages`: the project's work packages, [{ id, label, trade }].
const packageOf = (cond, packages) => (cond?.work_package_id && Array.isArray(packages) ? packages.find((p) => p?.id === cond.work_package_id) || null : null);
const keyOfTrade = (t) => (t === "floor" || t === "floors" ? "flooring" : t === "door" ? "doors" : t);
/** A work package's trade key ("flooring"), so a condition filed in it and one that only says it is a floor share one
 *  header; a package with no trade is its own group (`pkg:<id>`). */
export const packageKey = (p) => (p.id === "general" || norm(p.trade) === "general" ? "general" : norm(p.trade) ? keyOfTrade(norm(p.trade)) : `pkg:${p.id}`);

/** The trade group key of one condition (or of a scope item: the same fields). */
export function tradeKeyOf(cond, packages = null) {
  const t = norm(cond?.trade);
  if (t && t !== "general") return keyOfTrade(t);
  const ft = norm(cond?.flooring_type);
  if (ft && ft !== "unknown") return "flooring";
  const pkg = packageOf(cond, packages);
  if (pkg && packageKey(pkg) !== "general") return packageKey(pkg);
  const words = [cond?.finish_tag, cond?.name, cond?.label, cond?.product, cond?.description].filter(Boolean).join(" ");
  return saysFloorFinish(words) ? "flooring" : "general";
}

/** The header a trade key shows: a work package's own label, as the Estimate prints it. */
export function tradeLabel(key, packages = null) {
  const pkg = key !== "general" && (packages || []).find((p) => p && packageKey(p) === key);
  if (pkg?.label) return tradeLabelText(pkg.label);
  switch (key) {
    case "flooring": return tx("Flooring");
    case "framing": return tx("Framing");
    case "drywall": return tx("Drywall");
    case "doors": return tx("Doors");
    case "electrical": return tx("Electrical");
    case "plumbing": return tx("Plumbing");
    case "roofing": return tx("Roofing");
    case "general": return tx("General");
    default: { const w = tradeLabelText(key); return w !== String(key || "").trim() ? w : String(key || "").replace(/\b\w/g, (c) => c.toUpperCase()); }
  }
}

/** [{key, label, items}] in a steady trade order (known trades first, the rest A-Z, General last), each keeping the
 *  conditions' own order. */
export function groupByTrade(conds = [], packages = null) {
  const by = new Map();
  for (const c of conds) {
    const k = tradeKeyOf(c, packages);
    if (!by.has(k)) by.set(k, []);
    by.get(k).push(c);
  }
  const rank = (k) => (k === "general" ? 1e6 : ORDER.includes(k) ? ORDER.indexOf(k) : 100);
  return [...by.entries()]
    .sort((a, b) => rank(a[0]) - rank(b[0]) || a[0].localeCompare(b[0]))
    .map(([key, items]) => ({ key, label: tradeLabel(key, packages), items }));
}

/** The number of distinct trades among the conditions. */
export function tradeCount(conds = [], packages = null) {
  return new Set(conds.map((c) => tradeKeyOf(c, packages))).size;
}

/** The condition ids of one trade. */
export function tradeConditionIds(conds = [], key, packages = null) {
  return conds.filter((c) => tradeKeyOf(c, packages) === key).map((c) => c.id);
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
export function withHiddenTrades(hiddenConds, conds, hiddenTrades, packages = null) {
  if (!hiddenTrades || !hiddenTrades.size) return hiddenConds;
  const add = conds.filter((c) => hiddenTrades.has(tradeKeyOf(c, packages)) && !hiddenConds.has(c.id)).map((c) => c.id);
  return add.length ? new Set([...hiddenConds, ...add]) : hiddenConds;
}

const words = (v) => norm(v).split(/[^a-z0-9]+/).filter(Boolean).map((w) => (w === "door" ? "doors" : w === "floor" || w === "floors" ? "flooring" : w));
/** The work package the canvas's Trade picker follows when a condition's tool is armed (R12: it stayed on Flooring while
 *  a Doors or Drywall condition was in hand): the package of that condition's trade by the one mapping above
 *  (tradeKeyOf) — its own package when that is the trade's, else the project's package of that trade (a "doors"
 *  condition follows "Doors & windows", "framing" follows "Drywall & framing"). "" when the project has no such package
 *  (the picker stays). With a strict lens on, only the condition's own package (or none) — any other would hide it. */
export function followPackageId(cond, packages = null, { lensOn = false } = {}) {
  const list = (Array.isArray(packages) ? packages : []).filter((p) => p && p.id);
  if (!cond || !list.length) return "";
  const key = tradeKeyOf(cond, list);
  const match = (p) => {
    const pk = packageKey(p);
    if (pk === key) return true;
    if (key === "general" || pk === "general") return false;
    const want = words(key);
    return want.length === 1 && [p.trade, p.label, p.suite_id].some((v) => words(v).includes(want[0]));
  };
  const hits = list.filter(match);
  const own = cond.work_package_id ? hits.find((p) => p.id === cond.work_package_id) : null;
  const pick = (own || hits[0])?.id || "";
  if (lensOn && pick && cond.work_package_id && pick !== cond.work_package_id) return "";
  return pick;
}
