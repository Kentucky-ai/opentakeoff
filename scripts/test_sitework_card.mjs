// The Sitework card (open-source PR #671 ported): average end area with cut and fill apart, the area between traced ground
// lines on a section's two scales, trench / paving / footing helpers, and the card's rows. The worked example is the PR's:
// the Indiana DNR Ferdinand culvert cross sections, 37 printed stations, 34 matching the printed CY within 1 CY.
// Mirrors backend/tests/test_sitework_card.py (the same numbers for the same inputs).
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { averageEndArea, formatStation, parseScaleFtPerIn, parseStation, sectionAreas, trenchQuantities, slabPavingQuantities, footingQuantities, isSiteworkFeeder } from "../frontend/src/suites/trades/siteworkMath.js";
import { conditionSuite, figureCondition, planRowWrites, siteworkKind, typedStations, invalidInputs } from "../frontend/src/suites/trades/tradeSuites.js";
import { lineFeet } from "../frontend/src/lib/calibration.js";

const FERDINAND = JSON.parse(readFileSync(new URL("../backend/tests/fixtures/earthwork_ferdinand_stations.json", import.meta.url)));

test("stations read as printed and nothing else", () => {
  assert.equal(parseStation("14+50.00"), 1450); assert.equal(parseStation("14+50"), 1450); assert.equal(parseStation("STA 0+00"), 0);
  assert.equal(parseStation("28+58.50"), 2858.5); assert.equal(parseStation(1450), 1450); assert.equal(parseStation("1450"), 1450);
  for (const bad of ["invalid", "14+150", "", null, -10, "14-50"]) assert.equal(parseStation(bad), null, String(bad));
  assert.equal(formatStation(1450), "14+50.00"); assert.equal(formatStation(2858.5), "28+58.50");
  assert.equal(formatStation(1499.999), "15+00.00"); assert.equal(formatStation(99.996), "1+00.00");
});

test("Ferdinand culvert: 34 of 37 stations match the printed CY; cut and fill stay gross and apart", () => {
  const res = averageEndArea(FERDINAND.stations, { max_gap_ft: FERDINAND.max_gap_ft });
  assert.equal(res.checks.total_stations, 37); assert.equal(res.checks.matching_stations, 34);
  assert.deepEqual(res.stations.filter((s) => s.differs).map((s) => s.station), ["14+68.50", "15+12.00", "31+50.00"]);
  const seg = res.segments.find((s) => s.to_station === "14+50.00");
  assert.equal(seg.cut_cy, 9.92); assert.equal(seg.fill_cy, 11.63);
  assert.equal(res.totals.cut_bcy, 397.53); assert.equal(res.totals.fill_ccy, 421.91);
  assert.deepEqual(res.skipped_segments.map((s) => [s.from_station, s.to_station]), [["15+25.00", "19+90.00"], ["21+60.00", "28+50.00"]]);
});

test("swell on the export, shrink on the fill; a bad station is refused; a gap is reported", () => {
  const t = averageEndArea([{ station: "0+00", cut_sf: 100, fill_sf: 20 }, { station: "0+54", cut_sf: 100, fill_sf: 20 }], { swell_pct: 25, shrink_pct: 10 }).totals;
  assert.deepEqual([t.cut_bcy, t.fill_ccy, t.fill_bank_bcy, t.export_bcy, t.export_lcy, t.import_bcy], [200, 40, 44, 156, 195, 0]);
  assert.ok(averageEndArea([{ station: "abc", cut_sf: 1, fill_sf: 0 }]).errors);
  assert.match(averageEndArea([{ station: "1+00", cut_sf: 1, fill_sf: 0 }, { station: "100", cut_sf: 2, fill_sf: 0 }]).errors[0], /twice/);
  assert.ok(averageEndArea([{ station: "1+00", cut_sf: -1, fill_sf: 0 }]).errors);
  const g = averageEndArea([{ station: "10+00.00", cut_sf: 10, fill_sf: 5 }, { station: "10+50.00", cut_sf: 10, fill_sf: 5 }, { station: "20+00.00", cut_sf: 20, fill_sf: 10 }], { max_gap_ft: 100 });
  assert.equal(g.segments.length, 1); assert.equal(g.skipped_segments[0].distance_ft, 950);
});

