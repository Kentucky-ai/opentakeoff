// Node tests for lib/scheduleWorkspace.js — the Schedules workspace's review keys, reconciliation, issues, condition
// import rows and CSV export. Run: node scripts/test_schedule_workspace.mjs — exits non-zero on any failure.
import { isTagSchedule, tagLikeKey, reviewKey, cellReview, shownValue, rowReconcile, rowNeedsReview, tableIssues, importRows, scheduleCsv,
  takeoffByTag, moveCell, reconTable, isDataRow, groupOpenings, scheduleRowCount, orderScheduleCopies, conditionScheduleCount } from "../frontend/src/lib/scheduleWorkspace.js";
import { conditionForTag } from "../frontend/src/lib/tags.js";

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

console.log("title-block words and phrases on the plans are not missing marks");
{
  const t = { sheet: "e.pdf#9", title: { text: "Baker Emergency" }, headers: ["MARK"], rows: [{ key: "DATE", cells: {} }, { key: "JOB NUMBER", cells: {} }, { key: "MARK", cells: {} }, { key: "HP", cells: {} }, { key: "EF-1", cells: {} }] };
  const r = { tables: [{ sheet: "e.pdf#9", title: "BAKER EMERGENCY", rows: { DATE: { plan: 34, boxes: [] }, "JOB NUMBER": { plan: 17, boxes: [] }, MARK: { plan: 17, boxes: [] }, HP: { plan: 6, boxes: [] }, "EF-1": { plan: 2, boxes: [] } } }] };
  const st = t.rows.map((row) => rowReconcile({ recon: r, table: t, row, takeoff: new Map(), review: {} }).status);
  ok(st.join() === "seen,seen,seen,seen,not_in_takeoff", "DATE, JOB NUMBER, MARK, HP are seen; EF-1 is still not in takeoff", J(st));
  ok(tableIssues({ recon: r, table: t, takeoff: new Map(), review: {} }).map((i) => i.row).join() === "EF-1", "only EF-1 is an issue");
  const tk = takeoffByTag({ conditions: [{ id: "j", finish_tag: "JOB NUMBER" }], shapes: [{ condition_id: "j" }] });
  ok(rowReconcile({ recon: r, table: t, row: t.rows[1], takeoff: tk, review: {} }).status === "matched", "a phrase a condition already uses still matches");
  ok(!tagLikeKey("DATE") && !tagLikeKey("HP") && tagLikeKey("HP-1") && tagLikeKey("CU-1") && tagLikeKey("D101"), "HP-1, CU-1, D101 stay marks");
}

