// Node tests for lib/conditionDefaults.js — a new condition's measure, unit, distinct high-contrast colour and the
// pitch factor (UI rewrite 2026-10-30, audit #57, #80). Run: node scripts/test_condition_defaults.mjs
import { HIGH_CONTRAST, measureChoices, measureFromName, normalizeMeasure, measureUnit, nextColor, defaultAppearance, pitchFactor, pitchLabel } from "../frontend/src/lib/conditionDefaults.js";
import { computeShapeMetrics } from "../frontend/src/lib/shapeMetrics.js";

let failed = 0;
const ok = (cond, name, detail = "") => { if (cond) console.log(`  ✓ ${name}`); else { failed++; console.error(`  ✗ ${name} ${detail}`); } };
const near = (a, b, t = 0.011) => Math.abs(a - b) <= t;

console.log("1. one measure vocabulary: count and each are one choice");
ok(measureChoices("flooring").join() === "area,linear,count", "flooring offers area / linear / count");
ok(measureChoices("paint").join() === "area,linear,count,volume", "another trade adds volume");
ok(normalizeMeasure("each") === "count" && normalizeMeasure("bogus") === "area", "each → count, unknown → area");
ok(measureUnit("linear") === "LF" && measureUnit("area", "metric") === "m²" && measureUnit("count") === "EA" && measureUnit("volume") === "CY", "units");

console.log("1b. a condition's name hints its measure");
ok(measureFromName("1- Remove Doors") === "count" && measureFromName("Windows") === "count" && measureFromName("Duplex outlet") === "count", "doors, windows, outlets count");
ok(measureFromName("Wall base") === "linear" && measureFromName("Demo partitions") === "linear" && measureFromName("Crown trim") === "linear", "walls, partitions, base, trim run linear");
ok(measureFromName("Wall tile") === null && measureFromName("Door paint") === null && measureFromName("P-1") === null && measureFromName("") === null, "a surface word or a bare tag gives no hint");

console.log("2. distinct high-contrast colours; no hatch on lines");
ok(nextColor([]) === HIGH_CONTRAST[0], "first condition gets the first colour");
ok(nextColor([{ color: HIGH_CONTRAST[0] }, { color: HIGH_CONTRAST[1] }]) === HIGH_CONTRAST[2], "skips colours in use");
ok(!HIGH_CONTRAST.some((c) => ["#1f2937", "#64748b", "#dc2626", "#e11d48", "#be185d"].includes(c)), "no grey / red / pink defaults");
const line = defaultAppearance([], "linear");
ok(line.hatch === "solid", "a linear condition carries no hatch");
ok(defaultAppearance([], "count").hatch === "solid", "a count condition carries no hatch");
const area = defaultAppearance([], "area");
ok(!["brick", "plank", "solid"].includes(area.hatch), `an area gets a light hatch (${area.hatch})`);
ok(defaultAppearance([], "area", "#123456").color === "#123456", "an explicit colour wins");

console.log("3. pitch factor (rise per 12)");
ok(pitchFactor(0) === 1 && pitchFactor(undefined) === 1 && pitchFactor(-2) === 1, "flat / blank / negative = 1");
ok(near(pitchFactor(12), Math.SQRT2, 1e-9), "12/12 = √2");
ok(near(pitchFactor(6), 1.118, 0.001), "6/12 ≈ 1.118");
ok(pitchLabel(6) === "6/12" && pitchLabel(0) === "", "label");

