// Node tests for lib/scheduleWorkspace.js — the Schedules workspace's review keys, reconciliation, issues, condition
// import rows and CSV export. Run: node scripts/test_schedule_workspace.mjs — exits non-zero on any failure.
import { isTagSchedule, tagLikeKey, reviewKey, cellReview, shownValue, rowReconcile, rowNeedsReview, tableIssues, importRows, scheduleCsv,
  takeoffByTag, moveCell, reconTable, isDataRow } from "../frontend/src/lib/scheduleWorkspace.js";

let failed = 0;
const ok = (cond, name, detail = "") => {
  if (cond) console.log(`  ✓ ${name}`);
  else { failed++; console.error(`  ✗ ${name} ${detail}`); }
};
const J = (x) => JSON.stringify(x);

const cell = (text) => ({ text, bbox: [0.1, 0.1, 0.2, 0.12] });
const table = { sheet: "a.pdf#4", title: { text: "Door Schedule" }, headers: ["MARK", "TYPE", "MANUFACTURER", "HW SET"],
  rows: [
    { key: "D101", cells: { MARK: cell("D101"), TYPE: cell("Flush wood"), MANUFACTURER: cell("Acme"), "HW SET": cell("3") } },
    { key: "D102", cells: { MARK: cell("D102"), TYPE: cell("HM"), MANUFACTURER: cell("Acme"), "HW SET": cell("4") } },
    { key: "D103", cells: { MARK: cell("D103"), TYPE: cell("HM"), MANUFACTURER: cell(""), "HW SET": cell("4") } },
    { key: "D104", cells: { MARK: cell("D104"), TYPE: cell("Glass"), MANUFACTURER: cell(""), "HW SET": cell("5") } },
  ] };
const recon = { tables: [{ sheet: "a.pdf#4", title: "DOOR SCHEDULE", rows: {
  D101: { plan: 3, by_sheet: { "a.pdf#2": 3 }, boxes: [["a.pdf#2", [0.1, 0.1, 0.11, 0.11]]], ambiguous: 0 },
  D102: { plan: 1, by_sheet: { "a.pdf#2": 1 }, boxes: [], ambiguous: 0 },
  D103: { plan: 0, by_sheet: {}, boxes: [], ambiguous: 2 },
  D104: { plan: 0, by_sheet: {}, boxes: [], ambiguous: 0, duplicate: 2 },
}, unscheduled: [{ tag: "D105", plan: 1, by_sheet: { "a.pdf#2": 1 }, boxes: [] }] }] };
const takeoff = takeoffByTag({ conditions: [{ id: "c1", finish_tag: "D-101" }], shapes: [
  { id: "s1", condition_id: "c1" }, { id: "s2", condition_id: "c1", origin: { reviewed: false } }, { id: "s3", condition_id: "zz" }] });

console.log("keys match the server's");
ok(reviewKey(table, "d101", "hw set") === "a.pdf#4|DOOR SCHEDULE|D101|HW SET", "sheet|TITLE|ROW|COLUMN", reviewKey(table, "d101", "hw set"));
ok(reviewKey({ ...table, sheet: "a.pdf#1" }, "D101") === "a.pdf|DOOR SCHEDULE|D101|", "page one is the bare file, row keys have an empty column");

console.log("cell review");
{
  const k = reviewKey(table, "D101", "HW SET");
  const review = { cells: { [k]: { state: "verified", value: "3A", fingerprint: "3", actor: "Pat" } }, history: { [k]: [{ state: "verified" }] }, rows: {} };
  const r = cellReview(review, table, table.rows[0], "HW SET");
  ok(r.state === "verified" && r.value === "3A" && !r.stale && r.history.length === 1, "state, value and history read back", J(r));
  ok(shownValue(review, table, table.rows[0], "HW SET") === "3A", "a correction is the value shown");
  const reread = { ...table.rows[0], cells: { ...table.rows[0].cells, "HW SET": cell("6") } };
  ok(cellReview(review, table, reread, "HW SET").stale, "a re-read cell makes its review stale");
  ok(shownValue(review, table, reread, "HW SET") === "6", "a stale correction is never applied to new source text");
}

