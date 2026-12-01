// Node tests for lib/scheduleTakeoff.js — the room finish schedule ↔ takeoff cross-check (UX audit #10).
// Run: node scripts/test_schedule_takeoff.mjs — exits non-zero on any failure.
import assert from "node:assert/strict";
import { codesIn, conditionCode, conditionScheduleFlags, finishColumns, roomsTakeoff, scheduleCrossCheck } from "../frontend/src/lib/scheduleTakeoff.js";
import { rowNeedsReview, rowReconcile, takeoffByTag, tableIssues } from "../frontend/src/lib/scheduleWorkspace.js";

const cell = (text) => ({ text });
// A631-style room finish schedule: rooms 106-109 (107-109 scheduled RF-2), a base and wall column.
const finish = { index: 5, sheet: "a.pdf#27", kind: "room-finish", title: { text: "ROOM FINISH SCHEDULE" },
  headers: ["ROOM NUMBER", "ROOM NAME", "FLOOR", "BASE", "NORTH"],
  rows: [["106", "OPERATIONS", "CPTT-1", "WB-1", "P-1"], ["107", "OFFICE", "RF-2", "WB-1", "P-1"], ["108", "OFFICE", "RF-2", "WB-1", "P-2"],
    ["109", "OFFICE", "RF-2", "WB-1", "P-1"], ["110", "UTILITIES", "CPTT-1 / RF-1", "WB-1", "P-1"]]
    .map(([n, name, floor, base, north]) => ({ key: n, cells: { "ROOM NUMBER": cell(n), "ROOM NAME": cell(name), FLOOR: cell(floor), BASE: cell(base), NORTH: cell(north) } })) };
const box = (x, y) => [x, y, x + 0.01, y + 0.01];
const rooms = [{ tag: "106", name: "OPERATIONS", sheet: "a.pdf#13", bbox: box(0.10, 0.10) }, { tag: "107", name: "OFFICE", sheet: "a.pdf#13", bbox: box(0.30, 0.10) },
  { tag: "108", name: "OFFICE", sheet: "a.pdf#13", bbox: box(0.50, 0.10) }, { tag: "109", name: "OFFICE", sheet: "a.pdf#13", bbox: box(0.70, 0.10) },
  { tag: "110", name: "UTILITIES", sheet: "a.pdf#13", bbox: box(0.90, 0.10) }, { tag: "107", name: "OFFICE", sheet: "a.pdf#30", bbox: box(0.3, 0.3) }];
const sq = (x, y, s = 0.08) => [[x, y], [x + s, y], [x + s, y + s], [x, y + s]];
const conditions = [{ id: "cpt", finish_tag: "CPT-1" }, { id: "cptt", finish_tag: "CPTT-1" }, { id: "rf2", finish_tag: "RF-2" },
  { id: "un", finish_tag: "UNASSIGNED FLOOR" }, { id: "paint", finish_tag: "P-1" }, { id: "rb", finish_tag: "RB-1 rubber base" }];
const shapes = [
  { id: "a", sheet_id: "a.pdf#13", condition_id: "cptt", verts_norm: sq(0.07, 0.07), measure_role: "floor_area" },
  { id: "b", sheet_id: "a.pdf#13", condition_id: "cpt", verts_norm: sq(0.27, 0.07) },
  { id: "c", sheet_id: "a.pdf#13", condition_id: "cpt", verts_norm: sq(0.47, 0.07), origin: { reviewed: false } },
  { id: "d", sheet_id: "a.pdf#13", condition_id: "rf2", verts_norm: sq(0.67, 0.07) },
  { id: "e", sheet_id: "a.pdf#13", condition_id: "cpt", verts_norm: [[0.6, 0.05], [0.85, 0.05], [0.85, 0.2], [0.6, 0.2]],
    verts_norm_holes: [sq(0.69, 0.09, 0.03)] },   // around room 109's tag, but the tag sits in its hole
  { id: "f", sheet_id: "a.pdf#13", condition_id: "un", verts_norm: sq(0.87, 0.07) },
  { id: "g", sheet_id: "a.pdf#13", condition_id: "paint", verts_norm: sq(0.87, 0.07) },   // a wall finish code: not compared
  { id: "h", sheet_id: "a.pdf#13", condition_id: "rb", verts_norm: [[0.3, 0.2], [0.4, 0.2]] },   // a line: not an area
  { id: "i", sheet_id: "a.pdf#99", condition_id: "cpt", verts_norm: sq(0.27, 0.07), origin: { room_number: "108" } },
];

assert.deepEqual(finishColumns(finish), { room: "ROOM NUMBER", floor: "FLOOR", base: "BASE" });
assert.equal(finishColumns({ headers: ["MARK", "TYPE"], rows: [] }), null, "a door schedule is not a finish schedule");
assert.deepEqual(codesIn("CPTT-1 / RF-1"), ["CPTT1", "RF1"]);
assert.deepEqual(codesIn("SEALED CONCRETE"), [], "words without a code are not codes");
assert.deepEqual(conditionCode({ finish_tag: "RB-1 rubber base" }), { code: "RB1", label: "RB-1" });
assert.equal(conditionCode({ finish_tag: "UNASSIGNED FLOOR" }).code, "");

const per = roomsTakeoff({ rooms, conditions, shapes });
assert.deepEqual([...per.get("106").conditions.keys()], ["cptt"]);
assert.deepEqual([...per.get("108").conditions.values()].map((c) => [c.conditionId, c.shapes, c.pending]), [["cpt", 2, 1]],
  "a shape inside the room and a shape that names the room both count; the suggestion is counted as suggested");
