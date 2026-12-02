// The concrete trade card (concrete trade check 2026-11-21): slab CY with waste, rebar LF from spacing both ways plus lap
// (and weight from the bar size), edge forms from the perimeter, vapor retarder and finish SF, footing and pad volumes.
// Every expected number below is hand-figured from a fictional 60' x 40' slab, a 200 LF footing and four pads.
import test from "node:test";
import assert from "node:assert/strict";
import { concreteMetric, concreteQuantities, lapPctFromSplice, matRebarLf, parseBarSize } from "../frontend/src/suites/trades/concreteMath.js";
import { conditionSuite, figureCondition, planRowWrites, invalidInputs, concreteRows } from "../frontend/src/suites/trades/tradeSuites.js";

test("bar sizes read from #4, 4, No. 5; nothing else", () => {
  assert.equal(parseBarSize("#4"), 4); assert.equal(parseBarSize(" 5 "), 5); assert.equal(parseBarSize("No. 6"), 6);
  assert.equal(parseBarSize("#2"), null); assert.equal(parseBarSize("4M"), null); assert.equal(parseBarSize(""), null);
});

test("mat rebar on a rectangle is (H/s + 1)·W + (W/s + 1)·H", () => {
  // 60 x 40 at 12" each way: (40+1)·60 + (60+1)·40 = 2,460 + 2,440 = 4,900 LF
  assert.equal(matRebarLf({ area_sf: 2400, perimeter_lf: 200, spacing_x_in: 12, spacing_y_in: 12 }).lf, 4900);
  // at 18" x 12": 2400/1.5 + 2400/1 + 100 = 1,600 + 2,400 + 100 = 4,100
  assert.equal(matRebarLf({ area_sf: 2400, perimeter_lf: 200, spacing_x_in: 18, spacing_y_in: 12 }).lf, 4100);
});

test("a 4-inch slab: CY with waste, rebar with lap and weight, forms, vapor retarder, finish", () => {
  const q = concreteQuantities({ kind: "slab", area_sf: 2400, perimeter_lf: 200, thickness_in: 4, waste_pct: 5,
    bar_size: "#4", spacing_x_in: 12, spacing_y_in: 12, lap_pct: 10 });
  assert.equal(q.net_cy, 29.63);                 // 2,400 x 4/12 = 800 CF / 27
  assert.equal(q.order_cy, 31.11);               // x 1.05
  assert.equal(q.rebar.lf, 5390);                // 4,900 + 10% lap
  assert.equal(q.rebar.lb, 3600.52);             // 5,390 x 0.668 lb/ft (#4)
  assert.equal(q.edge_forms_lf, 200); assert.equal(q.vapor_retarder_sf, 2400); assert.equal(q.finish_sf, 2400);
});

test("a continuous footing and counted pads", () => {
  const f = concreteQuantities({ kind: "footing", run_lf: 200, width_in: 24, depth_in: 12, waste_pct: 0, bars: 3, bar_size: "#5", lap_pct: 0 });
  assert.equal(f.net_cy, 14.815); assert.equal(f.forms_sfca, 404); assert.match(f.forms_rule, /both faces.*ends/);   // 2 x 200 x 1 ft + 2 ends x 2 ft x 1 ft assert.equal(f.rebar.lf, 600); assert.equal(f.rebar.lb, 625.8);
  const p = concreteQuantities({ kind: "pad", count: 4, length_ft: 4, width_ft: 4, depth_ft: 1.5, waste_pct: 0 });
  assert.equal(p.net_cy, 3.556); assert.equal(p.forms_sfca, 96); assert.equal(p.rebar, undefined);   // no spacing: no rebar
});

const slab = { id: "s", finish_tag: "SOG-4", trade: "concrete", measure_kind: "volume", params: { depth_ft: 4 / 12 }, buildup: [] };
const shapes = [{ id: "a", condition_id: "s", measure_role: "floor_area", computed: { area_sf: 2400, perimeter_lf: 200 } },
  { id: "pit", condition_id: "s", measure_role: "deduct", computed: { area_sf: 48, perimeter_lf: 28 } }];

