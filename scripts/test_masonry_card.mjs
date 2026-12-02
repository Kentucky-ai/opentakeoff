// The masonry trade card (ported from OpenTakeoff #663, masonry_takeoff, by Asish Kumar): net wall SF, units per SF, the
// unit count with waste, mortar, joint reinforcement, vertical bars, grout and lintels. The PR's worked examples (the #612
// finish line: a 30 x 10 ft wall, one 3 x 4 ft opening, 16 x 8 in units), every number worked by hand beside it.
import test from "node:test";
import assert from "node:assert/strict";
import { jointReinforcementLines, masonryMetric, masonryQuantities, openingReachesWallTop, openingWidth, parseJoint, parseMasonryUnit } from "../frontend/src/suites/trades/masonryMath.js";
import { conditionSuite, figureCondition, invalidInputs, masonryRows, planRowWrites } from "../frontend/src/suites/trades/tradeSuites.js";

const near = (a, b, tol = 0.006) => assert.ok(Math.abs(a - b) <= tol, `${a} != ${b}`);

test("parseMasonryUnit reads the face the plans print; mm by name or on a metric project", () => {
  assert.deepEqual(parseMasonryUnit("16x8"), { length_in: 16, height_in: 8, mm: false });
  assert.deepEqual(parseMasonryUnit('8" × 16"'), { length_in: 16, height_in: 8, mm: false });   // either order, inch marks
  near(parseMasonryUnit("8 x 2-2/3").height_in, 2.667, 0.001);                                     // modular brick
  near(parseMasonryUnit("7-5/8 x 2 1/4 in").length_in, 7.625, 1e-9);
  const m = parseMasonryUnit("400x200", true);
  near(m.length_in, 15.748, 0.001); near(m.height_in, 7.874, 0.001);                               // 400 mm / 25.4
  assert.equal(parseMasonryUnit("400x200mm").mm, true);
  assert.equal(parseMasonryUnit("400x200").mm, false);                                             // imperial project: inches
  for (const bad of ["16", "0x8", "big", "", "400mm x 8in", "16x0"]) assert.equal(parseMasonryUnit(bad), null, bad);
  assert.equal(parseJoint("3/8"), 0.375); near(parseJoint("10", true), 0.3937, 0.0001); near(parseJoint("10mm"), 0.3937, 0.0001);
  assert.equal(parseJoint("wide"), null);
});

test("masonryQuantities: the #612 finish line", () => {
  const q = masonryQuantities({ gross_sf: 300, openings_sf: 12, unit_length_in: 16, unit_height_in: 8 });
  near(q.net_sf, 288);                    // 300 − 12
  near(q.units_per_sf, 1.125);            // 144 / (16 × 8)
  assert.equal(q.unit_count, 324);        // 288 × 1.125
  assert.equal(q.waste_pct, 5); assert.match(q.waste_source, /allowance/);
  assert.equal(q.unit_count_order, 341);  // 324 × 1.05 = 340.2
  assert.ok(q.not_figured.some((s) => /^mortar/.test(s)) && q.not_figured.some((s) => /^grout/.test(s)));
  assert.equal(masonryQuantities({ gross_sf: 300, openings_sf: 12, unit_length_in: 12, unit_height_in: 8 }).unit_count, 432);   // 288 × 1.5
  assert.equal(masonryQuantities({ gross_sf: 300, openings_sf: 12, unit_length_in: 16, unit_height_in: 8, waste_pct: 0 }).unit_count_order, 324);
  assert.throws(() => masonryQuantities({ gross_sf: 300, openings_sf: 0, unit_length_in: 0, unit_height_in: 8 }), /positive/);
  near(masonryQuantities({ gross_sf: 10, openings_sf: 50, unit_length_in: 16, unit_height_in: 8 }).net_sf, 0);   // openings never exceed the wall
});

