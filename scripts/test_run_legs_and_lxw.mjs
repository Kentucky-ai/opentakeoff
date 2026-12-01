// SPDX-License-Identifier: AGPL-3.0-only
// Copyright 2026 Kentucky AI and the OpenTakeoff contributors. Ported from Kentucky-ai/opentakeoff (7e3986b);
// see THIRD-PARTY-NOTICES.md.
// Drop / rise legs on linear runs and the L × W readout on areas, ported from the open-source app (web/test/
// shapeMetrics.test.ts "linear rise/drop" and web/test/geometry.test.ts "minAreaRect", 7e3986b), plus Premium's own case:
// a pitched run (a rake) keeps its slope factor and adds its legs on top.
import { test } from "node:test";
import assert from "node:assert/strict";
import { computeShapeMetrics, linearVerticalFt, shapeLxW } from "../frontend/src/lib/shapeMetrics.js";
import { minAreaRect } from "../frontend/src/lib/geometry.js";

const DIMS = { w: 1000, h: 800 };
const UPP = 0.05;   // 20 px per foot
const run = { measure_role: "linear", verts_norm: [[0.1, 0.1], [0.3, 0.1]] };   // 200 px = 10 LF plan

test("linear rise/drop: condition defaults add to LF; plan_lf/vertical_lf ride beside the total", () => {
  const m = computeShapeMetrics(run, DIMS, UPP, { rise_ft: 2, drop_ft: 8 });
  assert.equal(m.perimeter_lf, 20);
  assert.equal(m.plan_lf, 10);
  assert.equal(m.vertical_lf, 10);
  assert.equal(computeShapeMetrics(run, DIMS, UPP, { rise_ft: 2, drop_ft: 8, thickness_in: 6 }).area_sf, 10);
});

test("linear rise/drop: a flat run's record is unchanged (no plan_lf/vertical_lf keys)", () => {
  assert.deepEqual(computeShapeMetrics(run, DIMS, UPP, { rise_ft: 0 }), { perimeter_lf: 10, area_sf: 0 });
  assert.deepEqual(computeShapeMetrics(run, DIMS, UPP, undefined), { perimeter_lf: 10, area_sf: 0 });
});

test("linear rise/drop: a run's own value overrides that field outright, 0 included", () => {
  const cond = { rise_ft: 2, drop_ft: 8 };
  assert.equal(computeShapeMetrics({ ...run, drop_ft: 0 }, DIMS, UPP, cond).perimeter_lf, 12);
  assert.equal(computeShapeMetrics({ ...run, drop_ft: 12 }, DIMS, UPP, cond).perimeter_lf, 24);
  assert.equal(computeShapeMetrics({ ...run, rise_ft: 0, drop_ft: 0 }, DIMS, UPP, cond).perimeter_lf, 10);
  assert.deepEqual(linearVerticalFt({ rise_ft: 0 }, cond), { rise: 0, drop: 8 });
  assert.deepEqual(linearVerticalFt({}, cond), { rise: 2, drop: 8 });
  assert.deepEqual(linearVerticalFt({ rise_ft: -3, drop_ft: "x" }, cond), { rise: 0, drop: 0 });
});

test("linear rise/drop: a derived run (base, transition) never takes a leg", () => {
  const s = { ...run, origin: { method: "derived", derived: { from_shape_id: "f", gross_lf: 10, openings_lf: 0 } } };
  assert.deepEqual(computeShapeMetrics(s, DIMS, UPP, { rise_ft: 2, drop_ft: 8 }), { perimeter_lf: 10, area_sf: 0 });
});

test("Premium: a pitched run keeps its slope factor and adds its legs; plan_lf stays the plan", () => {
  const m = computeShapeMetrics(run, DIMS, UPP, { pitch_rise: 6, drop_ft: 2 });
  assert.equal(m.plan_lf, 10);
  assert.equal(m.vertical_lf, 2);
  assert.equal(m.perimeter_lf, +(10 * Math.sqrt(1.25) + 2).toFixed(6));
  assert.deepEqual(Object.keys(computeShapeMetrics(run, DIMS, UPP, { pitch_rise: 6 })).sort(), ["area_sf", "perimeter_lf", "pitch_factor", "plan_lf"]);
});

