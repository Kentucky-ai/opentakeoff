// The Plan Indexer walk over a set just dropped on the canvas: the evidence view (components/DecisionFocus.jsx, kind
// "Index") stepping sheet by sheet through the set.
//
// While the Plan Indexer reads the set, every sheet is a spot with nothing boxed on it yet (`reading`), and the bar names
// the step the indexer is on: a sheet is never said to be read before the indexer returned it.
// As it returns sheets DURING the read (each page's table boxes as its table read comes back, the marks' `live`; or an
// early result), the walk steps onto them one by one in the order they came back (walkMove below): each sheet's scan
// passes once, its tables pop up boxed, and its row in the list turns read; a page read with no tables just turns read.
// When the read ends it closes at once, on the first floor plan: nothing is stepped through after the read (owner
// 2026-12-16: that added 25-30 s on a 40-sheet set). Only the indexer's own reads are boxed; the free reader's early
// lines are not the indexer's work.
import { tx } from "../i18n/index.js";

const WHOLE_PAGE = [0, 0, 1, 1];
const COUNTED = { schedule: ["schedule", "schedules"] };
// Only the tables are boxed on the sheet (2026-12-10: "i just want the tables") — notes, legends,
// callouts, the title and the scale are read but never boxed.
const BOXED = new Set(["schedule"]);

// The read is over for the reading screen (TakeoffCanvas's index walk): a finished state, or a read that carries an error
// and has no live progress. Only a finished read ends the walk: "reconnecting" / "unavailable" / "" are a poll blipping
// mid-read. A failed start the status route is about to try again answers "indexing" with the error and no progress
// (live 2026-12-15: the reading screen stayed up for good and hid the tools); that is not a read going on.
// Likewise a pass the Plan Indexer is not reading for (its own state locked, waiting for a card or a price, stopped or
// failed) with no progress: a set locked before sign-in answered "indexing", no progress, indexer "locked", for good.
const READ_OVER = new Set(["ready", "error", "stopped", "locked"]);
const INDEXER_NOT_READING = new Set(["locked", "needs_card", "needs_ok", "stopped", "error"]);
export function readOver(summary) {
  const st = summary?.state || "";
  if (READ_OVER.has(st)) return true;
  if (!["indexing", "stale"].includes(st) || summary?.progress) return false;
  return !!summary?.error || INDEXER_NOT_READING.has(summary?.indexer?.state || "");
}

// The read ended without the indexer's answer (an error, stopped, locked, or a failed start). The reading screen closes at
// once on any end of the read; a finished one ("ready") lands on the first floor plan.
export function readFailed(summary) {
  return readOver(summary) && (summary?.state || "") !== "ready";
}

// The Plan Indexer is reading the set now: the reading screen may play.
export function readingNow(summary) {
  return ["indexing", "stale"].includes(summary?.state || "") && !readOver(summary);
}

// Has the read of the set started (the guide's "I'm reading" lines key on it): the Plan Indexer is reading it, re-reading
// it, or its progress is reconnecting mid-read. Waiting for the OK to its price, for a card, or for anything at all is not
// reading (tester 3c: Foreman said he was reading before the approval).
export function readStarted(state) {
  return ["indexing", "stale", "reconnecting"].includes(state || "");
}

// The read state the canvas shows Foreman (.cv-root data-index-state; the guide's flow picks its line from it: "locked",
// "unavailable" and "needs_card" say the company has no Plan Indexer, "ready" goes on, anything else is "reading"). The
// summary's "locked" covers more than a company without the Plan Indexer, so it is said as what is going on now:
// - the Plan Indexer is reading the set on the platform (its job pending) while the app's account check failed for a
//   moment: "indexing" (timed run 2026-12-15: "Your company doesn't have the Plan Indexer on" while it read);
// - the company has it and the read waits for the OK to its price (cost_ok_required): "needs_ok", never the locked line;
// - it waits for a card (card_required): "needs_card".
export function guideIndexState(summary) {
  const st = summary?.state || "";
  if (st !== "locked") return st;
  const ix = summary?.indexer || {};
  if (ix.state === "pending" && (ix.job || ix.sheets_ready)) return "indexing";
  const code = summary?.locked?.code || "";
  if (code === "cost_ok_required") return "needs_ok";
  if (code === "card_required") return "needs_card";
  return "locked";
}

