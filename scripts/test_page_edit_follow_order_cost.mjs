// Retest G17: Rotate left the canvas on (or jumped to) a superseded page of the old file, the Plan Indexer read the rotated
// file as a new set (43 -> 86 sheets, free pages used) with no word about the cost, and the sheet order differed between
// the gallery and the picker and changed on its own. Checked in the app with Playwright: after Rotate the canvas is on
// the turned page of the new revision (set6-2.pdf#3), and the set counts 6 pages, not 12 (backend test
// test_page_edit_not_doubled.py).
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { pageToolFollow } from "../frontend/src/lib/pageToolFollow.js";
import { pageEditReadNote } from "../frontend/src/lib/pageEditCost.js";
import { sortSheetEntries } from "../frontend/src/lib/sheetNames.js";

// the open sheets follow their pages
const rotate = { op: "rotate", file: "set.pdf", new_file: "set-2.pdf", moved: { "set.pdf": "set-2.pdf", "set.pdf#2": "set-2.pdf#2", "set.pdf#3": "set-2.pdf#3" } };
const f = pageToolFollow(rotate);
assert.equal(f("set.pdf#3"), "set-2.pdf#3");
assert.equal(f("set.pdf"), "set-2.pdf");
assert.equal(f("other.pdf#2"), "other.pdf#2", "another file stays");
const del = { op: "delete", file: "set.pdf", new_file: "set-2.pdf", moved: { "set.pdf": "set-2.pdf", "set.pdf#3": "set-2.pdf#2" } };
assert.equal(pageToolFollow(del)("set.pdf#2"), "set-2.pdf", "a deleted page: the revision's first page");
const merge = { op: "merge", file: "a.pdf", new_file: "a-2.pdf", moved: { "b.pdf": "a-2.pdf#4" }, source_files: [{ name: "a-2.pdf", merged_from: ["a.pdf", "b.pdf"] }] };
assert.equal(pageToolFollow(merge)("b.pdf"), "a-2.pdf#4");

// the cost, before the edit
const reading = { state: "ready" };
assert.equal(pageEditReadNote({ index: reading, pages: 43, file: "set.pdf", freePages: 457 }),
  "This saves set.pdf as a new revision, and the Plan Indexer reads its 43 pages again: 43 of your 457 free pages.");
assert.equal(pageEditReadNote({ index: reading, pages: 43, file: "set.pdf", freePages: 0, rate: "$0.50 a drawing page" }),
  "This saves set.pdf as a new revision, and the Plan Indexer reads its 43 pages again: billed at $0.50 a drawing page.");
assert.equal(pageEditReadNote({ index: { state: "ready", free_reading: { state: "ready" } }, pages: 43, file: "set.pdf" }), "", "free readers: nothing to say");
assert.equal(pageEditReadNote({ index: { state: "locked", locked: { code: "card_required" } }, pages: 43, file: "set.pdf" }), "");
const canvas = readFileSync(new URL("../frontend/src/pages/TakeoffCanvas.jsx", import.meta.url), "utf8");
const run = canvas.slice(canvas.indexOf("async function runPageTool(body)"), canvas.indexOf("// Google Drive / Microsoft 365 sync"));
assert.match(run, /if \(note && !\(await confirmDialog\(\{ title: tx\("Read the edited file again\?"\), body: note/);
assert.ok(run.indexOf("confirmDialog") < run.indexOf("api.pageTool(id"), "asked before the edit is made");
assert.match(run, /const follow = pageToolFollow\(r\);[^]*setOpenTabs\(\(t\) => \{ const next = \[\.\.\.new Set\(t\.map\(follow\)\)\]/);
assert.match(run, /const here = follow\(curSheetKey\);\s*if \(here && here !== curSheetKey\) goToSheet\(here\);/);

// one order: a number read off a thumbnail (shown) does not move the sheet; the set's own number (sortNumber) does
const entries = [
  { key: "s.pdf", number: "A-201", named: true, sortNumber: "s", sortNamed: false },
  { key: "s.pdf#2", number: "A-101", named: true, sortNumber: "s · page 2", sortNamed: false },
];
assert.deepEqual(sortSheetEntries(entries).map((e) => e.key), ["s.pdf", "s.pdf#2"], "page order until the set itself is numbered");
assert.deepEqual(sortSheetEntries(entries.map(({ sortNumber, sortNamed, ...e }) => e)).map((e) => e.key), ["s.pdf#2", "s.pdf"]);
assert.match(canvas, /return \{ key, \.\.\.nameOf\(key\), sortNumber: o\.number, sortNamed: o\.named,/);
assert.match(canvas, /sheets=\{sheets\} order=\{sheetOrder\}/, "the gallery is handed the picker's order");
const gallery = readFileSync(new URL("../frontend/src/components/SheetGallery.jsx", import.meta.url), "utf8");
assert.match(gallery, /const ord = \(k\) => \{ if \(orderIdx\.has\(k\)\) return \[-1, orderIdx\.get\(k\)\];/);
console.log("page edit: follows, says the cost, one order: ok");
