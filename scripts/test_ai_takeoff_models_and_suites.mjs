// Verifies the AI takeoff card offers the drawing models (Floors & Rooms, HVAC, Walls, Doors, Windows),
// does not put "Show all trades" inside a native <select>, and Project suites lists work packages, uses
// clear On/Off suite state labels, disables browser autofill collision, and validates inline.
// Run: node scripts/test_ai_takeoff_models_and_suites.mjs
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const read = (p) => readFileSync(new URL(`../frontend/src/${p}`, import.meta.url), "utf8");
const launcher = read("components/AiTakeoffLauncher.jsx");
const switcher = read("components/WorkPackageSwitcher.jsx");
const canvas = read("pages/TakeoffCanvas.jsx");

// 1. AI takeoff surfaces all 5 drawing models on the active sheet and wires review counts from TakeoffCanvas
assert.match(launcher, /data-testid="ait-drawing-models"/);
for (const id of ["floors", "hvac", "walls", "doors", "windows"]) {
  assert.match(launcher, new RegExp(`id: "${id}"`), `drawing model ${id} listed`);
}
assert.match(launcher, /otp:open-floor-model/);
assert.match(launcher, /otp:open-hvac-model/);
assert.match(launcher, /otp:open-suite/);
assert.match(launcher, /data-guide-yield=""/);
// AI takeoff lives in the canvas dock (it replaced Run models there, 2026-12-21); the top bar no longer carries it
assert.match(canvas, /<AiTakeoffLauncher dock projectId=\{id\} sheetId=\{sheetKey\} readOnly=\{readOnly\} reviews=\{cvReviews\} onReview=\{reopenReview\} \/>/);
assert.equal((canvas.match(/<AiTakeoffLauncher /g) || []).length, 1, "one AI takeoff on the canvas");

// 2. "Show all trades" is a button outside <select>, never a fake <option value="__all__"> that slams the menu shut
assert.doesNotMatch(launcher, /value="__all__"/);
assert.match(launcher, /data-testid="ait-show-all-trades"/);
assert.match(launcher, /data-testid="ait-project-trades-only"/);

// 3. Project suites shows work packages, uses clear On/Off suite toggles, disables autofill, validates inline
assert.match(switcher, /tx\("Work packages"\)/);
assert.match(switcher, /capabilities\.work_packages\.map/);
assert.match(switcher, /\{isOn \? tx\("On"\) : tx\("Off"\)\}/);
assert.doesNotMatch(switcher, /tx\("Close"\) : tx\("Open"\)/);
assert.match(switcher, /name="wps-trade-field" autoComplete="off"/);
assert.match(switcher, /noValidate autoComplete="off"/);
assert.match(switcher, /tx\("Enter a package name\."\)/);
assert.match(switcher, /tx\("Enter a trade\."\)/);

console.log("ai takeoff models & suites ok");
