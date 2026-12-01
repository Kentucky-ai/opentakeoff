// The addendum sheet picker's state (revisions, free flow): which addendum pages are paired, new, or still waiting,
// which earlier sheets are already taken, and what to do next. Pure, no DOM (scripts/test_sheet_link_picker.mjs).
// A page is DECIDED when it is linked to an earlier sheet, marked a new sheet, or marked as superseding nothing; a
// document page (narrative, spec text) needs no decision. Without the Plan Indexer nothing is pre-filled, so every
// drawing page starts undecided; with it, auto-links arrive linked but unconfirmed and the person reviews them.
import { tx } from "../i18n/index.js";

export const DECIDED = new Set(["linked", "new", "unlinked"]);
export const needsDecision = (row) => !!row && row.status !== "document" && !DECIDED.has(row.status);

/** Pages left to pair (drawing pages only), in the record's order. */
export function undecided(rows) {
  return (rows || []).filter(needsDecision);
}

/** The next page that still needs a decision after `currentId` (wrapping round); null when none is left. */
export function nextUndecided(rows, currentId) {
  const list = rows || [];
  const at = list.findIndex((r) => r.sheet_id === currentId);
  for (let i = 1; i <= list.length; i++) {
    const r = list[(at + i + list.length) % list.length];
    if (r && r.sheet_id !== currentId && needsDecision(r)) return r;
  }
  return null;
}

/** "3 pages · 1 paired · 1 new sheet · 1 left to pair" — what the picker says about its record. */
export function pickerSummary(rows) {
  const list = (rows || []).filter((r) => r.status !== "document");
  const n = (st) => list.filter((r) => r.status === st).length;
  const parts = [`${list.length} ${list.length === 1 ? "page" : "pages"}`];
  const paired = n("linked");
  const unconfirmed = list.filter((r) => r.status === "linked" && !r.match?.confirmed).length;
  if (paired) parts.push(`${paired} paired${unconfirmed ? ` (${unconfirmed} to review)` : ""}`);
  if (n("new")) parts.push(`${n("new")} new ${n("new") === 1 ? "sheet" : "sheets"}`);
  if (n("unlinked")) parts.push(`${n("unlinked")} replace nothing`);
  const left = undecided(list).length;
  parts.push(left ? `${left} left to pair` : "all decided");
  return parts.join(" · ");
}

/**
 * The earlier sheets to pick from for one addendum page: every link target, each with who already supersedes it
 * (another page of this record) so the picker can grey it out instead of failing on the server's 409, and a
 * `suggested` flag for the sheets the matcher or the sheet number pointed at. The page's own pick stays selectable.
 */
export function targetsFor(rows, targets, page) {
  const takenBy = new Map();
  for (const r of rows || []) if (r.status === "linked" && r.revises && r.sheet_id !== page?.sheet_id) takenBy.set(r.revises, r.sheet_id);
  const hinted = new Set((page?.candidates || []).map((c) => c.sheet_id));
  return (targets || []).map((t) => ({ ...t, takenBy: takenBy.get(t.sheet_id) || null, suggested: hinted.has(t.sheet_id), current: page?.revises === t.sheet_id }));
}

/** Narrow the earlier sheets by what the person types: a sheet number, part of a file name or a page ("p.3"). */
export function filterTargets(targets, query) {
  const q = String(query || "").trim().toLowerCase();
  if (!q) return targets || [];
  return (targets || []).filter((t) => `${t.sheet_no || ""} ${t.title || ""} ${t.sheet_id}`.toLowerCase().includes(q));
}

/** What the picker offers for a page in its state: the one-line hint shown on its card. */
export function pageHint(row) {
  if (!row) return "";
  switch (row.status) {
    case "linked": return row.match?.confirmed ? "Paired" : tx("Paired — check it");
    case "new": return tx("New sheet");
    case "unlinked": return tx("Replaces nothing");
    case "suggested": return tx("Suggested — pick to confirm");
    case "ambiguous": return tx("Several earlier sheets match — pick one");
    case "document": return tx("Narrative or spec page — nothing to pair");
    default: return tx("Pick the sheet it replaces, or mark it new");
  }
}

/** The 402 the Auto-match step answers without the Plan Indexer, in words (the card shows beside the button). */
export const AUTO_MATCH_NOTE = tx("Auto-match reads sheet numbers with the Plan Indexer. You can pair every page by hand without it.");
