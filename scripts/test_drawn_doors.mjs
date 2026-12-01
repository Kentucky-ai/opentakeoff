// Node tests for lib/drawnDoors.js: the Doors suite without the Plan Indexer counts the doors the free open-source door
// reader finds on a sheet (GET canvas/drawn-doors) as the open-source app's Doors suite does.
// Run: node scripts/test_drawn_doors.mjs   — exits non-zero on any failure.
import { readFileSync } from "node:fs";
import { drawnDoorCountLine, drawnDoorCounts, drawnDoorLabel, feetInches, freeDoorHeld } from "../frontend/src/lib/drawnDoors.js";

let failed = 0;
const ok = (cond, name, detail = "") => {
  if (cond) console.log(`  ✓ ${name}`);
  else { failed++; console.error(`  ✗ ${name} ${detail}`); }
};

const doors = [
  { bbox_norm: [0.1, 0.1, 0.12, 0.12], pair: false, leaves: 1, confidence: 0.9, width_ft: 3 },
  { bbox_norm: [0.2, 0.1, 0.24, 0.12], pair: true, leaves: 2, confidence: 0.8, width_ft: 6, dashed: true },
  { bbox_norm: [0.3, 0.1, 0.32, 0.12], pair: false, leaves: 1, confidence: 0.7, stall: true },
];
const c = drawnDoorCounts(doors);
ok(c.openings === 2 && c.leaves === 3, "openings and leaves: a pair is one opening with two leaves; a stall door is held out", JSON.stringify(c));
ok(c.pairs === 1 && c.dashed === 1 && c.stalls === 1 && c.unsure === 0, "pairs, dashed and stall doors are named", JSON.stringify(c));
ok(drawnDoorCountLine(c) === "2 openings · 3 door leaves", "the count line reads like the open-source app's", drawnDoorCountLine(c));
ok(drawnDoorCountLine(drawnDoorCounts([doors[0]])) === "1 opening · 1 door leaf", "singular");
ok(freeDoorHeld(doors[2]) && !freeDoorHeld(doors[0]), "only the stall door is held (cutoff foundFirst)");
ok(feetInches(3) === `3'-0"` && feetInches(2.875) === `2'-11"`, "feet and inches");
ok(drawnDoorLabel(doors[1], 1) === `Door 2 · Pair · 6'-0" as drawn · dashed`, "a door's line names its width as drawn", drawnDoorLabel(doors[1], 1));
ok(drawnDoorLabel(doors[2], 2).endsWith("stall door (held out)"), "a stall door says it is held out");
ok(drawnDoorCounts(null).openings === 0, "no read: nothing counted");

console.log("the Doors panel without the Plan Indexer");
{
  const src = readFileSync(new URL("../frontend/src/components/DoorsPanel.jsx", import.meta.url), "utf8");
  ok(/api\.drawnDoors\(/.test(src), "the free path asks the free door reader (canvas/drawn-doors)");
  ok(/if \(!indexer\) \{[^}]*return; \}/.test(src), "without the Plan Indexer the paid door suite is not called");
  ok(/props\.doors\?\.free \? <DrawnDoorOverlay/.test(src), "the overlay draws the drawn doors when the suite is not available");
  const api = readFileSync(new URL("../frontend/src/api.js", import.meta.url), "utf8");
  ok(/drawnDoors: \(projectId, sheet\) => sendRequest\(`\/projects\/\$\{projectId\}\/canvas\/drawn-doors\?sheet=/.test(api), "api.drawnDoors calls GET canvas/drawn-doors");
}

if (failed) { console.error(`\n${failed} failed`); process.exit(1); }
console.log("\nall passed");