// One line for a sheet: what the indexer read on it, in plain words.
export function readSummary(rows) {
  const by = {};
  for (const r of rows || []) (by[r.kind] ||= []).push(r);
  const parts = [];
  if (by.sheet_no) parts.push(tx("sheet number {{v}}", { v: by.sheet_no[0].label || "" }).trim());
  if (by.title) parts.push(tx("drawing title"));
  if (by.scale) parts.push(by.scale[0].label ? tx("scale {{v}}", { v: by.scale[0].label }) : tx("scale"));
  for (const [kind, [one, many]] of Object.entries(COUNTED)) {
    const n = by[kind]?.length || 0;
    if (n) parts.push(`${n} ${tx(n === 1 ? one : many)}`);
  }
  return parts.join(" · ");
}

// {kind:"Index", spots:[...], i, reading, step} for the set in `order` (sheet keys, set order).
// marks: usePlanMarks (the indexer's final pages in readIndexer/sheets; its live table boxes mid-read in live/liveOrder);
// labelOf(key) → the sheet's printed name when known; step: the indexer's current step, in words.
// seen: the sheets the walk has stepped through (their rows read "read"); only sheets the indexer returned are ever in it.
// A spot's `arrived` is when it came back (its place in liveOrder; sheets returned otherwise come after, in set order);
// `quiet`: it came back live with no tables, so its row just turns read.
export function indexWalk(order, marks, { reading, step = "", labelOf = () => "", i = 0, seen = [] } = {}) {
  if (!order?.length) return null;
  const live = marks?.live || {};
  const arrival = new Map((marks?.liveOrder || []).map((key, k) => [key, k]));
  const spots = order.map((key, k) => {
    // a sheet the Indexer has finished shows what it found even while the rest of the set is still being read
    const final = !!marks?.readIndexer?.has(key);
    const liveBoxes = !final && Array.isArray(live[key]) ? live[key] : null;
    const answered = final || !!liveBoxes;
    const rows = final ? (marks.sheets?.[key] || [])
      : liveBoxes ? liveBoxes.map((bbox) => ({ kind: "schedule", bbox, label: "" })) : [];
    const boxed = rows.filter((r) => BOXED.has(r.kind));
    const name = labelOf(key) || tx("Page {{n}}", { n: k + 1 });
    return {
      sheet_id: key, label: name, opt: "", box: WHOLE_PAGE, reading: !answered,
      hl: boxed.map((r) => r.bbox), kinds: boxed.map((r) => r.kind), names: boxed.map((r) => r.label || ""),
      // what it read, for the counts (the card's running total, the sheet's line): the final pages only. Live boxes are
      // raw per-page tables (detail blocks, calc tables...) that only the set-level pass joins and filters into schedules
      // (a 43-sheet run said "199 schedules" mid-read, 52 in the finished index): drawn, never counted
      read: final ? rows.map((r) => r.kind) : [],
      title: name, dwell: answered ? spotDwell(boxed.length) : 0,
      ref: final ? (readSummary(rows) || tx("no tables on this sheet"))
        : liveBoxes && !liveBoxes.length ? tx("no tables on this sheet") : "",
      arrived: arrival.has(key) ? arrival.get(key) : order.length * 4 + k,
      quiet: !!liveBoxes && !liveBoxes.length,
    };
  });
  return { kind: "Index", q: `Index:${reading ? "reading" : "read"}:${order.length}`, n: 0, title: tx("Plan Indexer"),
    i: Math.min(Math.max(0, i), spots.length - 1), spots, reading: !!reading, step,
    seen: seen.filter((key) => spots.some((sp) => sp.sheet_id === key && !sp.reading)) };
}

