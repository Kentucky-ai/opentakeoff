// Node tests for the T key (lib/repeatTool.js) — the pure read of a committed
// shape into the tool + condition + curve switch to arm. No browser.
// Run: node scripts/test_repeattool.mjs   — exits non-zero on any failure.
import { isAxisAlignedQuad, toolForShape, repeatPlan } from "../frontend/src/lib/repeatTool.js";
import { toolAllowed } from "../frontend/src/lib/measurePolicy.js";

let failed = 0;
const ok = (cond, name, detail = "") => {
  if (cond) console.log(`  ✓ ${name}`);
  else { failed++; console.error(`  ✗ ${name} ${detail}`); }
};
const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);

const rect = [[0.1, 0.1], [0.4, 0.1], [0.4, 0.3], [0.1, 0.3]];
const rectCCW = [[0.1, 0.1], [0.1, 0.3], [0.4, 0.3], [0.4, 0.1]];
const tri = [[0.1, 0.1], [0.4, 0.1], [0.25, 0.3]];
const skew = [[0.1, 0.1], [0.4, 0.12], [0.4, 0.3], [0.1, 0.3]];
const ell = [[0, 0], [0.2, 0], [0.2, 0.1], [0.1, 0.1], [0.1, 0.2], [0, 0.2]];

console.log("1. isAxisAlignedQuad — exactly the ring Rectangle draws, either winding");
ok(isAxisAlignedQuad(rect), "clockwise rectangle");
ok(isAxisAlignedQuad(rectCCW), "counter-clockwise rectangle");
ok(!isAxisAlignedQuad(tri), "three corners");
ok(!isAxisAlignedQuad(skew), "one edge off-axis");
ok(!isAxisAlignedQuad(ell), "six axis-aligned corners is still not a rectangle");
ok(!isAxisAlignedQuad([[0, 0], [0, 0], [1, 0], [1, 1]]), "zero-length edge");
ok(!isAxisAlignedQuad(undefined), "no verts");
ok(!isAxisAlignedQuad([[0, 0], [1, 0], [1, 1], null]), "a hole in the ring");

console.log("2. toolForShape — measure_role → tool, rectangles get the faster tool");
ok(toolForShape({ measure_role: "floor_area", verts_norm: rect }) === "rect", "floor rectangle → Rectangle");
ok(toolForShape({ measure_role: "floor_area", verts_norm: tri }) === "area", "floor triangle → Area");
ok(toolForShape({ measure_role: "floor_area", verts_norm: ell }) === "area", "floor L → Area");
ok(toolForShape({ measure_role: "deduct", verts_norm: rect }) === "deduct-rect", "deduct rectangle → Erase rectangle");
ok(toolForShape({ measure_role: "deduct", verts_norm: skew }) === "deduct", "deduct skew → Erase shape");
ok(toolForShape({ measure_role: "linear", verts_norm: [[0, 0], [1, 0]] }) === "linear", "linear → Linear");
ok(toolForShape({ measure_role: "surface_area", verts_norm: [[0, 0], [1, 0], [1, 1]], height_ft: 4 }) === "surface", "surface → Surface Area");
ok(toolForShape({ measure_role: "count", verts_norm: [[0.5, 0.5]] }) === "count", "count → Count");

console.log("3. a curved four-point ring is an Area, never a Rectangle");
ok(toolForShape({ measure_role: "floor_area", verts_norm: rect, curved: true }) === "area", "curved floor");
ok(toolForShape({ measure_role: "deduct", verts_norm: rect, curved: true }) === "deduct", "curved deduct");

console.log("4. nothing repeatable → null");
ok(toolForShape({ measure_role: "zone", verts_norm: rect }) === null, "unknown role");
ok(toolForShape({ verts_norm: rect }) === null, "no role");
ok(toolForShape(null) === null, "null");
ok(toolForShape("CPT-1") === null, "a string");

console.log("5. repeatPlan — condition + tool + curve switch, curve only on bendable tools");
ok(same(repeatPlan({ condition_id: "c1", measure_role: "floor_area", verts_norm: tri, curved: true }), { conditionId: "c1", tool: "area", curve: true }), "curved area keeps the curve switch");
ok(same(repeatPlan({ condition_id: "c1", measure_role: "floor_area", verts_norm: rect }), { conditionId: "c1", tool: "rect", curve: false }), "rectangle");
ok(same(repeatPlan({ condition_id: "c2", measure_role: "linear", verts_norm: [[0, 0], [1, 1]], curved: true }), { conditionId: "c2", tool: "linear", curve: true }), "curved linear");
ok(same(repeatPlan({ condition_id: "c3", measure_role: "count", verts_norm: [[0.5, 0.5]], curved: true }), { conditionId: "c3", tool: "count", curve: false }), "a count never flips the curve switch");
ok(same(repeatPlan({ measure_role: "surface_area", verts_norm: [[0, 0], [1, 0]] }), { conditionId: null, tool: "surface", curve: false }), "no condition on the record");
ok(repeatPlan({ measure_role: "zone", verts_norm: rect }) === null, "nothing to repeat");

console.log("6. every tool a plan can arm is a real, policy-checked tool id");
// The canvas gates the armed tool through measurePolicy.toolAllowed; a tool id
// the policy has never heard of would sail through ungated, so pin the set.
for (const t of ["rect", "area", "deduct", "deduct-rect", "linear", "surface", "count"]) {
  ok(typeof toolAllowed(undefined, t) === "boolean" && toolAllowed(undefined, t), `${t} is armable on an unrestricted condition`);
}
ok(!toolAllowed("base", "rect"), "a base condition still refuses a repeated Rectangle (the canvas reports why)");
ok(toolAllowed("base", "linear"), "a base condition repeats Linear");

if (failed) { console.error(`\n${failed} failed`); process.exit(1); }
console.log("\nall repeat-tool checks passed");