test("the card figures a concrete condition from the canvas: a deduct shape is cut out of the area and left out of the edge", () => {
  assert.equal(conditionSuite(slab), "concrete");
  assert.equal(conditionSuite({ finish_tag: "GRC-020" }), null);     // a trade-less tag is no suite's
  assert.equal(conditionSuite({ finish_tag: "CPT-1", trade: "flooring" }), null);
  // pours only: a concrete accessory measured on its own (vapor retarder area, edge-form run) is its own row, no card
  assert.equal(conditionSuite({ finish_tag: "GRC-020", trade: "concrete", measure_kind: "area" }), null);
  assert.equal(conditionSuite({ finish_tag: "EDGE", trade: "concrete", measure_kind: "linear" }), null);
  assert.equal(conditionSuite({ finish_tag: "F1", trade: "concrete", measure_kind: "count" }), "concrete");
  const fig = figureCondition(slab, [slab], shapes, { waste_pct: 5, bar_size: "#4", spacing_x_in: 12, spacing_y_in: 12, lap_pct: 10 });
  assert.equal(fig.kind, "slab");
  const by = Object.fromEntries(fig.rows.map((r) => [r.row, r]));
  assert.equal(by.concrete.qty, 30.49);          // 2,352 SF x 4/12 / 27 = 29.04 x 1.05
  assert.equal(by.concrete.unit, "cy");
  assert.equal(by.edge_forms.qty, 200); assert.equal(by.vapor_retarder.qty, 2352); assert.equal(by.finish.qty, 2352);
  assert.equal(by.rebar.qty, 5284.4);            // (2,352 x 2 + 100) x 1.10
  assert.equal(fig.facts[0], "Rebar weight: 3529.98 lb (#4 at 0.668 lb/ft)");   // 5,284.4 x 0.668
  assert.deepEqual(fig.needs, []);
});

test("nothing is figured from a missing input; it is named", () => {
  const bare = { ...slab, params: {} };
  const fig = figureCondition(bare, [bare], shapes, {});
  assert.equal(fig.rows.length, 0); assert.match(fig.needs[0], /thickness/i);
  const noWaste = figureCondition(slab, [slab], shapes, {});
  assert.ok(noWaste.needs.some((n) => /waste/.test(n)));
  assert.ok(!noWaste.rows.some((r) => r.row === "rebar"));        // no spacing: no rebar row
  assert.ok(invalidInputs({ spacing_x_in: "0" }).length && invalidInputs({ lap_pct: "-5" }).length && invalidInputs({ bars: "2.5" }).length);
  const pads = { id: "p", finish_tag: "FTG-1", trade: "concrete", measure_kind: "count", buildup: [] };
  const counted = [{ id: "c1", condition_id: "p", measure_role: "count", computed: { count: 4 } }];
  const pf = figureCondition(pads, [pads], counted, {});
  assert.equal(pf.kind, "pad"); assert.match(pf.needs[0], /length, width and depth/);
});

test("the rows reach the estimate once, and never beside the condition's own ready-mix row", () => {
  const fig = figureCondition(slab, [slab], shapes, { waste_pct: 5 });
  const first = planRowWrites(slab, "concrete", "concrete_card", fig.rows);
  assert.deepEqual(first.add.map((r) => r.source.row), ["concrete", "edge_forms", "vapor_retarder", "finish"]);
  const applied = { ...slab, buildup: first.add.map((r, i) => ({ ...r, key: `k${i}` })) };
  const again = planRowWrites(applied, "concrete", "concrete_card", fig.rows);
  assert.equal(again.add.length, 0); assert.equal(again.same.length, 4);
  // held only by a PRICED concrete item, and it says so (coordinator 2026-11-21); an unpriced placeholder holds nothing
  const own = { ...slab, buildup: [{ key: "rm", item: "Fictional ready-mix 3000 psi", role: "finish", cost_item_ref: "item-1" }] };
  const held = planRowWrites(own, "concrete", "concrete_card", fig.rows);
  assert.ok(held.held.some((h) => h.row === "concrete" && /^Priced by Fictional ready-mix 3000 psi/.test(h.why)) && !held.add.some((r) => r.source.row === "concrete"));
  const placeholder = { ...slab, buildup: [{ key: "rm", item: "Concrete", role: "finish" }] };
  const open = planRowWrites(placeholder, "concrete", "concrete_card", fig.rows);
  assert.ok(open.add.some((r) => r.source.row === "concrete") && !open.held.length);
});