console.log("a condition named by hand with the mark first is that row's takeoff");
{
  const tk = takeoffByTag({ conditions: [{ id: "h", finish_tag: "R1 2x4 troffer" }, { id: "e", finish_tag: "E1", schedule_row: {} },
    { id: "x", finish_tag: "S1 strip" }, { id: "y", finish_tag: "S1 surface" }, { id: "d1", finish_tag: "D-7" }, { id: "d2", finish_tag: "D7" }],
  shapes: [{ condition_id: "h" }, { condition_id: "h", origin: { reviewed: false } }, { condition_id: "e" }, { condition_id: "d2" }] });
  ok(tk.get("R1")?.condition === "h" && tk.get("R1").shapes === 2 && tk.get("R1").pending === 1, "R1 → \"R1 2x4 troffer\" with its marks", J(tk.get("R1")));
  ok(tk.get("E1")?.shapes === 1, "an exact tag still wins");
  ok(!tk.has("S1"), "two conditions leading with S1: neither is guessed");
  ok(tk.get("D7")?.shapes === 1, "a second condition with the same tag still adds its marks");
}
{
  const rt = { sheet: "e.pdf#2", title: { text: "Luminaire Schedule" }, headers: ["TYPE"], rows: [{ key: "R1", cells: { TYPE: cell("R1") } }, { key: "W1", cells: { TYPE: cell("W1") } }] };
  const rr = { tables: [{ sheet: "e.pdf#2", title: "LUMINAIRE SCHEDULE", rows: { R1: { plan: 23, by_sheet: {}, boxes: [] }, W1: { plan: 4, by_sheet: {}, boxes: [] } } }] };
  const tk = takeoffByTag({ conditions: [{ id: "h", finish_tag: "R1 2x4 troffer" }, { id: "w", finish_tag: "W1" }], shapes: [
    ...Array.from({ length: 7 }, () => ({ condition_id: "h", measure_role: "count", computed: { count: 1 } })), { condition_id: "w", measure_role: "linear" }] });
  const r1 = rowReconcile({ recon: rr, table: rt, row: rt.rows[0], takeoff: tk, review: {} });
  ok(rowReconcile({ recon: rr, table: rt, row: rt.rows[1], takeoff: tk, review: {} }).status === "matched", "a run measured another way is never called short");
  ok(r1.status === "matched" && !tableIssues({ recon: rr, table: rt, takeoff: tk, review: {} }).some((i) => i.row === "R1"), "fewer counted than tags seen is not flagged: a tag seen is not an installed unit", J([r1.status, r1.reason]));
  const none = takeoffByTag({ conditions: [{ id: "w", finish_tag: "W1", schedule_row: {} }], shapes: [] });
  const w1 = rowReconcile({ recon: rr, table: rt, row: rt.rows[1], takeoff: none, review: {} });
  ok(w1.status === "empty" && /W1/.test(w1.reason) && rowNeedsReview({ recon: rr, table: rt, takeoff: none, review: {} }, rt.rows[1]), "a condition made with nothing drawn is not a match", J(w1.status));
}
{
  const cs = [{ id: "h", finish_tag: "R1 2x4 troffer", trade: "electrical" }, { id: "e", finish_tag: "E-1", schedule_row: {} },
    { id: "s", finish_tag: "P1 pump", schedule_row: {} }];
  ok(conditionForTag(cs, "r-1", "electrical")?.id === "h", "Yes on the luminaire schedule finds \"R1 2x4 troffer\" instead of minting R1");
  ok(conditionForTag(cs, "R1", "plumbing") === null, "not across trades");
  ok(conditionForTag(cs, "E1")?.id === "e" && conditionForTag(cs, "P1") === null, "exact tag; never another schedule row's condition");
}

