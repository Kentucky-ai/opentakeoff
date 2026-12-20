// The Schedules → conditions fixes of the 2026-12-14 live test (a public ADU set, sheet A3-101), checked in the sources
// the canvas runs (TakeoffCanvas.jsx and the Schedules workspace are too large to mount here):
//  * one Yes over a schedule filed under several trades (a room finish schedule: flooring LVT / CPT / CT, drywall GWB) makes
//    every copy's conditions in one undo entry and says ONE count, the pill's ("Add 4" was followed by "Added 3");
//  * the message after Yes leads into measuring what it left: its one action opens the schedule's sheet and arms the
//    tool of the first condition "still to take off";
//  * the older "Create conditions…" dialog is not offered where the pill makes the conditions (it offered BEDROOM 1 /
//    BEDROOM 2 as trade "Other", unit "unknown").
// Run: node scripts/test_schedule_conditions_fixes.mjs
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const root = path.join(path.dirname(fileURLToPath(import.meta.url)), "..");
const read = (p) => fs.readFileSync(path.join(root, p), "utf8");
const canvas = read("frontend/src/pages/TakeoffCanvas.jsx");
const between = (src, a, b) => { const i = src.indexOf(a); assert.ok(i >= 0, `missing ${a}`); const j = src.indexOf(b, i + a.length); return src.slice(i, j < 0 ? undefined : j); };