console.log("reconciliation");
{
  const ctx = { recon, table, takeoff, review: { rows: {}, cells: {} } };
  const [a, b, c, d] = table.rows.map((row) => rowReconcile({ ...ctx, row }));
  ok(a.status === "matched" && a.label === "Matched" && a.takeoff.shapes === 2 && a.takeoff.pending === 1, "seen + condition → matched", J(a));
  ok(b.status === "not_in_takeoff" && b.state === "review", "seen, no condition → not in takeoff");
  ok(c.status === "ambiguous", "ambiguous tags are their own question");
  ok(d.status === "duplicate" && d.state === "conflict", "a mark printed twice is a duplicate");
  ok(rowReconcile({ ...ctx, row: { key: "D999" } }).status === null, "a row the index has no record of has no status");
  const excluded = { rows: { [reviewKey(table, "D102")]: { excluded: true } }, cells: {} };
  ok(rowReconcile({ ...ctx, review: excluded, row: table.rows[1] }).status === "excluded", "an excluded row is excluded first");
  const rooms = { ...table, rows: [{ key: "101", cells: {} }] };
  const roomRecon = { tables: [{ ...recon.tables[0], rows: { 101: { plan: 1, by_sheet: {}, boxes: [], ambiguous: 0 } } }] };
  const room = rowReconcile({ recon: roomRecon, table: rooms, row: rooms.rows[0], takeoff, review: {} });
  ok(room.status === "seen" && room.takeoff === null, "a room row is seen on plans; takeoff does not apply", J(room));
  ok(!rowNeedsReview(ctx, table.rows[0]) && rowNeedsReview(ctx, table.rows[1]), "only open questions need review");
  ok(reconTable(recon, { ...table, sheet: "b.pdf" }) === null, "a table on another sheet does not borrow this one's rows");
}

console.log("issues");
{
  const k = reviewKey(table, "D101", "TYPE");
  const issues = tableIssues({ recon, table, takeoff, review: { cells: { [k]: { state: "attention", fingerprint: "Flush wood" } }, rows: {} } });
  ok(J(issues.map((i) => i.kind)) === J(["duplicate", "not_in_takeoff", "unscheduled", "ambiguous", "attention"]), "ordered most important first", J(issues.map((i) => i.kind)));
  ok(/recall is not certified/.test(tableIssues({ recon: { tables: [{ ...recon.tables[0], rows: { D101: { plan: 0, ambiguous: 0 } } }] }, table, takeoff, review: {} }).find((i) => i.kind === "not_seen").detail),
    "not seen says recall is not certified");
}

console.log("import rows");
{
  const k = reviewKey(table, "D102", "MARK");
  const review = { cells: { [k]: { value: "D102A", fingerprint: "D102" } }, rows: { [reviewKey(table, "D103")]: { excluded: true } } };
  const rows = importRows(table, table.rows, review);
  ok(J(rows.map((r) => r.finish_tag)) === J(["D101", "D102A", "D104"]), "corrected marks, excluded rows left out", J(rows.map((r) => r.finish_tag)));
  ok(rows[0].description === "Flush wood" && rows[0].manufacturer === "Acme" && rows[0].category === "other", "description and manufacturer ride as spec", J(rows[0]));
  ok(importRows({ ...table, rows: [{ key: "101", cells: {} }] }, [{ key: "101", cells: {} }], {}).length === 0, "rooms are not conditions");
  ok(importRows(table, [{ key: "PATIENT ROOMS", cells: {} }, { key: "P-1", cells: {} }], {}).map((r) => r.finish_tag).join() === "P-1", "named rows are not marks");
}

console.log("csv");
{
  const csv = scheduleCsv([table], { recon, takeoff, review: {}, labelOf: (s) => s.toUpperCase() });
  const lines = csv.split("\r\n");
  ok(lines[0] === "Door Schedule,A.PDF#4" && lines[1].startsWith("Row,MARK,TYPE"), "a heading then the columns", lines.slice(0, 2).join(" / "));
  ok(lines[2].includes("Matched") && lines[2].includes("A.PDF#4"), "each row carries status and source sheet", lines[2]);
  ok(!scheduleCsv([{ ...table, rows: [{ key: "=cmd", cells: {} }] }], {}).includes("\r\n=cmd"), "formula injection is guarded");
}

console.log("keyboard");
ok(J(moveCell(table, { row: 0, column: 1 }, "j")) === J({ row: 1, column: 1 }), "j moves down");
ok(J(moveCell(table, { row: 0, column: 0 }, "k")) === J({ row: 0, column: 0 }), "k stops at the top");
ok(J(moveCell(table, { row: 3, column: 3 }, "ArrowRight")) === J({ row: 3, column: 3 }), "right stops at the last column");