console.log("4. the one quantity computer applies it to areas and runs, never walls or counts");
const dims = { w: 100, h: 100 };
const sq = { measure_role: "floor_area", verts_norm: [[0, 0], [0.5, 0], [0.5, 0.5], [0, 0.5]] };   // 50 × 50 px at 1 ft/px = 2,500 SF
const flat = computeShapeMetrics(sq, dims, 1, {});
const roof = computeShapeMetrics(sq, dims, 1, { pitch_rise: 12 });
ok(near(flat.area_sf, 2500) && flat.pitch_factor === undefined, "flat area unchanged");
ok(near(roof.area_sf, 2500 * Math.SQRT2, 0.01) && near(roof.plan_sf, 2500) && roof.pitch_factor > 1.41, "pitched area = plan × factor, plan kept", JSON.stringify(roof));
ok(near(roof.perimeter_lf, flat.perimeter_lf), "perimeter stays plan (eaves are level)");
const run = { measure_role: "linear", verts_norm: [[0, 0], [0.3, 0.4]] };   // 50 px
const runP = computeShapeMetrics(run, dims, 1, { pitch_rise: 12 });
ok(near(runP.perimeter_lf, 50 * Math.SQRT2, 0.01) && near(runP.plan_lf, 50), "a run along the slope", JSON.stringify(runP));
const wall = computeShapeMetrics({ measure_role: "surface_area", verts_norm: [[0, 0], [0.3, 0.4]], height_ft: 10 }, dims, 1, { pitch_rise: 12 });
ok(near(wall.area_sf, 500), "walls never pitched");
ok(computeShapeMetrics({ measure_role: "count", verts_norm: [[0, 0]] }, dims, 1, { pitch_rise: 12 }).count === 1, "counts never pitched");
ok(near(computeShapeMetrics(sq, dims, 1, { trade: "roofing", params: { pitch_rise: 12 } }).area_sf, 2500 * Math.SQRT2, 0.01), "a generic condition's params carry it too");

console.log("\nall passed");

// a volume condition (slab, footing) draws in the concrete stipple (concrete trade check 2026-11-21)
{
  const a = defaultAppearance([{ measure_kind: "area" }, { measure_kind: "area" }, { measure_kind: "area" }, { measure_kind: "area" }, { measure_kind: "area" }, { measure_kind: "area" }, { measure_kind: "area" }], "volume");
  if (a.hatch !== "concrete") throw new Error(`volume hatch ${a.hatch}`);
  console.log("volume conditions draw in the concrete hatch");
}
// a decimal multiplier is kept; nonsense is ×1 (trade check 2026-11-21: 1.5 was cut to 1 without a word)
{
  const { multiplierValue } = await import("../frontend/src/lib/conditionDefaults.js");
  ok(multiplierValue("1.5") === 1.5, "×1.5 stays ×1.5");
  ok(multiplierValue("3") === 3, "×3");
  ok(multiplierValue("1,25") === 1.25, "a decimal comma reads");
  ok(multiplierValue("0") === 1 && multiplierValue("") === 1 && multiplierValue("x") === 1 && multiplierValue("-2") === 1, "zero, blank, nonsense and negatives are ×1");
}
// W4: the multiplier box refuses what it cannot keep, and says why (1e9 was kept; 0 and -1 stayed on screen with no word).
// One rule (lib/numericInput.js parseMultiplier), the server's: whole units 1..500 for a count (set-multiplier), a
// positive number up to 500 for a measured condition (the commit refuses one that is not finite and positive).
{
  const { parseMultiplier, MAX_MULTIPLIER } = await import("../frontend/src/lib/numericInput.js");
  ok(MAX_MULTIPLIER === 500, "the cap is the server's 500");
  ok(parseMultiplier("3", { count: true }).value === 3 && parseMultiplier("500", { count: true }).value === 500, "a count takes whole units up to 500");
  for (const bad of ["1.5", "0", "-1", "1e9", "501", "abc", "3x"]) ok(!!parseMultiplier(bad, { count: true }).error, `a count refuses ${bad}`);
  ok(parseMultiplier("1.5").value === 1.5 && parseMultiplier("1,25").value === 1.25 && parseMultiplier("500").value === 500, "a measured condition keeps a decimal");
  for (const bad of ["0", "-1", "1e9", "1000000000", "500.5", "abc", "0.00001"]) ok(!!parseMultiplier(bad).error, `a measured condition refuses ${bad}`);
  ok(parseMultiplier("").value === 1 && parseMultiplier(" ", { count: true }).value === 1, "a blank box is ×1 (it clears the count)");
  const { tx } = await import("../frontend/src/i18n/index.js");
  ok(/500/.test(tx(parseMultiplier("1e9").error, { max: MAX_MULTIPLIER })) && /whole/i.test(parseMultiplier("1.5", { count: true }).error), "the reason names the range");
  const fs = await import("node:fs");
  const canvas = fs.readFileSync(new URL("../frontend/src/pages/TakeoffCanvas.jsx", import.meta.url), "latin1");
  ok(/parseMultiplier\(e\.target\.value[^\n]*setCommitMsg\(/.test(canvas), "the canvas box reads through parseMultiplier and says why it put the value back");
}
if (failed) { console.error(`\n${failed} failed`); process.exit(1); }
