// The condition settings' Measure picker for a base condition from a finish schedule (NG-RB-4, flooring type "base", no
// measure_kind): it showed "Area (SF)" with Linear greyed out, though the canvas measures it in LF (live test 2026-12-15).
// Run: node scripts/test_measure_base_display.mjs
import assert from "node:assert/strict";
import { conditionMeasure, measureOptions } from "../frontend/src/lib/measureChange.js";
import { drawToolFor } from "../frontend/src/lib/firstMeasure.js";

const base = { id: "c-fict-1", finish_tag: "NG-RB-4", flooring_type: "base" };
assert.equal(conditionMeasure(base), "linear", "a base measures LF");
assert.equal(drawToolFor(base), "linear", "as the canvas draws it");
const opts = measureOptions(base);
const linear = opts.find((o) => o.measure === "linear"), area = opts.find((o) => o.measure === "area");
assert.ok(linear?.current && !linear.block, "Linear is the current measure, not greyed out");
assert.ok(!area?.current, "Area is not shown as current");
assert.equal(conditionMeasure({ flooring_type: "transition" }), "linear");
assert.equal(conditionMeasure({ flooring_type: "lvt" }), "area");
assert.equal(conditionMeasure({ flooring_type: "carpet" }), "area");
assert.equal(conditionMeasure({ flooring_type: "base", measure_kind: "count" }), "count", "a count made on purpose stays a count");
assert.equal(conditionMeasure({ trade: "drywall", measure_kind: "linear" }), "linear");
assert.equal(conditionMeasure({ trade: "painting" }), "area");
console.log("  ✓ a base condition shows Linear (LF) as its measure");
