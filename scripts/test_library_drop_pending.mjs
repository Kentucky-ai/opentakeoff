// node scripts/test_library_drop_pending.mjs — an open price-list drop found on load never blocks the Library items
// (tester 2026-12-15: a stranded drop that never finished hid the whole items list until it was cancelled). It waits as
// its own notice, Resume or Cancel, unless it is the review this tab was in before a reload; the items list loads and
// works on its own. The server half:
// backend/tests/test_library_drop_columns.py (a drop whose reader is gone stops, and can be cancelled).
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { pendingDrop, restoreAs, resumeAs } from "../frontend/src/lib/libraryDrop.js";

let n = 0;
const files = [{ name: "door_window_price_book.csv" }, { name: "Old Bids/quote.pdf" }];
// 1. which open drops wait as a notice: one being read, or one in review; rows held after an Accept come back as the
//    done banner (it never hides the list); anything else is not open
assert.deepEqual(pendingDrop({ id: "d1", status: "reading", files }), { how: "reading", files: ["door_window_price_book.csv", "Old Bids/quote.pdf"], items: 0, reading: true }); n++;
assert.deepEqual(pendingDrop({ id: "d1", status: "ready", files, totals: { items: 3 } }), { how: "review", files: ["door_window_price_book.csv", "Old Bids/quote.pdf"], items: 3, reading: false }); n++;
assert.equal(pendingDrop({ id: "d1", status: "accepted", files, rows: [{ key: "r1", look: ["price"] }] }), null); n++;
assert.equal(resumeAs({ id: "d1", status: "accepted", files, rows: [{ key: "r1", look: ["price"] }] }), "held"); n++;
for (const status of ["failed", "cancelled", "accepted"]) assert.equal(pendingDrop({ id: "d1", status, files }), null, status), n++;
assert.equal(pendingDrop(null), null); n++;

// 2. on load the flow never opens a review (or the reading screen) it was not in: a drop found on load that this tab was
//    not reviewing is held as `pending`. Only this tab's own review comes back in place after a reload
//    (lib/libraryDrop.js reviewKept, restoreAs; scripts/test_library_drop_review_kept.mjs).
for (const status of ["reading", "ready"]) {
  assert.equal(restoreAs({ id: "d1", status, files }, null), "pending", status); n++;
  assert.equal(restoreAs({ id: "d1", status, files }, { id: "d2" }), "pending", `${status}, another drop kept`); n++;
}
const src = readFileSync(new URL("../frontend/src/components/library/LibraryDrop.jsx", import.meta.url), "utf8");
const load = src.slice(src.indexOf("const resume = (d) => {"), src.indexOf("const fromServer"));
assert.match(load, /const how = restoreAs\(d, kept\);/); n++;
assert.match(load, /if \(how === "pending"\) \{ setPending\(d\); return true; \}/); n++;
// a phase is set from load only after the pending return, for this tab's own drop
assert.ok(load.indexOf('if (how === "pending")') < load.indexOf("setPhase("), "the notice comes first: no phase for a drop found elsewhere"); n++;
// Resume reads the drop again (it may have finished, or stopped, since); Cancel ends it on the server
const resume = src.slice(src.indexOf("async function resumePending"), src.indexOf("async function cancelPending"));
assert.match(resume, /await api\.libraryDropGet\(was\.id\)/); n++;
assert.match(resume, /d\.status === "failed"/, "a drop that stopped says so, and is not reopened"); n++;
const cancel = src.slice(src.indexOf("async function cancelPending"), src.indexOf("const finish = "));
assert.match(cancel, /api\.libraryDropCancel\(was\.id\)/); n++;
assert.match(cancel, /lastDrop\.set\(""\)/, "it does not come back on this browser"); n++;
// the notice, with both buttons, while the drop box is idle (the items below it are untouched)
const notices = src.slice(src.indexOf("function Notices"), src.indexOf("// the hidden file and folder inputs"));
assert.match(notices, /flow\.phase === "idle" \? pendingDrop\(flow\.pending\) : null/); n++;
assert.match(notices, /onClick=\{flow\.resumePending\}>\{tx\("Resume it"\)\}/); n++;
assert.match(notices, /onClick=\{flow\.cancelPending\}>\{tx\("Cancel it"\)\}/); n++;
assert.match(src, /pending, resumePending, cancelPending, group, setGroup \};/); n++;

// 3. the page goes full width (the items hidden) only for a drop the person is working: active phases, never `pending`
const page = readFileSync(new URL("../frontend/src/pages/Library.jsx", import.meta.url), "utf8");
assert.match(page, /const full = !inSettings && \(\(drop\.active && \(dropSection \|\| handStep\)\)/); n++;
assert.match(src, /const ACTIVE = \["uploading", "reading", "ready", "accepting"\];/, "idle is not active"); n++;
// and the items list's own gate is the price book alone
const items = readFileSync(new URL("../frontend/src/components/library/ItemsSection.jsx", import.meta.url), "utf8");
assert.match(items, /if \(!book\) return loadError/); n++;
assert.match(items, /<LibraryDrop canEdit=\{canEdit\}[^\n]*flow=\{drop\} idleOnly=\{!!drop\} \/>/); n++;

console.log(`library drop pending: ${n} checks passed`);
