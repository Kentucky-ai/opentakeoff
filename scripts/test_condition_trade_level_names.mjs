// A General condition named for a level ("1st Floor", "Ground floor", "Floor 2") was filed under Flooring (tester W14):
// the floor-words rule read the level's "floor" as a floor finish. A level is not a finish; "Floor tile" still is.
import assert from "node:assert/strict";
import { tradeKeyOf, saysFloorFinish } from "../frontend/src/lib/conditionTrades.js";
import { conditionSuite } from "../frontend/src/suites/trades/tradeSuites.js";

for (const name of ["1st Floor", "2nd floor", "Ground Floor", "First floor", "Floor 2", "Level 3 floor", "Main floor", "Upper floors",
  "Basement floor", "3RD FLOOR", "Floor 1 slab"]) {
  assert.equal(tradeKeyOf({ name, trade: "general" }), "general", `${name}: a level, not a flooring`);
  assert.equal(saysFloorFinish(name), false, name);
}
for (const name of ["Floor tile", "1st floor carpet", "Resilient flooring", "Sealed concrete", "Floor finish", "Rubber base",
  "Ground floor LVT"]) {
  assert.equal(tradeKeyOf({ name, trade: "general" }), "flooring", `${name}: still a floor finish`);
}
// the trade-suite router reads the same words: a level-named RF- condition is a roof condition, not "says floor"
const roof = conditionSuite({ finish_tag: "RF-1", name: "Roof area", measure_kind: "area" });
assert.ok(roof, "an RF-1 area is a roof condition");
assert.equal(conditionSuite({ finish_tag: "RF-1", name: "1st Floor", measure_kind: "area" }), roof);
assert.equal(conditionSuite({ finish_tag: "RF-1", name: "Resilient flooring", measure_kind: "area" }), null, "a flooring RF-1 stays off the roof");
console.log("condition trade level names: ok");
