// Two conditions, one scope item, one build-up — what still gets decided for him.
//
// The commit sums every condition that RESOLVES to the same scope item into one
// group (backend/main.py commit_annotations `_resolve`: an explicit
// scope_item_id first, then tag identity). Quantities add up, which is right —
// two conditions of one finish are one line on the bid.
//
// The case this file was born for: the wall tile was twinned into "CT" and "CT — CT shower" and put a liquid waterproofing on the
// shower. Both conditions carried the same scope_item_id, the commit kept plain
// CT's build-up because it met it first, and the waterproofing never reached the
// Estimates tab. This file's first job was to SAY so before the send.
//
// It doesn't need to any more: `_merge_buildups` merges them. A row only some of
// the conditions carry survives and is quantified off its own carriers (the
// shower's membrane off the shower's 757 SF, not the job's 2,657 SF of wall).
// Nothing is dropped, so nothing is warned about.
//
// What the merge still decides silently is a row they BOTH carry with different
// numbers: the keeper's waste, coverage and spec'd product win. That is the one
// thing left worth a sentence — 7% waste on one twin and 10% on the other means
// one of them is not what the estimator typed, and the difference is money.
//
// Same resolution rule and same keeper rule as the commit, so what it reports is
// what the commit does. Pure; no React, no network.
import { normTag } from "./tags.js";
import { tx } from "../i18n/index.js";

// A row's identity across two conditions: the material, in the role it plays.
// Mirrors backend main.py `_row_identity` — a twin is minted by copying, so the
// row keys differ while the identity does not.
const rowKey = (r) => `${(r.role || "").trim().toLowerCase()}|${(r.item || "").trim().toLowerCase()}`;
const hasRows = (c) => ((c.buildup || []).some((r) => r && (r.item || r.role)));
const num = (v) => (v == null || v === "" ? null : Number(v));

// The fields the keeper wins. Waste and coverage are the two that move a quantity;
// the spec'd product is what gets ordered. Everything else on a row (its key, its
// notes, its grout geometry) either follows from these or never reaches the bid.
const CONFLICT_FIELDS = [
  // 0.07 → "7%", not "7.0%": the fraction × 100 is 7.000000000000001 in binary
  // floating point, so a bare remainder test reads every whole percent as fractional.
  { key: "waste_pct", label: "waste", fmt: (v) => `${Number((Number(v) * 100).toFixed(2))}%` },
  { key: "coverage", label: "coverage", fmt: (v) => `${Number(v)}` },
  { key: "product_key", label: "product", fmt: (v) => String(v).split("/").pop() },
];

function conflictsBetween(keeperRow, row) {
  const out = [];
  for (const f of CONFLICT_FIELDS) {
    const a = f.key === "product_key" ? (keeperRow[f.key] || "") : num(keeperRow[f.key]);
    const b = f.key === "product_key" ? (row[f.key] || "") : num(row[f.key]);
    if (f.key === "product_key") {
      if (a !== b && a && b) out.push({ field: f.label, kept: f.fmt(a), lost: f.fmt(b) });
    } else if (a != null && b != null && Math.abs(a - b) > 1e-9) {
      out.push({ field: f.label, kept: f.fmt(a), lost: f.fmt(b) });
    }
  }
  return out;
}

/**
 * @param {Array} conditions the canvas's conditions
 * @param {Array} shapes     the canvas's shapes — a condition with none commits
 *                           nothing and cannot collide with anything
 * @returns {Array<{ key: string, by: "link"|"tag", winner: {id,finish_tag},
 *                   losers: Array<{id, finish_tag, conflicts: Array<{item, field, kept, lost}>}> }>}
 *   One entry per scope item that more than one condition lands on AND where a
 *   later condition's copy of a shared row carries a different waste, coverage or
 *   spec'd product. Two conditions whose shared rows agree are the ordinary twin:
 *   nothing is decided for him, so nothing is reported.
 */
export function scopeCollisions(conditions = [], shapes = []) {
  // commit order is SHAPE order — the group meets its conditions in the order
  // their first shape appears, and that is which build-up is the keeper
  const firstShapeAt = new Map();
  (shapes || []).forEach((s, i) => {
    if (s && s.condition_id != null && !firstShapeAt.has(s.condition_id)) firstShapeAt.set(s.condition_id, i);
  });
  const groups = new Map();
  for (const c of conditions || []) {
    if (!c || !c.finish_tag || !firstShapeAt.has(c.id)) continue;
    const key = c.scope_item_id ? `id:${c.scope_item_id}` : `tag:${normTag(c.finish_tag)}`;
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key).push(c);
  }
  const out = [];
  for (const [key, raw] of groups) {
    if (raw.length < 2) continue;
    const cs = raw.slice().sort((a, b) => firstShapeAt.get(a.id) - firstShapeAt.get(b.id));
    // the keeper is the first NON-EMPTY build-up, exactly as the commit picks it
    const winner = cs.find(hasRows);
    if (!winner) continue;                      // nobody carries materials — nothing to decide
    const kept = new Map();
    for (const r of (winner.buildup || [])) if (r && (r.item || r.role)) kept.set(rowKey(r), r);
    const losers = cs
      .filter((c) => c.id !== winner.id)
      .map((c) => {
        const conflicts = [];
        for (const r of (c.buildup || [])) {
          if (!r || !(r.item || r.role)) continue;
          const k = kept.get(rowKey(r));
          if (!k) continue;                     // unique to this condition — it MERGES, see above
          for (const cf of conflictsBetween(k, r)) conflicts.push({ item: r.item || r.role, ...cf });
        }
        return { id: c.id, finish_tag: c.finish_tag, conflicts };
      })
      .filter((l) => l.conflicts.length);
    if (losers.length) {
      out.push({ key, by: key.startsWith("id:") ? "link" : "tag",
                 winner: { id: winner.id, finish_tag: winner.finish_tag }, losers });
    }
  }
  return out;
}

/** What the estimator can do about it, in one sentence per kind.
 *  A LINKED collision is one click — the condition is pointed at an item that
 *  belongs to another tag, and dropping the link lets it mint its own, which
 *  gives its rows their own numbers back.
 *  A TAG collision is a naming decision, which belongs to the estimator: two conditions genuinely
 *  called the same thing ARE one scope item, and the way to separate them is to
 *  name the variant (which bakes into the tag — see lib/variants). */
export const collisionFix = (c) => (c.by === "link"
  ? tx("Give it its own scope item to keep its own numbers — it is pointed at one that belongs to another tag.")
  : tx("Name the variant so the two stop sharing a tag — same tag, same scope item, one set of numbers."));
