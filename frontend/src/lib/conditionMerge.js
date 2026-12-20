// Merge conditions into one — "Merge into…".
//
// Two conditions that turn out to be one scope (the blank-condition run that booked 39 markers under "1", "2", …;
// an upper cabinet drawn as "UC" on one sheet and "UC-1" on another) used to take one reassign per marker. A merge
// moves EVERY takeoff of the source conditions onto the target and removes the sources, as one undoable step.
//
// What it decides, in the open:
//  - Quantities move, they are never copied: each takeoff has exactly one condition, so the sum of the target and
//    the sources before is the target after, and a source that had reached the estimate leaves it on the next send
//    (the same removal a delete makes). Nothing is counted twice.
//  - Build-up rows: a row the source carries that the target does not (same role + item = the same row, as
//    scopeCollision / the commit's `_row_identity` read it) is CARRIED to the target so no estimate line is lost;
//    a row both carry is the target's, once. Carried rows follow the target's whole quantity from then on.
//  - Only like with like: the same trade and the same way of measuring (area, length, count) — a count marker does
//    not become a square-foot condition.
// Pure; no React, no network.
import { normTag } from "./tags.js";
import { conditionMeasure } from "./measureChange.js";
import { tx } from "../i18n/index.js";

const rowKey = (r) => `${(r?.role || "").trim().toLowerCase()}|${(r?.item || "").trim().toLowerCase()}`;
const isRow = (r) => !!(r && (r.item || r.role));
// a pencilled ADD is not a real row yet (it travels with its review, not with a merge)
const isPencilAdd = (r) => r?.origin?.reviewed === false && r?.origin?.op === "add";

/** How a condition measures: its trade and the measure it takes off in (lib/measureChange.js conditionMeasure: area,
 *  linear, count, volume). Not the finish type: LVT, CPT, CT and a Floors & Rooms "UNASSIGNED FLOOR" are all Area (SF), but
 *  compared by flooring_type / a missing measure_kind they read as different, and Merge into offered nothing (QA 2026-12-15). */
export function measureOf(c) {
  return `${c?.trade || ""}:${conditionMeasure(c)}`;
}

/** Why `src` cannot merge into `target`, or "" when it can. */
export function mergeBlocker(src, target) {
  if (!src || !target) return tx("That condition is gone.");
  if (src.id === target.id) return tx("A condition cannot merge into itself.");
  if ((src.trade || "") !== (target.trade || "")) return tx("{{finish_tag}} is a {{v1}} condition and {{finish_tag2}} is a {{v2}} one.", { finish_tag: src.finish_tag, v1: src.trade || "finish", finish_tag2: target.finish_tag, v2: target.trade || "finish" });
  if (measureOf(src) !== measureOf(target)) return tx("{{finish_tag}} and {{finish_tag2}} do not measure the same way.", { finish_tag: src.finish_tag, finish_tag2: target.finish_tag });
  return "";
}

/**
 * What merging the conditions in `sourceIds` into `targetId` does, from one consistent state.
 * Returns { ok:false, reason } or { ok:true, target, sources, moveIds, carried, skipped, del, tags }.
 *  moveIds  — the takeoffs that change condition
 *  carried  — build-up rows added to the target (copies of the sources' rows it lacked)
 *  skipped  — source rows the target already had (kept once, the target's)
 */
export function planConditionMerge({ conditions = [], shapes = [] } = {}, sourceIds, targetId) {
  const target = conditions.find((c) => c.id === targetId);
  const ids = [...new Set(sourceIds || [])].filter((id) => id !== targetId);
  const sources = ids.map((id) => conditions.find((c) => c.id === id)).filter(Boolean);
  if (!target) return { ok: false, reason: tx("The condition to merge into is gone.") };
  if (!sources.length) return { ok: false, reason: tx("Pick at least one other condition to merge.") };
  for (const s of sources) {
    const why = mergeBlocker(s, target);
    if (why) return { ok: false, reason: why };
  }
  const del = new Set(sources.map((s) => s.id));
  const moveIds = shapes.filter((s) => del.has(s.condition_id)).map((s) => s.id);

  const have = new Set((target.buildup || []).filter((r) => isRow(r) && !isPencilAdd(r)).map(rowKey));
  const carried = [];
  const skipped = [];
  for (const s of sources) {
    for (const r of s.buildup || []) {
      if (!isRow(r) || isPencilAdd(r)) continue;
      const k = rowKey(r);
      if (have.has(k)) { skipped.push({ from: s.id, item: r.item || r.role }); continue; }
      have.add(k);   // two sources carrying the same new row carry it once
      carried.push({ from: s.id, row: r });
    }
  }
  return { ok: true, target, sources, moveIds, carried, skipped, del, tags: sources.map((s) => s.finish_tag) };
}

/**
 * The target after the merge: carried rows appended under fresh keys (`mintKey()`), inheritance links dropped (the
 * row is the target's own now), and any material group the carried rows belonged to left behind — a group is a
 * recipe choice on the source, not something to guess a place for on the target.
 */
export function mergedTarget(plan, mintKey) {
  const t = plan.target;
  if (!plan.carried.length) return t;
  const rows = plan.carried.map(({ row }) => {
    const { origin, origin_key, inherited, ...rest } = row;
    return { ...rest, key: mintKey() };
  });
  return { ...t, buildup: [...(t.buildup || []), ...rows] };
}

/** A sentence for the confirm dialog. */
export function describeMerge(plan, nShapesWord = (n) => `${n} takeoff${n === 1 ? "" : "s"}`) {
  if (!plan.ok) return plan.reason;
  const parts = [`${nShapesWord(plan.moveIds.length)} move to ${plan.target.finish_tag}`];
  if (plan.carried.length) parts.push(`${plan.carried.length} build-up row${plan.carried.length === 1 ? "" : "s"} it did not have come${plan.carried.length === 1 ? "s" : ""} along and price${plan.carried.length === 1 ? "s" : ""} all of its takeoffs`);
  if (plan.skipped.length) parts.push(`${plan.skipped.length} row${plan.skipped.length === 1 ? "" : "s"} it already has ${plan.skipped.length === 1 ? "is" : "are"} kept once`);
  return tx("{{parts2}}. {{v1}} {{v2}} removed.", { parts2: parts.join("; "), v1: plan.tags.length === 1 ? plan.tags[0] : `${plan.tags.length} conditions`, v2: plan.tags.length === 1 ? "is" : "are" });
}

/** Candidate targets for a source: every other condition it can merge into, same-tag-first. */
export function mergeTargets(conditions, srcId) {
  const src = (conditions || []).find((c) => c.id === srcId);
  if (!src) return [];
  const n = normTag(src.finish_tag);
  return conditions
    .filter((c) => c.id !== srcId && !mergeBlocker(src, c))
    .sort((a, b) => (normTag(b.finish_tag) === n) - (normTag(a.finish_tag) === n) || String(a.finish_tag).localeCompare(String(b.finish_tag)));
}