console.log("door rows of one type and size are one condition (live 2026-12-14, Porterville ADU)");
{
  const row = (key, type, w) => ({ id: `row:t:${key}`, tag: key, what: `Door · ${type} · ${w} × 6' - 8"`, rows: [{ key }],
    group: { tag: `DR-${type} ${w.replace(/[' "]/g, "").replace("-", "-")}x6-8`, what: `Door type ${type}` }, plans: { n: 1, marks: [{ sheet_id: "a.pdf#11", at: [0.1, 0.1] }] } });
  const items = groupOpenings([row("1", "A", "3' - 0\""), row("2", "E", "2' - 8\""), row("3", "A", "3' - 0\""), row("5", "A", "3' - 0\""), { id: "x", tag: "P-1" }]);
  const a = items.find((it) => it.group?.what === "Door type A");
  ok(items.length === 3 && a.marks.join(",") === "1,3,5" && a.qty === 3 && a.plans.n === 3 && a.plans.marks.length === 3,
    "doors 1, 3 and 5 (type A 3'-0\" x 6'-8\") are one item counting 3, priced once", J(items.map((it) => [it.tag, it.marks])));
  ok(!/^Door \d/.test(a.tag) && /A/.test(a.tag) && /3-0/.test(a.tag), "named by its type and size, not \"Door 1\"", a.tag);
  ok(items.some((it) => it.tag === "P-1" && !it.marks), "a row with no group stays its own");

  // the Schedules table links those door rows (and a room finish row) to the conditions Yes made
  const dt = { sheet: "a.pdf#11", title: { text: "DOOR SCHEDULE" }, headers: ["NO.", "TYPE"], rows: [{ key: "3", cells: { "NO.": cell("3"), TYPE: cell("A") } }] };
  const wt = { ...dt, title: { text: "WINDOW SCHEDULE" } };
  const dr = { tables: [{ sheet: "a.pdf#11", title: "DOOR SCHEDULE", rows: { 3: { plan: 1, by_sheet: {}, boxes: [] } } },
    { sheet: "a.pdf#11", title: "WINDOW SCHEDULE", rows: { 3: { plan: 1, by_sheet: {}, boxes: [] } } }] };
  const tk = takeoffByTag({ conditions: [{ id: "d", finish_tag: "DR-A 3-0x6-8", schedule_row: { title: "DOOR SCHEDULE", row_id: "row:t:1", marks: ["1", "3", "5"] } }], shapes: [] });
  const d3 = rowReconcile({ recon: dr, table: dt, row: dt.rows[0], takeoff: tk, review: {} });
  ok(d3.status === "empty" && d3.takeoff?.condition === "d", "door 3's takeoff is the DR-A condition: nothing drawn yet, not \"Not in takeoff\"", J([d3.status, d3.takeoff]));
  ok(!rowReconcile({ recon: dr, table: wt, row: wt.rows[0], takeoff: tk, review: {} }).takeoff, "window 3 is never door 3's condition");
  // QA 2026-12-15: the row read "Seen 1× on plans; the 1 condition has nothing drawn yet"
  ok(d3.reason === "Seen once on the plans; condition DR-A 3-0x6-8 has nothing drawn yet.", "door 3's reason names its condition, in a sentence", d3.reason);
  const dr2 = { tables: [{ ...dr.tables[0], rows: { 3: { plan: 2, by_sheet: {}, boxes: [] } } }] };
  ok(rowReconcile({ recon: dr2, table: dt, row: dt.rows[0], takeoff: tk, review: {} }).reason === "Seen 2 times on the plans; condition DR-A 3-0x6-8 has nothing drawn yet.",
    "two sightings read \"2 times\"");
  const dm = { ...dt, rows: [{ key: "D101", cells: { "NO.": cell("D101"), TYPE: cell("A") } }] };
  const lone = rowReconcile({ recon: { tables: [{ ...dr.tables[0], rows: { D101: { plan: 1, by_sheet: {}, boxes: [] } } }] }, table: dm, row: dm.rows[0],
    takeoff: takeoffByTag({ conditions: [], shapes: [] }), review: {} });
  ok(lone.status === "not_in_takeoff" && lone.reason === "Seen once on the plans; no takeoff condition uses D101.", "once, not 1×", J([lone.status, lone.reason]));
  const amb = { tables: [{ ...dr.tables[0], rows: { 3: { plan: 0, ambiguous: 1, ambiguous_with: [{ table: "WINDOW SCHEDULE" }], by_sheet: {}, boxes: [] } } }] };
  ok(rowReconcile({ recon: amb, table: dt, row: dt.rows[0], takeoff: tk, review: {} }).reason === "“3” on the plans could also be a row of WINDOW SCHEDULE, so that tag was not counted here. Show it to check.",
    "one shared tag reads in the singular");
  const unsched = tableIssues({ recon: { tables: [{ ...dr.tables[0], unscheduled: [{ tag: "D9", plan: 1 }] }] }, table: dt, takeoff: tk, review: {} }).find((i) => i.kind === "unscheduled");
  ok(unsched?.detail === "D9 is drawn once but no row defines it", "an unscheduled tag drawn once", unsched?.detail);

  // the count a Yes carries into the condition (QA 2026-12-15: DR-A and every window read "needs a quantity")
  ok(scheduleRowCount(a).qty === 3 && scheduleRowCount(a).qty_from === "schedule", "door type A: the schedule's three doors", J(scheduleRowCount(a)));
  const qtyCol = groupOpenings([{ ...row("7", "B", "3' - 0\""), rows: [{ key: "7", scheduled_qty: 2 }] }, { ...row("8", "B", "3' - 0\""), rows: [{ key: "8" }] }]);
  ok(qtyCol.length === 1 && qtyCol[0].qty === 3, "a row's QTY column counts in its type's total (2 + 1)", J(qtyCol.map((it) => it.qty)));
  ok(J(scheduleRowCount({ tag: "LT-A", qty: null, plans: { n: 6 } })) === J({ qty: 6, qty_from: "plans" }), "else the tags found on the plans");
  ok(J(scheduleRowCount({ tag: "LT-A", qty: null, plans: { n: 0 } })) === "{}" && J(scheduleRowCount({ tag: "X" })) === "{}", "else nothing: it waits for a count");

  const ft = { sheet: "a.pdf#11", kind: "room-finish", title: { text: "FINISH SCHEDULE- ADU PLAN 3" }, headers: ["NAME", "FLOOR", "CEILING"],
    rows: [{ key: "LIVING", cells: { NAME: cell("LIVING"), FLOOR: cell("LVT"), CEILING: cell("GWB") } }, { key: "WIC", cells: { NAME: cell("W.I.C."), FLOOR: cell("CPT"), CEILING: cell("GWB") } }] };
  const fr = { tables: [{ sheet: "a.pdf#11", title: "FINISH SCHEDULE- ADU PLAN 3", rows: { LIVING: { plan: 23, by_sheet: {}, boxes: [] }, "W.I.C.": { plan: 22, by_sheet: { "a.pdf#2": 22 }, boxes: [] } } }] };
  const before = rowReconcile({ recon: fr, table: ft, row: ft.rows[0], takeoff: takeoffByTag({ conditions: [], shapes: [] }), review: {} });
  ok(before.plan == null && before.status === "finish_not_in_takeoff", "a finish row shows no raw text-hit count (LIVING 23 across the set)", J([before.plan, before.status]));
  const made = takeoffByTag({ conditions: [{ id: "l", finish_tag: "LVT", schedule_row: { title: "FINISH SCHEDULE- ADU PLAN 3", row_id: "schedule:t:LVT" } },
    { id: "c", finish_tag: "CPT", schedule_row: { title: "FINISH SCHEDULE- ADU PLAN 3", row_id: "schedule:t:CPT" } }], shapes: [{ condition_id: "c", verts_norm: [[0, 0], [1, 0], [1, 1]] }] });
  const after = rowReconcile({ recon: fr, table: ft, row: ft.rows[0], takeoff: made, review: {} });
  ok(after.status === "finish_empty" && after.label !== "Not in takeoff" && after.takeoff?.condition === "l", "after Yes the LIVING row is linked to LVT", J([after.status, after.label]));
  const wic = rowReconcile({ recon: fr, table: ft, row: ft.rows[1], takeoff: made, review: {} });
  ok(wic.status === "matched" && wic.bySheet["a.pdf#2"] === 22 && wic.plan == null, "WIC finds its W.I.C. observations and its drawn CPT", J(wic.status));
}

