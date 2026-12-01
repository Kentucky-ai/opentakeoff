// Node tests for lib/scaleCheck.js — naming a scale, the calibration-vs-printed check that must fire for custom
// calibrations too, and the gallery's per-sheet detected-scale plan (UI rewrite 2026-10-30, audit #12, #13).
// Run: node scripts/test_scale_check.mjs
import { STANDARD_SCALES } from "../frontend/src/lib/sheets.js";
import { nearestScale, describeScale, scaleDisagrees, detectedScalePlan } from "../frontend/src/lib/scaleCheck.js";

let failed = 0;
const ok = (cond, name, detail = "") => { if (cond) console.log(`  ✓ ${name}`); else { failed++; console.error(`  ✗ ${name} ${detail}`); } };
const eighth = STANDARD_SCALES.find((s) => s.label.startsWith("1/8"));
const quarter = STANDARD_SCALES.find((s) => s.label.startsWith("1/4"));

console.log("1. naming a scale");
ok(describeScale(eighth.upp, STANDARD_SCALES) === eighth.label, "an exact standard scale names itself");
ok(describeScale(quarter.upp * 0.97, STANDARD_SCALES) === `≈ ${quarter.label}`, "within 6% reads as approximately", describeScale(quarter.upp * 0.97, STANDARD_SCALES));
ok(describeScale(eighth.upp * 1.37, STANDARD_SCALES) === "custom" || describeScale(eighth.upp * 1.37, STANDARD_SCALES).startsWith("≈"), "far from any standard");
ok(describeScale(0, STANDARD_SCALES) === "not set", "unset");
ok(nearestScale(quarter.upp, STANDARD_SCALES).label === quarter.label, "nearest");

console.log("2. the plan-says check fires for a custom calibration too");
ok(scaleDisagrees(eighth.upp * 1.1, { upp: eighth.upp }), "a 10% custom calibration disagrees");
ok(!scaleDisagrees(eighth.upp * 1.01, { upp: eighth.upp }), "1% is the same scale");
ok(scaleDisagrees(quarter.upp, { upp: eighth.upp }), "a different standard disagrees");
ok(!scaleDisagrees(eighth.upp, null) && !scaleDisagrees(0, { upp: eighth.upp }), "nothing to compare");

console.log("3. detected scales on selected sheets");
const plan = detectedScalePlan(["a", "b", "c", "d"], {
  scales: { b: eighth.upp },
  detected: { a: { upp: eighth.upp, label: eighth.label }, b: { upp: eighth.upp, label: eighth.label }, c: { upp: quarter.upp, label: quarter.label, multi: true } },
});
ok(plan[0].apply && plan[0].upp === eighth.upp, "an unscaled sheet with one printed scale applies");
ok(!plan[1].apply && plan[1].reason === "already scaled", "a scaled sheet is left alone");
ok(!plan[2].apply && plan[2].optional, "a sheet with several scales is listed, unticked");
ok(!plan[3].apply && plan[3].reason === "no printed scale found", "no detected scale");

if (failed) { console.error(`\n${failed} failed`); process.exit(1); }
console.log("\nall passed");
