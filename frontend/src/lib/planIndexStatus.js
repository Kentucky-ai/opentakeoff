// Presentation only. Readiness and progress come from Premium's server index;
// a percentage never promotes partial source data to a completed reading.
//
// RED (warning) only when drawing text is actually missing: a file could not be read, or a page has no searchable text
// (scanned_pages). A helper engine that failed on a page whose text WAS read (unread_pages: ink, table grid…), a file
// that fell back to the base reader (reading_degraded) or a graph built without the helpers (graph_degraded) is a quiet
// `note` naming the sheets: never red, never a card over the canvas (walkthrough #12, 2026-10-16: Office showed red
// although every page had text; only the table and ink helpers had failed on two cover/code sheets).
//
// UX audit #47 (2026-10-30): one progress element with plain stages, a STABLE overall percentage (the pages stage and
// the schedule-page stage have different denominators, 65 then 48, so the bar is weighted across stages instead of
// restarting), an ETA from the observed rate, and estimator words: no "SHX", "helper failed" or "Linking everything
// together". unreadGroups() lists what could not be read, per file, for "Re-read these pages" / "Open page" (#9).
import { tx, appLocale, isEnglish } from "../i18n/index.js";
import { costOkWords, readPriceWords } from "./stacks.js";

// What each reading helper does, in words an estimator knows (the page's TEXT was read either way).
// i18n: translate values
const HELPER = { vectorgrid: "tables", odl: "tables and layout", ink: "hand-drawn marks", ocr: "scanned text", visible: "visible text" };

// The stages a person sees, in order; the server's stage names map onto them.
export const STAGES = [
  { id: "pages", label: tx("Parsing sheets") },
  { id: "schedules", label: tx("Finding schedules") },
  { id: "legends", label: tx("Reading legends") },
  { id: "record", label: tx("Cross-referencing sheets and schedules") },
];
const STAGE_OF = { pages: "pages", tables: "schedules", schedules: "schedules", legends: "legends", record: "record" };
// The hosted Plan Indexer's own stages (indexer/runner.py job.stage, passed through by the platform as `step`), in the
// words the bar shows, and the share of the whole pass each takes (measured on 40-sheet sets: reading the sheets is
// most of it). Status bar 2026-12-03: "Reading sheets · 3 of 18 Plan Indexer steps · about 27 minutes left" on a set
// that finished in two minutes; the count was an inner stage's (pages, then schedule sheets) and the time left was
// guessed from it. Now the bar names the stage and shows how long it has been reading, never a guessed time left.
const INDEXER_STEPS = {
  queued: { label: tx("Waiting for the Plan Indexer"), span: [0, 4] },
  starting: { label: tx("Sending the set"), span: [4, 8] },
  staging: { label: tx("Sending the set"), span: [4, 8] },
  drawings: { label: tx("Parsing sheets"), span: [8, 60] },
  scale_reads: { label: tx("Reading scales"), span: [60, 72] },
  search_index: { label: tx("Making the text searchable"), span: [72, 82] },
  record: { label: tx("Cross-referencing sheets and schedules"), span: [82, 95] },
  export: { label: tx("Sending the results back"), span: [95, 99] },
};
// Share of the whole pass each stage takes (measured on the County set: pages ~65 %, schedules ~25 %).
const SPAN = { pages: [0, 68], schedules: [68, 92], legends: [92, 96], record: [96, 100] };

function sheetName(key, labelOf) {
  const label = labelOf && labelOf(key);
  if (label) return label;
  const m = /#(\d+)$/.exec(key || "");
  return m ? `p.${m[1]}` : "p.1";
}

