// Node tests for the 45-sheet stress test's schedule rows (2026-12-15): a header printed again inside a schedule is no
// row (lib/scheduleTableView.js headerRepeatRow); a sub-heading ("STANDARD PLAN" / "ADAPTABLE PLAN") starts a block whose
// marks are its own. Fictional rows shaped like the real ones.
// Run: node scripts/test_schedule_blocks.mjs — exits non-zero on any failure.
import { headerRepeatRow, scheduleTableView, subheadingText } from "../frontend/src/lib/scheduleTableView.js";
import { groupOpenings, isDataRow, rowReconcile, tableIssues } from "../frontend/src/lib/scheduleWorkspace.js";

let failed = 0;
const ok = (cond, name, detail = "") => {
  if (cond) console.log(`  ✓ ${name}`);
  else { failed++; console.error(`  ✗ ${name} ${detail}`); }
};
const J = (x) => JSON.stringify(x);
const cell = (text) => ({ text, bbox: [0.1, 0.1, 0.2, 0.12] });
const row = (headers, texts) => ({ key: texts[0], cells: Object.fromEntries(headers.map((h, i) => [h, cell(texts[i] ?? "")])) });

console.log("a header printed again inside a schedule is no row");
{
  const H = ["NUMBER", "TYPE", "WIDTH", "HEIGHT", "NOTES"];
  ok(headerRepeatRow(H, ["NUMBER", "TYPE", "SIZE", "SIZE", "NOTES"]), "NUMBER TYPE SIZE SIZE NOTES");
  ok(headerRepeatRow(H, ["NUMBER", "TYPE", "WIDTH", "HEIGHT", "NOTES"]), "NUMBER TYPE WIDTH HEIGHT NOTES");
  ok(headerRepeatRow(["MARK", "DOOR TYPE", "REMARKS"], ["MARK", "TYPE", ""]), "two cells, one a heading of the table");
  ok(!headerRepeatRow(H, ["1", "A", "3'-0\"", "6'-8\"", ""]), "a door row stays");
  ok(!headerRepeatRow(H, ["B-01", "A", "2'-6\"", "6'-8\"", "ADAPTABLE"]), "a door row with a note stays");
  ok(!headerRepeatRow(["CODE", "MATERIAL", "MANUFACTURER"], ["CPT", "CARPET", "ACME"]), "a finish legend row of words stays");
  ok(!headerRepeatRow(H, ["STANDARD PLAN", "", "", "", ""]), "a one-cell sub-heading is not a header row");
  ok(!headerRepeatRow(["ROOM", "NAME", "FLOOR"], ["", "FLOOR", ""]), "one filled cell is not a header row");

  const H2 = ["NUMBER", "TYPE", "WIDTH", "HEIGHT", "NOTES"];
  const unitB = { sheet: "set.pdf#31", title: { text: "UNIT B DOOR SCHEDULE" }, headers: H2, rows: [
    row(H2, ["1", "A", "3'-0\"", "6'-8\"", ""]),
    row(H2, ["2", "B", "2'-8\"", "6'-8\"", ""]),
    row(H2, ["NUMBER", "TYPE", "SIZE", "SIZE", "NOTES"]),
    row(H2, ["3", "A", "3'-0\"", "6'-8\"", ""]),
    row(H2, ["NUMBER", "TYPE", "WIDTH", "HEIGHT", "NOTES"]),
    row(H2, ["4", "C", "2'-6\"", "6'-8\"", "POCKET"]),
  ] };
  const view = scheduleTableView(unitB);
  ok(J(view.rows.map((r) => r.key)) === J(["1", "2", "3", "4"]), "the Schedules pane lists the doors only", J(view.rows.map((r) => r.key)));
}

