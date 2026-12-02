// Node tests for lib/countDisplay.js — the optional paper-space count ring (OpenTakeoff #660): a ring keeps its printed
// size at every zoom, an unset or unusable size keeps the standard 14 px pin, and the settings box refuses bad entries.
// Run: node scripts/test_count_display.mjs   — exits non-zero on any failure.
import { countDiameterPt, countRadiusPx, parseCountDiameter, COUNT_DIAMETER_MIN_PT, COUNT_DIAMETER_MAX_PT } from "../frontend/src/lib/countDisplay.js";

let failed = 0;
const ok = (cond, name, detail = "") => {
  if (cond) console.log(`  ✓ ${name}`);
  else { failed++; console.error(`  ✗ ${name} ${detail}`); }
};
const RENDER_SCALE = 2;   // frontend/src/lib/sheets.js — stage px per PDF point

console.log("1. a ring follows the paper at overview and working zoom (the PR's worked example: 36 pt)");
{
  const c = Object.freeze({ count_diameter_pt: 36 });
  for (const z of [0.25, 1, 2.5]) {
    ok(countRadiusPx(c, z, RENDER_SCALE) * 2 * z === 36 * RENDER_SCALE * z, `zoom ${z}: on screen ${36 * RENDER_SCALE * z} px = 36 pt of sheet`);
    ok(countRadiusPx(c, z, RENDER_SCALE) === 36, `zoom ${z}: radius in sheet px is constant (36)`);
  }
  ok(countDiameterPt(c) === 36, "the stored diameter reads back");
  ok(countDiameterPt({ count_diameter_pt: 60 }) === 60 && countDiameterPt({ count_diameter_pt: 18 }) === 18, "the PR's TA/TB/sa sizes (60/40/18 pt) are kept");
}

console.log("2. unset and unusable sizes keep the legacy 14 px pin");
{
  for (const v of [undefined, null, 0, -1, 0.5, 289, NaN, Infinity, "36", true]) {
    const c = { count_diameter_pt: v };
    ok(countDiameterPt(c) === null, `${String(v)} → pin`);
    for (const z of [0.25, 1, 2.5]) if (countRadiusPx(c, z, RENDER_SCALE) * 2 * z !== 14) ok(false, `${String(v)} at zoom ${z} is 14 px`);
  }
  ok(countDiameterPt(null) === null && countDiameterPt(undefined) === null, "no condition → pin");
  ok(countDiameterPt({ count_diameter_pt: COUNT_DIAMETER_MIN_PT }) === 1 && countDiameterPt({ count_diameter_pt: COUNT_DIAMETER_MAX_PT }) === 288, "the bounds are inclusive (1 and 288 pt)");
}

console.log("3. the settings box: blank clears, a good size is stored, a bad one is refused");
{
  ok(parseCountDiameter("").value === undefined && !parseCountDiameter("").error, "blank → back to the pin");
  ok(parseCountDiameter("  ").value === undefined && !parseCountDiameter(null).error, "whitespace / null → the pin");
  ok(parseCountDiameter("36").value === 36, "36 → 36");
  ok(parseCountDiameter("12,5").value === 12.5, "a decimal comma (es/fr keyboards) → 12.5");
  ok(parseCountDiameter("40.04").value === 40, "kept to a tenth of a point");
  for (const bad of ["0", "-5", "0.9", "300", "abc", "1e9", "Infinity"]) ok(parseCountDiameter(bad).error === true, `"${bad}" is refused, nothing stored`);
}

console.log(failed ? `\n${failed} FAILED` : "\nall green");
process.exit(failed ? 1 : 0);