console.log("a schedule condition's count on the canvas, as the server reads it (backend schedule_counts)");
{
  ok(J(conditionScheduleCount({ measure_kind: "count", schedule_row: { qty: 3, qty_from: "schedule" } })) === J({ n: 3, from: "schedule" }), "Yes's count");
  ok(J(conditionScheduleCount({ measure_kind: "count", schedule_row: { qty: 6, qty_from: "plans" } })) === J({ n: 6, from: "plans" }), "the plan tags' count");
  ok(J(conditionScheduleCount({ measure_kind: "count", schedule_row: { marks: ["1", "3", "5"] } })) === J({ n: 3, from: "schedule" }), "made before: its grouped marks");
  ok(conditionScheduleCount({ measure_kind: "area", schedule_row: { qty: 4 } }) === null && conditionScheduleCount({ measure_kind: "count" }) === null
    && conditionScheduleCount({ measure_kind: "count", schedule_row: { text: "x" } }) === null, "an area, a hand-made condition, a row with no count: none");
}

console.log("a code a schedule files under two trades is made under its own, not Paint (QA 2026-12-15: GWB as Paint)");
{
  const paint = { trade: "paint", t: { title: "ROOM FINISH SCHEDULE" } }, dry = { trade: "drywall", t: { title: "ROOM FINISH SCHEDULE" } };
  const floor = { trade: "flooring", t: { title: "ROOM FINISH SCHEDULE" } };
  // the server's trade order (most rows first) put Paint, which claims every wall and ceiling code, ahead of Drywall
  ok(J(orderScheduleCopies([paint, floor, dry]).map((h) => h.trade)) === J(["flooring", "drywall", "paint"]), "Paint goes last; the others keep their order");
  ok(orderScheduleCopies([paint]).length === 1 && orderScheduleCopies([]).length === 0, "a lone copy stays");
}

if (failed) { console.error(`\n${failed} failed`); process.exit(1); }
console.log("\nall schedule workspace checks passed");