test("area between ground lines: exact at a crossing, a step is a step, only where both are drawn", () => {
  assert.deepEqual(sectionAreas([[0, 10], [20, 10]], [[0, 8], [20, 8]]), { cut_sf: 40, fill_sf: 0, width_ft: 20, unpaired_ft: 0 });
  const x = sectionAreas([[0, 10], [20, 10]], [[20, 12], [0, 8]]);
  assert.equal(x.cut_sf, 10); assert.equal(x.fill_sf, 10);
  assert.equal(sectionAreas([[-5, 10], [25, 10]], [[0, 8], [20, 8]]).unpaired_ft, 10);
  const step = sectionAreas([[0, 10], [10, 10], [10, 6], [20, 6]], [[0, 8], [20, 8]]);
  assert.equal(step.cut_sf, 20); assert.equal(step.fill_sf, 20);
  assert.match(sectionAreas([[0, 10], [10, 10], [5, 9]], [[0, 8], [20, 8]]).error, /doubles back/);
  assert.match(sectionAreas([[0, 10], [5, 10]], [[6, 8], [20, 8]]).error, /do not overlap/);
});

test("printed scales and the section's two scales (vertical exaggeration)", () => {
  assert.equal(parseScaleFtPerIn("1\"=10'"), 10); assert.equal(parseScaleFtPerIn("1 in = 5 ft"), 5);
  assert.equal(parseScaleFtPerIn("1/4\" = 1'-0\""), 4); assert.equal(parseScaleFtPerIn("1:120"), 10);
  for (const bad of ["", "abc", "1\"=0'", "0\"=10'", "1:0"]) assert.equal(parseScaleFtPerIn(bad), null, bad);
  // a 1200 x 800 px sheet (600 x 400 pt): 144 px across = 1 paper inch = 10 ft; 144 px up = 5 ft
  const line = { verts_norm: [[0, 0.5], [144 / 1200, 0.5 - 144 / 800]] };
  const ft = lineFeet(line, { w: 1200, h: 800 }, {}, { x: 10, y: 5 });
  assert.equal(ft.how, "typed"); assert.ok(Math.abs(ft.points[1][0] - 10) < 1e-9); assert.ok(Math.abs((ft.points[1][1] - ft.points[0][1]) - 5) < 1e-9);
  const axes = { schema_version: "opentakeoff.calibration_axes.v1", units_per_px_x: 10 / 144, units_per_px_y: 5 / 144, confirmed: true };
  assert.equal(lineFeet(line, { w: 1200, h: 800 }, { calibration_axes: axes }).how, "axes");
  assert.equal(lineFeet(line, { w: 1200, h: 800 }, { units_per_px: 10 / 144 }).how, "uniform");
  assert.ok(lineFeet(line, { w: 1200, h: 800 }, {}).error);                 // no scale: said, never 0
  assert.ok(lineFeet(line, null, {}, { x: 10, y: 5 }).error);
});

