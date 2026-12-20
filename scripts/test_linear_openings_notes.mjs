// The Linear tool's smaller misreads (Linear tool check 2026-12-16):
// - openings longer than the run showed "−100 LF → 0 LF net" with no word: the card now says the openings are longer
//   than the run (runGrossPlanLf is what they are measured against, before slope and legs);
// - openings text that does not read (-3, abc, 1e9) was dropped with only a red outline: the card says it was not read
//   and what the run keeps;
// - with the 45° / 90° guides off, the menu said "hold ⇧ to force" and Shift did nothing: Shift forces the guide;
// - a metric job's height box showed feet unrounded (29.5275590551): a condition's length parameter shows in the job's
//   unit, rounded, through the same LengthInput the rail uses.
import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import { computeShapeMetrics, parseOpenings, runGrossPlanLf, runOriginWithOpenings } from "../frontend/src/lib/shapeMetrics.js";
import { formatLength } from "../frontend/src/lib/lengthInput.js";

const DIMS = { w: 1000, h: 800 }, UPP = 0.05;
const run = { id: "r", measure_role: "linear", verts_norm: [[0.1, 0.1], [0.1 + 13.23 * 20 / 1000, 0.1]] };   // 13.23 LF
const canvas = fs.readFileSync(new URL("../frontend/src/pages/TakeoffCanvas.jsx", import.meta.url), "utf8");
const picker = fs.readFileSync(new URL("../frontend/src/components/ConditionAssemblyPicker.jsx", import.meta.url), "utf8");

test("openings longer than the run: measured against the run's own plan length, and said", () => {
  const over = { ...run, origin: runOriginWithOpenings(run, 100, "100") };
  assert.equal(+runGrossPlanLf(over, DIMS, UPP).toFixed(2), 13.23);
  // pitched, with legs: the gross is still the plan run, not its sloped total
  const pitched = { ...over, rise_ft: 4 };
  assert.equal(+runGrossPlanLf(pitched, DIMS, UPP).toFixed(2), 13.23);
  assert.equal(computeShapeMetrics(over, DIMS, UPP, { rise_ft: 6.56 }).perimeter_lf, 6.56, "the run's plan goes, its rise stays");
  // a derived base's stated doors are measured the same way
  const base = { ...run, origin: { derived: { from_shape_id: "room", openings_lf: 20 } } };
  assert.equal(+runGrossPlanLf(base, DIMS, UPP).toFixed(2), 13.23);
  assert.match(canvas, /data-run-openings-over/);
  assert.match(canvas, /tx\("The openings \(\{\{open\}\} LF\) are longer than this run \(\{\{run\}\} LF\)/);
});

test("openings text that does not read is refused out loud", () => {
  for (const text of ["-3", "abc", "1e9", "3x", "2@"]) assert.equal(parseOpenings(text, { linear: true }), null, text);
  assert.match(canvas, /if \(!p\) \{ e\.target\.setAttribute\("aria-invalid", "true"\); setRunOpeningsRefused\(\{ id: selShape\.id, text: e\.target\.value\.trim\(\) \}\); return; \}/);
  assert.match(canvas, /data-run-openings-refused/);
  assert.match(canvas, /tx\("“\{\{text\}\}” was not read, so the openings stay at \{\{lf\}\} LF\./);
});

test("Shift forces the 45° / 90° guide with the guides off, as the menu says", () => {
  assert.match(canvas, /label: tx\("45° \/ 90° guides \(hold ⇧ to force\)"\)/);
  assert.match(canvas, /if \(\(angleOn \|\| e\.shiftKey\) && anchor && !bowOpen && !closing/);
  assert.match(canvas, /\(!rawCursor && aimFresh && \(angleOn \|\| e\.shiftKey\) && angleRef\.current\) \? angleRef\.current/);
});

test("a condition's length parameter shows in the job's unit, rounded", () => {
  assert.equal(formatLength(29.5275590551, { units: "metric" }), "9");
  assert.equal(formatLength(9.84251968503937, { units: "metric" }), "3");
  assert.match(picker, /if \(\/_ft\$\/\.test\(name\)\) return <label[^]*?<LengthInput aria-label=\{tx\("Condition parameter"\) \+ " " \+ name\} value=\{value\} units=\{units\}/);
  assert.match(canvas, /<ConditionAssemblyPicker key=\{aCond\.id\} condition=\{aCond\} onApply=\{updateCond\} units=\{units\} \/>/);
  // the rail's H box is the one height box (scripts/test_condition_height.mjs)
  assert.match(picker, /!\(name === "height_ft" && heightBoxed\)/);
});
