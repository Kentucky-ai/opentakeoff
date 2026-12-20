// Review mode row labels (frontend/src/lib/suggestions.js reviewRowLabel). Plumbing trade check 2026-11-21: a count
// suggestion labelled with its keynote mark ("1") read "Room 1"; a count names its condition, sheet and number.
import assert from "node:assert/strict";
import { reviewRowLabel } from "../frontend/src/lib/suggestions.js";

assert.equal(reviewRowLabel({ measure_role: "count", label: "1" }, "RPD-FD-SPEC", 4, "P103"), "RPD-FD-SPEC · P103 #4");
assert.equal(reviewRowLabel({ measure_role: "count" }, "WC-1", 2, ""), "WC-1 #2");
assert.equal(reviewRowLabel({ measure_role: "floor_area", label: "104" }, "CPT-1", 1, "A101"), "Room 104 · A101");
assert.equal(reviewRowLabel({ measure_role: "floor_area", label: "104" }, "CPT-1", 1, ""), "Room 104");
assert.equal(reviewRowLabel({ measure_role: "count", label: "Lobby lav" }, "L-1", 3, "P101"), "Lobby lav · P101");
assert.equal(reviewRowLabel({ measure_role: "count", label: "WC-1" }, "WC-1", 5, "P103"), "WC-1 · P103 #5", "a label that only repeats the tag is not a name");
console.log("review row labels ok");

// The Keep / Dismiss note's name for one suggestion (reviewShapeName). HVAC live test 2026-12-14: keeping a duct run labelled
// with its size read "Kept Room 12x10"; only a room outline is a Room.
import { reviewShapeName } from "../frontend/src/lib/suggestions.js";
assert.equal(reviewShapeName({ measure_role: "linear", label: "12x10" }, "Supply duct 12x10"), "Supply duct 12x10");
assert.equal(reviewShapeName({ measure_role: "linear", label: "12x10 (check)" }, "Supply duct 12x10"), "Supply duct 12x10");
assert.equal(reviewShapeName({ measure_role: "linear", label: "12x10" }, "Duct"), "12x10 (Duct)");
assert.equal(reviewShapeName({ measure_role: "count", label: "2 CFM" }, "Grilles, registers & diffusers"), "2 CFM (Grilles, registers & diffusers)");
assert.doesNotMatch(reviewShapeName({ measure_role: "count", label: "12" }, "Duct fittings"), /Room/);
assert.equal(reviewShapeName({ measure_role: "floor_area", label: "104" }, "CPT-1"), "Room 104 (CPT-1)");
assert.equal(reviewShapeName({ label: "104" }, ""), "Room 104", "a shape without a role is a floor outline");
assert.equal(reviewShapeName({ measure_role: "linear" }, "Flex duct"), "Flex duct");
console.log("review shape names ok");
