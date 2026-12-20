import { tx } from "../i18n/index.js";
// What the Projects page shows (pages/Dashboard.jsx), as a pure decision its node test shares
// (scripts/test_projects_page_mode.mjs):
//   "loading" — the list, or whether any archived job exists, is still being asked;
//   "first"   — no job at all: the first-run page (one action, New project);
//   "list"    — the page itself: views, search, sort, the Archived toggle and the rows (or an empty state).
// Live test r30 (item 12d): archiving the only project left an empty active list, which read as a brand-new account —
// the first-run page, with no Archived toggle to get the job back. A company with archived jobs is not new.
// `count`: the active (or archived) list's length; `hasArchived`: whether any archived job exists (null: not asked yet).
export function projectsPageMode({ loaded = false, archivedView = false, count = 0, broken = 0, err = "", hasArchived = null } = {}) {
  if (!loaded) return "loading";
  if (archivedView || count > 0 || err || broken > 0) return "list";
  if (hasArchived == null) return "loading";
  return hasArchived ? "list" : "first";
}

/** Whether a project matches the Projects page's search: by what the row shows (name, client, location, owner), never by
 *  its hidden id (retest G12: "0" or "9" listed projects whose generated id happened to hold the digit). */
export function projectMatches(p, q) {
  const Q = String(q || "").trim().toLowerCase();
  if (!Q) return true;
  return [p?.name, p?.gc, p?.market, p?.owner].some((v) => String(v || "").toLowerCase().includes(Q));
}

/** What to say when archiving or restoring a project from the list fails: a project deleted elsewhere (a 404) in words
 *  (retest G13: the raw "project not found"), any other refusal as the server put it. */
export function archiveError(err, project) {
  if (err?.status === 404) return tx("{{name}} was deleted, so it's no longer in the list.", { name: project?.name || tx("This project") });
  return err?.message || tx("That didn't save. Try again.");
}
