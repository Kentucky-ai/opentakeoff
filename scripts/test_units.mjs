// Node tests for the unit-system display layer (no browser, no pdfjs).
// Run: node scripts/test_units.mjs   — exits non-zero on any failure.
import {
  M_PER_FT, M2_PER_SF, areaVal, areaUnit, lenVal, lenUnit,
  calInputToFeet, ftIn, fmtCheckLen, parseLenInput, parsePlanLength, signedPct,
} from "../frontend/src/lib/units.js";

let failed = 0;
const ok = (cond, name, detail = "") => {
  if (cond) console.log(`  ✓ ${name}`);
  else { failed++; console.error(`  ✗ ${name} ${detail}`); }
};
const approx = (a, b, tol = 1e-9) => Math.abs(a - b) <= tol;

console.log("1. conversions are display-only edges");
ok(areaVal(1000, "imperial") === 1000, "imperial area is identity");
ok(approx(areaVal(1000, "metric"), 92.90304), "1000 SF → 92.90304 m²");
ok(areaUnit("imperial") === "SF" && areaUnit("metric") === "m²", "area unit labels");
ok(lenVal(100, "imperial") === 100, "imperial length is identity");
ok(approx(lenVal(100, "metric"), 30.48), "100 LF → 30.48 m");
ok(lenUnit("imperial") === "LF" && lenUnit("metric") === "m", "length unit labels");
ok(approx(areaVal(1, "metric"), M2_PER_SF) && approx(lenVal(1, "metric"), M_PER_FT), "constants line up");

console.log("2. round-trip: metric calibrate then metric display is lossless");
{
  const feet = calInputToFeet(10, "metric");          // user types 10 m
  ok(approx(feet, 10 / M_PER_FT, 1e-9), "10 m → 32.808… ft internal");
  ok(approx(lenVal(feet, "metric"), 10, 1e-9), "…and displays as 10 m again");
  ok(calInputToFeet(25, "imperial") === 25, "imperial calibrate passes through");
}

console.log("3. ftIn drawing-style formatting");
ok(ftIn(12.51) === "12′ 6″", "12.51 → 12′ 6″");
ok(ftIn(11.999) === "12′ 0″", "11.999 rolls up to 12′ 0″");
ok(ftIn(0) === "0′ 0″", "zero");
ok(ftIn(-3.5) === "-3′ 6″", "negative keeps its sign");
ok(ftIn(NaN) === "", "NaN → empty");

console.log("4. fmtCheckLen per system");
ok(fmtCheckLen(12.5, "imperial") === "12′ 6″", "imperial reads ft-in");
ok(fmtCheckLen(10 / M_PER_FT, "metric") === "10.00 m", "metric reads meters");

console.log("5. parseLenInput — imperial forms");
ok(approx(parseLenInput("12.5", "imperial"), 12.5), "decimal feet");
ok(approx(parseLenInput("12'6", "imperial"), 12.5), "12'6");
ok(approx(parseLenInput("12' 6\"", "imperial"), 12.5), "12' 6\"");
ok(approx(parseLenInput("12-6", "imperial"), 12.5), "12-6");
ok(approx(parseLenInput("12ft 6in", "imperial"), 12.5), "12ft 6in");
ok(Number.isNaN(parseLenInput("12'13", "imperial")), "inches ≥ 12 rejected");
ok(Number.isNaN(parseLenInput("", "imperial")), "empty rejected");
ok(Number.isNaN(parseLenInput("garbage", "imperial")), "garbage rejected");

console.log("6. parseLenInput — metric takes meters");
ok(approx(parseLenInput("10", "metric"), 10 / M_PER_FT), "10 → meters → feet");
ok(approx(parseLenInput("10m", "metric"), 10 / M_PER_FT), "'10m' suffix accepted");
ok(approx(parseLenInput("2.5", "metric"), 2.5 / M_PER_FT), "decimal meters");
ok(Number.isNaN(parseLenInput("x", "metric")), "metric garbage rejected");

console.log("7. ratio-scale math (mirrors lib/sheets.js metric())");
{
  // 1:50 at RENDER_SCALE 2 → one paper inch = 50 real inches = 50/12 ft over 144 px
  const upp = (50 / 12) / (72 * 2);
  const px = 300;                                   // a 300-px run on the sheet
  const feet = px * upp;
  ok(approx(lenVal(feet, "metric"), px * (50 / 12) * M_PER_FT / 144, 1e-9), "1:50 run displays in meters");
}

console.log("6. metric lengths: a decimal comma is a decimal, a thousands comma is refused");
ok(approx(parsePlanLength("12,5", "metric"), 12.5 / M_PER_FT), "12,5 m reads as 12.5 m");
ok(approx(parsePlanLength("12,5 m", "metric"), 12.5 / M_PER_FT), "12,5 m with its unit");
ok(approx(parsePlanLength("12.5", "metric"), 12.5 / M_PER_FT), "12.5 m");
ok(Number.isNaN(parsePlanLength("1,200", "metric")), "1,200 is refused, never read as 1.2 or 1200");
ok(Number.isNaN(parsePlanLength("-5", "metric")) && Number.isNaN(parsePlanLength("abc", "metric")), "negative and text refused");

console.log("7. signed percentages never read -0.0");
ok(signedPct(-0.003) === "0.0" && signedPct(0.04) === "0.0" && signedPct(0) === "0.0", "a difference that rounds to nothing is 0.0");
ok(signedPct(0.2) === "+0.2" && signedPct(-1.5) === "-1.5" && signedPct(100) === "+100.0", "signs follow the rounded value");

console.log("8. Check a dimension: the hyphen form takes an inch mark (OpenTakeoff #568)");
ok(approx(parseLenInput('12-6"', "imperial"), 12.5), '12-6" reads as 12\'-6"');
ok(approx(parseLenInput("12-6in", "imperial"), 12.5) && approx(parseLenInput("12-6", "imperial"), 12.5), "12-6in and 12-6 still read");
ok(Number.isNaN(parseLenInput('12-13"', "imperial")), "13 inches on the hyphen form is still a typo");

console.log(failed ? `\n${failed} FAILED` : "\nall green");
process.exit(failed ? 1 : 0);