test("joint reinforcement lines: bed joints at the spacing, strictly below the top of the wall", () => {
  assert.equal(jointReinforcementLines(10, 16), 7);    // 16 … 112 in; 128 is past the 120 in top
  assert.equal(jointReinforcementLines(8, 16), 5);     // the joint at 96 in is the top of the wall
  assert.equal(jointReinforcementLines(8, 8), 11);
  assert.equal(jointReinforcementLines(1, 16), 0); assert.equal(jointReinforcementLines(0, 16), 0); assert.equal(jointReinforcementLines(10, 0), 0);
});

test("mortar, joint reinforcement, vertical bars, grout and lintels", () => {
  const q = masonryQuantities({ gross_sf: 300, openings_sf: 12, unit_length_in: 16, unit_height_in: 8, mortar_cf_per_100_units: 8,
    runs: [{ length_lf: 30, height_ft: 10 }], joint_reinf_spacing_in: 16, vertical_bar_spacing_in: 32, grout_spacing_in: 32, grout_cell_area_in2: 24,
    opening_widths_ft: [3], lintel_bearing_in: 8 });
  near(q.mortar_cf, 25.92);               // 324 / 100 × 8
  near(q.joint_reinforcement_lf, 210);    // 7 lines × 30 LF
  near(q.vertical_bar_lf, 112.5);         // 300 SF / (32/12)
  near(q.grout_cf, 18.75);                // 300 × (12/32) × 24 / 144
  assert.deepEqual(q.lintels, { count: 1, lengths_ft: [4.33], total_lf: 4.33, bearing_in: 8 });   // 3 + 2 × 8/12
  const noBearing = masonryQuantities({ gross_sf: 300, openings_sf: 12, unit_length_in: 16, unit_height_in: 8, opening_widths_ft: [3] });
  assert.equal(noBearing.lintels, undefined); assert.ok(noBearing.not_figured.some((s) => /^lintels/.test(s)));
  assert.throws(() => masonryQuantities({ gross_sf: 300, openings_sf: 0, unit_length_in: 16, unit_height_in: 8, grout_spacing_in: 0, grout_cell_area_in2: 24 }), /grout needs/);
  // metric: 400 x 200 mm on the same wall, mortar in m³, lintel in m
  const m = masonryQuantities({ gross_sf: 300, openings_sf: 12, unit_length_in: 400 / 25.4, unit_height_in: 200 / 25.4, mortar_cf_per_100_units: 8,
    opening_widths_ft: [3], lintel_bearing_in: 8 });
  assert.equal(m.unit_count, 335);        // 288 × 144 / (15.748 × 7.874) = 334.4
  const mm = masonryMetric(m);
  near(mm.net_m2, 26.76); near(mm.mortar_m3, 0.76); assert.deepEqual(mm.lintel_lengths_m, [1.32]); assert.equal(mm.unit_length_mm, 400);
});

test("opening width along the ground line; an opening to the wall top takes no lintel", () => {
  near(openingWidth([[0, 0], [7, 0], [7, 3], [0, 3]], 90), 3);
  near(openingWidth([[0, 0], [3, 0], [3, 7], [0, 7]]), 3);
  const wall = [[0, 0], [30, 0], [30, 10], [0, 10]];
  assert.equal(openingReachesWallTop([[5, 0], [8, 0], [8, 10], [5, 10]], [wall]), true);
  assert.equal(openingReachesWallTop([[15, 3], [18, 3], [18, 7], [15, 7]], [wall]), false);
  assert.equal(openingReachesWallTop([[5, 0], [8, 0], [8, 10], [5, 10]], []), undefined);
  const stepped = [[0, 0], [10, 0], [10, 4], [30, 4], [30, 10], [0, 10]];
  assert.equal(openingReachesWallTop([[20, 4], [23, 4], [23, 10], [20, 10]], [stepped]), true);
});

