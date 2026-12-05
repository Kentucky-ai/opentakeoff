// The paid line is MEANING, not "touches the PDF": reading what a plan says — its text layer (getTextContent /
// pageText), sheet numbers and titles, scale notes, room numbers and names, tags, notes, specs, schedules, legends,
// search — is the Plan Indexer, a paid feature of the Kentucky AI account. Geometry is free: rendering, vector linework
// (getOperatorList) for snapping and measuring, line trace, One-Click's flood, stair geometry, the wall
// model, and Symbol Sweep from the person's own seed (a manual tool, fully free, Precise mode's label masking included).
// Pick run / Run ends are the exception: the server's run reader names each run's system and size from the sheet's text,
// labels and legends, so they are the Plan Indexer's (backend/linear_networks.py).
//
// Free plan reading (owner decision 2026-11-24): the merged app loses nothing the open-source OpenTakeoff app reads for
// free. A page's own text (copy text, markup by text, the words around a shape), set search, sheet numbers, the printed
// scale note, the sheet graph with find_schedule / resolve_tag, the room-finish schedule in a marquee, room numbers and
// the drawn door swings are FREE_PLAN_READS: without the Plan Indexer the backend answers them from the open-source
// readers (backend/os_reading.py), with it from the Plan Indexer. Callers of those reads ask freePlanReading(). The paid
// gate below stays on what goes beyond the open-source app: the whole-set index service, sheet titles, every trade's
// Schedules panel, legends, the drawn-run reader (Pick run / Run ends), placed doors and walls, the project record and
// spec books.
//
// The account hook (hooks/useKentuckyExtensions.js) tells this gate what GET /api/ka/account says. Callers ask
//   planContentAllowedNow()   synchronous: true only once the account is known to have plan_indexer
//   planContentAllowed()      a promise: waits for the first account answer (an automatic read at sheet load must not
//                             be skipped just because the answer is still on its way)
// and a manual aid (snapping a hand measurement to a drawn line) falls back silently to plain manual measuring.
// Pure module: no React and no fetch, so the Node suites can import it.
import { tx } from "../i18n/index.js";

let known = false;
let allowed = false;
let loader = null;
let waiters = [];
const listeners = new Set();

export const PLAN_INDEXER_LOCK = Object.freeze({
  code: "paid_feature_locked", feature: "plan_indexer", title: tx("Add Plan Indexer"),
  message: tx("The Plan Indexer reads the whole set: sheet titles, every trade's schedules, legends, spec books and the project record. Page text, search, sheet numbers, the printed scale, room finish schedules and drawn doors (found and counted) are read free; the door suite (boxes, review, door schedule match) is a paid Kentucky AI feature."),
});

/** What the open-source app reads for free, read free here too (backend/os_reading.py without the Plan Indexer). */
export const FREE_PLAN_READS = Object.freeze(["page text", "search", "sheet numbers", "printed scales", "sheet graph",
  "room-finish schedules", "room numbers", "drawn door swings",
  // the open-source Doors Suite (lib/os/doorSuite.ts, read in the browser): its door schedule and its door hardware sets
  // from spec 08 71 00 (owner 2026-12-01: only what the open-source app reads free; other trades' schedules, window
  // schedules, wall-type legends, floor finishes and the rest of the spec books stay Plan Indexer reads)
  "door schedule", "door hardware sets"]);

/** A free read (FREE_PLAN_READS) never waits on the account: it runs with or without the Plan Indexer. */
export const freePlanReadingAllowed = () => true;
export const freePlanReading = () => Promise.resolve(true);

/** The account answered: whether it has the Plan Indexer. */
export function setPlanContentAllowed(next) {
  const was = known && allowed;
  known = true;
  allowed = !!next;
  const w = waiters; waiters = [];
  for (const r of w) r(allowed);
  if (was !== allowed) for (const l of listeners) l(allowed);
}

/** How to ask the account when nobody has yet (the hook registers its refresh). */
export function setPlanContentLoader(fn) { loader = typeof fn === "function" ? fn : null; }

export const planContentKnown = () => known;
export const planContentAllowedNow = () => known && allowed;

export function planContentAllowed() {
  if (known) return Promise.resolve(allowed);
  const p = new Promise((r) => waiters.push(r));
  if (loader && waiters.length === 1) { try { loader(); } catch { /* the hook publishes an answer either way */ } }
  return p;
}

/** Called when the answer flips (e.g. "Check again" after adding the Plan Indexer). Returns an unsubscribe. */
export function onPlanContentChange(fn) { listeners.add(fn); return () => listeners.delete(fn); }

/** A 402 paid_feature_locked for the Plan Indexer (api.js puts the detail on err.paidFeature). */
export const isPlanIndexerLocked = (e) => !!(e && e.paidFeature && (e.paidFeature.feature || "plan_indexer") === "plan_indexer");

/** The plan-index summary says the Plan Indexer is not added (state "locked", or the older indexer.state "locked"). */
export const indexLocked = (index) => !!index && (index.state === "locked" || index?.indexer?.state === "locked");

/** The locked detail the summary carries, else the generic one. */
export const indexLockDetail = (index) => (index && index.locked && typeof index.locked === "object" ? index.locked : PLAN_INDEXER_LOCK);
