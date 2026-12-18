// Symbol-sweep commit target + discard guard — pure, so the review panel, the
// bottom bar, the cross-sheet list and commitSweep/commitSweepAll all agree on
// WHERE a reviewed sweep lands and WHEN throwing it away needs a second look.
//
// Why this exists (live report, 2026-10-18): Commit with no active condition
// used to return with only a status-line "Pick or add a condition first." —
// the sweep stayed staged, the estimator pressed Escape, and the global
// Escape reset discarded every match and every answered question. Now the
// panel names the target itself ("Count as"), a new count condition can be
// named on the spot, and Escape on reviewed work asks before discarding.
//
// A target is {kind: "existing", id} | {kind: "new", name} | null.
import { roleAllowed, policyMessage } from "./measurePolicy.js";
import { genericConditionSpec } from "./genericConditions.js";
import { normTag } from "./tags.js";
import { sweepTally, commitRows } from "./sweepReview.js";
import { tx } from "../i18n/index.js";

/** Conditions a sweep may count into: the measure policy allows `count`, and
 * they belong to the active work package (or predate packages). The ACTIVE
 * condition is always offered, whatever its package: the estimator picked it on
 * the rail, and a condition made by the Assistant or an import under another
 * trade ("structural steel" while the work package is still "General") left the
 * panel saying "Choose a condition" with that very condition missing from the
 * list. Explicit count/each conditions first — they are what a sweep is usually
 * for — the rest keep the condition bar's order. */
export function countableConditions(conditions, packageId = "", activeId = "") {
  const ok = (conditions || []).filter((c) => c && roleAllowed(c, "count")
    && (!packageId || !c.work_package_id || c.work_package_id === packageId || (!!activeId && c.id === activeId)));
  const isCount = (c) => !!c.trade && (c.measure_kind === "count" || c.measure_kind === "each");
  return [...ok.filter(isCount), ...ok.filter((c) => !isCount(c))];
}

/** The target the panel opens on: the active condition when it takes counts,
 * otherwise nothing — never a silent guess at some other condition. */
export function defaultTarget(conditions, activeId, packageId = "") {
  if (!activeId) return null;
  return countableConditions(conditions, packageId, activeId).some((c) => c.id === activeId)
    ? { kind: "existing", id: activeId } : null;
}

/** What Commit will do with `target`, or why it can't yet.
 *   {ok: true, kind: "existing", cond}   count into that condition
 *   {ok: true, kind: "new", name}        mint a count condition named `name`
 *   {ok: false, hint}                    one short line for the panel
 * A typed name that IS an existing countable condition (tag identity, the
 * normTag rule) reuses it rather than minting a duplicate; one that names a
 * condition measured some other way is refused with that condition's policy
 * sentence, not quietly minted beside it. */
export function resolveTarget(target, conditions, packageId = "") {
  if (!target) return { ok: false, hint: tx("Choose a condition to count into, or name a new one.") };
  if (target.kind === "existing") {
    const cond = (conditions || []).find((c) => c.id === target.id);
    if (!cond) return { ok: false, hint: tx("That condition is gone — choose another.") };
    if (!roleAllowed(cond, "count")) return { ok: false, hint: policyMessage(cond) };
    return { ok: true, kind: "existing", cond };
  }
  if (target.kind === "new") {
    const name = String(target.name || "").trim();
    if (!name) return { ok: false, hint: tx("Name the new count (e.g. SD-3 supply diffuser).") };
    if (name.length > 120) return { ok: false, hint: tx("Keep the name under 120 characters.") };
    const same = (conditions || []).filter((c) => c && normTag(c.finish_tag) === normTag(name)
      && (!packageId || !c.work_package_id || c.work_package_id === packageId));
    const countable = same.find((c) => roleAllowed(c, "count"));
    if (countable) return { ok: true, kind: "existing", cond: countable };
    if (same.length) return { ok: false, hint: tx("{{v1}} Pick another name.", { v1: policyMessage(same[0]) || tx("{{finish_tag}} already exists.", { finish_tag: same[0].finish_tag }) }) };
    return { ok: true, kind: "new", name };
  }
  return { ok: false, hint: tx("Choose a condition to count into, or name a new one.") };
}

/** The `generic` input mintCondition takes for a new count condition — the
 * AddConditionDialog "any trade" shape with measure_kind "count", so the
 * minted condition's policy (GENERIC_POLICY.count) actually allows counts.
 * A flooring package has no count kind of its own, so it mints under
 * "general", exactly as the dialog defaults. */
export function newCountInput(trade, workPackageId = "") {
  const t = String(trade || "").trim().toLowerCase();
  return { ...genericConditionSpec(!t || t === "flooring" ? "general" : t, "count", ""),
    parameter_metadata: {}, work_package_id: workPackageId || "" };
}

/** How much reviewed work Escape would throw away, read off the review's one
 * tally (sweepReview.sweepTally) so the Dismiss wording, the panel and the
 * toast never disagree: the markers Keep would write ("sure": the boxed one
 * when counted, every match not left out — or, with the cross-sheet list up,
 * every sheet's matches) and the questions already answered (every question
 * that is no longer "to check"). `seed` is 1 when the boxed one is among them. */
export function reviewedWork(sweep, sweepAll = null) {
  if (!sweep) return { matches: 0, answers: 0, seed: 0 };
  const t = sweepTally({ ...sweep, matches: sweep.matches || [], withheld: sweep.withheld || [] });
  const seed = commitRows({ ...sweep, matches: sweep.matches || [], withheld: sweep.withheld || [] }).seed ? 1 : 0;
  const across = sweepAll?.rows ? sweepAll.rows.reduce((n, r) => n + (r.matches?.length || 0), 0) : 0;
  const otherAnswers = sweepAll?.rows?.reduce((n,r) => r.source ? n : n + (r.accepted?.length || 0) + (r.dismissed?.length || 0), 0) || 0;
  const answers = (sweep.withheld?.length || 0) - t.open + otherAnswers;
  return { matches: Math.max(t.sure, across), answers, seed: across > t.sure ? 0 : seed };
}

/** Escape with nothing reviewed keeps today's one-press behaviour (the boxed
 * one alone is not reviewed work: a new box finds it again). */
export function worthConfirmingDiscard(sweep, sweepAll = null) {
  const w = reviewedWork(sweep, sweepAll);
  return w.matches - w.seed + w.answers > 0;
}

/** The Dismiss button / armed-Escape wording: says what goes (Keep / Dismiss, lib/vocabulary.js). */
export function discardLabel(sweep, sweepAll = null) {
  const { matches, answers } = reviewedWork(sweep, sweepAll);
  const parts = [];
  if (matches) parts.push(`${matches} match${matches === 1 ? "" : "es"}`);
  if (answers) parts.push(`${answers} answer${answers === 1 ? "" : "s"}`);
  return parts.length ? tx("Dismiss {{parts2}}", { parts2: parts.join(" + ") }) : "Dismiss";
}

/** The post-commit line, naming where the count went. */
export function countedMessage(n, tag, extra = "") {
  return tx("Counted {{n}} to {{v1}}{{extra}} (⌘Z undoes).", { n, v1: tag || tx("the condition"), extra });
}
