// Node tests for the OpenTakeoff-import planner (lib/importTakeoff.js).
// Run: node scripts/test_importtakeoff.mjs — exits non-zero on any failure.
// The properties under test: the estimator's project wins (tag identity via
// normTag, nothing existing touched), re-import is idempotent (preserved ids
// skip), only open+scaled sheets land, and quantities come from THIS
// project's scale — never the file's.
import { parseTakeoffImport, planTakeoffImport, computeImported } from "../frontend/src/lib/importTakeoff.js";

let failed = 0;
const ok = (cond, name, detail = "") => {
  if (cond) console.log(`  ✓ ${name}`);
  else { failed++; console.error(`  ✗ ${name} ${detail}`); }
};
const approx = (a, b, tol) => Math.abs(a - b) <= tol;

const doc = (over = {}) => ({
  schema: "opentakeoff.takeoff_canvas.v1",
  conditions: [
    { id: "c1", finish_tag: "CPT-1" },
    { id: "c2", finish_tag: "LVT-1" },
  ],
  shapes: [
    { id: "s1", sheet_id: "plan.pdf", condition_id: "c1", measure_role: "floor_area",
      verts_norm: [[0.1, 0.1], [0.3, 0.1], [0.3, 0.3], [0.1, 0.3]],
      origin: { method: "one_click_v1", actor: "agent", reviewed: false } },
    { id: "s2", sheet_id: "plan.pdf#2", condition_id: "c2", measure_role: "floor_area",
      verts_norm: [[0.5, 0.5], [0.6, 0.5], [0.6, 0.6]] },
  ],
  ...over,
});
const openScaled = { w: 1000, h: 800, upp: 0.05 };
const ctx = (over = {}) => ({
  conditions: [{ id: "mine", finish_tag: " cpt-1 " }],   // matches CPT-1 through normTag
  panelFor: (k) => (k === "plan.pdf" ? openScaled : null),
  existingShapeIds: new Set(),
  ...over,
});

console.log("1. parse gate — bad JSON, wrong schema, the real thing");
{
  let threw = "";
  try { parseTakeoffImport("{nope"); } catch (e) { threw = e.message; }
  ok(/not valid JSON/.test(threw), "bad JSON throws banner copy", threw);
  try { parseTakeoffImport(JSON.stringify({ schema: "something.else" })); } catch (e) { threw = e.message; }
  ok(/not an OpenTakeoff export/.test(threw), "wrong schema names the expected one", threw);
  ok(parseTakeoffImport(JSON.stringify(doc())).shapes.length === 2, "valid doc parses");
}

console.log("2. tag identity — normTag matches join the estimator's condition; new tags mint once");
{
  const { mintTags, shapes, note } = planTakeoffImport(doc(), ctx());
  ok(shapes.length === 1 && shapes[0].tag === "CPT-1", "open-sheet shape planned under its tag", JSON.stringify(shapes));
  ok(note.matched === 1, "CPT-1 matched ' cpt-1 ' through normTag", `matched ${note.matched}`);
  ok(mintTags.length === 0, "no mint for a matched tag", JSON.stringify(mintTags));
  // both shapes on the open sheet, two new tags, one repeated → mint list dedupes
  const d2 = doc({
    conditions: [{ id: "c9", finish_tag: "VCT-9" }],
    shapes: [1, 2, 3].map((n) => ({ id: `v${n}`, sheet_id: "plan.pdf", condition_id: "c9",
      measure_role: "floor_area", verts_norm: [[0.1, 0.1], [0.2, 0.1], [0.2, 0.2]] })),
  });
  const p2 = planTakeoffImport(d2, ctx());
  ok(p2.mintTags.length === 1 && p2.mintTags[0] === "VCT-9", "new tag mints once for three shapes", JSON.stringify(p2.mintTags));
  ok(p2.shapes.length === 3, "all three shapes planned", `${p2.shapes.length}`);
}

