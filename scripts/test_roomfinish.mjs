// Node tests for lib/roomFinishSchedule.js — the drawing's room → finish
// table read with OpenTakeoff's schedule engine (lib/sheetgraph.ts), on a real
// PDF through pdf.js (scripts/fixtures/room-finish-schedule.pdf), and through
// the backend's sheet-text lines (the MCP's path).
// Run: node scripts/test_roomfinish.mjs   — exits non-zero on any failure.
import { readFileSync } from "node:fs";
import * as pdfjs from "../frontend/node_modules/pdfjs-dist/legacy/build/pdf.mjs";
import { normTag } from "../frontend/src/lib/tags.js";
import { register } from "node:module";
// frontend/src/lib/os (the open-source readers, verbatim) imports its siblings without an extension: resolve them
register(new URL("../mcp/scripts/os_read_hooks.mjs", import.meta.url).href, import.meta.url);
const { reconcileRooms } = await import("../frontend/src/lib/roomReconcile.js");
const { spansFromTextContent, spansFromLines, readRoomFinishSchedules, compareWithParsedRooms, scheduleTags,
  surfaceOf, tagsIn, categoryOfTag, isExistingTag, repairHeaderSpans } = await import("../frontend/src/lib/roomFinishSchedule.js");

let failed = 0;
const ok = (cond, name, detail = "") => {
  if (cond) console.log(`  ✓ ${name}`);
  else { failed++; console.error(`  ✗ ${name} ${detail}`); }
};
const eq = (a, b) => JSON.stringify(a) === JSON.stringify(b);

console.log("headers and cells");
{
  ok(surfaceOf("ROOM") === "number" && surfaceOf("Room No.") === "number" && surfaceOf("NAME") === "name", "room and name columns");
  ok(surfaceOf("FLOOR") === "floor" && surfaceOf("BASE") === "base" && surfaceOf("CEILING") === "ceiling", "floor / base / ceiling");
  ok(surfaceOf("NORTH") === "wall:N" && surfaceOf("W") === "wall:W" && surfaceOf("WALLS") === "walls", "walls by direction, or one WALLS column");
  ok(surfaceOf("MATERIAL") === null, "a column this does not use");
  ok(eq(tagsIn("CPT-1/VCT-1"), ["CPT-1", "VCT-1"]) && eq(tagsIn("ct-1, ct-2"), ["CT-1", "CT-2"]), "split tags");
  ok(eq(tagsIn("N/A"), []) && eq(tagsIn("MATCH EXIST"), []) && eq(tagsIn("SEE FINISH PLAN"), []), "phrases are not tags");
  ok(eq(tagsIn("C"), ["C"]), "a one-letter tag (concrete sealer) is a tag");
}

const doc = await pdfjs.getDocument({ data: new Uint8Array(readFileSync(new URL("./fixtures/room-finish-schedule.pdf", import.meta.url))), verbosity: 0 }).promise;
const page = await doc.getPage(1);
const vp = page.getViewport({ scale: 2 });
const tc = await page.getTextContent();

console.log("a real schedule through pdf.js");
const { tables } = readRoomFinishSchedules(spansFromTextContent(tc, vp, pdfjs.Util), "rf.pdf");
{
  ok(tables.length === 1 && tables[0].rooms.length === 5, "one table, five rooms", JSON.stringify(tables.map((t) => t.rooms.length)));
  const by = Object.fromEntries(tables[0].rooms.map((r) => [r.number, r]));
  ok(by["101"].name === "OFFICE" && eq(by["101"].floor, ["CPT-1"]) && eq(by["101"].base, ["RB-1"]), "101 OFFICE: CPT-1 / RB-1");
  ok(eq(by["101"].walls, { N: ["P-1"], E: ["P-1"], S: ["P-2"], W: ["P-1"] }) && eq(by["101"].ceiling, ["ACT-1"]), "…walls by direction, ceiling");
  ok(eq(by["103"].floor, ["CPT-1", "VCT-1"]) && by["103"].remarks === "SEE FINISH PLAN", "103: a split floor and its remark");
  ok(eq(by["104"].base, []) && by["104"].as_written.base === "N/A", "104: N/A is kept as written, never a tag");
  ok(eq(by["105"].floor, []) && by["105"].as_written.floor === "MATCH EXIST", "105: MATCH EXIST is kept as written");
  const cell = by["101"].cells.floor;
  ok(cell && Math.abs(cell[0] - 230 * 2) < 4, "every value cites its cell box (image px)", JSON.stringify(cell));
}

