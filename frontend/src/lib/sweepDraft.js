// Symbol-sweep review DRAFTS — a reviewed-but-uncommitted sweep survives a
// reload. Pure + node-testable; `storage` is passed in (window.localStorage
// in the app, a Map-backed stub in the tests).
//
// Per-viewer convenience, not durable state: a draft lives only in this
// browser, it can come back empty (private window, cleared site data), and
// every read and write is wrapped so a throwing accessor never breaks the
// canvas. It is never re-staged silently — the canvas offers Resume /
// Discard — and it is dropped when the sheet's source file changed (its
// sha256), when it is older than a week, or when it no longer parses as a
// review. Commit and an explicit discard clear it.
import { tx } from "../i18n/index.js";

export const DRAFT_VERSION = 1;
export const DRAFT_TTL_MS = 7 * 24 * 3600 * 1000;
/** A review past this many characters isn't kept (localStorage is ~5 MB a
 * site, shared with every other per-user preference). */
export const DRAFT_MAX_CHARS = 600_000;
const PREFIX = "ot.sweepDraft.v1:";

export const draftKey = (projectId, sheetKey) => `${PREFIX}${projectId}:${sheetKey}`;

const isIdx = (a, n) => Array.isArray(a) && a.every((i) => Number.isInteger(i) && i >= 0 && i < n);
const isPt = (p) => Array.isArray(p) && p.length >= 2 && Number.isFinite(p[0]) && Number.isFinite(p[1]);

/** Is `sweep` a review this canvas can stage again? */
export function validSweep(s) {
  if (!s || typeof s !== "object" || typeof s.key !== "string") return false;
  if (!Array.isArray(s.matches) || !Array.isArray(s.withheld)) return false;
  if (!s.matches.every((m) => m && isPt(m.at)) || !s.withheld.every((q) => q && isPt(q.at))) return false;
  if (!isIdx(s.accepted || [], s.withheld.length) || !isIdx(s.dismissed || [], s.withheld.length)) return false;
  if (!s.seed || !isPt(s.seed.center)) return false;
  return true;
}

/** The stored text for a draft, or null when it can't or shouldn't be kept
 * (invalid, nothing reviewed, too big). `extra` carries the UI state around
 * the review: the chosen target. */
export function serialiseDraft({ projectId, sheetKey, sha = "", sweep, extra = {}, now = Date.now() }) {
  if (!validSweep(sweep) || sweep.key !== sheetKey) return null;
  if (!sweep.matches.length && !(sweep.accepted?.length || sweep.dismissed?.length)) return null;
  let text;
  try { text = JSON.stringify({ v: DRAFT_VERSION, project: String(projectId), key: sheetKey, sha: sha || "", savedAt: now, sweep, extra }); }
  catch { return null; }
  return text.length > DRAFT_MAX_CHARS ? null : text;
}

/** Parse + validate a stored draft. {ok: true, draft} or {ok: false, why}
 * where why is "missing" | "corrupt" | "expired" | "source_changed" |
 * "mismatch". Anything but ok means the caller drops it. */
export function parseDraft(text, { projectId, sheetKey, sha = "", now = Date.now() }) {
  if (text == null || text === "") return { ok: false, why: "missing" };
  let d;
  try { d = JSON.parse(text); } catch { return { ok: false, why: "corrupt" }; }
  if (!d || d.v !== DRAFT_VERSION || !validSweep(d.sweep)) return { ok: false, why: "corrupt" };
  if (d.project !== String(projectId) || d.key !== sheetKey || d.sweep.key !== sheetKey) return { ok: false, why: "mismatch" };
  if (!Number.isFinite(d.savedAt) || now - d.savedAt > DRAFT_TTL_MS || d.savedAt - now > 60_000) return { ok: false, why: "expired" };
  if ((d.sha || "") !== (sha || "")) return { ok: false, why: "source_changed" };
  return { ok: true, draft: d };
}

/** One line for the Resume banner. */
export function draftSummary(d) {
  const n = d?.sweep?.matches?.length || 0;
  const a = (d?.sweep?.accepted?.length || 0) + (d?.sweep?.dismissed?.length || 0);
  return tx("Unfinished symbol sweep ({{n}} match{{v1}}{{v2}})", { n, v1: n === 1 ? "" : "es", v2: a ? tx(", {{a}} answered", { a }) : "" });
}

// ── storage wrappers: never throw ──────────────────────────────────────────

/** How many of a draft's questions the estimator answered. */
export function draftAnswered(d) {
  return (d?.sweep?.accepted?.length || 0) + (d?.sweep?.dismissed?.length || 0);
}

export function saveDraft(storage, args) {
  try {
    const k = draftKey(args.projectId, args.sheetKey);
    // another review's answers are never written over (nor cleared) by this one: a new sweep of the same sheet keeps
    // the old draft until the estimator resumes it, discards it or confirms replacing it (the canvas asks first)
    const kept = parseDraft(storage.getItem(k), { projectId: args.projectId, sheetKey: args.sheetKey, sha: args.sha, now: args.now ?? Date.now() });
    if (kept.ok && draftAnswered(kept.draft) && (kept.draft.sweep.reviewId || null) !== (args.sweep?.reviewId || null)) return false;
    const text = serialiseDraft(args);
    if (text) storage.setItem(k, text);
    else storage.removeItem(k);   // nothing worth keeping (or too big): no stale draft either
    return !!text;
  } catch { return false; }
}

/** The draft for this project+sheet, or null — an invalid/expired/stale one
 * is removed on the way. */
export function loadDraft(storage, { projectId, sheetKey, sha = "", now = Date.now() }) {
  let text = null;
  try { text = storage.getItem(draftKey(projectId, sheetKey)); } catch { return null; }
  const r = parseDraft(text, { projectId, sheetKey, sha, now });
  if (r.ok) return r.draft;
  if (r.why !== "missing") clearDraft(storage, projectId, sheetKey);
  return null;
}

/** Close the Resume banner without throwing the draft away: the draft stays (Resume comes back before a new sweep
 * replaces it) but is no longer offered on its own. Kept in the draft itself, so it lasts exactly as long as the draft. */
export function hideDraft(storage, projectId, sheetKey) {
  try {
    const k = draftKey(projectId, sheetKey);
    const d = JSON.parse(storage.getItem(k) || "null");
    if (!d || typeof d !== "object") return false;
    storage.setItem(k, JSON.stringify({ ...d, hidden: true }));
    return true;
  } catch { return false; }
}

export function clearDraft(storage, projectId, sheetKey) {
  try { storage.removeItem(draftKey(projectId, sheetKey)); } catch { /* storage unavailable: nothing to clear */ }
}