test("a footing strip drawn as an area (ring with a hole): ready-mix is proposed and both faces are formed; a pad on all four sides", () => {
  // outer 100 x 50 ft ring (perimeter 300), inner 98 x 48 ft hole (perimeter 292), 2 ft deep: strip 1 ft wide
  const area = 100 * 50 - 98 * 48;                                    // 296 SF
  const q = concreteQuantities({ kind: "placement", area_sf: area, perimeter_lf: 300, form_perimeter_lf: 300 + 292, thickness_in: 24, waste_pct: 5 });
  assert.equal(q.net_cy, 21.926);                                     // 296 x 2 / 27
  assert.equal(q.order_cy, 23.02);
  assert.equal(q.forms_sfca, 1184);                                   // (300 + 292) x 2 ft: both faces
  assert.match(q.forms_rule, /both faces/);
  const rows = concreteRows(q);
  assert.deepEqual(rows.map((r) => r.row), ["concrete", "forms"]);    // the ready-mix row is there: it was 0 and dropped before
  assert.match(rows[1].how, /both faces/);
  const pad = concreteQuantities({ kind: "placement", area_sf: 24, perimeter_lf: 20, form_perimeter_lf: 20, thickness_in: 24, waste_pct: 0 });
  assert.equal(pad.forms_sfca, 40); assert.equal(pad.net_cy, 1.778);   // 20 LF x 2 ft: all four sides
  assert.equal(concreteQuantities({ kind: "slab", area_sf: 100, perimeter_lf: 40, thickness_in: 6 }).forms_rule, "one face (the slab edge)");
});

// ── what OpenTakeoff #662 (concrete_takeoff, Asish Kumar) adds: cast walls, splice laps, welded wire, base course, metric ──
test("a cast-in-place wall: face x thickness, both faces formed, bars each way on its curtains (the #662 example)", () => {
  const w = concreteQuantities({ kind: "wall", area_sf: 160, perimeter_lf: 56, rebar_perimeter_lf: 56, thickness_in: 8, waste_pct: 0,
    bar_size: "#5", spacing_x_in: 18, spacing_y_in: 18, lap_pct: 0 });
  assert.equal(w.net_cy, 3.951);                 // 20 x 8 ft x 8/12 = 106.67 CF / 27 (#662: 3.95)
  assert.equal(w.forms_sfca, 320);               // both faces (#662: 320)
  assert.equal(w.rebar.lf, 241.33);              // 160 / 1.5 x 2 = 213.33 (#662's count) + one edge bar per side 2 x (20 + 8) / 2
  assert.equal(w.rebar.lb, 251.71);              // 241.33 x 1.043
  const two = concreteQuantities({ kind: "wall", area_sf: 160, perimeter_lf: 56, rebar_perimeter_lf: 56, thickness_in: 8, spacing_x_in: 18, spacing_y_in: 18, curtains: 2 });
  assert.equal(two.rebar.lf, 482.66);             // two curtains: 2 x 241.33
  assert.deepEqual(concreteRows(w).map((r) => r.row), ["concrete", "rebar", "forms"]);
  assert.match(concreteRows(w)[2].how, /^2 × 160 SF face: both faces/);
});

test("splice laps on a bar length, welded wire, base course, edge form contact, metric (the #662 slab)", () => {
  assert.equal(Math.round(lapPctFromSplice(24, 20) * 100) / 100, 11.11);     // 20 / (20 - 2) - 1
  assert.throws(() => lapPctFromSplice(240, 20), /not shorter/);
  const q = concreteQuantities({ kind: "slab", area_sf: 1000, perimeter_lf: 130, thickness_in: 5, waste_pct: 5, bar_size: "#4",
    spacing_x_in: 12, spacing_y_in: 12, lap_in: 24, mesh_roll_width_ft: 5, mesh_lap_in: 6, base_depth_in: 4 });
  assert.equal(q.net_cy, 15.432); assert.equal(q.order_cy, 16.2);           // #662: 15.43 / 16.2
  assert.equal(q.rebar.lf, 2294.44);             // (2000 + 65 edge bars) x 20 / 18 (#662 without edge bars: 2222.22)
  assert.equal(q.rebar.pieces, 115);
  assert.equal(q.mesh_sf, 1111.11);              // 1000 x 5 / 4.5 (#662: 1111.11)
  assert.equal(q.base_cy, 12.35);                // 1000 x 4/12 / 27 (#662: 12.35)
  assert.equal(q.edge_form_sfca, 54.17);         // 130 x 5/12 (#662: 54.17)
  const m = concreteMetric(q);
  assert.equal(m.order_m3, 12.39); assert.equal(m.rebar_kg, Math.round(q.rebar.lb * 0.45359237 * 100) / 100);
  const rows = concreteRows(q);
  assert.deepEqual(rows.map((r) => r.row), ["concrete", "rebar", "edge_forms", "vapor_retarder", "finish", "mesh", "base"]);
  assert.match(rows[1].how, /24 in splices on 20 ft bars/);
  assert.throws(() => concreteQuantities({ kind: "slab", area_sf: 100, perimeter_lf: 40, thickness_in: 5, mesh_roll_width_ft: 0.4, mesh_lap_in: 6 }), /wider than its side lap/);
});