console.log("the same schedule through the backend's text lines (the MCP path)");
{
  // the backend groups words into lines with normalized boxes — build them the same way from pdf.js items
  const W = vp.width, H = vp.height;
  const lines = spansFromTextContent(tc, vp, pdfjs.Util).map((s) => ({ text: s.str, bbox: [s.x / W, s.y / H, (s.x + s.w) / W, (s.y + s.h) / H] }));
  const viaLines = readRoomFinishSchedules(spansFromLines(lines, W, H), "rf.pdf").tables;
  ok(eq(viaLines.map((t) => t.rooms.map((r) => [r.number, r.floor, r.base])), tables.map((t) => t.rooms.map((r) => [r.number, r.floor, r.base]))),
    "lines read the same rooms and finishes as pdf.js spans");
}

console.log("check against the parsed rooms");
{
  const parsed = [
    { number: "101", finish_floor: ["CPT-1"], finish_base: ["RB-1"], finish_wall: ["P-1", "P-2"], finish_tags: ["CPT-1", "RB-1", "P-1", "P-2"] },
    { number: "103", finish_floor: ["CPT-1"], finish_tags: ["CPT-1"] },
    { number: "201", finish_floor: ["LVT-1"], finish_tags: ["LVT-1"] },
  ];
  const c = compareWithParsedRooms(tables, parsed, []);
  ok(c.agrees === 3, "101 agrees on floor, base and walls", String(c.agrees));
  const d = c.differs.find((x) => x.room === "103" && x.surface === "floor");
  ok(d && eq(d.schedule, ["CPT-1", "VCT-1"]) && eq(d.parse, ["CPT-1"]) && d.cell, "103's floor differs: the schedule adds VCT-1 — with the cell to look at");
  ok(c.schedule_only.some((x) => x.room === "102") && c.parse_only.some((x) => x.room === "201"), "scheduled-only and parsed-only rooms are named");
  ok(!c.differs.some((x) => x.room === "105"), "a surface the schedule leaves 'as existing' is not compared");
}

console.log("finishes to create");
{
  const tags = scheduleTags(tables);
  const t = Object.fromEntries(tags.map((x) => [x.tag, x]));
  ok(t["P-1"].rooms === 4 && eq(t["P-1"].surfaces, ["wall"]), "P-1: walls, four rooms");
  ok(t["RB-1"] && categoryOfTag(t["RB-1"]) === "base" && categoryOfTag(t["CPT-1"]) === "floor" && categoryOfTag(t["ACT-1"]) === "ceiling", "each tag's category by its surface");
  ok(!t["N/A"] && !t["MATCH"], "no phrase becomes a finish");
}