test("trench, slab / paving and footing reproduce the PR; impossible inputs are refused", () => {
  const q = trenchQuantities({ length_lf: 100, width_ft: 2, depth_ft: 4, bedding_in: 6, pipe_od_in: 12, swell_pct: 20 });
  assert.deepEqual([q.trench_cy, q.bedding_cy, q.pipe_displacement_cy, q.backfill_cy, q.spoil_bcy, q.spoil_lcy], [29.63, 3.7, 2.91, 23.02, 6.61, 7.94]);
  assert.match(trenchQuantities({ length_lf: 100, width_ft: 1, depth_ft: 4, pipe_od_in: 24 }).error, /wider/);
  const p = slabPavingQuantities({ area_sf: 2000, perimeter_lf: 180, thickness_in: 4, base_thickness_in: 6, tons_per_cy: 1.4 });
  assert.deepEqual([p.surface_sy, p.paving_cy, p.subbase_cy, p.subbase_tons, p.edge_forms_sfca], [222.22, 24.69, 37.04, 51.85, 60]);
  const f = footingQuantities({ run_lf: 150, width_ft: 1.5, depth_ft: 3, working_space_ft: 1, excavation_depth_ft: 4 });
  assert.deepEqual([f.forms_sfca, f.concrete_cy, f.excavation_cy, f.backfill_cy], [900, 25, 77.78, 52.78]);
});

const cut = { id: "c", finish_tag: "EW-CUT", trade: "sitework", measure_kind: "volume", buildup: [] };
const eg = { id: "eg", finish_tag: "EW-EG", trade: "sitework", measure_kind: "linear" };
const fg = { id: "fg", finish_tag: "EW-FG", trade: "sitework", measure_kind: "linear" };

test("which conditions get the card, and in which mode", () => {
  assert.equal(conditionSuite(cut), "sitework");
  assert.equal(conditionSuite({ finish_tag: "TR-SEWER", measure_kind: "linear" }), "sitework");
  assert.equal(conditionSuite({ finish_tag: "PV-1", measure_kind: "area" }), "sitework");
  assert.equal(conditionSuite(eg), null); assert.equal(conditionSuite(fg), null);            // the section lines feed the card
  assert.equal(conditionSuite({ finish_tag: "EW-MH", measure_kind: "count" }), null);
  assert.equal(conditionSuite({ finish_tag: "FL-1", measure_kind: "area" }), null);           // FL- stays flooring
  assert.ok(isSiteworkFeeder(eg) && !isSiteworkFeeder(cut));
  assert.equal(siteworkKind({ finish_tag: "TR-W", measure_kind: "linear" }), "trench");
  assert.equal(siteworkKind({ finish_tag: "EW-FTG", measure_kind: "linear" }), "footing");
  assert.equal(siteworkKind({ finish_tag: "PV-1", measure_kind: "area" }), "slab_paving");
  assert.equal(siteworkKind(cut), "sections");
});

