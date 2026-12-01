// Node tests for lib/shapeMetrics.js — the ONE role-aware shape-quantity
// computer (extracted from TakeoffCanvas.recomputeShape) and needsMetrics,
// the load-time heal's "is this shape missing its numbers" gate. The heal
// exists because shapes can ARRIVE geometry-only (the R2 archive recovery
// restored Mayflower's takeoffs without `computed`) and every summer reads
// computed?.x || 0 — so the gap must be detected and priced, never guessed.
// Run: node scripts/test_shapemetrics.mjs — exits non-zero on any failure.
import { computeShapeMetrics, needsMetrics } from "../frontend/src/lib/shapeMetrics.js";

let failed = 0;
const ok = (cond, name, detail = "") => {
  if (cond) console.log(`  ✓ ${name}`);
  else { failed++; console.error(`  ✗ ${name} ${detail}`); }
};
const approx = (a, b, tol = 1e-6) => Math.abs(a - b) <= tol;

const DIMS = { w: 1000, h: 800 };
const UPP = 0.05;   // 20 px per foot

console.log("1. floor_area — closed metrics at scale");
{
  // 200×160 px = 10×8 ft = 80 SF, 36 LF perimeter
  const s = { measure_role: "floor_area", verts_norm: [[0.1, 0.1], [0.3, 0.1], [0.3, 0.3], [0.1, 0.3]] };
  const m = computeShapeMetrics(s, DIMS, UPP);
  ok(approx(m.area_sf, 80), "area 80 SF", String(m.area_sf));
  ok(approx(m.perimeter_lf, 36), "perimeter 36 LF", String(m.perimeter_lf));
}

console.log("2. floor_area with holes — nets the cutout like recomputeShape always did");
{
  const s = {
    measure_role: "floor_area",
    verts_norm: [[0.1, 0.1], [0.3, 0.1], [0.3, 0.3], [0.1, 0.3]],
    verts_norm_holes: [[[0.15, 0.15], [0.2, 0.15], [0.2, 0.2], [0.15, 0.2]]],   // 50×40 px = 5 SF
  };
  const m = computeShapeMetrics(s, DIMS, UPP);
  ok(approx(m.area_sf, 75), "hole nets out (75 SF)", String(m.area_sf));
  ok(m.perimeter_lf > 36, "hole boundary ADDS to perimeter");
}

console.log("3. linear — LF, and border SF only with a condition thickness");
{
  const s = { measure_role: "linear", verts_norm: [[0.1, 0.1], [0.3, 0.1]] };   // 200 px = 10 LF
  const plain = computeShapeMetrics(s, DIMS, UPP);
  ok(approx(plain.perimeter_lf, 10) && plain.area_sf === 0, "10 LF, no thickness → 0 border SF");
  const trimmed = computeShapeMetrics(s, DIMS, UPP, { thickness_in: 6 });
  ok(approx(trimmed.area_sf, 5), "6\" thickness → LF × T/12 = 5 SF", String(trimmed.area_sf));
}

console.log("3b. linear with origin.derived — derive_base openings net out on EVERY recompute (#184)");
{
  // a base run re-using a 10×8 ft room's ring, closed: 36 LF gross
  const ring = [[0.1, 0.1], [0.3, 0.1], [0.3, 0.3], [0.1, 0.3], [0.1, 0.1]];
  const s = { measure_role: "linear", verts_norm: ring,
              origin: { derived: { from_shape_id: "shp-x", gross_lf: 36, openings_lf: 6 } } };
  const m = computeShapeMetrics(s, DIMS, UPP);
  ok(approx(m.perimeter_lf, 30), "36 LF gross − 6 LF stated openings = 30 LF net", String(m.perimeter_lf));
  const trimmed = computeShapeMetrics(s, DIMS, UPP, { thickness_in: 6 });
  ok(approx(trimmed.area_sf, 15), "border SF prices the NET run (30 × 6\"/12)", String(trimmed.area_sf));
  const shrunk = computeShapeMetrics({ ...s, verts_norm: [[0.1, 0.1], [0.3, 0.1]],
                                       origin: { derived: { openings_lf: 100 } } }, DIMS, UPP);
  ok(shrunk.perimeter_lf === 0, "openings past the geometry clamp at 0, never negative", String(shrunk.perimeter_lf));
  const plainRun = computeShapeMetrics({ measure_role: "linear", verts_norm: [[0.1, 0.1], [0.3, 0.1]],
                                         origin: { method: "mcp_agent_v1", reviewed: false } }, DIMS, UPP);
  ok(approx(plainRun.perimeter_lf, 10), "a run without origin.derived is untouched", String(plainRun.perimeter_lf));
}