console.log("every room on the plans against the schedule (reconcileRooms)");
{
  // a plan page with five labelled rooms, and a schedule page: four numbered rows + a typical-rooms table
  const set = await pdfjs.getDocument({ data: new Uint8Array(readFileSync(new URL("./fixtures/room-plan-set.pdf", import.meta.url))), verbosity: 0 }).promise;
  const sheets = [];
  for (let n = 1; n <= set.numPages; n++) {
    const pg = await set.getPage(n);
    sheets.push({ key: n > 1 ? `set.pdf#${n}` : "set.pdf", spans: spansFromTextContent(await pg.getTextContent(), pg.getViewport({ scale: 2 }), pdfjs.Util) });
  }
  const r = reconcileRooms(sheets);
  const res = Object.fromEntries(r.resolved.map((x) => [x.room, x]));
  // free reading is the open-source sheet graph (frontend/src/lib/os, OS parity): it reads the numbered schedule; the
  // typical-rooms table beside it is not one of its tables, so a room only a typical row covers is a named gap
  ok(r.schedules === 1, "the numbered schedule is found (the open-source reader)");
  ok(eq(Object.keys(res).sort(), ["101", "102", "103"]) && Object.values(res).every((x) => x.status === "resolved" && x.sheet === "set.pdf"),
    "rooms drawn on the plan and answered by a row resolve, located on the plan", JSON.stringify(Object.keys(res)));
  const f101 = Object.fromEntries(res["101"].finishes.map((f) => [f.surface, f]));
  ok(f101.FLOOR.code === "CPT-1" && f101.BASE.code === "RB-1" && f101.FLOOR.cell?.sheet === "set.pdf#2" && f101.FLOOR.cell.bbox,
    "…each finish cited to its schedule cell");
  ok(res["101"].bbox && res["101"].bbox[0] > 150 && res["101"].bbox[0] < 260, "…and the room label's own box on the plan", JSON.stringify(res["101"].bbox));
  ok(eq(r.typical, []), "no typical row is read by the open-source reader");
  ok(eq(r.unmatched.map((x) => [x.room, x.name]), [["120", "STAIR"], ["130", "PATIENT"]]), "a room on the plan no row answers for is named — look before pricing");
  ok(eq(r.not_drawn.map((x) => x.room), ["104"]), "a scheduled room the plans never draw is named");
}

console.log("tag identity is tags.js's normTag (the panel and the check agree with the rest of the app)");
{
  const existing = new Set(["CPT1", "RB1"].map(normTag));          // the canvas builds this from its conditions
  ok(isExistingTag(existing, "CPT-1") && isExistingTag(existing, "rb 1") && !isExistingTag(existing, "VCT-1"),
    "CPT-1 is 'already a condition' when the job has CPT1 (the panel's old hyphen-keeping norm never matched)");
  const sched = [{ rooms: [{ number: "101", name: "OFFICE", floor: ["CPT 1"], base: ["RB1"], walls: { all: ["P-1"] }, ceiling: [], cells: { floor: [1, 2, 3, 4] } }] }];
  for (const [parsedFloor, label] of [["CPT-1", "CPT-1"], ["CPT1", "CPT1"], ["cpt 1", "cpt 1"], ["CPT_1", "CPT_1"]]) {
    const c = compareWithParsedRooms(sched, [{ number: "101", finish_floor: [parsedFloor], finish_base: ["RB-1"], finish_wall: ["P-1"], finish_tags: [parsedFloor, "RB-1", "P-1"] }], []);
    ok(c.differs.length === 0 && c.agrees === 3, `check vs parse: schedule "CPT 1" agrees with parsed "${label}"`, JSON.stringify(c.differs));
  }
  const c = compareWithParsedRooms(sched, [{ number: "101", finish_floor: ["CPT-2"], finish_base: ["RB-1"], finish_wall: ["P-1"], finish_tags: ["CPT-2", "RB-1", "P-1"] }], []);
  ok(c.differs.length === 1 && eq(c.differs[0].schedule, ["CPT1"]) && eq(c.differs[0].parse, ["CPT-2"]), "a real difference (CPT-1 vs CPT-2) still differs", JSON.stringify(c.differs));
}

