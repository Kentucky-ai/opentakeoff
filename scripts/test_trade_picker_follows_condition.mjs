// R12: the canvas's bottom Trade picker stayed on Flooring while a Doors or Drywall condition's tool was armed. It now
// follows the armed condition's trade by the one condition-to-trade mapping (lib/conditionTrades.js tradeKeyOf).
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { followPackageId, tradeKeyOf } from "../frontend/src/lib/conditionTrades.js";

const packages = [
  { id: "general", label: "General", trade: "general" },
  { id: "flooring", label: "Flooring", trade: "flooring" },
  { id: "pkg-doors", label: "Doors & windows", trade: "doors_windows", suite_id: "doors_windows" },
  { id: "pkg-gwb", label: "Drywall & framing", trade: "drywall" },
];
const door = { id: "c1", finish_tag: "DR-1", trade: "doors", measure_kind: "count", work_package_id: "general" };
const wall = { id: "c2", finish_tag: "WALL-1", trade: "framing", measure_kind: "linear" };
const gwb = { id: "c3", finish_tag: "GWB-1", trade: "drywall", work_package_id: "pkg-gwb" };
const lvt = { id: "c4", finish_tag: "LVT-1", flooring_type: "lvt", work_package_id: "general" };
const misc = { id: "c5", finish_tag: "MISC", trade: "", work_package_id: "general" };

assert.equal(tradeKeyOf(door, packages), "doors");
assert.equal(followPackageId(door, packages), "pkg-doors", "a door condition follows the Doors & windows package");
assert.equal(followPackageId(wall, packages), "pkg-gwb", "framing follows Drywall & framing");
assert.equal(followPackageId(gwb, packages), "pkg-gwb", "its own package");
assert.equal(followPackageId(lvt, packages), "flooring", "a Flooring-type condition is Flooring, as the Estimate files it");
assert.equal(followPackageId(misc, packages), "general");
// a trade the project has no package for: the picker stays where it is
assert.equal(followPackageId({ id: "c6", trade: "electrical" }, packages), "");
assert.equal(followPackageId(door, [packages[0], packages[1]]), "");
assert.equal(followPackageId(null, packages), "");
// a strict lens never jumps to a package that would hide the condition in hand
assert.equal(followPackageId(door, packages, { lensOn: true }), "");
assert.equal(followPackageId(gwb, packages, { lensOn: true }), "pkg-gwb");
assert.equal(followPackageId(wall, packages, { lensOn: true }), "pkg-gwb", "a condition with no package shows in any lens");

// the canvas wires it: an armed condition sets this canvas's view trade (never remembered, never a project write)
const src = readFileSync(new URL("../frontend/src/pages/TakeoffCanvas.jsx", import.meta.url), "utf8");
assert.match(src, /const armedCond = tool !== "select" && activeCond/);
assert.match(src, /followPackageId\(armedCond, suitePackages, \{ lensOn \}\)[\s\S]{0,120}viewTrade\.setPick\(pkgId\)/);
console.log("trade picker follows the armed condition: ok");