console.log("a sub-heading starts a block, and a mark is unique per block");
{
  const H = ["NUMBER", "TYPE", "WIDTH", "HEIGHT", "NOTES"];
  const only = (text) => ({ key: text, cells: { NUMBER: cell(text) } });
  ok(subheadingText(H, only("STANDARD PLAN")) === "STANDARD PLAN", "STANDARD PLAN is a sub-heading");
  ok(subheadingText(H, { key: "", cells: { TYPE: cell("ADAPTABLE PLAN") } }) === "ADAPTABLE PLAN", "printed centred, in another column");
  ok(!subheadingText(H, only("B-05")), "a lone mark is no sub-heading");
  ok(!subheadingText(H, only("NOTES")) && !subheadingText(H, only("SEE SHEET A-601")), "a note is no sub-heading");
  ok(!subheadingText(H, { key: "", cells: { NOTES: cell("See spec section") } }), "a wrapped note line is no sub-heading");
  ok(!subheadingText(H, row(H, ["B-01", "A", "2'-6\"", "6'-8\"", ""])), "a door row is no sub-heading");

  const unit = { sheet: "set.pdf#40", title: { text: "UNIT C DOOR SCHEDULE" }, headers: H, rows: [
    only("STANDARD PLAN"),
    row(H, ["B-01", "A", "2'-6\"", "6'-8\"", ""]),
    row(H, ["B-02", "B", "3'-0\"", "6'-8\"", ""]),
    row(H, ["B-03", "A", "2'-6\"", "6'-8\"", ""]),
    row(H, ["B-04", "C", "2'-4\"", "6'-8\"", "POCKET"]),
    only("ADAPTABLE PLAN"),
    row(H, ["B-01", "A", "3'-0\"", "6'-8\"", ""]),
    row(H, ["B-02", "A", "2'-6\"", "6'-8\"", ""]),
    row(H, ["B-03", "A", "3'-0\"", "6'-8\"", ""]),
    row(H, ["B-04", "C", "3'-0\"", "6'-8\"", "POCKET"]),
  ] };
  const view = scheduleTableView(unit);
  ok(view.rows.length === 10, "every printed row is listed, the sub-headings as printed", view.rows.length);
  ok(J(view.rows.filter((r) => !r.subheading).map((r) => r.block)) === J([...Array(4).fill("STANDARD PLAN"), ...Array(4).fill("ADAPTABLE PLAN")]),
    "each door row carries its block", J(view.rows.map((r) => r.block)));
  ok(!isDataRow(view.rows[0]) && isDataRow(view.rows[1]), "a sub-heading is not a data row");
  // the index's observations are keyed by mark: both B-01 rows land on one entry, printed twice
  const recon = { tables: [{ sheet: "set.pdf#40", title: "UNIT C DOOR SCHEDULE", rows: Object.fromEntries(["B-01", "B-02", "B-03", "B-04"].map((k) =>
    [k, { plan: 2, by_sheet: { "set.pdf#12": 2 }, boxes: [], ambiguous: 0, duplicate: 2 }])) }] };
  const statuses = view.rows.filter((r) => !r.subheading).map((r) => rowReconcile({ recon, table: view, row: r, takeoff: null, review: {} }).status);
  ok(!statuses.includes("duplicate"), "B-01 … B-04 of each block are no duplicate marks", J(statuses));
  ok(!tableIssues({ recon, table: view, takeoff: null, review: {} }).some((i) => i.kind === "duplicate"), "no Duplicate mark issue");
  const twice = { ...view, rows: [...view.rows, { ...view.rows[9] }] };
  ok(rowReconcile({ recon, table: twice, row: twice.rows[10], takeoff: null, review: {} }).status === "duplicate", "a mark printed twice in one block still is");
  const flat = scheduleTableView({ ...unit, rows: unit.rows.filter((r) => !/PLAN/.test(r.key)) });
  ok(rowReconcile({ recon, table: flat, row: flat.rows[0], takeoff: null, review: {} }).status === "duplicate", "without blocks, a repeated mark is a duplicate");

  // Yes: one condition per door type and size counts the doors of every block (A 2'-6": B-01, B-03 standard, B-02 adaptable)
  const items = view.rows.filter((r) => !r.subheading).map((r) => {
    const t = r.cells.TYPE.text, w = r.cells.WIDTH.text;
    return { tag: r.key, rows: [r], group: { tag: `DR-${t} ${w.replace(/["']/g, "").replace(/'/, "-")}x6-8` } };
  });
  const a26 = groupOpenings(items).find((it) => it.tag.startsWith("DR-A 2"));
  ok(a26?.qty === 3, "A 2'-6\" counts 3 doors", J(a26?.marks));
}