console.log("tag schedules vs printed tables (founder test 2026-11-25, FAA ATCT)");
const T = (keys, extra = {}) => ({ title: { text: "SCHEDULE" }, headers: ["A", "B"], rows: keys.map((key) => ({ key, cells: {} })), ...extra });
ok(["D101", "1-RH-1", "LT-A", "WC-1", "101A", "CPT-2", "P3", "101"].every(tagLikeKey), "marks and room numbers read as tags");
ok(!["TBD BY DESIGN-BUILDER", "TOTAL", "MECHANICAL / EQUIPMENT SPACE", "485 (580)", "255 NET", ""].some(tagLikeKey), "words, totals and areas are not tags");
ok(!isTagSchedule(T(["772", "189", "255 NET", "955"]), ["general:rooms"]), "an occupant-load table is shown as printed");
ok(!isTagSchedule(T(["TBD BY DESIGN-BUILDER", "TOTAL"]), ["general:rooms"]), "CAB OCCUPANT LOAD is shown as printed");
ok(!isTagSchedule(T(["G001", "G002"]), ["general:reference"]), "a drawing index is shown as printed");
ok(!isTagSchedule(T(["A", "B"]), ["other:unclassified"]), "an unclassified table is shown as printed");
ok(isTagSchedule(T(["D101", "D102", "D103"]), ["doors:doors"]), "a door schedule keeps its checks");
ok(isTagSchedule(T(["101", "102", "103A"]), ["general:rooms", "flooring:finishes"]), "a room finish schedule keeps its checks");
ok(!isTagSchedule(T(["MECHANICAL / EQUIPMENT SPACE", "AT TRAINING ROOM", "LOUNGE"]), ["flooring:finishes"]), "rows of words are not marks, whatever the trade");

ok(!isTagSchedule({ title: { text: "PANELBOARD MCL4" }, headers: ["CKT"], rows: ["1", "3", "5", "7"].map((key) => ({ key, cells: {} })) }, ["electrical:distribution"]), "a panel schedule's circuit numbers are not marks");
ok(!isTagSchedule({ title: { text: "VERIFICATION AND INSPECTION FOR CONCRETE" }, headers: ["A"], rows: ["YES", "YES", "NO"].map((key) => ({ key, cells: {} })) }, ["structural:concrete"]), "YES/NO rows are not marks");
ok(!isTagSchedule({ title: { text: "C. THE VENDOR(S) PROVIDING THE ELECTRICAL EQUIPMENT" }, headers: ["A"], rows: ["6", "100A"].map((key) => ({ key, cells: {} })) }, ["electrical:distribution"]), "note text read as a table is shown as printed");
ok(!isTagSchedule({ title: { text: "" }, headers: ["A"], rows: ["11"].map((key) => ({ key, cells: {} })) }, ["paint:finishes"]), "an untitled table is shown as printed");
ok(isTagSchedule({ title: { text: "LIGHTING FIXTURE SCHEDULE" }, headers: ["TYPE"], rows: ["A1", "A2E", "D1"].map((key) => ({ key, cells: {} })) }, ["electrical:lighting"]), "a lighting fixture schedule keeps its checks");

console.log("totals and notes are not schedule rows");
ok(["TOTAL", "GRAND TOTAL", "NOTES:", "NOTE 1", "SEE SHEET A-601", "1. PROVIDE BLOCKING AT ALL DOORS", "* ALL DOORS 1-3/4\" U.N.O.", "", "PROVIDE FIRE CAULK AT PENETRATIONS"].every((k) => !isDataRow({ key: k })), "total/note/sentence lines");
ok(["D101", "WC-1", "AHU-1", "101", "LP-1", "CPT-1"].every((k) => isDataRow({ key: k })), "marks and room numbers stay rows");
{
  const t = { sheet: "a.pdf#4", title: { text: "Door Schedule" }, headers: ["MARK"], rows: [{ key: "D101", cells: {} }, { key: "TOTAL", cells: {} }, { key: "SEE NOTE 4", cells: {} }] };
  const r = { tables: [{ sheet: "a.pdf#4", title: "DOOR SCHEDULE", rows: { D101: { plan: 1, boxes: [] }, TOTAL: { plan: 0, boxes: [] }, "SEE NOTE 4": { plan: 2, boxes: [] } }, unscheduled: [] }] };
  ok(t.rows.map((row) => rowNeedsReview({ recon: r, table: t, takeoff: new Map(), review: {} }, row)).join() === "true,false,false", "a TOTAL or note line never needs a look; a real row still does");
}

if (failed) { console.error(`\n${failed} failed`); process.exit(1); }
console.log("\nall schedule workspace checks passed");
