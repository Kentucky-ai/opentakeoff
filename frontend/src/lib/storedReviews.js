// The Run models button's "Review doors (N left)" / "Review walls (N left)" after a page reload (bug 2026-12-15: the
// entries were only the open suite's count in memory, so a reload dropped them while the reviews still waited). The
// counts come back from what the server keeps for the project: the walls / windows models' stored reads
// (GET plan-models/<kind>, read without waking the model's service) with their saved answers, and the Doors suite's
// saved Keep / Dismiss answers with its reads of this sheet (kept beside the project by the open-source readers).
// Pure apart from the `api` it is handed (scripts/test_stored_reviews.mjs); hooks/useStoredReviews.js runs it.
import { doorsSuite, doorsView, modelView } from "./cvSuite.js";

const bare = (k) => String(k || "").replace(/#1$/, "");

/** The model suites the canvas reviews (components/CvSuite.jsx useCvSuite). */
export const REVIEW_KINDS = ["doors", "walls", "windows"];

/** What a suite's review still waits on: components/CvSuite.jsx reviewLeft, here so the node suites can run it. */
export function reviewWaiting(view) {
  if (!view) return 0;
  if (view.kind === "doors" || (view.items || []).some((i) => i && i.review)) {
    return (view.items || []).filter((i) => i && !i.hidden && !["kept", "dismissed", "out", "existing"].includes(i.review)).length;
  }
  return (view.open || []).length;
}

/** Whether the Doors review was started on this sheet: a Keep or Dismiss saved for one of its doors (the answer ids are
 *  sheet-scoped, lib/cvSuite.js keepId / dismissId). Only then are its doors read back: the suite reads the plans only
 *  after a deliberate open (lib/suitePanel.js), never on a page load by itself. */
export function doorsReviewedOn(answers, sheet) {
  const s = bare(sheet);
  if (!s) return false;
  return Object.entries(answers || {}).some(([k, v]) => v && (k.startsWith(`keep:${s}:`) || k.startsWith(`dismiss:${s}:`)));
}

/** Whether a model's stored reads include this sheet (GET plan-models/<kind> `sheets`, or a find on it). */
export function modelReadOn(kind, suite, sheet) {
  const s = bare(sheet);
  if (!suite || !s) return false;
  if ((suite.sheets || []).some((k) => bare(k) === s)) return true;
  const list = (kind === "walls" ? suite.walls : suite.windows) || [];
  return list.some((x) => bare(x?.sheet) === s);
}

/** One suite's waiting count on this sheet from the stored state; 0 when nothing was read or reviewed there. */
export function storedReviewLeft({ kind, sheet, suite = null, docs = null, read = null, answers = {} }) {
  const s = bare(sheet);
  if (!s) return 0;
  if (kind === "doors") {
    if (!read || !Array.isArray(read.doors)) return 0;
    const rd = { ...read, status: "done", sheet: s };
    const dc = docs ? { status: "done", ...docs } : null;
    const v = doorsSuite({ docs: dc, read: rd, answers, sheetLabel: s });
    return reviewWaiting(doorsView({ view: v, docs: dc, read: rd, answers, sheetLabel: s, scheduleLabel: "", status: {} }));
  }
  if (!modelReadOn(kind, suite, s)) return 0;
  return reviewWaiting(modelView({ kind, suite, sheet: s, sheetLabel: s, answers }));
}

/** {kind: n} with only the reviews still waiting (n > 0). */
export function waitingOnly(counts) {
  return Object.fromEntries(Object.entries(counts || {}).filter(([, n]) => Number(n) > 0));
}

/** The Run models button's reviews: the stored counts, with the open suite's own live count in place of its kind's
 *  (`live` {kind, n}, or null while that suite has not finished loading what it shows). */
export function mergeReviews(stored, live) {
  const out = { ...(stored || {}) };
  if (live && live.kind && Number.isFinite(Number(live.n))) out[live.kind] = Number(live.n);
  return waitingOnly(out);
}

/** The open suite's live count once it shows what the server keeps (its reads and answers loaded), else null: until
 *  then the stored count stands, so the badge does not drop while the suite loads. `s` is useCvSuite's value. */
export function liveReview(s) {
  if (!s || !s.open || !s.view || s.view.status?.busy) return null;
  if (s.kind === "doors") {
    const rd = s.doorKey ? s.reads?.[s.doorKey] : null;
    if (s.docs?.status !== "done" || rd?.status !== "done") return null;
  } else if (!s.suite) {
    return null;
  }
  return { kind: s.kind, n: reviewWaiting(s.view) };
}

/** Load the stored counts for one sheet. `kinds` the suites this account may open (hosted models on, the model added);
 *  `cache` a per-project object kept between sheets (the suites, answers and the set-wide door read are project-wide).
 *  Never throws: a suite that cannot be read counts nothing. */
export async function loadStoredReviews({ api, projectId, sheet, kinds = REVIEW_KINDS, cache = {} }) {
  const s = bare(sheet);
  if (!projectId || !s) return {};
  const once = (key, fn) => {
    if (!cache[key]) cache[key] = Promise.resolve().then(fn).catch(() => null);
    return cache[key];
  };
  const counts = {};
  await Promise.all(kinds.filter((k) => REVIEW_KINDS.includes(k)).map(async (kind) => {
    const got = await once(`answers:${kind}`, () => api.suiteAnswers(projectId, kind));
    const answers = got?.answers || {};
    if (kind === "doors") {
      if (!doorsReviewedOn(answers, s)) return;
      const docs = await once("doors:docs", () => api.doorSuiteDocs(projectId));
      if (!docs) return;
      const read = await once(`doors:sheet:${s}`, () => api.doorSuiteSheet(projectId, s));
      counts.doors = storedReviewLeft({ kind, sheet: s, docs, read, answers });
      return;
    }
    const suite = await once(`suite:${kind}`, () => api.planModelSuite(projectId, kind, { warm: false }));
    counts[kind] = storedReviewLeft({ kind, sheet: s, suite, answers });
  }));
  return waitingOnly(counts);
}