const fileOf = (key) => String(key || "").replace(/#\d+$/, "");
const plural = (n, word) => `${n} ${tx(n === 1 ? word : `${word}s`)}`;

function helperWords(failures) {
  const words = [...new Set((failures || []).map(f => (HELPER[f.engine] ? tx(HELPER[f.engine]) : tx("some details"))))];
  if (words.length > 1) return tx("{{first}} and {{last}}", { first: words.slice(0, -1).join(", "), last: words[words.length - 1] });
  return words.length ? words[0] : tx("some details");
}
// Every sentence below is said in the app's language (live test 2026-12-15: "Drawings read" stayed English in Spanish):
// counts go in as {{placeholders}}, and the English plural endings as {{vN}} grammar fragments other languages drop.
const pagesWord = (n) => tx("{{n}} page{{v1}}", { n: n.toLocaleString(appLocale()), v1: n === 1 ? "" : "s" });

// Without the Plan Indexer (state "locked", owner rule "no free indexing") nothing reads the drawings: the sheets are
// named from the file and page ("A-set p.3"), and the place that shows progress shows the locked card instead — never
// a bar or a spinner that would never end. `locked` carries the 402-style detail for PaidFeatureLocked.
function lockedStatus(index) {
  const pages = (index.sheets || []).length || index.pages_total || 0;
  const detail = index.locked && typeof index.locked === "object" ? index.locked : { code: "paid_feature_locked", feature: "plan_indexer", title: tx("Add Plan Indexer") };
  // the Plan Indexer is added but no card is on file (backend plan_index._card_detail): said calmly, read free meanwhile
  const card = detail.code === "card_required";
  // a card on file, the paid read's price not yet said (backend plan_index._cost_ok_detail): asked once, read free meanwhile
  const ask = detail.code === "cost_ok_required" ? costOkWords(detail.quote) : null;
  return { title: ask ? ask.title : card ? tx("Plan Indexer: add a card to start") : detail.title || tx("Add Plan Indexer"), locked: detail,
    message: ask ? ask.message : card ? tx("Sheet numbers, printed scales and page text are read free on this computer. The Plan Indexer starts once a card is on file.")
      : detail.message || tx("Sheets are named from the file and page. Add the Plan Indexer to read sheet numbers, titles, scales, text and schedules."),
    note: null, busy: false, warning: false, noSchedules: false, ready: false, failed: [], files: index.files || [], stage: null,
    stages: STAGES.map(s => ({ ...s, state: "todo" })), finishing: false, unit: "pages", stageLabel: null, stageNo: 0,
    stageCount: STAGES.length, determinate: false, done: 0, total: pages, pct: null, overall: null };
}

// the platform's refusals for money, not for a missing feature (backend kentucky_ai.MONEY_REFUSALS)
const MONEY_REFUSALS = ["spend_limit", "payment_required"];

export function planIndexStatus(index, labelOf) {
  if (!index || index.state === "empty") return null;
  if (index.state === "locked") return lockedStatus(index);
  const files = index.files || [];
  // Stop indexing (billed per page): the set reads "stopped", not as files that failed to read
  const stopped = index.state === "stopped";
  const failed = stopped ? [] : files.filter(file => file.error);
  const scannedKeys = new Set(index.scanned_pages || []);
  const scanned = scannedKeys.size;
  const degraded = scanned > 0;
  const helpers = (index.unread_pages || []).filter(u => u && !scannedKeys.has(u.sheet_id));
  const noteParts = [];
  if (helpers.length) {
    // one sentence per kind of detail: "Tables and layout could not be read on G000, A651, E0.02. Their text is complete."
    const byWords = new Map();
    for (const u of helpers) {
      const w = helperWords(u.failures);
      if (!byWords.has(w)) byWords.set(w, []);
      byWords.get(w).push(sheetName(u.sheet_id, labelOf));
    }
    const shown = [...byWords].map(([w, names]) =>
      tx("{{charAt2}}{{slice}} could not be read on {{slice22}}{{v1}}", { charAt2: w.charAt(0).toUpperCase(), slice: w.slice(1), slice22: names.slice(0, 6).join(", "), v1: names.length > 6 ? " " + tx("and {{v1}} more", { v1: names.length - 6 }) : "" }));
    noteParts.push(tx("{{sentences}}. Their text is complete.", { sentences: shown.join(". ") }));
  }
  if (files.some(file => file.reading_degraded)) noteParts.push(tx("A file was read in the basic mode; its text is complete."));
  if (index.graph_degraded) noteParts.push(tx("Schedules and rooms were built from the text alone; tables may be thinner."));
  const note = noteParts.length ? noteParts.join(" ") : null;
  const count = index.pages_read ?? index.pages_indexed ?? 0;
  const total = index.pages_total || 0;
  const known = index.pages_total_known !== false && total > 0;
  const rawStage = index.progress?.stage;
  const busy = ["indexing", "stale"].includes(index.state);
  const stage = busy ? STAGE_OF[rawStage] || "pages" : null;
  const tables = index.graph?.tables;
  const warning = !stopped && (index.state === "error" || failed.length > 0 || degraded);
  let title, message;
  if (stopped) {
    title = tx("Indexing stopped — not charged");
    message = tx("Nothing more was read or charged. Index again when the right set is uploaded.");
  } else if (index.state === "reconnecting") {
    title = tx("Reconnecting to drawing progress…");
    message = tx("The server did not answer. Checking again shortly.");
  } else if (index.state === "unavailable") {
    title = tx("Sheet indexing is unavailable here");
    message = tx("This server cannot index the drawings. You can still open and measure the plans.");
  } else if (index.state === "error") {
    title = tx("The drawings could not finish reading");
    message = tx("You can still open and measure the plans. Re-read the pages below, or open them on the canvas.");
    // Kentucky AI refused the set for the company's monthly spending limit (or its card): its own words say what to do
    // (app e2e 2026-11-25: the page said only "Re-read the pages below", and re-reading was refused the same way)
    if (MONEY_REFUSALS.includes(index.indexer?.code)) message = tx("{{why}} You can still open and measure the plans.", { why: index.error || index.indexer.message });
  } else if (busy) {
    const tableProgress = rawStage === "tables" && index.progress?.total > 0;
    title = tx("Parsing your drawings");
    const step = INDEXER_STEPS[index.progress?.step]?.label;
    message = rawStage === "indexer"
      ? (step ? tx("The Plan Indexer: {{step}}.", { step: isEnglish() ? step.toLowerCase() : step })
        : tx("The set is with the Plan Indexer; reading starts shortly."))
      : stage === "pages"
      ? (known ? tx("{{count}} of {{total}} page{{v1}} read.", { count, total, v1: total === 1 ? "" : "s" }) : tx("Checking the uploaded PDFs and counting their pages."))
      : stage === "schedules"
        ? (tableProgress ? tx("Checking {{done}} of {{sheets}} that may hold schedules.", { done: index.progress.done, sheets: plural(index.progress.total, "sheet") })
          : tx("Building the schedules, rooms and tags from the drawings."))
        : stage === "legends" ? tx("Reading the hatch, symbol and line legends on each sheet.")
          : tx("Connecting rooms, schedules, notes and specs so search and the assistant can answer from them.");
    if (index.progress?.file) message += ` ${index.progress.file}`;
    // uploads waiting for the running pass: their pages are in the total but not read yet (live 2026-11-05: "33 pages"
    // with 56 uploaded, because the queued files were left out of the count)
    const queued = Number(index.files_queued) || 0;
    if (queued > 0) message += ` ${tx("{{files}} still queued.", { files: plural(queued, "file") })}`;
  } else if (warning) {
    title = tx("Some pages could not be read");
    const bits = [failed.length ? tx("{{files}} could not be opened", { files: plural(failed.length, "file") }) : "",
      scanned ? tx("{{pages}} {{v1}} no searchable text", { pages: plural(scanned, "scanned page"), v1: scanned === 1 ? "has" : "have" }) : ""].filter(Boolean);
    message = tx("{{problems}}. Re-read them, or open them on the canvas and measure by hand.", { problems: bits.join("; ") });
  } else if (tables === 0) {
    title = tx("Drawings read · no schedules found");
    message = tx("You can search the drawings and measure by hand. No schedule was found in this set.");
  } else {
    title = tx("Your drawings are ready");
    message = tables != null
      ? tx("{{total}} page{{v1}} read · {{tables}} schedule{{v2}}.", { total, tables, v1: total === 1 ? "" : "s", v2: tables === 1 ? "" : "s" })
      : tx("{{total}} page{{v1}} read.", { total, v1: total === 1 ? "" : "s" });
  }
  // the sheets are read (the Plan Indexer's early result) and its search index is still being built: ready, and said
  const searching = index.state === "ready" && index.search === "indexing";
  if (searching) message += ` ${tx("Search is still finishing.")}`;
  const tableProgress = busy && rawStage === "tables" && index.progress.total > 0;
  // the hosted Plan Indexer's own steps (plan_indexer_client.job_progress): its count, never "0 of 39 pages read" for the
  // whole time it reads (platform e2e 2026-11-24)
  const indexerStep = busy && rawStage === "indexer" ? INDEXER_STEPS[index.progress?.step] || null : null;
  const indexerProgress = !!indexerStep;
  // A stage whose count is complete ("48 of 48", "65 of 65") is still working on what it read: it says it is finishing,
  // with no count and no time left, instead of a frozen "48 of 48 · less than a minute left" (fix round F3).
  // the Plan Indexer is finishing only once it is sending its answer back (an inner count reaching its total is not)
  const finishing = busy && (indexerProgress ? index.progress.step === "export"
    : tableProgress ? index.progress.done >= index.progress.total
    : stage === "pages" && rawStage !== "indexer" && known && count >= total);
  if (finishing) message = indexerProgress ? tx("The Plan Indexer has read the set; storing its answer.") : stage === "pages" ? tx("Every page is read; putting the sheets in order.") : tx("Every sheet is checked; building the schedules found.");
  // the Plan Indexer stopped reporting progress (live test 2026-12-14: "55% · Waiting" for a whole session): said, with how
  // long, so a stuck job is never a silent bar; the app keeps asking and the person can stop it
  const stalledMin = stalledMinutes(index);
  if (stalledMin) message = tx("The Plan Indexer hasn't reported progress for {{min}} minutes. It may be busy: this keeps checking, or stop it and index again later.", { min: stalledMin });
  // the Plan Indexer's inner counts are not shown (they restart per inner stage): its bar is the weighted whole, no count
  const determinate = !finishing && !indexerProgress && (tableProgress
    || (busy && !["schedules", "legends", "record", "indexer"].includes(rawStage) && known) || (!busy && known));
  const done = tableProgress ? Math.min(index.progress.done, index.progress.total) : count;
  const max = tableProgress ? index.progress.total : total;
  // what the count counts, so "54 of 65" never sits unexplained beside another number
  const unit = tableProgress ? "sheets checked" : "pages read";
  const pct = determinate ? Math.min(100, Math.round(100 * done / max)) : null;
  // The whole pass, weighted across stages: never goes backwards when the stage (and its denominator) changes.
  let overall = null;
  if (indexerProgress) {
    const [lo, hi] = indexerStep.span;
    const p = index.progress || {};
    const frac = p.step === "drawings" && p.total > 0 ? Math.min(1, p.done / p.total) : 0;
    overall = Math.round(lo + (hi - lo) * frac);
  } else if (busy && (known || stage !== "pages")) {
    const [lo, hi] = SPAN[stage];
    const frac = stage === "pages" ? (known ? count / total : 0) : tableProgress ? done / max : 0;
    overall = Math.max(lo, Math.min(hi, Math.round(lo + (hi - lo) * frac)));
  } else if (!busy && index.state === "ready") overall = 100;
  const stages = STAGES.map((s, i) => ({ ...s,
    state: !busy ? (index.state === "ready" ? "done" : "todo") : s.id === stage ? "now"
      : i < STAGES.findIndex(x => x.id === stage) ? "done" : "todo" }));
  const stageNo = stage ? STAGES.findIndex(s => s.id === stage) + 1 : 0;
  // a Plan Indexer job is queued or running for the set: it can be stopped (POST .../plan-index/stop)
  const stoppable = index.state === "indexing" && rawStage === "indexer";
  // what this read costs, or the free pages it uses, while the Plan Indexer reads the upload (backend read_quote; QA
  // 2026-12-15: a 1-page upload was billed the $2.00 minimum and nothing named a price)
  const price = stoppable ? readPriceWords(index.read_quote) : "";
  if (price) message += ` ${tx("This read: {{price}}.", { price })}`;
  return { title, message, note, busy, warning, noSchedules: !busy && !stopped && tables === 0, stopped, stoppable, price, searching, stalled: !!stalledMin,
    ready: index.state === "ready" && !warning, failed, files, stage, stages, finishing, unit, indexer: indexerProgress,
    stageLabel: indexerStep ? indexerStep.label : stage ? STAGES.find(s => s.id === stage).label : null, stageNo, stageCount: STAGES.length,
    determinate, done, total: max, pct, overall };
}

// A running Plan Indexer job whose progress has not moved for this long is said as stalled.
export const STALL_S = 10 * 60;
/** Whole minutes a running Plan Indexer job has reported no progress, once that is STALL_S or more; else 0. */
export function stalledMinutes(index, now = Date.now() / 1000) {
  if (!index || index.state !== "indexing" || index.progress?.stage !== "indexer") return 0;
  const since = Number(index.progress_at || index.started_at) || 0;
  if (!since || now - since < STALL_S) return 0;
  return Math.floor((now - since) / 60);
}

/** The busy line in words: "Reading sheets · 45 of 65 pages read", "Finding schedules · finishing". "" when idle. */
// The canvas status bar goes quiet once the set is read and FINE. "No schedules found" is not fine (a warn state that
// changes what the person can do), so it stays, as warnings, an unavailable indexer and a reconnect do: dismissing the
// next-step card must not leave nothing saying it (e2e index-progress).
export function quietInBar(status, index) {
  if (!status || status.busy || status.warning || status.noSchedules || status.stopped) return false;
  return index?.state !== "unavailable" && index?.state !== "reconnecting";
}

export function progressWords(status) {
  if (!status?.busy) return "";
  if (status.finishing) return tx("{{stageLabel}} · finishing", { stageLabel: status.stageLabel });
  // status.unit stays the English name of what is counted; the line says it in the app's language
  const unit = status.unit === "sheets checked" ? tx("sheets checked") : status.unit === "pages read" ? tx("pages read") : status.unit;
  return status.determinate ? tx("{{stageLabel}} · {{done}} of {{total}} {{unit}}", { stageLabel: status.stageLabel, done: status.done, total: status.total, unit }) : status.stageLabel || status.title;
}

/**
 * The time left a person is shown, steadied (fix round F3): it only ever counts down. A new estimate that is later than
 * the one already shown is not shown — the shown one keeps counting down — and once that runs out while the pass is
 * still working, no time is shown at all (never a frozen "less than a minute left"). `prev` = { sec, at } last shown.
 */
export function steadyEta(prev, sec, now = Date.now()) {
  if (sec == null) return prev && prev.sec - (now - prev.at) / 1000 > 0 ? { sec: Math.round(prev.sec - (now - prev.at) / 1000), at: now, kept: true } : null;
  const left = prev ? prev.sec - (now - prev.at) / 1000 : Infinity;
  if (sec <= left + 10) return { sec, at: now };
  if (left > 0) return { sec: Math.round(left), at: now, kept: true };
  return null;
}

// Seconds left, from samples [{at: ms, overall: %}] of the same pass: the rate over the last two minutes, once at
// least 20 s and 3 points of progress were seen; null until then (an ETA that guesses is worse than none).
export function etaSeconds(samples) {
  const pts = (samples || []).filter(p => Number.isFinite(p?.overall) && Number.isFinite(p?.at));
  if (pts.length < 2) return null;
  const last = pts[pts.length - 1];
  const first = pts.find(p => last.at - p.at <= 120000) || pts[0];
  const dt = (last.at - first.at) / 1000, dp = last.overall - first.overall;
  if (dt < 20 || dp < 3 || last.overall >= 100) return null;
  return Math.max(5, Math.round(((100 - last.overall) * dt) / dp));
}

/** How long the pass has been reading, for the Plan Indexer (whose time left is not known): "0:45", "2:05". */
export function elapsedText(sec) {
  if (!Number.isFinite(sec) || sec < 0) return "";
  const s = Math.floor(sec);
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
}

export function etaText(sec) {
  if (sec == null) return "";
  if (sec < 60) return tx("less than a minute left");
  const min = Math.round(sec / 60);
  return min === 1 ? tx("about a minute left") : tx("about {{min}} minutes left", { min });
}

// What could not be read, grouped per file, for the recovery list (Docs tab, plan-set index, the project home):
// [{file, sha256, whole: bool, why, pages: [{sheet_id, label, why}]}]. A whole file that failed is one entry; scanned
// pages and pages whose details (tables, hand-drawn marks) failed are listed under their file.
export function unreadGroups(index, labelOf) {
  if (!index) return [];
  const byName = new Map((index.files || []).filter(f => !f.superseded_by).map(f => [f.name, f]));
  const groups = new Map();
  const group = (name) => {
    if (!groups.has(name)) groups.set(name, { file: name, sha256: byName.get(name)?.sha256 || "", whole: false, why: "", pages: [] });
    return groups.get(name);
  };
  for (const f of byName.values()) {
    if (!f.error) continue;
    const g = group(f.name);
    g.whole = true;
    g.why = /timed out/i.test(f.error) ? tx("Reading this file took too long.") : tx("This file could not be opened (damaged, password-protected or not a drawing).");
  }
  const scanned = new Set(index.scanned_pages || []);
  for (const key of scanned) {
    if (!byName.has(fileOf(key))) continue;
    group(fileOf(key)).pages.push({ sheet_id: key, label: sheetName(key, labelOf), why: tx("Scanned: no searchable text") });
  }
  for (const u of index.unread_pages || []) {
    if (!u || scanned.has(u.sheet_id) || !byName.has(fileOf(u.sheet_id))) continue;
    group(fileOf(u.sheet_id)).pages.push({ sheet_id: u.sheet_id, label: sheetName(u.sheet_id, labelOf),
      why: tx("Text read; {{helperWords}} could not be read", { helperWords: helperWords(u.failures) }), minor: true });
  }
  return [...groups.values()];
}

// The overview's Documents figure: the size of what was UPLOADED (every PDF, counted at upload or from the file, read
// or still queued), and beside it how many pages are read while the reader has not reached them all: "56 pages · 44
// read". Live 2026-11-06: "44 pages" with 56 uploaded in 7 files looked final and wrong. `files` is the fallback when
// no page count is known yet.
export function documentsFigure(index, files = 0) {
  const uploaded = index?.pages_uploaded_known ? Number(index.pages_uploaded) || 0 : 0;
  const drawingsKnown = index?.pages_total_known !== false;
  const drawings = drawingsKnown ? Number(index?.pages_total) || 0 : 0;
  const size = Math.max(uploaded, drawings);
  if (!size) return files ? plural(files, "file") : "";
  const read = Number(index?.pages_read ?? index?.pages_indexed) || 0;
  const busy = ["indexing", "stale"].includes(index?.state);
  if (index?.state === "locked") return pagesWord(size);   // nothing is read without the Plan Indexer
  const reading = busy || !drawingsKnown || read < drawings;
  return `${pagesWord(size)}${reading ? " " + tx("· {{read2}} read", { read2: read.toLocaleString(appLocale()) }) : ""}`;
}

/** The Documents tab's reading-status line before/without a sheet index (``idx`` = planIndexStatus(index), null for none).
 *  A project with no drawings (the plan index's state "empty": a spec book only) has nothing to queue: it says so, instead of
 *  a "Queued: the sheet index starts…" that never ends. */
export function readStatusTitle({ docs, index, idx, read = 0, pages = 0, busyWords = null }) {
  if (!docs) return tx("No documents yet");
  if (idx) return idx.busy ? (busyWords ? busyWords(idx) : idx.title) : idx.title;
  if (index?.state === "empty") return tx("No drawings to read. Specifications are read from the Specifications tab.");
  return pages ? tx("Queued · {{read}} of {{pages}} pages received", { read, pages }) : tx("Queued: the sheet index starts as soon as the upload is stored");
}
