// Node tests for lib/canvasHistory.js — named undo entries and the undo/redo key map (UI rewrite 2026-10-30,
// audit #15). Run: node scripts/test_canvas_history.mjs — exits non-zero on failure.
import { historyLabel, describeShapes, entryLabel, historyKey, deletedText } from "../frontend/src/lib/canvasHistory.js";

let failed = 0;
const ok = (cond, name, detail = "") => { if (cond) console.log(`  ✓ ${name}`); else { failed++; console.error(`  ✗ ${name} ${detail}`); } };

const conds = new Map([["c1", { id: "c1", finish_tag: "CPT-1" }], ["c2", { id: "c2", finish_tag: "RB-1" }]]);
const shapes = [
  { id: "a", condition_id: "c1", measure_role: "floor_area" },
  { id: "b", condition_id: "c1", measure_role: "floor_area" },
  { id: "c", condition_id: "c2", measure_role: "linear" },
];

console.log("1. labels name the verb, condition and kind");
ok(historyLabel({ type: "delete", ids: ["a"] }, shapes, conds) === "delete CPT-1 area", "delete one area", historyLabel({ type: "delete", ids: ["a"] }, shapes, conds));
ok(historyLabel({ type: "delete", ids: ["a", "b"] }, shapes, conds) === "delete 2 CPT-1 areas", "delete two areas");
ok(historyLabel({ type: "delete", ids: ["a", "c"] }, shapes, conds) === "delete 2 shapes", "mixed delete");
ok(historyLabel({ type: "add", shapes: [{ condition_id: "c2", measure_role: "linear" }] }, shapes, conds) === "add RB-1 linear", "add a linear");
ok(historyLabel({ type: "geom", editKind: "flip", targets: [{ id: "c" }] }, shapes, conds) === "flip RB-1 linear", "flip");
ok(historyLabel({ type: "reassign", ids: ["a"], condition: "c2" }, shapes, conds) === "move CPT-1 area to RB-1", "reassign names the target");
ok(historyLabel({ type: "derived", commands: [{ type: "delete", ids: ["c"] }] }, shapes, conds) === "delete RB-1 linear", "derived reads its source command");
// live test 59: the Cut tools dispatch `erase`; their undo line said "erase CPT-1 area"
ok(historyLabel({ type: "erase", targets: [{ id: "a" }] }, shapes, conds) === "cut CPT-1 area", "a cut reads as cut, not erase",
  historyLabel({ type: "erase", targets: [{ id: "a" }] }, shapes, conds));
ok(describeShapes([], conds) === "shape", "empty fallback");

console.log("2. entry labels for other families");
ok(entryLabel({ label: "delete CPT-1 area" }) === "delete CPT-1 area", "stored label wins");
ok(entryLabel({ family: "markup" }) === "annotation edit", "markup family");
ok(entryLabel({ family: "approval", kind: "add" }) === "approval seal", "approval family");

console.log("3. keys: Ctrl+Y and ⇧⌘Z redo, ⌘Z undoes");
ok(historyKey({ ctrlKey: true, key: "z" }) === "undo", "Ctrl+Z");
ok(historyKey({ metaKey: true, key: "Z", shiftKey: true }) === "redo", "⇧⌘Z");
ok(historyKey({ ctrlKey: true, key: "y" }) === "redo", "Ctrl+Y");
ok(historyKey({ key: "y" }) === null && historyKey({ ctrlKey: true, altKey: true, key: "z" }) === null, "plain Y and ⌥ combos ignored");

if (failed) { console.error(`\n${failed} failed`); process.exit(1); }
console.log("\nall passed");

// condition settings on the undo stack (owner decision 2026-11-21)
{
  const { conditionEditEntry, foldConditionEdit, applyConditionEdit } = await import("../frontend/src/lib/canvasHistory.js");
  const ok = (c, m) => { if (!c) { console.error("FAIL", m); process.exit(1); } };
  const cond = { id: "c1", finish_tag: "E-REC", multiplier: 1, height_ft: 8 };
  ok(conditionEditEntry(cond, { multiplier: 1 }) === null, "no change, no entry");
  const e1 = conditionEditEntry(cond, { height_ft: 1 }, { ts: 1000 });
  ok(e1.label === "edit E-REC height" && e1.before.height_ft === 8, "names the field and keeps the old value");
  const e2 = conditionEditEntry({ ...cond, height_ft: 1 }, { height_ft: 12 }, { ts: 1800 });
  const folded = foldConditionEdit([e1], e2);
  ok(folded && folded.length === 1 && folded[0].before.height_ft === 8 && folded[0].after.height_ft === 12, "typing folds into one step");
  ok(foldConditionEdit([e1], { ...e2, ts: 9000 }) === null, "a later edit is its own step");
  ok(foldConditionEdit([e1], conditionEditEntry(cond, { multiplier: 3 }, { ts: 1100 })) === null, "another field is its own step");
  const after = applyConditionEdit([{ ...cond, height_ft: 12 }], folded[0], "undo");
  ok(after[0].height_ft === 8, "undo puts the setting back");
  ok(applyConditionEdit(after, folded[0], "redo")[0].height_ft === 12, "redo applies it again");
  console.log("condition settings undo ok");
}

{
  // the delete toast names what went without saying the count twice (tester: "Deleted 7 shapes — 7 shapes.")
  const mixed = Array.from({ length: 7 }, (_, i) => ({ id: `m${i}`, condition_id: i % 2 ? "c1" : "c2", measure_role: i % 2 ? "floor_area" : "linear" }));
  const said = deletedText(mixed, describeShapes(mixed, conds), false);
  ok(said === "Deleted 7 shapes.", "mixed shapes: the count once", said);
  const same = shapes.slice(0, 2);
  const one = deletedText(same, describeShapes(same, conds), false);
  ok(one === "Deleted 2 shapes — 2 CPT-1 areas.", "one condition: the count and what they are", one);
  const single = deletedText([shapes[2]], describeShapes([shapes[2]], conds), false);
  ok(single === "Deleted 1 shape — RB-1 linear.", "one shape", single);
  const dis = deletedText(mixed, describeShapes(mixed, conds), true);
  ok(dis === "Dismissed 7 suggestions.", "dismissed mixed suggestions: the count once", dis);
  if (failed) process.exit(1);
  console.log("delete toast ok");
}