console.log("header layouts the reader used to drop silently");
{
  const sp = (str, x, y, w = str.length * 12) => ({ str, x, y, w, h: 14 });
  // cols: [header lines], x; rows below. The gap is the wrapped header's line pitch.
  const build = (cols, xs, rows, gap = 16) => {
    const o = [];
    cols.forEach((c, i) => (Array.isArray(c) ? c : [c]).forEach((l, j) => o.push(sp(l, xs[i], 100 + j * gap))));
    const hy = 100 + (Math.max(...cols.map((c) => (Array.isArray(c) ? c.length : 1))) - 1) * gap;
    rows.forEach((r, ri) => r.forEach((v, i) => o.push(sp(v, xs[i], hy + 40 + ri * 30))));
    return o;
  };
  const read = (spans) => readRoomFinishSchedules(spans, "s.pdf");
  const row = { 0: ["101", "OFFICE", "CPT-1", "RB-1", "P-1", "P-1", "P-2", "P-1"] };
  // 1. single-letter N / E / S / W wall headers
  let r = read(build(["NO.", "NAME", "FLOOR", "BASE", "N", "E", "S", "W"], [100, 200, 450, 600, 750, 850, 950, 1050], [row[0]]));
  ok(r.tables.length === 1 && eq(r.tables[0].rooms[0].walls, { N: ["P-1"], E: ["P-1"], S: ["P-2"], W: ["P-1"] }), "N / E / S / W headers read as the four walls", JSON.stringify(r.tables[0]?.rooms[0]?.walls));
  ok(r.warnings.length === 0, "…and nothing to warn about");
  // 2. NO. beside ROOM NAME: number and name both kept
  r = read(build(["NO.", "ROOM NAME", "FLOOR", "BASE", "NORTH", "EAST", "SOUTH", "WEST"], [100, 200, 450, 600, 750, 850, 950, 1050], [row[0]]));
  ok(r.tables[0]?.rooms[0].number === "101" && r.tables[0].rooms[0].name === "OFFICE", "NO. + ROOM NAME: the room number is not lost", JSON.stringify(r.tables[0]?.rooms[0]));
  // 3. stacked wrapped header: WALL over BASE keeps BASE; ROOM over NAME keeps NAME
  for (const gap of [16, 20]) {
    r = read(build(["ROOM", ["ROOM", "NAME"], "FLOOR", ["WALL", "BASE"], "WALLS", "CEILING"], [100, 220, 520, 700, 900, 1100],
      [["101", "OFFICE", "CPT-1", "RB-1", "P-1", "ACT-1"], ["102", "LOBBY", "LVT-1", "WB-1", "P-2", "ACT-1"]], gap));
    const [a, b] = r.tables[0]?.rooms || [];
    ok(a && eq(a.base, ["RB-1"]) && eq(b.base, ["WB-1"]) && a.name === "OFFICE" && eq(a.floor, ["CPT-1"]), `stacked WALL/BASE and ROOM/NAME headers keep both columns (line pitch ${gap})`, JSON.stringify(r.tables[0]?.headers));
  }
  // the plain layouts are untouched: the repair never edits a data cell
  const plain = build(["ROOM", "NAME", "FLOOR", "BASE", "WALLS", "CEILING"], [100, 220, 520, 700, 900, 1100], [["101", "WALL", "CPT-1", "BASE", "P-1", "ACT-1"]]);
  ok(eq(repairHeaderSpans(plain).map((x) => x.str).sort(), plain.map((x) => x.str).sort()), "a table that needs no repair comes through byte-for-byte");
  // 4. what cannot be placed is said out loud
  r = read(build(["ROOM", "NO.", "FLOOR", "BASE"], [100, 200, 450, 600], [["101", "7", "CPT-1", "RB-1"]]));
  ok(r.warnings.some((w) => /both read as "number"/.test(w)) && r.tables[0].warnings.length === r.warnings.length, "two columns that both read as the room number raise a warning", JSON.stringify(r.warnings));
  // a lone N (one direction column, not a set) is not renamed — and its values are not lost without a word
  r = read(build(["ROOM", "NAME", "FLOOR", "BASE", "N", "CEILING"], [100, 200, 450, 600, 750, 900], [["101", "OFFICE", "CPT-1", "RB-1", "P-1", "ACT-1"]]));
  ok(r.warnings.some((w) => /header "N" .*not read/.test(w)), "a header the reader drops raises a warning naming it", JSON.stringify(r.warnings));
}

console.log(failed ? `\n${failed} FAILED` : "\nall roomfinish tests passed");
process.exit(failed ? 1 : 0);