test("the card: typed stations, traced stations on the section's scales, rows written once", () => {
  const inputs = { stations: [{ station: "0+00", cut_sf: "100", fill_sf: "20" }, { station: "0+54", cut_sf: "100", fill_sf: "20" }, { station: "", cut_sf: "", fill_sf: "" }], swell_pct: "25", shrink_pct: "10" };
  const fig = figureCondition(cut, [cut, eg, fg], [], inputs, {});
  assert.deepEqual(fig.rows.map((r) => [r.row, r.qty, r.unit]), [["cut", 200, "cy"], ["fill", 40, "cy"], ["export", 195, "cy"]]);
  const first = planRowWrites(cut, "sitework", "earthwork_takeoff", fig.rows);
  assert.equal(first.add.length, 3);
  const applied = { ...cut, buildup: first.add.map((r, i) => ({ ...r, key: `k${i}` })) };
  assert.equal(planRowWrites(applied, "sitework", "earthwork_takeoff", fig.rows).add.length, 0);
  // a half-typed row is named, nothing figured from it
  assert.equal(typedStations([{ station: "0+00", cut_sf: "1", fill_sf: "" }]).needs.length, 1);
  assert.equal(figureCondition(cut, [cut], [], { stations: [{ station: "0+00", cut_sf: "x", fill_sf: "0" }, { station: "0+50", cut_sf: "1", fill_sf: "0" }] }).rows.length, 0);
  // traced: one station from lines, one typed
  const shapes = [{ id: "a", condition_id: "eg", measure_role: "linear", label: "0+50", pts: [[0, 10], [20, 10]] },
    { id: "b", condition_id: "fg", measure_role: "linear", label: "0+50", pts: [[0, 8], [20, 8]] }];
  const lineFt = (s, typed) => (typed ? { points: s.pts.map(([x, y]) => [x * typed.x / 10, y * typed.y / 5]), how: "typed" } : { error: "the sheet has no scale" });
  const both = { stations: [{ station: "0+00", cut_sf: "0", fill_sf: "0" }], h_scale: "1\"=10'", v_scale: "1\"=5'", shrink_pct: "0" };
  const tf = figureCondition(cut, [cut, eg, fg], shapes, both, { lineFt });
  assert.equal(tf.traced.lines[0].cut_sf, 40); assert.equal(tf.quantities.totals.cut_bcy, 37.04);   // (0 + 40) / 2 x 50 / 27
  // bad scale, one scale, no scale, a missing line: nothing figured, each named
  assert.equal(figureCondition(cut, [cut, eg, fg], shapes, { ...both, v_scale: "five" }, { lineFt }).rows.length, 0);
  assert.equal(figureCondition(cut, [cut, eg, fg], shapes, { ...both, v_scale: "" }, { lineFt }).rows.length, 0);
  const none = figureCondition(cut, [cut, eg, fg], shapes, { ...both, h_scale: "", v_scale: "" }, { lineFt });
  assert.equal(none.rows.length, 0); assert.ok(none.needs.some((n) => /no scale/.test(n)));
  const lone = figureCondition(cut, [cut, eg, fg], shapes.slice(0, 1), both, { lineFt });
  assert.equal(lone.rows.length, 0); assert.ok(lone.needs.some((n) => /0\+50 has no proposed-grade line/.test(n)));
  // a missing station between two far ones is said
  const gap = figureCondition(cut, [cut], [], { stations: [{ station: "0+00", cut_sf: "1", fill_sf: "0" }, { station: "9+00", cut_sf: "1", fill_sf: "0" }] });
  assert.ok(gap.needs.some((n) => /missing station/.test(n)));
  assert.equal(invalidInputs({ swell_pct: "-5" }).length, 1); assert.equal(invalidInputs({ tons_per_cy: "0" }).length, 1);
});

test("trench and paving read the condition's runs and areas", () => {
  const tr = { id: "t", finish_tag: "TR-SEWER", measure_kind: "linear", buildup: [] };
  const sh = [{ id: "r", condition_id: "t", measure_role: "linear", computed: { perimeter_lf: 100 } }];
  const fig = figureCondition(tr, [tr], sh, { tr_width_ft: "2", tr_depth_ft: "4", bedding_in: "6", pipe_od_in: "12", swell_pct: "20" });
  assert.deepEqual(fig.rows.map((r) => [r.row, r.qty]), [["trench", 29.63], ["bedding", 3.7], ["backfill", 23.02], ["spoil", 7.94]]);
  assert.equal(figureCondition(tr, [tr], sh, { tr_width_ft: "1", tr_depth_ft: "4", pipe_od_in: "24" }).rows.length, 0);
  assert.equal(figureCondition(tr, [tr], [], { tr_width_ft: "2", tr_depth_ft: "4" }).rows.length, 0);
  const pv = { id: "p", finish_tag: "PV-ASPHALT", measure_kind: "area", buildup: [] };
  const pf = figureCondition(pv, [pv], [{ id: "x", condition_id: "p", measure_role: "floor_area", computed: { area_sf: 2000, perimeter_lf: 180 } }], { thickness_in: "4", base_thickness_in: "6" });
  assert.deepEqual(pf.rows.map((r) => [r.row, r.qty, r.unit]), [["surface", 222.22, "sy"], ["paving", 24.69, "cy"], ["edge_forms", 60, "sfca"], ["subbase", 37.04, "cy"]]);
  assert.ok(pf.needs.some((n) => /tons per CY/.test(n)));
});