// 1. Yes: every copy into one accumulator, one report
{
  const offer = between(canvas, "const scheduleOffer = (table) => {", "async function addScheduleRows(");
  const yes = between(offer, "yes: async () => {", "no: () =>");
  assert.match(yes, /const acc = scheduleAddAcc\(\);/, "Yes starts one accumulator");
  assert.match(yes, /for \(const hit of hits\)[\s\S]*addScheduleRows\(\{[^}]*\bacc\b/, "each copy's rows add into it");
  assert.equal((yes.match(/scheduleAddReport\(/g) || []).length, 1, "and one report follows the loop");
  assert.ok(yes.indexOf("scheduleAddReport(acc)") > yes.lastIndexOf("addScheduleRows("), "after every copy is added");
  const add = between(canvas, "async function addScheduleRows(", "function scheduleAddReport(");
  assert.doesNotMatch(add, /setCommitMsg\(|recordCommand\(/, "addScheduleRows itself neither reports nor records history");
  assert.match(add, /if \(!into\) scheduleAddReport\(acc\);/, "a lone call (the Scope panel) still reports itself");
  const report = between(canvas, "function scheduleAddReport(", "function autoCondition(");
  assert.match(report, /recordCommand\(/, "one history entry per Yes");
  assert.match(report, /made\.length === 1 \? "Added 1 condition from \{\{title\}\}"/, "the count said is every copy's made");
  console.log("  ✓ one Yes, one message, one undo, over every copy of the schedule");
}

// 2. the duplicate entry point
{
  const ps = read("frontend/src/components/PlanSchedules.jsx");
  assert.match(ps, /\{onImportRows && !pill && importable > 0 && <button/, "Create conditions… only without the pill");
  assert.match(ps, /pill=\{!!addOffer\}/, "the workspace says when the pill makes conditions");
  assert.match(canvas, /addOffer=\{readOnly \|\| !scheduleScope\?\.trades \? null : scheduleOffer\}/,
    "the pill is offered only once the schedules' scope is read (else the dialog stays the way in)");
  console.log("  ✓ \"Create conditions…\" is not offered beside the pill");
}

// 3. No holds across a reload: by the schedule's id and by its title and sheet (a re-read gives it a new id)
{
  const offer = between(canvas, "const scheduleOffer = (table) => {", "async function addScheduleRows(");
  assert.match(canvas, /const scheduleNoKey = \(t\) => `title:\$\{scheduleTitleKey\(t\?\.title\)\}\|/, "a No key that survives a new id");
  assert.match(offer, /!scheduleAddNo\.has\(h\.t\.schedule_id\) && !scheduleAddNo\.has\(scheduleNoKey\(h\.t\)\)/, "either key hides the pill");
  const no = between(offer, "no: () =>", "\n    };");
  assert.match(no, /n\.add\(h\.t\.schedule_id\); n\.add\(scheduleNoKey\(h\.t\)\);/, "No stores both");
  assert.match(no, /saveAddNo\(id, n\)/, "and keeps them for the next visit");
  console.log("  ✓ No stays No after a reload");
}

// 4. "still to take off" is one click from measuring
{
  const { scheduleTakeOff } = await import(pathToFileURL(path.join(root, "frontend/src/lib/firstMeasure.js")).href);
  const sheets = { a: "set.pdf#11", b: "set.pdf" + "#1" };
  const left = [{ id: "a", finish_tag: "DR-A 3-0x6-8", measure_kind: "count" }, { id: "b", finish_tag: "LVT", measure_kind: "area" }];
  const next = scheduleTakeOff(left, (id) => sheets[id]);
  assert.deepEqual(next, { id: "a", tag: "DR-A 3-0x6-8", tool: "count", count: true, sheet: "set.pdf#11" }, JSON.stringify(next));
  const area = scheduleTakeOff(left.slice(1), (id) => sheets[id]);
  assert.ok(area && area.tool && !area.count && area.sheet === "set.pdf", JSON.stringify(area));   // page 1 is the bare file name
  assert.equal(scheduleTakeOff([], () => ""), null);
  const report = between(canvas, "function scheduleAddReport(", "function autoCondition(");
  assert.match(report, /const next = scheduleTakeOff\(uncounted,/, "the report picks what is left");
  assert.match(report, /onClick: \(\) => takeOffScheduled\(next\)/, "and its action takes it off");
  const take = between(canvas, "function takeOffScheduled(next) {", "\n  }\n");
  assert.match(take, /new CustomEvent\("otp:open-sheet", \{ detail: \{ projectId: id, sheetId: next\.sheet \} \}\)/, "through the canvas's open-sheet event");
  assert.match(take, /setActiveCond\(next\.id\)/, "the condition picked");
  assert.match(take, /setTool\(next\.tool\)/, "and its tool armed");
  console.log("  ✓ the Yes message's action opens the sheet with the tool armed for what is left");
}

// 5. Yes carries the schedule's count into the condition (QA 2026-12-15: DR-A, three doors, read "needs a quantity")
{
  const offer = between(canvas, "const scheduleOffer = (table) => {", "async function addScheduleRows(");
  assert.match(offer, /\.\.\.\(it\.rooms \? \{\} : scheduleRowCount\(it\)\)/, "each counted row's count goes with it (a finish code is measured)");
  const add = between(canvas, "async function addScheduleRows(", "function scheduleAddReport(");
  assert.match(add, /\.\.\.\(r\.qty > 0 \? \{ qty: r\.qty, qty_from: r\.qty_from \|\| "schedule" \} : \{\}\)/, "into schedule_row, with where it came from");
  console.log("  ✓ Yes writes the schedule's count on the condition");
}

// 6. a code filed under Paint and Drywall (GWB) is made a Drywall condition: Yes keeps a code's first copy
{
  const offer = between(canvas, "const scheduleOffer = (table) => {", "async function addScheduleRows(");
  assert.match(offer, /hits = orderScheduleCopies\(hits\.filter\(/, "the copies are ordered before their codes are deduplicated");
  assert.ok(offer.indexOf("orderScheduleCopies(") < offer.indexOf("seen.has(k)"), "and the first copy of a code wins");
  console.log("  ✓ GWB is made under Drywall & framing, not Paint");
}

// 7. the conditions rail shows the schedule's count until something is counted, marked as the schedule's
{
  assert.match(canvas, /const schedCount = !qtyText && !split\.suggested \? conditionScheduleCount\(c\) : null;/, "only with nothing counted or suggested");
  assert.match(canvas, /tx\("\{\{n\}\} EA · schedule", \{ n: schedCount\.n \}\)/, "said as the schedule's");
  console.log("  ✓ the rail reads \"3 EA · schedule\" for a door type nothing counted yet");
}

console.log("\nall schedule-conditions fix checks passed");