console.log("3. idempotent re-import — preserved ids skip; closed/unscaled sheets report");
{
  const { shapes, note } = planTakeoffImport(doc(), ctx({ existingShapeIds: new Set(["s1"]) }));
  ok(shapes.length === 0 && note.skipped_existing === 1, "already-landed id skipped", JSON.stringify(note));
  const n2 = planTakeoffImport(doc(), ctx()).note;
  ok(n2.skipped_closed.length === 1 && n2.skipped_closed[0] === "plan.pdf#2", "closed sheet reported by key", JSON.stringify(n2.skipped_closed));
  const n3 = planTakeoffImport(doc(), ctx({ panelFor: (k) => (k === "plan.pdf" ? { w: 1000, h: 800, upp: null } : null) })).note;
  ok(n3.skipped_unscaled.length === 1 && n3.skipped_unscaled[0] === "plan.pdf", "open-but-unscaled sheet reported", JSON.stringify(n3.skipped_unscaled));
}

console.log("4. junk stays out — bad verts, unknown roles, dangling condition ids");
{
  const d = doc({
    shapes: [
      { id: "b1", sheet_id: "plan.pdf", condition_id: "c1", measure_role: "floor_area", verts_norm: [[0.1, 0.1], [1.2, 0.1], [0.2, 0.2]] },  // off-sheet
      { id: "b2", sheet_id: "plan.pdf", condition_id: "c1", measure_role: "wormhole", verts_norm: [[0.1, 0.1], [0.2, 0.1], [0.2, 0.2]] },     // unknown role
      { id: "b3", sheet_id: "plan.pdf", condition_id: "GONE", measure_role: "floor_area", verts_norm: [[0.1, 0.1], [0.2, 0.1], [0.2, 0.2]] }, // dangling cond
      { id: "b4", sheet_id: "plan.pdf", condition_id: "c1", measure_role: "floor_area", verts_norm: [[0.1, 0.1], [0.2, 0.1]] },               // area needs 3
    ],
  });
  const { shapes, note } = planTakeoffImport(d, ctx());
  ok(shapes.length === 0 && note.skipped_invalid === 4, "all four rejected, counted", JSON.stringify(note));
}

console.log("5. quantities come from THIS project's scale — commitPoly/commitLinear math");
{
  // 0.2×0.2 of a 1000×800 panel at 0.05 ft/px → 200×160 px → 10×8 ft = 80 SF, 36 LF perimeter
  const area = computeImported(
    { measure_role: "floor_area", verts_norm: [[0.1, 0.1], [0.3, 0.1], [0.3, 0.3], [0.1, 0.3]] }, openScaled);
  ok(approx(area.area_sf, 80, 0.01), "area recomputed against panel dims × upp²", `got ${area.area_sf}`);
  ok(approx(area.perimeter_lf, 36, 0.01), "perimeter recomputed", `got ${area.perimeter_lf}`);
  // straight linear: 400 px × 0.05 = 20 LF; 4" border thickness → 20×4/12 ≈ 6.67 SF
  const lin = computeImported(
    { measure_role: "linear", verts_norm: [[0.1, 0.1], [0.5, 0.1]] }, openScaled, 4);
  ok(approx(lin.perimeter_lf, 20, 0.01), "linear LF from openLen × upp", `got ${lin.perimeter_lf}`);
  ok(approx(lin.area_sf, 6.67, 0.01), "border SF = LF × T/12", `got ${lin.area_sf}`);
  // curved control points flatten to a LONGER path than the straight chord
  const curved = computeImported(
    { measure_role: "linear", curved: true, verts_norm: [[0.1, 0.1], [0.3, 0.4], [0.5, 0.1]] }, openScaled);
  const chord = computeImported(
    { measure_role: "linear", verts_norm: [[0.1, 0.1], [0.5, 0.1]] }, openScaled);
  ok(curved.perimeter_lf > chord.perimeter_lf, "curved linear measures the flattened spline, not the chord", `${curved.perimeter_lf} vs ${chord.perimeter_lf}`);
}

console.log(failed ? `\n${failed} FAILED` : "\nall green");
process.exit(failed ? 1 : 0);