console.log("4. surface_area — height default vs explicit override (even 0)");
{
  const s = { measure_role: "surface_area", verts_norm: [[0.1, 0.1], [0.3, 0.1]] };
  const cond = computeShapeMetrics(s, DIMS, UPP, { height_ft: 8 });
  ok(approx(cond.area_sf, 80), "condition height fallback (10 LF × 8 ft)", String(cond.area_sf));
  const own = computeShapeMetrics({ ...s, height_ft: 9 }, DIMS, UPP, { height_ft: 8 });
  ok(approx(own.area_sf, 90), "drawn height wins over condition");
  const zeroed = computeShapeMetrics({ ...s, height_override: true, height_ft: 0 }, DIMS, UPP, { height_ft: 8 });
  ok(approx(zeroed.area_sf, 0), "explicit override 0 stays 0 — never silently re-heights");
  // wall_finish_takeoff's door openings ride on origin.derived: re-subtracted on every recompute (drag, rescale)
  const opened = computeShapeMetrics({ ...s, height_ft: 9, origin: { derived: { openings_sf: 21 } },
                                       computed: { openings: [{ mark: "101", sf: 21 }] } }, DIMS, UPP, {});
  ok(approx(opened.area_sf, 69) && approx(opened.wall_sf, 90) && approx(opened.wall_sf_net, 69), "openings come off the run (90 - 21)",
     JSON.stringify(opened));
  ok(opened.openings?.[0]?.mark === "101", "the opening list survives a recompute");
  const over = computeShapeMetrics({ ...s, height_ft: 9, origin: { derived: { openings_sf: 500 } } }, DIMS, UPP, {});
  ok(approx(over.area_sf, 0), "openings never take a run below zero");
}

console.log("5. count — always {count: 1}, dims/scale irrelevant");
{
  const m = computeShapeMetrics({ measure_role: "count", verts_norm: [[0.5, 0.5]] }, DIMS, 0);
  ok(m.count === 1, "count is 1");
}

console.log("6. needsMetrics — missing-only detection, role-aware, never on 0");
{
  ok(needsMetrics({ measure_role: "floor_area", verts_norm: [[0, 0], [0.1, 0], [0.1, 0.1]] }), "floor_area with no computed → heal");
  ok(needsMetrics({ measure_role: "floor_area", verts_norm: [[0, 0], [0.1, 0], [0.1, 0.1]], computed: {} }), "empty computed {} → heal");
  ok(!needsMetrics({ measure_role: "floor_area", verts_norm: [[0, 0], [0.1, 0], [0.1, 0.1]], computed: { area_sf: 0 } }), "explicit 0 is a VALUE, not a gap");
  ok(!needsMetrics({ measure_role: "floor_area", verts_norm: [[0, 0], [0.1, 0]] }), "2-vertex 'polygon' stays unpriced (malformed, never guess)");
  ok(needsMetrics({ measure_role: "deduct", verts_norm: [[0, 0], [0.1, 0], [0.1, 0.1]] }), "deduct with no computed → heal");
  ok(needsMetrics({ measure_role: "linear", verts_norm: [[0, 0], [0.1, 0]] }), "linear with no computed → heal");
  ok(!needsMetrics({ measure_role: "linear", verts_norm: [[0, 0], [0.1, 0]], computed: { perimeter_lf: 12 } }), "priced linear → leave");
  ok(needsMetrics({ measure_role: "surface_area", verts_norm: [[0, 0], [0.1, 0]] }), "surface with no computed → heal");
  ok(needsMetrics({ measure_role: "count", verts_norm: [[0.5, 0.5]] }), "count with no computed → heal");
  ok(!needsMetrics({ measure_role: "count", verts_norm: [[0.5, 0.5]], computed: { count: 1 } }), "counted count → leave");
  ok(!needsMetrics({ measure_role: "zone", verts_norm: [[0, 0], [0.1, 0], [0.1, 0.1]] }), "unknown role → never heals");
}

// Full precision in a shape, rounding only for display and at the money step (sweep 09; found by sweep-06): 2,500 small
// shapes of 0.2844 SF are 711.00 SF in all, not the 700.00 SF that 2,500 x 0.28 gives when each is stored to the hundredth.
{
  const { computeShapeMetrics: csm } = await import("../frontend/src/lib/shapeMetrics.js");
  const { conditionTotals } = await import("../frontend/src/lib/totals.js");
  const sheet = { units_per_px: 1, scale_origin: { confirmed: true } };
  const side = Math.sqrt(0.2844);                                   // a square whose area is 0.2844 SF
  const px = side / 1;                                              // 1 ft per unit; normalized to a 100 x 100 sheet
  const verts = [[0, 0], [px / 100, 0], [px / 100, px / 100], [0, px / 100]];
  const shape = { measure_role: "floor_area", verts_norm: verts };
  const one = csm(shape, { w: 100, h: 100 }, 1, {}, sheet);
  ok(one.area_sf === 0.2844, "a shape keeps its quantity beyond the hundredth", String(one.area_sf));
  const cond = { id: "c1", finish_tag: "X", buildup: [{ key: "b", role: "finish", item: "Tile", unit: "sf", basis: "area_sf" }] };
  const shapes = Array.from({ length: 2500 }, (_, i) => ({ id: `s${i}`, condition_id: "c1", measure_role: "floor_area", computed: one }));
  const total = conditionTotals([cond], shapes).find((t) => t.finish_tag === "X");
  ok(total.floor_sf === 711, "2,500 x 0.2844 SF = 711.00 SF (700.00 when each shape was rounded first)", String(total.floor_sf));
}

console.log(failed ? `\n${failed} FAILED` : "\nall green");
process.exit(failed ? 1 : 0);
