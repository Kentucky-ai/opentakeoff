// The served plan words and reads mapped into the canvas's shapes (frontend/src/lib/servedPlanText.js): the browser
// reads no plan text itself, so these mappings are what the net engine, the schedule marquee and the room reconcile see.
import assert from "node:assert/strict";
import { wordsToMarks, wordsToItems, wordsInRect, IMAGE_PX_TRANSFORM, scaleFromSuggestion, scaleFromIndexRow,
  indexedLabelsOf, scheduleTablesFromReply, planFromReconcileReply, mergePlans, wordsToTextRuns } from "../frontend/src/lib/servedPlanText.js";
import { findRoomLabels } from "../frontend/src/lib/roombinder.js";
import { textSpansInBox } from "../frontend/src/lib/oneclick.js";
import { copyTextFrom } from "../frontend/src/lib/copyText.js";
import { readFileSync } from "node:fs";

const W = 1000, H = 500;
const words = [
  { str: "101", x0: 0.1, y0: 0.2, x1: 0.13, y1: 0.24 },
  { str: "  ", x0: 0.5, y0: 0.5, x1: 0.6, y1: 0.6 },
  { str: "OFFICE", x0: 0.2, y0: 0.2, x1: 0.3, y1: 0.22 },
];

// marks: x the left edge, y the BOTTOM of the box (extractTextMarks' convention), blank words dropped
const marks = wordsToMarks(words, W, H);
assert.equal(marks.length, 2);
assert.deepEqual(marks[0], { str: "101", x: 100, y: 120, w: 30, h: 20 });

// items + the identity transform place each word's origin at its left/bottom corner in image px
const items = wordsToItems(words, W, H);
const index = new Map([["101", {}]]);
assert.deepEqual(findRoomLabels(items, IMAGE_PX_TRANSFORM, index, W, H), [{ num: "101", x: 100, y: 120 }]);
assert.deepEqual(textSpansInBox(items, IMAGE_PX_TRANSFORM, [0, 0, 0.5, 0.5], { w: W, h: H }).map((s) => s.t), ["101", "OFFICE"]);

// marquee tokens: only the words inside the rect, extractRegionText's {str, x, y, h}
assert.deepEqual(wordsInRect(words, W, H, { x0: 150, y0: 0, x1: 50, y1: 200 }), [{ str: "101", x: 100, y: 120, h: 20 }]);

// scales: a plan-scale suggestion and a summary row, in detectScale's shape
const s1 = scaleFromSuggestion({ label: '1/8" = 1\'-0"', why: "printed under the plan title", source: "text" });
assert.equal(s1.label, '1/8" = 1\'-0"'); assert.ok(s1.upp > 0); assert.equal(s1.why, "printed under the plan title");
assert.equal(scaleFromSuggestion(null), null);
assert.equal(scaleFromSuggestion({ label: "UNKNOWN" }), null);
assert.equal(scaleFromIndexRow({ scale: { label: '1/4" = 1\'-0"', multi: true } }).multi, true);
assert.equal(scaleFromIndexRow({ scale: '1/4" = 1\'-0"' }).label, '1/4" = 1\'-0"');
assert.equal(scaleFromIndexRow({ scale: null }), null);

// labels of one file's pages from the summary rows
assert.deepEqual(indexedLabelsOf({ sheets: [{ file: "a.pdf", page: 1, sheet_no: "A-101" }, { file: "a.pdf", page: 2, sheet_no: "" },
  { file: "b.pdf", page: 1, sheet_no: "M-1" }] }, "a.pdf"), { 1: "A-101" });

// schedule-read reply → rooms with cells in panel px; the server's check keeps its cell in px too
const reply = { tables: [{ headers: ["ROOM", "FLOOR"], rooms: [{ number: "101", name: "OFFICE", floor: ["CPT-1"], base: [], walls: {}, ceiling: [],
  as_written: { number: "101", floor: "CPT-1" }, cells_norm: { number: [0.1, 0.1, 0.2, 0.2], floor: [0.3, 0.1, 0.4, 0.2] } }] }],
  finishes: [{ tag: "CPT-1", surfaces: ["floor"], rooms: 1 }], check: { agrees: 0, differs: [{ room: "101", surface: "floor", cell: [0.3, 0.1, 0.4, 0.2] }], schedule_only: [], parse_only: [] } };
