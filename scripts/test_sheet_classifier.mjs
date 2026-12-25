import assert from "node:assert/strict";
import {
  classifySheet,
  routeSheetsForTrade,
  formatSheetTypeLabel,
  formatDisciplineLabel,
} from "../frontend/src/lib/sheetClassifier.js";

function test(name, fn) {
  fn();
  console.log(`  ✓ ${name}`);
}

console.log("1. standard and non-standard sheet classification");
test("classifies standard roof plan", () => {
  const r = classifySheet({
    sheetNo: "A102",
    title: "OVERALL ROOF PLAN",
    text: "tpo membrane roof drain scupper parapet flashing slope 1/4 per ft",
  });
  assert.equal(r.sheet_type, "roof_plan");
  assert.equal(r.discipline, "architectural");
  assert.ok(r.trades.includes("roofing"));
  assert.ok(r.sheet_type_confidence > 0.7);
});

test("classifies non-standard numbered floor plan (A2.01)", () => {
  const r = classifySheet({
    sheetNo: "A2.01",
    title: "MAIN LEVEL FLOOR PLAN",
    text: "corridor vestibule office restroom door window partition room 101",
  });
  assert.equal(r.sheet_type, "floor_plan");
  assert.equal(r.discipline, "architectural");
});

test("classifies unnumbered roof plan from text layer alone", () => {
  const r = classifySheet({
    sheetNo: "Sheet 9",
    title: "PERMIT SET",
    text: "tpo membrane roof drain overflow drain scupper parapet coping cricket ridge valley",
  });
  assert.equal(r.sheet_type, "roof_plan");
  assert.ok(r.trades.includes("roofing"));
});

test("classifies multi-label plan + schedule sheet with multiple labels", () => {
  const r = classifySheet({
    sheetNo: "A601",
    title: "FLOOR FINISH PLAN & FINISH SCHEDULE",
    text: "cpt-1 vct-1 lvt-1 carpet tile finish schedule room number room name floor base wall ceiling",
  });
  const types = r.sheet_types.map((t) => t.type);
  assert.ok(types.includes("finish_plan"), `expected finish_plan in ${types}`);
  assert.ok(types.includes("schedule_sheet"), `expected schedule_sheet in ${types}`);
});

test("low confidence / empty input returns unknown without throwing or hiding", () => {
  const empty = classifySheet({ sheetNo: "", title: "", text: "" });
  assert.equal(empty.sheet_type, "unknown");
  assert.equal(empty.discipline, "unknown");
  assert.deepEqual(empty.sheet_types, [{ type: "unknown", confidence: 0 }]);

  const vague = classifySheet({ sheetNo: "00", title: "COVER", text: "project manual" });
  assert.equal(vague.sheet_type, "unknown");
});

console.log("2. trade suite routing");
test("routes 'roofing' directly to the roof plan in a non-standard set", () => {
  const set = [
    { sheet_no: "00", title: "COVER", text: "project manual" },
    { sheet_no: "101", title: "FIRST FLOOR PLAN", text: "corridor office restroom door" },
    { sheet_no: "104", title: "REFLECTED CEILING PLAN", text: "act-1 2x4 troffer diffuser" },
    { sheet_no: "106", title: "PERMIT SET", text: "tpo membrane roof drain overflow drain scupper parapet flashing cricket ridge valley" },
  ];
  const top = routeSheetsForTrade(set, "roofing", 2);
  assert.equal(top[0].sheet_no, "106");
});

console.log("3. labels and 400-sheet browser latency");
test("formats human-readable labels", () => {
  assert.equal(formatSheetTypeLabel("reflected_ceiling_plan"), "Reflected ceiling plan");
  assert.equal(formatDisciplineLabel("fire_protection"), "Fire protection");
});

test("classifies 400 sheets in under 200ms", () => {
  const sample = {
    sheetNo: "A102",
    title: "ROOF PLAN",
    text: "tpo membrane roof drain scupper parapet flashing cricket ridge valley",
  };
  const t0 = performance.now();
  for (let i = 0; i < 400; i++) classifySheet(sample);
  const dt = performance.now() - t0;
  assert.ok(dt < 200, `400-sheet classification took ${dt.toFixed(1)} ms`);
  console.log(`    (400 sheets in ${dt.toFixed(1)} ms)`);
});

console.log("\nall passed");