test("the card: a C-WALL condition is a wall; runs need a height; nothing is guessed", () => {
  const cw = { id: "cw", finish_tag: "C-WALL-1", trade: "concrete", measure_kind: "volume", buildup: [] };
  const surf = [{ id: "s", condition_id: "cw", measure_role: "surface_area", height_ft: 8, computed: { area_sf: 160, perimeter_lf: 20 } }];
  const fig = figureCondition(cw, [cw], surf, { thickness_in: "8", waste_pct: "0", bar_size: "#5", spacing_x_in: "18", spacing_y_in: "18", lap_pct: "0" });
  assert.equal(fig.kind, "wall"); assert.equal(fig.rows.find((r) => r.row === "forms").qty, 320); assert.equal(fig.rows.find((r) => r.row === "rebar").qty, 241.33);
  assert.match(figureCondition(cw, [cw], surf, {}).needs[0], /Wall thickness/);
  const runs = [{ id: "r", condition_id: "cw", measure_role: "linear", computed: { perimeter_lf: 20 } }];
  assert.match(figureCondition(cw, [cw], runs, { thickness_in: "8" }).needs[0], /wall height/);
  assert.equal(figureCondition(cw, [cw], runs, { thickness_in: "8", height_ft: "8", waste_pct: "0" }).quantities.net_cy, 3.951);
  const slab2 = figureCondition(slab, [slab], shapes, { waste_pct: "5", mesh_roll_width_ft: "5" });
  assert.ok(slab2.needs.some((n) => /roll width and the side lap/.test(n)) && !slab2.rows.some((r) => r.row === "mesh"));
  const split = figureCondition(slab, [slab], shapes, { waste_pct: "5", spacing_x_in: "12", spacing_y_in: "12", lap_in: "24", lap_pct: "10" });
  assert.ok(split.needs.some((n) => /splice is used/.test(n)) && split.needs.some((n) => /20 ft bars carried/.test(n)));
  assert.match(figureCondition(slab, [slab], shapes, { lap_in: "240", spacing_x_in: "12", spacing_y_in: "12", stock_ft: "20" }).needs[0], /not shorter/);
  assert.ok(invalidInputs({ curtains: "3" }).length && invalidInputs({ base_depth_in: "0" }).length);
  const metric = figureCondition(slab, [slab], shapes, { waste_pct: "5" }, { metric: true });
  assert.ok(metric.facts.some((f) => /^Metric: 22\.2 m³ net/.test(f)), metric.facts.join(" | "));
});

test("a C-WALL drawn as a plan footprint keeps its placement: never formed as a face", () => {
  const cw = { id: "cf", finish_tag: "C-WALL-9", trade: "concrete", measure_kind: "volume", params: { depth_ft: 8 }, buildup: [] };
  const plan = [{ id: "p", condition_id: "cf", measure_role: "floor_area", computed: { area_sf: 20 * (8 / 12), perimeter_lf: 2 * (20 + 8 / 12) } }];
  const fig = figureCondition(cw, [cw], plan, { waste_pct: "0" });
  assert.equal(fig.kind, "placement"); assert.equal(fig.quantities.net_cy, 3.951);   // 20 ft x 8 in footprint x 8 ft
  assert.equal(fig.quantities.forms_sfca, 330.67);                                    // 41.33 LF of edge x 8 ft: both faces and ends
});
