// HVAC in 3D (frontend/src/lib/scene3dDucts.js): duct runs at bottom-of-duct, sized from the condition, coloured by
// system; GRDs as ceiling panels, equipment as boxes. Hand-built geometry only — no client data in the repo.
import assert from "node:assert/strict";
import { buildDuctLayer, ductSize, ductSystem, ductBodFt, isDuctCondition, ductTriangles, sectionOf, SYSTEM_COLORS, NOMINAL_BOD_FT, legendColor } from "../frontend/src/lib/scene3dDucts.js";
import { buildSplineScene } from "../frontend/src/lib/scene3dSpline.js";

let n = 0;
const ok = (c, m) => { assert.ok(c, m); n++; };
const eq = (a, b, m) => { assert.deepStrictEqual(a, b, m); n++; };
const near = (a, b, m, tol = 1e-6) => { assert.ok(Math.abs(a - b) <= tol, `${m}: ${a} vs ${b}`); n++; };
const sheet = { widthPx: 1000, heightPx: 1000, upp: 0.1 };   // 100' × 100'

// size, system, height parsing
eq(ductSize({ finish_tag: "SA 12x10" }), { shape: "rect", wIn: 12, hIn: 10 }, "12x10 rectangular");
eq(ductSize({ name: "Supply 24 × 12 duct" }), { shape: "rect", wIn: 24, hIn: 12 }, "× with spaces");
eq(ductSize({ finish_tag: "RA 14\"Ø" }), { shape: "round", dIn: 14 }, "14\"Ø round");
eq(ductSize({ finish_tag: "FLEX Ø8" }), { shape: "round", dIn: 8 }, "Ø8 round");
eq(ductSize({ params: { size: "10 dia" }, finish_tag: "SA" }), { shape: "round", dIn: 10 }, "params.size wins");
eq(ductSize({ finish_tag: "SA" }), null, "no size → null, never a guess");
eq(ductSystem({ finish_tag: "SA 12x10" }), "supply", "SA = supply");
eq(ductSystem({ name: "Return air" }), "return", "return");
eq(ductSystem({ finish_tag: "EA 8x6" }), "exhaust", "EA = exhaust");
eq(ductSystem({ finish_tag: "DUCT 12x10" }), null, "no system named");
eq(ductSystem({ finish_tag: "S1" }), "supply", "S1 device = supply"); eq(ductSystem({ finish_tag: "R2" }), "return", "R2 = return"); eq(ductSystem({ finish_tag: "E3" }), "exhaust", "E3 = exhaust"); eq(ductSystem({ finish_tag: "RTU-1" }), null, "RTU is not a return device");
eq(ductBodFt({ params: { elevation_ft: 10.5 } }), { ft: 10.5, nominal: false }, "params.elevation_ft = BOD");
eq(ductBodFt({}), { ft: NOMINAL_BOD_FT, nominal: true }, "unset → nominal, flagged");
ok(isDuctCondition({ trade: "mechanical", finish_tag: "SA 12x10" }), "mechanical trade linear = duct");
ok(!isDuctCondition({ trade: "flooring", finish_tag: "RB-1", flooring_type: "base" }), "base is not a duct");
ok(!isDuctCondition({ trade: "mechanical", finish_tag: "SD-1 24x24" }), "a GRD tag is not a duct");

// section rings
{ const s = sectionOf({ shape: "rect", wIn: 24, hIn: 12 }); near(s.widthFt, 2, "24\" wide = 2'"); near(s.heightFt, 1, "12\" high = 1'"); }
{ const s = sectionOf({ shape: "round", dIn: 12 }); eq(s.ring.length, 12, "round = 12-gon"); near(Math.min(...s.ring.map((p) => p[1])), 0, "round sits on BOD"); }