// the canvas: a 30 ft surface run at 10 ft, a 3 x 4 ft opening on M-OPEN (rings in feet through ringFt)
const wall = { id: "w", finish_tag: "M-WALL-1", trade: "masonry", measure_kind: "area", buildup: [] };
const open = { id: "o", finish_tag: "M-OPEN", trade: "masonry", measure_kind: "area" };
const lint = { id: "l", finish_tag: "M-LINTEL-1", trade: "masonry", measure_kind: "count" };
const bb = { id: "b", finish_tag: "M-BB", trade: "masonry", measure_kind: "linear" };
const conds = [wall, open, lint, bb];
const shapes = [{ id: "r", condition_id: "w", measure_role: "surface_area", height_ft: 10, computed: { area_sf: 300, perimeter_lf: 30 } },
  { id: "op", condition_id: "o", sheet_id: "e", measure_role: "floor_area", ring: [[5, 3], [8, 3], [8, 7], [5, 7]], computed: { area_sf: 12, perimeter_lf: 14 } },
  { id: "l1", condition_id: "l", measure_role: "count", computed: { count: 1 } }, { id: "l2", condition_id: "l", measure_role: "count", computed: { count: 1 } },
  { id: "b1", condition_id: "b", measure_role: "linear", computed: { perimeter_lf: 20 } }];
const ctx = { ringFt: (s) => s.ring || null };
const FULL = { unit: "16x8", mortar_cf_per_100: "8", joint_reinf_in: "16", bar_spacing_in: "32", grout_spacing_in: "32", grout_cell_in2: "24", lintel_bearing_in: "8" };

test("the card is the wall's: feeders and other measures get none", () => {
  assert.equal(conditionSuite(wall), "masonry");
  assert.equal(conditionSuite({ finish_tag: "M-WALL-2" }), "masonry");                 // the tag alone
  for (const c of [open, lint, bb]) assert.equal(conditionSuite(c), null, c.finish_tag);
  assert.equal(conditionSuite({ finish_tag: "CMU-1", trade: "masonry", measure_kind: "linear" }), null);
  assert.equal(conditionSuite({ finish_tag: "M-1" }), null);                           // a bare M- tag is not masonry
});

test("the card figures the wall from the canvas: the #612 numbers, the rows, a lintel check, metric facts", () => {
  const fig = figureCondition(wall, conds, shapes, { ...FULL, lintel_condition: "l" }, ctx);
  const by = Object.fromEntries(fig.rows.map((r) => [r.row, r]));
  assert.equal(by.units.qty, 341); assert.equal(by.units.unit, "ea"); assert.equal(by.units.role, "finish");
  assert.equal(by.mortar.qty, 25.92); assert.equal(by.joint_reinforcement.qty, 210); assert.equal(by.vertical_bars.qty, 112.5); assert.equal(by.grout.qty, 18.75);
  assert.equal(by.units.how, "288 SF net x 1.125 per SF = 324 units x (1 + 5% waste)");   // backend rows() prints the same
  assert.ok(fig.facts.some((f) => /Lintels: 1 at 4\.33 ft/.test(f)) && fig.facts.some((f) => /Bond beams \(M-BB\): 20 LF/.test(f)));
  assert.ok(fig.needs.some((n) => /2 lintels counted on M-LINTEL-1 against 1/.test(n)));
  assert.ok(fig.needs.some((n) => /5% suite allowance/.test(n)));
  const metric = figureCondition(wall, conds, shapes, { ...FULL, unit: "400x200" }, { ...ctx, metric: true });
  assert.equal(metric.rows[0].qty, Math.ceil(334.45 * 1.05));                            // 352: the order count in a metric project
  assert.ok(metric.facts.some((f) => /Metric: 26\.76 m² net/.test(f)));
  const own = figureCondition(wall, conds, shapes, { ...FULL, openings_condition: "none" }, ctx);
  assert.equal(own.quantities.net_sf, 300);                                              // the wall's own deducts only
});