assert.deepEqual([...per.get("109").conditions.keys()], ["rf2"], "a room tag inside a hole is not in that shape");
assert.ok(!per.get("107").conditions.has("rb"), "a line never lands in a room");

const check = scheduleCrossCheck({ tables: [finish], rooms, conditions, shapes });
const row = (k) => check.rows.get(`5:${k}`);
assert.equal(row("106").conflict, null, "CPTT-1 drawn where CPTT-1 is scheduled matches");
assert.equal(row("107").conflict.text, "Room 107 scheduled RF-2, drawn as CPT-1", "the audit's case: CPT-1 in an RF-2 room");
assert.equal(row("108").conflict.text, "Room 108 scheduled RF-2, drawn as CPT-1");
assert.equal(row("109").conflict, null, "RF-2 in an RF-2 room");
assert.equal(row("110").conflict, null, "an uncoded condition and a wall finish are never floor conflicts");
assert.deepEqual(row("110").drawn.map((d) => d.label).sort(), ["P-1", "UNASSIGNED FLOOR"], "but they are listed in the Takeoff cell");
const flags = conditionScheduleFlags(check);
assert.deepEqual([...flags.keys()], ["cpt"]);
assert.match(flags.get("cpt").text, /^Drawn in 2 rooms the finish schedule gives another floor: 107 \(RF-2\), 108 \(RF-2\)$/);
const partial = scheduleCrossCheck({ tables: [finish], rooms, conditions,
  shapes: [...shapes, { id: "j", sheet_id: "a.pdf#13", condition_id: "rf2", verts_norm: sq(0.27, 0.07) }] });
assert.equal(partial.rows.get("5:107").conflict.text, "Room 107 scheduled RF-2, also drawn as CPT-1");
const corrected = scheduleCrossCheck({ tables: [finish], rooms, conditions, shapes,
  shownValue: (t, r, c) => (r.key === "107" && c === "FLOOR" ? "CPT-1" : r.cells?.[c]?.text || "") });
assert.equal(corrected.rows.get("5:107").conflict, null, "a person's correction of the schedule cell is what is compared");
const empty = scheduleCrossCheck({ tables: [finish], rooms, conditions, shapes: [] });
assert.equal(empty.rows.get("5:107").conflict, null, "a room nobody drew in is not a conflict");
assert.equal(empty.byCondition.size, 0);

// The workspace: the row says it, needs a look, and the noise does not.
const takeoff = takeoffByTag({ conditions, shapes });
assert.equal(takeoff.annotations.conditions.length, conditions.length, "the takeoff map carries its annotations");
assert.ok(!Object.keys(takeoff).includes("annotations"));
const recon = { tables: [{ sheet: "a.pdf#27", title: "ROOM FINISH SCHEDULE", rows: {
  106: { plan: 0, ambiguous: 3, ambiguous_with: [{ row: "106", table: "OCCUPANCY SCHEDULE" }], ambiguous_boxes: [["a.pdf#4", box(0.1, 0.1)]] },
  107: { plan: 2, by_sheet: {}, ambiguous: 0 }, 108: { plan: 0, ambiguous: 0 } } }] };
const ctx = { recon, table: finish, takeoff, review: {}, cross: check };
const r107 = rowReconcile({ ...ctx, row: finish.rows[1] });
assert.equal(r107.status, "conflict");
assert.equal(r107.label, "Drawn differently");
assert.match(r107.reason, /Room 107 scheduled RF-2, drawn as CPT-1\. Check the room on the plan/);
assert.ok(rowNeedsReview(ctx, finish.rows[1]));
const r106 = rowReconcile({ ...ctx, row: finish.rows[0] });
assert.equal(r106.status, "room_matched", "a room drawn as scheduled reads as matching");
const amb = rowReconcile({ ...ctx, cross: null, row: finish.rows[0] });
assert.equal(amb.status, "ambiguous");
assert.notEqual(amb.label, "Ambiguous tag", "never the bare word");
assert.match(amb.reason, /could also be a row of OCCUPANCY SCHEDULE, so those 3 tags were not counted here/);
assert.ok(!rowNeedsReview({ ...ctx, cross: null }, finish.rows[0]), "a shared tag alone is information, not a row to review");
assert.ok(!rowNeedsReview({ ...ctx, cross: null }, finish.rows[2]), "nor is a tag not found on the plans");
const issues = tableIssues(ctx);
assert.equal(issues[0].kind, "conflict", "a conflict is the first issue");
assert.deepEqual(tableIssues({ ...ctx, cross: null }).find((i) => i.kind === "ambiguous").boxes, [["a.pdf#4", box(0.1, 0.1)]],
  "Show on plan for a shared tag steps through the tags that were not counted");
// A sheet index lists sheet numbers seen on the plans; they are not missing takeoff (they were part of the noise).
const index = { index: 9, sheet: "a.pdf#1", title: { text: "SHEET INDEX" }, headers: ["SHEET", "TITLE"], rows: [{ key: "A101", cells: {} }] };
const indexRecon = { tables: [{ sheet: "a.pdf#1", title: "SHEET INDEX", rows: { A101: { plan: 4, by_sheet: {}, ambiguous: 0 } } }] };
assert.equal(rowReconcile({ recon: indexRecon, table: index, row: index.rows[0], takeoff, review: {} }).status, "seen");
assert.ok(!rowNeedsReview({ recon: indexRecon, table: index, takeoff, review: {} }, index.rows[0]));
console.log("schedule ↔ takeoff cross-check: rooms, conflicts, condition flags and row reasons passed");