// The pace of the stepping (owner 2026-12-16: "boxes show up on each sheet as it is read"): a sheet with tables stays up
// long enough for its scan to pass and its boxes to pop; a sheet without goes by quicker.
export const WALK_STEP_MS = { tables: 1000, plain: 450 };
export const WALK_RENDER_WAIT_MS = 2500;   // a sheet that takes longer than this to draw is not waited for
export function spotDwell(tables) { return tables ? WALK_STEP_MS.tables : WALK_STEP_MS.plain; }
// the scan's one pass down an answered sheet, inside its dwell (its boxes pop as it passes them)
export function scanMs(spot, fallback) { return spot?.dwell ? Math.round(spot.dwell * 0.8) : fallback; }

// What the marks hold that the walk is built from, as one value: the canvas rebuilds the walk when it changes (the
// indexer's final pages, or its live table boxes, grew).
export function marksCount(marks) {
  return `${marks?.readIndexer?.size || 0}|${marks?.liveOrder?.length || 0}`;
}

// What the reading screen shows now: "reading" (the indexer has returned nothing it has not shown yet, the scan loops),
// "stepping" (it is on a returned sheet, boxing it), "" (not on screen).
export function walkPhase(f) {
  if (f?.kind !== "Index") return "";
  const cur = f.spots?.[f.i];
  return cur && !cur.reading ? "stepping" : "reading";
}

// The returned sheets not shown yet, in the order they came back: the first one is boxed next.
function nextFresh(spots, seen) {
  let best = -1;
  spots.forEach((sp, k) => {
    if (sp.reading || sp.quiet || seen.has(sp.sheet_id)) return;
    if (best < 0 || (sp.arrived ?? k) < (spots[best].arrived ?? best)) best = k;
  });
  return best;
}

// The walk's next move (TakeoffCanvas runs it on a timer). f: the walk (indexWalk + {auto, seen}); over: readOver(summary);
// failed: readFailed(summary).
//   {do:"close"}                      the read is over (done, failed or locked): at once, whatever is left unshown
//   {do:"step", i, seen, dwell}       after `dwell` ms on the current sheet, go to sheet i with `seen` read
//   {do:"wait"}                       nothing returned to show yet: the indexer is still reading (the screen sits on the
//                                     sheet its progress is on)
// A sheet only joins `seen` while it is the current one AND the indexer has returned it, except a page that came back
// with no tables: its row turns read where the walk stands, with no dwell.
export function walkMove(f, { over = false, failed = false } = {}) {
  if (f?.kind !== "Index" || !f.spots?.length) return { do: "wait" };
  if (failed || over) return { do: "close" };
  if (f.auto === false) return { do: "wait" };
  const seen = f.seen || [];
  const had = new Set(seen);
  const quiet = f.spots.filter((sp) => sp.quiet && !sp.reading && !had.has(sp.sheet_id)).map((sp) => sp.sheet_id);
  if (quiet.length) return { do: "step", i: f.i, seen: [...seen, ...quiet], dwell: 0 };
  // the returned sheets go by in the order they came back: the first one not shown yet is boxed next (the walk is on it,
  // or goes there)
  const k = nextFresh(f.spots, had);
  if (k >= 0 && k === f.i) {
    const cur = f.spots[k];
    const next = [...seen, cur.sheet_id];
    const to = nextFresh(f.spots, new Set(next));
    return { do: "step", i: to >= 0 ? to : f.i, seen: next, dwell: cur.dwell || spotDwell(cur.hl?.length) };
  }
  if (k >= 0) return { do: "step", i: k, seen, dwell: 0 };
  return { do: "wait" };
}

// How long until a step is taken: the dwell runs from when the sheet was drawn; a sheet not drawn yet is waited for, at most
// WALK_RENDER_WAIT_MS past when the walk stepped onto it.
export function walkDelay(dwell, { steppedAt = 0, shownAt = 0, now = Date.now() } = {}) {
  if (!dwell) return 0;
  if (shownAt) return Math.max(0, dwell - (now - shownAt));
  return Math.max(0, dwell + WALK_RENDER_WAIT_MS - (now - (steppedAt || now)));
}