test("nothing is figured from a missing or unreadable input; it is named", () => {
  assert.match(figureCondition(wall, conds, shapes, {}, ctx).needs[0], /Unit face/);
  assert.equal(figureCondition(wall, conds, shapes, {}, ctx).rows.length, 0);
  assert.match(figureCondition(wall, conds, shapes, { unit: "big" }, ctx).needs[0], /not a unit face/);
  assert.match(figureCondition(wall, conds, shapes, { unit: "400x200" }, ctx).needs[0], /in long unit/);         // never 400 in
  assert.match(figureCondition(wall, conds, shapes, { unit: "16x8" }, { ...ctx, metric: true }).needs[0], /mm long unit/);   // never 16 mm
  assert.match(figureCondition(wall, conds, shapes, { unit: "16x8", joint: "2" }, ctx).needs[0], /Mortar joint/);
  assert.ok(invalidInputs({ joint_reinf_in: "0" }).length && invalidInputs({ mortar_cf_per_100: "-1" }).length && invalidInputs({ lintel_bearing_in: "x" }).length);
  assert.ok(figureCondition(wall, conds, shapes, { unit: "16x8", grout_spacing_in: "32" }, ctx).needs.some((n) => /Grout needs both/.test(n)));
  // a face drawn as an area needs the wall height for what follows height
  const face = { id: "f", condition_id: "w", sheet_id: "e", measure_role: "floor_area", ring: [[0, 0], [30, 0], [30, 10], [0, 10]], computed: { area_sf: 300, perimeter_lf: 80 } };
  assert.match(figureCondition(wall, conds, [face], { unit: "16x8", joint_reinf_in: "16" }, ctx).needs[0], /wall height/);
  const ok = figureCondition(wall, conds, [face], { unit: "16x8", joint_reinf_in: "16", height_ft: "10" }, ctx);
  assert.equal(ok.quantities.joint_reinforcement_lf, 210); assert.equal(ok.quantities.unit_count, 338);   // 300 × 1.125 = 337.5
  // an actual size and its joint: 15-5/8 x 7-5/8 + 3/8 = the 16 x 8 nominal face
  assert.equal(figureCondition(wall, conds, shapes, { unit: "15-5/8 x 7-5/8", joint: "3/8" }, ctx).quantities.units_per_sf, 1.125);
  assert.match(figureCondition(wall, conds, [], { unit: "16x8" }, ctx).needs[0], /no wall measured/);
});

test("the rows reach the estimate once and update in place", () => {
  const fig = figureCondition(wall, conds, shapes, FULL, ctx);
  const first = planRowWrites(wall, "masonry", "masonry_card", fig.rows);
  assert.deepEqual(first.add.map((r) => r.source.row), ["units", "mortar", "joint_reinforcement", "vertical_bars", "grout"]);
  const applied = { ...wall, buildup: first.add.map((r, i) => ({ ...r, key: `k${i}` })) };
  assert.equal(planRowWrites(applied, "masonry", "masonry_card", fig.rows).same.length, 5);
  const bigger = figureCondition(wall, conds, shapes, { ...FULL, unit: "12x8" }, ctx);
  const upd = planRowWrites(applied, "masonry", "masonry_card", bigger.rows);
  assert.equal(upd.add.length, 0); assert.ok(upd.update.some((u) => u.key === "k0" && u.patch.manual_qty === 454));   // 432 × 1.05 = 453.6
  // the condition's own priced CMU row holds the units row (never a second covering line)
  const priced = { ...wall, buildup: [{ key: "x", item: "8 in CMU", role: "finish", cost_item_ref: "i1" }] };
  assert.ok(planRowWrites(priced, "masonry", "masonry_card", fig.rows).held.some((h) => h.row === "units"));
  assert.deepEqual(masonryRows({ unit_count_order: 0, net_sf: 0, units_per_sf: 1, unit_count: 0, waste_pct: 5 }), []);
});
