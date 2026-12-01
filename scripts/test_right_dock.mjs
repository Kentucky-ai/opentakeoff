// Node tests for lib/rightDock.js — when the Assistant and the Schedules workspace can share the right dock.
// Run: node scripts/test_right_dock.mjs   — exits non-zero on any failure.
import { dockFits, schedulesMax, clampSchedules, closesOnOpen, CLOSE_EVENT, SCHEDULES_MIN, MIN_DRAWING, RAIL, SIDEBAR } from "../frontend/src/lib/rightDock.js";

let failed = 0;
const ok = (cond, name, detail = "") => {
  if (cond) console.log(`  ✓ ${name}`);
  else { failed++; console.error(`  ✗ ${name} ${detail}`); }
};

console.log("fit");
ok(dockFits(1440, { assistant: 420, schedules: 480 }), "1440: assistant 420 + schedules at its minimum leave a usable drawing");
ok(!dockFits(1100, { assistant: 420, schedules: 560 }), "1100: the same pair leaves too little drawing");
ok(dockFits(420 + RAIL + SIDEBAR + MIN_DRAWING, { assistant: 420 }), "exact fit counts as fitting (the app rail counts too)");

console.log("schedules width");
ok(schedulesMax(1920, 420) === 1920 - 420 - RAIL - SIDEBAR - MIN_DRAWING, "max leaves room for assistant, rails and drawing");
ok(schedulesMax(900, 420) === SCHEDULES_MIN, "never below the schedules minimum");
ok(clampSchedules(2000, 1440, 420) === schedulesMax(1440, 420), "a remembered wide width is clamped beside the assistant");
ok(clampSchedules(null, 1600, 0) === 800, "default is half the window");

console.log("one right panel at a time");
ok(closesOnOpen("schedules") === "assistant", "opening Schedules closes the assistant");
ok(closesOnOpen("assistant") === "schedules", "opening the assistant closes Schedules");
ok(closesOnOpen("conditions") === null, "a panel outside the pair closes nothing");
ok(CLOSE_EVENT.assistant === "spline:ask-close" && CLOSE_EVENT.schedules === "otp:schedules-close", "each close event is the one its panel listens for");

if (failed) { console.error(`\n${failed} failed`); process.exit(1); }
console.log("\nall right-dock checks passed");
