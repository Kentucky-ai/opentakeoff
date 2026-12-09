// Quantities still waiting as suggestions, seen from the estimate and the project's Home (UI rewrite 2026-10-30,
// audit #29 and #31). A condition whose shapes are all Suggested has no kept quantity, so the estimate cannot price
// it; these helpers say how many suggestions wait, on which sheets, and link to the canvas review that keeps them.
//
// THE CANVAS REVIEW LINK (contract with workstream C, which builds the canvas review mode):
//   /projects/:id/canvas?review=<conditionId>&sheet=<sheet_id>
//     review  the canvas condition id whose suggestions to review, or "all" for every pending suggestion
//     sheet   optional: the sheet to open first (the sheet_id shapes carry, "file.pdf#13"); without it the canvas
//             opens the first sheet that has one of those suggestions
// The canvas opens in review mode filtered to that condition. Links are built only by reviewLink() below.
//
// Pure (no React, no fetches): scripts/test_estimate_review_queue.mjs pins it.
import { isSuggestion } from "./suggestions.js";
import { proposalFlags } from "./proposalReview.js";
import { plural } from "./vocabulary.js";
import { tx } from "../i18n/index.js";

const normTag = (s) => String(s || "").toUpperCase().replace(/[\s\-._]+/g, "");

/** "/projects/p1/canvas?review=cnd-1&sheet=a.pdf%2313" — the one place the review URL is written. */
export function reviewLink(projectId, conditionId = "all", sheetId = "") {
  const q = new URLSearchParams({ review: conditionId || "all" });
  if (sheetId) q.set("sheet", sheetId);
  return `/projects/${encodeURIComponent(projectId)}/canvas?${q}`;
}

/** sheet_id → printed sheet number ("A101"), from the plan index's sheets; falls back to "p.13". */
export function sheetLabeler(sheets = []) {
  const byId = new Map((sheets || []).map((s) => [s.sheet_id || s.key, s.sheet_no || ""]));
  return (sheetId) => byId.get(sheetId) || (String(sheetId || "").match(/#(\d+)$/) ? `p.${String(sheetId).match(/#(\d+)$/)[1]}` : "p.1");
}

/**
 * Pending suggestions per canvas condition: Map(conditionId → { id, tag, count, flagged, kept, sheets: [{ id, label, count }] }),
 * sheets by count (most first). `kept` is how many of the condition's shapes are already kept; `flagged` how many of the
 * pending ones carry a flag (a revision carry crossing changed linework, a weak trace…): Keep all leaves those for a
 * look on the canvas, so the Estimate offers it only for the rest (verify-b, H05 B8).
 */
export function pendingByCondition(annotations, sheets = []) {
  const label = sheetLabeler(sheets);
  const conds = new Map((annotations?.conditions || []).map((c) => [c.id, c]));
  const out = new Map();
  for (const shape of annotations?.shapes || []) {
    const c = conds.get(shape.condition_id);
    if (!c) continue;
    let row = out.get(c.id);
    if (!row) out.set(c.id, row = { id: c.id, tag: c.finish_tag || "", count: 0, flagged: 0, kept: 0, bySheet: new Map() });
    if (!isSuggestion(shape)) { row.kept++; continue; }
    row.count++;
    if (proposalFlags(shape.origin || {}).length) row.flagged++;
    row.bySheet.set(shape.sheet_id || "", (row.bySheet.get(shape.sheet_id || "") || 0) + 1);
  }
  for (const row of out.values()) {
    row.sheets = [...row.bySheet.entries()].map(([id, count]) => ({ id, label: label(id), count })).sort((a, b) => b.count - a.count);
    delete row.bySheet;
  }
  return out;
}

/** The pending entry for an estimate line's finish tag (scope items carry the condition's tag, not its id). */
export function pendingForTag(pending, tag) {
  const key = normTag(tag);
  if (!key) return null;
  for (const row of pending.values()) if (row.count && normTag(row.tag) === key) return row;
  return null;
}

/** "3 suggestions on A101 waiting" / "12 suggestions on A101 and 2 more sheets waiting". */
export function waitingText(row) {
  if (!row?.count) return "";
  const [first, ...rest] = row.sheets;
  const where = !first ? "" : rest.length ? ` on ${first.label} and ${plural(rest.length, "more sheet")}` : ` on ${first.label}`;
  return `${plural(row.count, "suggestion")}${where} waiting`;
}

/** Conditions with suggestions and no estimate line to show them on (nothing kept, so nothing reached the scope). */
export function waitingWithoutLines(pending, lines = []) {
  const tags = new Set((lines || []).map((l) => normTag(l.finish_tag)).filter(Boolean));
  return [...pending.values()].filter((row) => row.count && !tags.has(normTag(row.tag)));
}

/**
 * Home's "Take off the quantities" step (audit #29): done only when nothing waits as a suggestion and every
 * condition has a kept quantity. Returns { done, detail, href? }.
 */
export function takeoffStep(annotations, sheets = [], projectId = "") {
  const conditions = annotations?.conditions || [];
  const pending = pendingByCondition(annotations, sheets);
  let waiting = 0;
  const onSheets = new Set();
  for (const row of pending.values()) {
    waiting += row.count;
    for (const s of row.sheets) onSheets.add(s.id);
  }
  const empty = conditions.filter((c) => !(pending.get(c.id)?.kept > 0));
  if (waiting) {
    return { done: false, waiting, detail: tx("{{plural}} to review on {{plural2}}", { plural: plural(waiting, "suggestion"), plural2: plural(onSheets.size, "sheet") }),
      href: projectId ? reviewLink(projectId, "all") : "" };
  }
  if (!conditions.length) return { done: false, waiting: 0, detail: tx("Nothing measured yet") };
  if (empty.length) {
    const names = empty.slice(0, 3).map((c) => c.finish_tag || "untitled").join(", ");
    return { done: false, waiting: 0, detail: tx("{{plural}} with no kept quantity: {{names}}{{v1}}", { plural: plural(empty.length, "condition"), names, v1: empty.length > 3 ? "…" : "" }) };
  }
  return { done: true, waiting: 0, detail: tx("{{plural}} measured and kept", { plural: plural(conditions.length, "condition") }) };
}