console.log("one schedule printed on two sheets reads the tags of either copy");
{
  const H = ["NUMBER", "TYPE", "WIDTH", "HEIGHT", "NOTES"];
  const rows = [row(H, ["1", "A", "3'-0\"", "6'-8\"", ""]), row(H, ["2", "B", "2'-8\"", "6'-8\"", ""])];
  const on403 = scheduleTableView({ sheet: "set.pdf#33", title: { text: "UNIT C DOOR SCHEDULE" }, headers: H, rows });
  const on404 = scheduleTableView({ sheet: "set.pdf#34", title: { text: "UNIT C DOOR SCHEDULE" }, headers: H, rows });
  // the index linked every drawn tag to the A-403 copy (tags drawn on both sheets)
  const recon = { tables: [
    { sheet: "set.pdf#33", title: "UNIT C DOOR SCHEDULE", rows: {
      1: { plan: 2, by_sheet: { "set.pdf#33": 1, "set.pdf#34": 1 }, boxes: [["set.pdf#33", [0.1, 0.1, 0.11, 0.11]], ["set.pdf#34", [0.2, 0.2, 0.21, 0.21]]], ambiguous: 0 },
      2: { plan: 1, by_sheet: { "set.pdf#34": 1 }, boxes: [["set.pdf#34", [0.3, 0.3, 0.31, 0.31]]], ambiguous: 0 } } },
    { sheet: "set.pdf#34", title: "UNIT C DOOR SCHEDULE", rows: { 1: { plan: 0, by_sheet: {}, boxes: [], ambiguous: 0 }, 2: { plan: 0, by_sheet: {}, boxes: [], ambiguous: 0 } } },
    // another unit's schedule with other marks is no copy
    { sheet: "set.pdf#35", title: "UNIT C DOOR SCHEDULE", rows: { 1: { plan: 0, by_sheet: {}, boxes: [], ambiguous: 0 }, 7: { plan: 0, by_sheet: {}, boxes: [], ambiguous: 0 } } },
  ] };
  const other = scheduleTableView({ sheet: "set.pdf#35", title: { text: "UNIT C DOOR SCHEDULE" }, headers: H, rows: [rows[0], row(H, ["7", "A", "3'-0\"", "6'-8\"", ""])] });
  const a404 = on404.rows.map((r) => rowReconcile({ recon, table: on404, row: r, takeoff: null, review: {} }));
  ok(a404.every((r) => r.status !== "not_seen"), "no A-404 row says Not found on plans", J(a404.map((r) => r.status)));
  ok(J(a404.map((r) => r.plan)) === J([2, 1]), "each row's count is the tags of either copy, counted once", J(a404.map((r) => r.plan)));
  ok(a404[0].boxes.length === 2, "and its boxes step through them");
  const a403 = on403.rows.map((r) => rowReconcile({ recon, table: on403, row: r, takeoff: null, review: {} }));
  ok(J(a403.map((r) => r.plan)) === J([2, 1]), "the A-403 copy keeps its count, not doubled");
  ok(rowReconcile({ recon, table: other, row: other.rows[0], takeoff: null, review: {} }).status === "not_seen", "a schedule with other marks borrows nothing");
}

if (failed) { console.error(`\n${failed} schedule block check(s) failed`); process.exit(1); }
console.log("\nall schedule block checks passed");
