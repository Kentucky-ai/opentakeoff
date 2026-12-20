// "A101 has the same sheet number as A-101. Record it as an addendum?" (live 2026-12-14): a plan file uploaded as plain
// sheets whose sheet numbers the set already has (the plan index summary's possible_revisions, backend plan_index.py)
// is offered to the existing Record-an-addendum flow, preselected with that file. "Not an addendum" hides the offer
// for that file in this browser. Pure helpers (scripts/test_possible_revisions.mjs); storage never throws.
import { tx } from "../i18n/index.js";

const DISMISS_KEY = (projectId) => `ot:revision-offer-dismissed:${projectId}`;

/** One notice per file, in the summary's order: {file, text, pages}. Files dismissed, or that a person can no longer
 * record (not offered by Documents › Addenda: owned by a record, the base set, added as new sheets), are left out. */
export function revisionNotices(possible, { dismissed = [], offered = null } = {}) {
  const hidden = new Set(dismissed || []);
  const byFile = new Map();
  for (const p of possible || []) {
    if (!p?.file || !(p.matches || []).length || hidden.has(p.file)) continue;
    if (offered && !offered.has(p.file)) continue;
    if (!byFile.has(p.file)) byFile.set(p.file, []);
    byFile.get(p.file).push(p);
  }
  return [...byFile].map(([file, pages]) => ({ file, pages, text: noticeText(file, pages) }));
}

function noticeText(file, pages) {
  const sheet = pages[0].sheet_no || file;
  const match = [...new Set((pages[0].matches || []).map((m) => m.sheet_no).filter(Boolean))].join(", ") || sheet;
  if (pages.length === 1) return tx("{{sheet}} has the same sheet number as {{match}}. Record it as an addendum?", { sheet, match });
  const list = pages.slice(0, 4).map((p) => p.sheet_no).join(", ") + (pages.length > 4 ? " …" : "");
  return tx("{{count}} sheets of {{file}} have the same sheet numbers as sheets already in this project ({{list}}). Record it as an addendum?",
    { count: pages.length, file, list });
}

function store() { try { return window.localStorage; } catch { return null; } }

/** The files whose offer was dismissed in this browser. */
export function loadDismissed(projectId) {
  try { const v = JSON.parse(store()?.getItem(DISMISS_KEY(projectId)) || "[]"); return Array.isArray(v) ? v.map(String) : []; } catch { return []; }
}

/** Dismiss the offer for one file (kept for the next visit); returns the new list. */
export function dismissFile(projectId, file, current = loadDismissed(projectId)) {
  const next = [...new Set([...(current || []), String(file)])];
  try { store()?.setItem(DISMISS_KEY(projectId), JSON.stringify(next)); } catch { /* private window: this view only */ }
  return next;
}