// a layer: one supply run, one return run with no size, one GRD, one RTU, one floor (ignored)
const conds = [
  { id: "sa", trade: "mechanical", finish_tag: "SA 24x12", color: "#000000", params: { elevation_ft: 10 } },
  { id: "ra", trade: "mechanical", finish_tag: "RA", color: "#111111" },
  { id: "sd", trade: "mechanical", finish_tag: "SD-1 24x24" },
  { id: "rtu", trade: "mechanical", finish_tag: "RTU-1" },
  { id: "s1", trade: "mechanical / hvac", finish_tag: "S1" },
  { id: "fl", trade: "flooring", finish_tag: "LVT-1", flooring_type: "lvt", color: "#888888" },
];
const shapes = [
  { id: "d1", sheet_id: "S", condition_id: "sa", measure_role: "linear", verts_norm: [[0.1, 0.1], [0.5, 0.1], [0.5, 0.3]], computed: {} },
  { id: "d2", sheet_id: "S", condition_id: "ra", measure_role: "linear", verts_norm: [[0.1, 0.5], [0.3, 0.5]], computed: {} },
  { id: "g1", sheet_id: "S", condition_id: "sd", measure_role: "count", verts_norm: [[0.2, 0.2]], computed: { count: 1 } },
  { id: "s1a", sheet_id: "S", condition_id: "s1", measure_role: "count", verts_norm: [[0.3, 0.3]], computed: { count: 1 } },
  { id: "e1", sheet_id: "S", condition_id: "rtu", measure_role: "count", verts_norm: [[0.7, 0.7]], computed: { count: 1 } },
  { id: "f1", sheet_id: "S", condition_id: "fl", measure_role: "floor_area", verts_norm: [[0, 0], [0.9, 0], [0.9, 0.9], [0, 0.9]], computed: { area_sf: 8100 } },
];
const L = buildDuctLayer({ shapes, conditions: conds, sheet, sheetId: "S" });
eq(L.ducts.length, 2, "two runs");
near(L.stats.lf, 40 + 20 + 20, "LF = 40 + 20 (supply) + 20 (return)");
near(L.stats.bySystem.supply, 60, "supply LF"); near(L.stats.bySystem.return, 20, "return LF");
eq(L.ducts[0].color, SYSTEM_COLORS.supply, "supply blue"); eq(L.ducts[1].color, SYSTEM_COLORS.return, "return green");
near(L.ducts[0].z0, 10, "supply at its 10' BOD");
ok(L.notes.some((x) => x.kind === "duct-size" && x.tag === "RA"), "RA size missing is said");
ok(L.notes.some((x) => x.kind === "duct-bod" && x.tag === "RA"), "RA nominal height is said");
eq(L.panels.length, 2, "GRD panels: SD-1 by name, S1 by HVAC trade"); near(L.panels[0].w, 2, "24x24 GRD = 2'");
eq(L.boxes.length, 1, "one equipment box");
ok(!L.ductIds.has("f1"), "a floor is never HVAC");

// triangles: a 2-segment rect run = 2 × (4 sides × 2 + 2 caps × 2) triangles, all at/above BOD
{ const t = ductTriangles(L.ducts[0]); eq(t.length / 9, 2 * (8 + 4), "triangle count"); const ys = t.filter((_, i) => i % 3 === 1); near(Math.min(...ys), 10, "bottom at BOD"); near(Math.max(...ys), 11, "top at BOD + 12\""); }

// the scene: ducts out of the floor ribbons, into hvac; flat-count note no longer counts HVAC devices
{
  const sc = buildSplineScene({ shapes, conditions: conds, sheetId: "S", sheet });
  ok(!sc.ribbons.some((r) => r.shapeId === "d1" || r.shapeId === "d2"), "no duct drawn as a flush floor strip");
  eq(sc.stats.ducts, 2, "stats.ducts"); eq(sc.stats.grds, 2, "stats.grds");
  ok(!sc.notes.some((x) => x.kind === "flat-count"), "GRD/RTU are drawn, not 'flat'");
  ok(sc.info.get("shape:d1").rows.some(([k, v]) => k === "Duct" && /24" × 12"/.test(v)), "chip says the size");
  eq(sc.slabs.filter((s) => s.kind === "floor").length, 1, "the floor still builds");
}
// the 3D legend swatch is the colour the scene draws: an HVAC condition's system colour, anything else its own
{
  eq(legendColor({ finish_tag: "SD-1", trade: "mechanical", color: "#123456" }), SYSTEM_COLORS.supply, "supply legend swatch");
  eq(legendColor({ finish_tag: "RG-2", trade: "hvac", color: "#123456" }), SYSTEM_COLORS.return, "return legend swatch");
  eq(legendColor({ finish_tag: "LVT-1", trade: "flooring", color: "#abcdef" }), "#abcdef", "a floor keeps its colour");
}
console.log(`test_ducts3d: ${n} assertions passed`);
