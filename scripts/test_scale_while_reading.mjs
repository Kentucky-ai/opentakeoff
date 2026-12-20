// Reading never blocks working (time-to-value 2026-12-15): each sheet's scale chip comes up as soon as that sheet is read,
// not when the whole set is. The plan-index summary lists the sheets read so far with their printed scale while the free
// readers are still reading (backend os_reading part reads); the canvas keeps asking for it in full while they are, offers
// each sheet's scale as its row gets one, never over an offer it has, and asks again for the Schedules pills as the read
// moves on.
import assert from "node:assert/strict";
import { indexedScalesOf } from "../frontend/src/lib/servedPlanText.js";
import { pollPlanIndex, readingBusy, scheduleScopeSig, scaleUnread, SCALE_UNREAD_ASKS } from "../frontend/src/lib/planIndexPoll.js";

const Q = { label: "1/4\" = 1'-0\"", upp: 1 / 36, multi: false, set_by: "printed", source: "open_source_reader" };
const E = { label: "1/8\" = 1'-0\"", upp: 1 / 18, multi: false, set_by: "printed", source: "open_source_reader" };
const row = (page, scale, file = "set.pdf") => ({ sheet_id: page === 1 ? file : `${file}#${page}`, file, page, scale, ...(scale ? { read_by: "open_source_reader" } : {}) });

// ── which sheets have an offer now ───────────────────────────────────────────────────────────────────────────────────
{
  // the free read has reached pages 1-3 of 40: those three are offered, the 37 still being read are not
  const rows = Array.from({ length: 40 }, (_, i) => row(i + 1, i < 3 ? (i % 2 ? Q : E) : null));
  const got = indexedScalesOf({ state: "indexing", free_reading: { state: "reading" }, sheets: rows }, "set.pdf");
  assert.deepEqual(Object.keys(got), ["set.pdf", "set.pdf#2", "set.pdf#3"]);
  assert.equal(got["set.pdf#2"].label, Q.label);
  assert.ok(Math.abs(got["set.pdf"].upp - 1 / 18) < 1e-12);
  // the next poll has page 20: it comes up, the three before keep what they were offered
  rows[19] = row(20, Q);
  const have = { ...got, "set.pdf": { ...got["set.pdf"], why: "its own plan-scale answer" } };
  const next = indexedScalesOf({ sheets: rows }, "set.pdf", have);
  assert.deepEqual(Object.keys(next), ["set.pdf#20"], "only the sheet just read is added; an offer the sheet has stays");
  // another file's rows, a row with no sheet id or an unreadable label offer nothing
  assert.deepEqual(indexedScalesOf({ sheets: [row(1, Q, "other.pdf"), { file: "set.pdf", scale: Q }, row(4, { label: "SEE PLAN" })] }, "set.pdf"), {});
  assert.deepEqual(indexedScalesOf(null, "set.pdf"), {});
}

// ── the summary is asked for in full, every 2.5 s, while the free readers read (also with the set locked) ───────────────
{
  let st = { state: "locked", free_reading: { state: "reading" }, files: [{ sha256: "a", indexed: false, pages: 40 }], pages_total: 40 };
  const calls = [];
  const api = { planIndex: async (id, sheets) => { calls.push(sheets); return sheets ? { ...st, sheets: [] } : { ...st, free_reading: undefined }; } };
  assert.equal(readingBusy(st), true, "a set read free is busy while its pages come in");
  let out = await pollPlanIndex(api, "p", true, null);
  assert.equal(out.delay, 2500);
  for (let i = 0; i < 3; i++) {
    out = await pollPlanIndex(api, "p", true, out.memo);
    assert.ok(out.index?.sheets, "each poll brings the sheet list, with the scales read since");
    assert.equal(out.delay, 2500, "not backed off while reading");
  }
  assert.deepEqual(calls, [true, true, true, true], "never the small summary (it carries no sheets and no free_reading)");
  st = { ...st, free_reading: { state: "ready" } };
  out = await pollPlanIndex(api, "p", true, out.memo);
  assert.equal(out.delay, 10000, "read: settled as before");
  assert.equal(readingBusy({ state: "ready" }), false);
  assert.equal(readingBusy({ state: "indexing" }), true);
}

// ── the open sheet's own plan-scale answer: asked again while nobody has read it yet ──────────────────────────────────
{
  const reading = { state: "indexing" }, free = { state: "locked", free_reading: { state: "reading" } }, read = { state: "ready" };
  const notYet = { sheet_id: "set.pdf#5", suggestion: null, pending: false, indexed: false };   // the Plan Indexer's job is starting
  assert.equal(scaleUnread(notYet, reading), true);
  assert.equal(scaleUnread(notYet, free), true);
  assert.equal(scaleUnread(notYet, read), false, "the set is read: no scale is the answer");
  assert.equal(scaleUnread({ ...notYet, source: "open_source_reader" }, reading), false, "the free reader read the page: final");
  assert.equal(scaleUnread({ ...notYet, suggestion: { label: Q.label } }, reading), false);
  assert.equal(scaleUnread({ sheet_id: "x", suggestion: null }, reading), false, "read by the Plan Indexer: it states none");
  assert.equal(scaleUnread(null, reading), false);
  assert.ok(SCALE_UNREAD_ASKS * 5 >= 60, "asked for at least a minute");
}

// ── the Schedules pills are asked for again as the read moves on ─────────────────────────────────────────────────────
{
  const reading = { state: "indexing", indexer: { state: "pending" }, files_indexed: 0, pages_indexed: 0 };
  const early = { state: "ready", search: "indexing", indexer: { state: "pending" }, files_indexed: 1, pages_indexed: 40 };
  const done = { state: "ready", indexer: { state: "ready" }, files_indexed: 1, pages_indexed: 40 };
  const sigs = [reading, early, done].map(scheduleScopeSig);
  assert.equal(new Set(sigs).size, 3, "the sheets stored, then the record: each changes it");
  assert.equal(scheduleScopeSig({ ...done, progress: { done: 5 }, sheets: [1, 2] }), sigs[2], "a poll that changes nothing asks nothing");
  assert.equal(scheduleScopeSig(null), "");
}
console.log("scale while reading: each sheet's scale is offered as its page is read, the summary is polled in full while read free, the pills are asked again as the read moves on");