const t = scheduleTablesFromReply(reply, W, H);
assert.deepEqual(t.tables[0].rooms[0].cells.floor, [300, 50, 400, 100]);
assert.equal(t.tables[0].rooms[0].cells_norm, undefined);
assert.equal(t.tags[0].tag, "CPT-1");
assert.deepEqual(t.check.differs[0].cell, [300, 50, 400, 100]);
assert.deepEqual(scheduleTablesFromReply({ status: "index_building" }, W, H).tables, []);

// rooms-reconcile reply → the Plan view's rows in each sheet's panel px
const dims = { "a.pdf": { w: 1000, h: 500 }, "a.pdf#2": { w: 2000, h: 1000 } };
const rec = { schedules: 1,
  resolved: [{ room: "101", name: "OFFICE", sheet_id: "a.pdf#2", bbox_norm: [0.1, 0.1, 0.2, 0.2], status: "scheduled",
    finishes: [{ surface: "FLOOR", code: "CPT-1", cell: { sheet_id: "a.pdf", bbox_norm: [0.3, 0.1, 0.4, 0.2] } }] }],
  typical: [{ room: "120", name: "", sheet_id: "a.pdf#2", bbox_norm: [0, 0, 0.1, 0.1], typical_row: "TYP" }],
  unmatched: [{ room: "130", name: "STOR", sheet_id: "a.pdf#2", bbox_norm: [0, 0, 0.1, 0.1], reason: "no row" }],
  not_drawn: [{ room: "140", schedule_sheet_id: "a.pdf" }, { room: "150", schedule_sheet_id: "a.pdf" }] };
const plan = planFromReconcileReply(rec, (k) => dims[k] || null);
assert.deepEqual(plan.resolved[0].bbox, [200, 100, 400, 200]);
assert.equal(plan.resolved[0].sheet, "a.pdf#2");
assert.deepEqual(plan.resolved[0].finishes[0].cell.bbox, [300, 50, 400, 100]);
assert.equal(plan.typical[0].typical_row, "TYP");
assert.equal(plan.unmatched[0].room, "130");
assert.deepEqual(plan.not_drawn.map((x) => x.room), ["140", "150"]);

// a Continue pass: the earlier pass's rooms on sheets not re-read stay; a room drawn there is not "not drawn"
const later = planFromReconcileReply({ schedules: 1, resolved: [{ room: "140", sheet_id: "a.pdf#3", bbox_norm: null, finishes: [] }],
  typical: [], unmatched: [], not_drawn: [{ room: "101", schedule_sheet_id: "a.pdf" }, { room: "150", schedule_sheet_id: "a.pdf" }] }, () => null);
const merged = mergePlans(plan, later, ["a.pdf", "a.pdf#3"]);
assert.deepEqual(merged.resolved.map((x) => x.room), ["101", "140"]);
assert.deepEqual(merged.not_drawn.map((x) => x.room), ["150"]);

// text runs for markup-by-text: the quad runs along the top edge, then back along the bottom
const runs = wordsToTextRuns(words, W, H);
assert.deepEqual(runs[0].quad, [[100, 100], [130, 100], [130, 120], [100, 120]]);
assert.deepEqual(runs[0].rect, [[100, 100], [130, 120]]);

console.log("served plan text: ok");

// Copy text reads the served words, never pdf.js getTextContent: a box over "101 OFFICE" copies that text from the items
// the canvas builds out of the sheet-words reply, and the canvas's readTextContent is a free read with no getTextContent call.
{
  const got = copyTextFrom({ items: wordsToItems(words, W, H) }, IMAGE_PX_TRANSFORM, { x0: 0, y0: 0, x1: W / 2, y1: H / 2 });
  assert.match(got.text, /101/);
  assert.match(got.text, /OFFICE/);
  const src = readFileSync(new URL("../frontend/src/pages/TakeoffCanvas.jsx", import.meta.url), "latin1");
  const block = src.slice(src.indexOf("readTextContent: async"), src.indexOf("readText: async"));
  assert(block.length > 50, "found the canvas's Copy text reader");
  assert(!/getTextContent\s*\(/.test(block), "Copy text must not call pdf.js getTextContent");
  // owner 2026-11-24: page text is a free read, as in the open-source app (lib/planContentGate.js FREE_PLAN_READS)
  assert(/freePlanReading\(\)/.test(block) && !/planContentAllowed\(\)/.test(block), "Copy text is a free read, not the Plan Indexer's");
  assert(/servedWords\(key\)/.test(block), "Copy text reads the served words");
}
