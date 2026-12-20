// Which conditions the Conditions panel lists (the trade lens, TakeoffCanvas condScope). Pure, tested in
// scripts/test_condition_lens.mjs.
//
// The panel opens on "All": every trade the project uses (phase 5, 2026-11-20 — on General, the doors takeoff's DR-CHECK
// "check" suggestions were booked to the Doors & windows package and hidden until the person found "All"). A trade the
// person picks is strict (owner, 2026-10-31): a roofer on Roofing sees nothing of another trade, not its conditions and
// not its waiting AI suggestions. A condition with no package (a project from before packages) always shows.
//
// Nothing is hidden silently: work waiting in another trade — pending suggestions, or conditions the Assistant just
// created or filled — is counted per trade (`hiddenWork`) and the filter shows "3 new in Doors & windows", which switches
// to that trade when clicked.
import { isSuggestion } from "./suggestions.js";
import { tx } from "../i18n/index.js";
import { tradeLabelText } from "./tradeWords.js";

export const DEFAULT_COND_SCOPE = "all";

const inLens = (c, activePackageId) => !c.work_package_id || c.work_package_id === activePackageId;

export function lensConditions(conditions, { lensOn = false, activePackageId = "" } = {}) {
  const list = conditions || [];
  return lensOn ? list.filter((c) => inLens(c, activePackageId)) : list;
}

// Work the lens hides, per other trade, most first: [{ packageId, label, count }]. `count` is the pending suggestions in
// that trade, plus the conditions the Assistant created or filled there (`arrived`) that hold no pending suggestion.
export function hiddenWork(conditions, shapes, { lensOn = false, activePackageId = "", arrived = null, packages = [] } = {}) {
  if (!lensOn) return [];
  const byId = new Map((conditions || []).map((c) => [c.id, c]));
  const counts = new Map(), waiting = new Set();
  const bump = (c) => counts.set(c.work_package_id, (counts.get(c.work_package_id) || 0) + 1);
  for (const s of shapes || []) {
    const c = isSuggestion(s) ? byId.get(s.condition_id) : null;
    if (!c || inLens(c, activePackageId)) continue;
    waiting.add(c.id); bump(c);
  }
  for (const cid of arrived || []) {
    const c = byId.get(cid);
    if (c && !inLens(c, activePackageId) && !waiting.has(c.id)) bump(c);
  }
  // conditions with takeoff in another package are said too, not only new work (demo 2026-11-21: 18 kept door counts
  // sat under Doors & windows while the list showed General, and nothing said they were there)
  const kept = new Map();
  const withShapes = new Set((shapes || []).filter((s) => s?.condition_id).map((s) => s.condition_id));
  for (const c of conditions || []) {
    if (!c?.work_package_id || inLens(c, activePackageId) || waiting.has(c.id) || !withShapes.has(c.id)) continue;
    kept.set(c.work_package_id, (kept.get(c.work_package_id) || 0) + 1);
  }
  const label = (id) => tradeLabelText((packages || []).find((p) => p.id === id)?.label || id);
  const ids = new Set([...counts.keys(), ...kept.keys()]);
  return [...ids].map((packageId) => ({ packageId, label: label(packageId), count: counts.get(packageId) || 0, kept: kept.get(packageId) || 0 }))
    .sort((a, b) => b.count - a.count || b.kept - a.kept || a.label.localeCompare(b.label));
}

export const hiddenWorkText = (w) => (w.count
  ? tx("{{countN}} new in {{label}}", { countN: w.count, label: w.label })
  : tx("{{kept}} condition{{v1}} in {{label}} — switch", { kept: w.kept, v1: w.kept === 1 ? "" : "s", label: w.label }));

// What the Assistant's latest batch touched: conditions that are new since the last look, and the conditions of the
// suggestions that are new since the last look. `select` is the one to select: the newest suggestion's condition, else
// the newest condition — the caller selects it only when the panel lists it. Pure: the caller keeps the "seen" sets.
export function arrivalConditions({ conditions = [], seenConditionIds = null, freshShapes = [] } = {}) {
  const created = seenConditionIds ? conditions.filter((c) => !seenConditionIds.has(c.id)).map((c) => c.id) : [];
  const filled = [...new Set(freshShapes.map((s) => s.condition_id).filter(Boolean))];
  const touched = [...new Set([...created, ...filled])];
  const select = (freshShapes.length ? freshShapes[freshShapes.length - 1].condition_id : "") || created[created.length - 1] || "";
  return { touched, select };
}

// Whether the panel lists this condition under the current lens (the server merge selects only a listed condition).
export const listedUnderLens = (c, { lensOn = false, activePackageId = "" } = {}) => !!c && (!lensOn || inLens(c, activePackageId));

// The picked trade's list emptied under the person (final walk 2026-12-15: deleting the last condition of the trade
// left "No … conditions yet. Add one, or show All." in the Conditions column): the same trade, the same view, it listed
// conditions a moment ago and lists none now while the project still has some. The list falls back to All then. Picking
// a trade that has nothing yet keeps its empty view (that is a choice, not a removal). `prev` / `next`:
// { scope, packageId, listed, total } — the lens scope, the trade, how many conditions it lists, how many the job has.
export function lensEmptiedScope(prev, next) {
  if (!prev || !next || next.scope === DEFAULT_COND_SCOPE) return null;
  if (prev.scope !== next.scope || prev.packageId !== next.packageId) return null;
  return prev.listed > 0 && next.listed === 0 && next.total > 0 ? DEFAULT_COND_SCOPE : null;
}
