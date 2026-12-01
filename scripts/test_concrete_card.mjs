// The concrete trade card (concrete trade check 2026-11-21): slab CY with waste, rebar LF from spacing both ways plus lap
// (and weight from the bar size), edge forms from the perimeter, vapor retarder and finish SF, footing and pad volumes.
// Every expected number below is hand-figured from a fictional 60' x 40' slab, a 200 LF footing and four pads.
import test from "node:test";
import assert from "node:assert/strict";
import { concreteQuantities, matRebarLf, parseBarSize } from "../frontend/src/suites/trades/concreteMath.js";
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
