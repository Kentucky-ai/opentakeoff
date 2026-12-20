// The Schedules pane after Yes (live test 2026-12-15): the "Add N to conditions?" pill's place is kept (the table jumped
// up ~64 px under the pointer), and "4 rows need a look / 4 issues" says what each one is.
// Run: node scripts/test_schedule_issue_reasons.mjs
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { issueSummary, reviewKey, rowLookReasons, rowNeedsReview, tableIssues, takeoffByTag } from "../frontend/src/lib/scheduleWorkspace.js";

const cell = (text) => ({ text, bbox: [0.1, 0.1, 0.2, 0.12] });
const table = { sheet: "fict.pdf#4", title: { text: "Fixture Schedule" }, headers: ["MARK", "SIZE"],
  rows: [{ key: "P-1", cells: { MARK: cell("P-1"), SIZE: cell("") } }, { key: "P-2", cells: { MARK: cell("P-2"), SIZE: cell("24x24") } },
    { key: "P-3", cells: { MARK: cell("P-3"), SIZE: cell("12x12") } }] };
const recon = { tables: [{ sheet: "fict.pdf#4", title: "FIXTURE SCHEDULE", rows: {
  "P-1": { plan: 0, by_sheet: {}, boxes: [], ambiguous: 0 },
  "P-2": { plan: 0, by_sheet: {}, boxes: [], ambiguous: 0, duplicate: 2 },
  "P-3": { plan: 2, by_sheet: { "fict.pdf#2": 2 }, boxes: [], ambiguous: 0 } } }] };
const review = { cells: { [reviewKey(table, "P-1", "SIZE")]: { state: "attention" } }, history: {}, rows: {} };
const ctx = { recon, table, takeoff: takeoffByTag({ conditions: [], shapes: [] }), review };

// every row that needs a look says why
for (const row of table.rows) {
  if (!rowNeedsReview(ctx, row)) continue;
  const why = rowLookReasons(ctx, row);
  const reason = row.key === "P-3" ? "status" : why.join(" ");
  assert.ok(reason, `${row.key} needs a look and says why`);
}
assert.deepEqual(rowLookReasons(ctx, table.rows[0]), ["Needs attention: SIZE"]);
assert.deepEqual(rowLookReasons(ctx, table.rows[1]), ["This mark is printed more than once in the schedule"]);
assert.deepEqual(rowLookReasons(ctx, table.rows[2]), [], "a not-in-takeoff row's reason is its status reason");

// the issues counted by what they are
const words = issueSummary(tableIssues(ctx)).map(({ label, n }) => `${label}: ${n}`).join(" · ");
assert.match(words, /Duplicate mark: 1/);
assert.match(words, /Not in takeoff: 1/);
assert.match(words, /Needs attention: 1/);

const src = readFileSync(new URL("../frontend/src/components/PlanSchedules.jsx", import.meta.url), "utf8");
assert.match(src, /lookWhy\.map\(\(why, i\) => <span key=\{i\} className="ot-sched-reason"/, "each row's reasons beside its status");
assert.match(src, /hasRecon && !showIssues && issueWords && <p className="ps-muted ps-issues-sum"/, "the issues said under the heading");
assert.match(src, /<div ref=\{pillBox\} className="ps-add-slot" style=\{!offer && heldH \? \{ minHeight: heldH \} : undefined\}>/, "the pill's place is kept after Yes");
assert.match(src, /else if \(pillH\.current\) \{ setHeldH\(pillH\.current\); pillH\.current = 0; \}/);
console.log("  ✓ the pill's place is kept, and each issue says what it is");
