// One condition height (Linear tool check 2026-12-16): the condition panel's "height ft" parameter box wrote
// params.height_ft = 7 alone. Both boxes then showed 7 while the Estimate kept 390.48 LF × 9 = 3,514.35 SF. The height is
// one number now: every writer sets height_ft and its params mirror together (withConditionHeight, run by the canvas's
// updateCond), and every reader asks conditionHeightFt, which reads an older record that disagrees the way its boxes showed
// it. backend/condition_height.py condition_height_ft is the same rule (backend/tests/test_generic_canvas.py).
import { test } from "node:test";
import assert from "node:assert/strict";
import { conditionHeightFt, withConditionHeight } from "../frontend/src/lib/conditionHeight.js";
import { conditionSurfaceHeight } from "../frontend/src/lib/genericConditions.js";
import { computeShapeMetrics } from "../frontend/src/lib/shapeMetrics.js";
import { listBasis } from "../frontend/src/lib/assemblies.js";
import { heightOf } from "../frontend/src/lib/scene3d.js";

const meta = { height_ft: { dimension: "length", unit: "ft", origin: "user" } };
const linear = { id: "c", trade: "wall covering", measure_kind: "linear", height_ft: 9, params: { height_ft: 9 }, parameter_metadata: meta };
const apply = (c, patch) => { const p = withConditionHeight(c, patch); return { ...c, ...p }; };

test("the parameter box's patch (params only) moves the condition's height with it", () => {
  // ConditionAssemblyPicker's onBlur: onApply({ params: { ...condition.params, height_ft: 7 } })
  const after = apply(linear, { params: { ...linear.params, height_ft: 7 } });
  assert.equal(after.height_ft, 7);
  assert.equal(after.params.height_ft, 7);
  assert.equal(conditionHeightFt(after), 7);
  // the Estimate's wall surface for the repro run: 390.48 LF × 7, not × 9
  assert.equal(Math.round(390.48 * conditionHeightFt(after) * 100) / 100, 2733.36);
});

test("the H box's patch (height_ft) moves the params mirror; clearing it clears both", () => {
  const after = apply(linear, { height_ft: 10 });
  assert.deepEqual([after.height_ft, after.params.height_ft], [10, 10]);
  const cleared = apply(after, { height_ft: null });
  assert.equal(cleared.height_ft, null);
  assert.ok(!("height_ft" in cleared.params));
  assert.equal(conditionHeightFt(cleared), null);
  // a condition of no other trade with no params keeps its record shape
  assert.deepEqual(withConditionHeight({ id: "f", height_ft: 4 }, { height_ft: 8 }), { height_ft: 8 });
  // a patch that leaves the height alone is returned as it was
  const other = { params: { ...linear.params, depth_ft: 2 } };
  assert.equal(withConditionHeight(linear, other), other);
});

test("a saved record whose two fields disagree reads the height its boxes showed, everywhere", () => {
  const legacy = { ...linear, height_ft: 9, params: { height_ft: 7 } };
  assert.equal(conditionHeightFt(legacy), 7);
  assert.equal(conditionSurfaceHeight(legacy), 7);
  assert.equal(heightOf({}, legacy), 7);
  assert.equal(listBasis(legacy, { unit: "sf" }), "wall_sf");
  // a wall traced on it with no height of its own measures at that height
  const wall = { measure_role: "surface_area", verts_norm: [[0.1, 0.1], [0.3, 0.1]] };   // 10 LF
  assert.equal(computeShapeMetrics(wall, { w: 1000, h: 800 }, 0.05, legacy).area_sf, 70);
  // a condition of no other trade: its H box shows height_ft
  assert.equal(conditionHeightFt({ height_ft: 9, params: { height_ft: 7 } }), 9);
  assert.equal(conditionHeightFt({ params: { height_ft: 7 } }), 7);
  assert.equal(conditionHeightFt({ trade: "paint", height_ft: "", params: { height_ft: true } }), null);
  // its next params edit settles the saved disagreement on that height
  assert.deepEqual(apply(legacy, { params: { ...legacy.params, depth_ft: 1 } }).height_ft, 7);
});
