// The addendum sheet picker's state (revisions, free flow): which addendum pages are paired, new, or still waiting,
// which earlier sheets are already taken, and what to do next. Pure, no DOM (scripts/test_sheet_link_picker.mjs).
// A page is DECIDED when it is linked to an earlier sheet, marked a new sheet, or marked as superseding nothing; a
// document page (narrative, spec text) needs no decision. Without the Plan Indexer nothing is pre-filled, so every
// drawing page starts undecided; with it, auto-links arrive linked but unconfirmed and the person reviews them.
import { tx } from "../i18n/index.js";

export const DECIDED = new Set(["linked", "new", "unlinked", "attached"]);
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
  // said in the reader's language, singular and plural apart (B37: this was English in every language)
  const parts = [list.length === 1 ? tx("1 page") : tx("{{n}} pages", { n: list.length })];
  const paired = n("linked");
  const unconfirmed = list.filter((r) => r.status === "linked" && !r.match?.confirmed).length;
  if (paired) parts.push(unconfirmed ? tx("{{n}} paired ({{review}} to review)", { n: paired, review: unconfirmed }) : tx("{{n}} paired", { n: paired }));
  if (n("new")) parts.push(n("new") === 1 ? tx("1 new sheet") : tx("{{n}} new sheets", { n: n("new") }));
  if (n("unlinked")) parts.push(n("unlinked") === 1 ? tx("1 replaces nothing") : tx("{{n}} replace nothing", { n: n("unlinked") }));
  // pairs the sheet numbers suggest wait for one click each, not for a hand pairing (H09 verify: "15 left to pair"
  // read as if nothing had been matched while all 15 were suggested)
  const sugg = n("suggested");
  if (sugg) parts.push(sugg === 1 ? tx("1 suggested by sheet number: confirm it") : tx("{{n}} suggested by sheet number: confirm them", { n: sugg }));
  const left = undecided(list).filter((r) => r.status !== "suggested").length;
  parts.push(left ? tx("{{n}} left to pair", { n: left }) : sugg ? tx("nothing else to pair") : tx("all decided"));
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

/** "large_set_60.pdf#3" → "large_set_60 p.3": the label the picker shows for a page (and that its search must find). */
export function pageWords(sheetId) {
  const s = String(sheetId || "");
  const hash = s.lastIndexOf("#");
  const file = hash > 0 ? s.slice(0, hash) : s, page = hash > 0 ? Number(s.slice(hash + 1)) || 1 : 1;
  return `${file.replace(/\.pdf$/i, "")} p.${page}`;
}

const squash = (v) => String(v || "").toLowerCase().replace(/[\s\-_]+/g, "");

/** Narrow the earlier sheets by what the person types: a sheet number (as printed, "A-111" = "A111"), a title, part of
 * a file name or a page ("p.3", "large_set_60 p.3") — every word of what the row SHOWS matches (B34). */
export function filterTargets(targets, query) {
  const q = String(query || "").trim().toLowerCase();
  if (!q) return targets || [];
  const words = q.split(/\s+/).filter(Boolean);
  return (targets || []).filter((t) => {
    const hay = `${t.sheet_no || ""} ${t.title || ""} ${t.sheet_id} ${pageWords(t.sheet_id)}`.toLowerCase();
    if (hay.includes(q)) return true;
    if (t.sheet_no && squash(t.sheet_no) === squash(q)) return true;
    return words.every((w) => hay.includes(w) || (t.sheet_no && squash(t.sheet_no).includes(squash(w))));
  });
}

/** What the picker offers for a page in its state: the one-line hint shown on its card. */
export function pageHint(row) {
  if (!row) return "";
  switch (row.status) {
    case "linked": return row.match?.confirmed ? "Paired" : tx("Paired — check it");
    case "new": return tx("New sheet");
    case "unlinked": return tx("Replaces nothing");
    case "suggested": return tx("Suggested by sheet number — confirm it");
    case "attached": return tx("Sketch — attached, replaces nothing");
    case "ambiguous": return tx("Several earlier sheets match — pick one");
    case "document": return tx("Narrative or spec page — nothing to pair");
    default: return tx("Pick the sheet it replaces, or mark it new");
  }
}

/** The 402 the Auto-match step answers without the Plan Indexer, in words (the card shows beside the button). */
export const AUTO_MATCH_NOTE = tx("Auto-match reads sheet numbers with the Plan Indexer. You can pair every page by hand without it.");

/** Pages the sheet numbers SUGGEST (read free, or by the Plan Indexer without corroboration) with one earlier sheet:
 * "Confirm N suggested pairs" accepts them all (each one is a person's link, confirmed). */
export function suggestedPairs(rows) {
  return (rows || []).filter((r) => r.status === "suggested" && (r.candidates || []).length >= 1 && r.candidates[0]?.sheet_id);
}

/** "A2.1 · addendum_02 p.2" — a page named by its sheet number when one was read, its file and page always. */
export function sheetPageLabel(row) {
  if (!row) return "";
  const where = pageWords(row.sheet_id);
  return row.sheet_no ? `${row.sheet_no} · ${where}` : where;
}