test("minAreaRect: sides of a rectangle, a rotated one, an L, a triangle, degenerate input", () => {
  const near = (r, w, h, e = 1e-6) => assert.ok(r && Math.abs(r.w - w) < e && Math.abs(r.h - h) < e, JSON.stringify(r));
  near(minAreaRect([[0, 0], [10, 0], [10, 4], [0, 4]]), 10, 4);
  const a = Math.PI / 6, c = Math.cos(a), s = Math.sin(a);
  near(minAreaRect([[0, 0], [12, 0], [12, 5], [0, 5]].map(([x, y]) => [x * c - y * s, x * s + y * c])), 12, 5);
  near(minAreaRect([[0, 0], [8, 0], [8, 3], [3, 3], [3, 6], [0, 6]]), 8, 6);
  near(minAreaRect([[0, 0], [8, 0], [8, 6]]), 8, 6);
  const seg = minAreaRect([[0, 0], [3, 4]]);
  assert.ok(seg && Math.abs(seg.w - 5) < 1e-9 && seg.h < 1e-9);
  assert.equal(minAreaRect([[1, 1]]), null);
  assert.equal(minAreaRect([[1, 1], [1, 1]]), null);
  assert.equal(minAreaRect([]), null);
});

test("shapeLxW: an area's L × W in feet on the sheet's scale; none without a scale or for a run", () => {
  const room = { measure_role: "floor_area", verts_norm: [[0.1, 0.1], [0.34, 0.1], [0.34, 0.2], [0.1, 0.2]] };   // 240 x 80 px
  const r = shapeLxW(room, DIMS, UPP);
  assert.ok(Math.abs(r.w - 12) < 1e-9 && Math.abs(r.h - 4) < 1e-9);
  assert.equal(shapeLxW(room, DIMS, 0), null);
  assert.equal(shapeLxW(run, DIMS, UPP), null);
});

// a run's own rise / drop goes through the canvas's patch command (trade check, electrical, 2026-11-21): the leg fields
// were never whitelisted, so typing a run's rise threw "patch may not touch rise_ft" and nothing was saved
{
  const { applyShapeCommand } = await import("../frontend/src/lib/shapeCommands.js");
  const run = { id: "r1", measure_role: "linear", computed: { perimeter_lf: 81.57 } };
  for (const field of ["rise_ft", "drop_ft"]) {
    const fwd = applyShapeCommand([run], { type: "patch", id: "r1", set: { [field]: 14 }, computed: { perimeter_lf: 95.57, plan_lf: 81.57, vertical_lf: 14 } });
    assert.equal(fwd.shapes[0][field], 14);
    assert.equal(fwd.shapes[0].computed.perimeter_lf, 95.57);
    const back = applyShapeCommand(fwd.shapes, fwd.inverse);
    assert.equal(field in back.shapes[0], false, "undo removes the run's own leg");
  }
  console.log("run legs patch ok");
}

// a run's legs named on its hover card, without View › Readout (owner decision 2026-11-21)
{
  const { runLegsText } = await import("../frontend/src/lib/shapeMetrics.js");
  const run = { measure_role: "linear", rise_ft: 12 };
  if (runLegsText(run, { drop_ft: 35 }) !== "rise 12′ · drop 35′") throw new Error("both legs named: " + runLegsText(run, { drop_ft: 35 }));
  if (runLegsText({ measure_role: "linear", drop_ft: 0 }, { drop_ft: 35 }) !== "") throw new Error("a run's own 0 overrides the condition's drop");
  if (runLegsText({ measure_role: "floor_area", rise_ft: 3 }, {}) !== "") throw new Error("only runs carry legs");
  console.log("run legs text ok");
}
