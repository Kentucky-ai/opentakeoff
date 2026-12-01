// Node tests for "no free indexing": lib/planContentGate.js (the browser-side content-read gate) and the locked plan
// index in lib/planIndexStatus.js (no bar, no spinner — the locked card), lib/sheetPickerRows.js and lib/projectNav.js
// (file-and-page names). Run: node scripts/test_plan_indexer_locked.mjs   — exits non-zero on any failure.
import {
  FREE_PLAN_READS, PLAN_INDEXER_LOCK, freePlanReading, freePlanReadingAllowed, indexLockDetail, indexLocked,
  isPlanIndexerLocked, onPlanContentChange, planContentAllowed, planContentAllowedNow, planContentKnown,
  setPlanContentAllowed, setPlanContentLoader,
} from "../frontend/src/lib/planContentGate.js";
import { readFileSync } from "node:fs";
import { documentsFigure, planIndexStatus, progressWords } from "../frontend/src/lib/planIndexStatus.js";
import { pickerRows } from "../frontend/src/lib/sheetPickerRows.js";
import { sheetsByKey } from "../frontend/src/lib/projectNav.js";

let failed = 0;
const ok = (cond, name, detail = "") => {
  if (cond) console.log(`  ✓ ${name}`);
  else { failed++; console.error(`  ✗ ${name} ${detail}`); }
};
const J = (x) => JSON.stringify(x);

console.log("the content-read gate");
{
  ok(!planContentKnown() && !planContentAllowedNow(), "before the account answers nothing is allowed synchronously");
  let asked = 0;
  setPlanContentLoader(() => { asked++; });
  const waiting = planContentAllowed();
  ok(asked === 1, "an automatic read asks the account once instead of skipping");
  const flips = [];
  const off = onPlanContentChange((v) => flips.push(v));
  setPlanContentAllowed(false);
  ok(await waiting === false && planContentKnown() && !planContentAllowedNow(), "no Plan Indexer: the waiting read is told no");
  setPlanContentAllowed(true);
  ok(planContentAllowedNow() && await planContentAllowed() === true, "with the Plan Indexer the reads run");
  ok(J(flips) === J([true]), "listeners hear the answer flip", J(flips));
  off();
  ok(isPlanIndexerLocked({ paidFeature: { code: "paid_feature_locked", feature: "plan_indexer" } }), "a 402 plan_indexer is recognised");
  ok(!isPlanIndexerLocked({ paidFeature: { feature: "hosted_models" } }) && !isPlanIndexerLocked(new Error("x")), "other errors are not");
}

console.log("free reading (owner 2026-11-24): what the open-source app reads runs without the Plan Indexer");
{
  setPlanContentAllowed(false);
  ok(freePlanReadingAllowed() && await freePlanReading() === true, "a free read runs with the Plan Indexer off");
  setPlanContentAllowed(true);
  ok(freePlanReadingAllowed() && await freePlanReading() === true, "and with it on");
  setPlanContentAllowed(false);
  for (const r of ["page text", "search", "sheet numbers", "printed scales", "sheet graph", "room-finish schedules", "room numbers", "drawn door swings"]) {
    ok(FREE_PLAN_READS.includes(r), `${r} is a free read`);
  }
  ok(!/reads the text, linework, schedules and scales/.test(PLAN_INDEXER_LOCK.message) && /read free/.test(PLAN_INDEXER_LOCK.message),
    "the lock card no longer says text, schedules and scales need it", PLAN_INDEXER_LOCK.message);
  // the canvas's free reads do not ask the paid gate (TakeoffCanvas.jsx, SheetGallery.jsx)
  const canvas = readFileSync(new URL("../frontend/src/pages/TakeoffCanvas.jsx", import.meta.url), "latin1");
  const gallery = readFileSync(new URL("../frontend/src/components/SheetGallery.jsx", import.meta.url), "latin1");
  ok(!/needPlanIndexer\("(Reading the printed scale|Finding the rooms on the sheet|Reading a schedule off the sheet|Reading the room numbers)"\)/.test(canvas),
    "scale note, room numbers, Import from schedule and the room reconcile are not behind the Plan Indexer");
  ok(!/planContentAllowed\(\)/.test(canvas) && /const READING_TOOLS = \{\};/.test(canvas), "no canvas read waits on the paid gate; the schedule marquee is free");
  ok(/notePlanIndexerOnce\("runs"/.test(canvas) && /planContentAllowedNow\(\)\) return;\s+\/\/ reading the drawn run/.test(canvas),
    "the drawn-run reader (Pick run) stays the Plan Indexer's");
  ok(/freePlanReading\(\)/.test(gallery) && !/planContentAllowed\(\)/.test(gallery), "the sheet gallery's numbers and scales are free");
}

console.log("the locked plan index");
{
  const locked = {
    state: "locked", pages_total: 2,
    locked: { code: "paid_feature_locked", feature: "plan_indexer", title: "Add Plan Indexer", message: "Add it.", add_url: "https://example.test/pi", signed_in: true },
    files: [{ name: "Fictional Set.pdf", pages: 2 }],
    sheets: [
      { sheet_id: "Fictional Set.pdf", file: "Fictional Set.pdf", page: 1, sheet_no: "", title: "Fictional Set p.1", named_from_file: true },
      { sheet_id: "Fictional Set.pdf#2", file: "Fictional Set.pdf", page: 2, sheet_no: "", title: "Fictional Set p.2", named_from_file: true },
    ],
    graph: null, legends: null,
  };
  const st = planIndexStatus(locked);
  ok(st.locked && st.locked.feature === "plan_indexer" && st.title === "Add Plan Indexer", "status carries the locked detail", J(st.locked));
  ok(!st.busy && st.overall == null && st.pct == null && !st.determinate && progressWords(st) === "", "no progress bar and no busy words");
  ok(!st.ready && !st.warning && !st.noSchedules, "neither ready, failed nor 'no schedules found'");
  ok(indexLocked(locked) && indexLockDetail(locked).add_url === "https://example.test/pi", "the summary's own detail is used");
  ok(indexLockDetail({ state: "locked" }) === PLAN_INDEXER_LOCK, "a bare locked state gets the generic detail");
  ok(documentsFigure(locked, 1) === "2 pages", "the documents figure never says '0 read'", documentsFigure(locked, 1));
  ok(planIndexStatus({ state: "ready", pages_total: 1, files: [] }).locked === undefined, "a ready index is not locked");

  const rows = pickerRows([{ name: "Fictional Set.pdf", pages: 2 }], locked);
  ok(rows.map((r) => r.label).join("|") === "Fictional Set p.1|Fictional Set p.2", "the page picker names pages from the file", J(rows.map((r) => r.label)));
  // the free open-source reader's sheet number on a locked row (backend plan_index.summary, os_reading.py)
  const freeRows = pickerRows([{ name: "Fictional Set.pdf", pages: 2 }],
    { ...locked, sheets: [{ ...locked.sheets[0], sheet_no: "A-101", read_by: "open_source_reader" }, locked.sheets[1]] });
  ok(freeRows.map((r) => r.label).join("|") === "A-101 · Fictional Set p.1|Fictional Set p.2", "a locked row shows the free sheet number", J(freeRows.map((r) => r.label)));
  const byKey = sheetsByKey(locked.sheets);
  ok(byKey.get("Fictional Set.pdf#2")?.title === "Fictional Set p.2" && byKey.get("Fictional Set.pdf")?.no === "", "file-and-page titles keep the file's spelling");
}

if (failed) { console.error(`\n${failed} failed`); process.exit(1); }
console.log("\nall passed");
