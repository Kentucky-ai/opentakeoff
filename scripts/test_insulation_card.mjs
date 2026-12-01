// The Insulation card: the JS math twins backend suites/trade_math.insulation_quantities (the same figures the Python test
// pins), R-value and thickness ride in the row text, and a missing height / pitch / thickness is named inline, nothing guessed.
import test from "node:test";
import assert from "node:assert/strict";
import { insulationQuantities, insulationRows } from "../frontend/src/suites/trades/insulationMath.js";
import { conditionSuite, figureCondition, insulationKind, invalidInputs } from "../frontend/src/suites/trades/tradeSuites.js";

test("math: the figures the backend test pins", () => {
  const b = insulationQuantities({ kind: "wall_batt", lf: 100, height_ft: 9, openings_sf: 21, r_value: 13, thickness_in: 3.5, waste_pct: 5 });
  assert.deepEqual([b.gross_sf, b.net_sf, b.order_sf, b.needs.length], [900, 879, 922.95, 0]);
  const r = insulationQuantities({ kind: "roof_board", area_sf: 9155.212593, openings_sf: 23.60325, pitch: 4, r_value: 26, thickness_in: 4 });
  assert.equal(r.net_sf, 9625.56);
  const s = insulationQuantities({ kind: "spray_foam", area_sf: 1995.86, thickness_in: 3, r_value: 19.8, waste_pct: 12 });
  assert.deepEqual([s.board_feet, s.order_board_feet], [5987.58, 6706.09]);
  assert.deepEqual(insulationQuantities({ kind: "wall_batt", lf: 100 }).needs, ["wall height (typed, or the wall type's)"]);
  assert.deepEqual(insulationQuantities({ kind: "roof_board", area_sf: 10 }).needs, ["pitch (rise per 12)"]);
});

test("rows carry thickness and R-value in the item text, install at the net SF", () => {
  const q = insulationQuantities({ kind: "roof_board", area_sf: 1000, pitch: 4, r_value: 26, thickness_in: 4 });
  const by = Object.fromEntries(insulationRows(q).map((r) => [r.row, r]));
  assert.equal(by.material.item, "Rigid roof insulation board (4 in, R-26)");
  assert.equal(by.material.qty, q.order_sf); assert.equal(by.install.role, "labor"); assert.equal(by.install.qty, q.net_sf);
});

const roof = { id: "r", finish_tag: "RI-1", trade: "insulation", measure_kind: "area", multiplier: 1 };
const shapes = [
  { id: "a", condition_id: "r", measure_role: "floor_area", computed: { area_sf: 9155.212593 } },
  { id: "d", condition_id: "r", measure_role: "deduct", computed: { area_sf: 23.60325 } },
];
test("the card: a roof with no pitch asks for it, with the pitch it figures and names the missing R-value", () => {
  assert.equal(conditionSuite(roof), "insulation");
  assert.equal(insulationKind(roof), "roof_board");
  const none = figureCondition(roof, [roof], shapes, {});
  assert.equal(none.rows.length, 0); assert.match(none.needs.join(" "), /Roof pitch/);
  const got = figureCondition(roof, [roof], shapes, { pitch: "4/12", thickness_in: "4", waste_pct: "10" });
  assert.equal(got.quantities.net_sf, 9625.56); assert.equal(got.rows[0].qty, 10588.12);
  assert.match(got.needs.join(" "), /No R-value typed/);
  const full = figureCondition(roof, [roof], shapes, { pitch: "4/12", thickness_in: "4", waste_pct: "10", r_value: "26" });
  assert.deepEqual(full.needs, []); assert.equal(full.rows[0].item, "Rigid roof insulation board (4 in, R-26)");
});

test("the card: wall batts need a run and a height; a bad R-value is refused as a sentence", () => {
  const batt = { id: "b", finish_tag: "INS-BATT", trade: "insulation", measure_kind: "linear" };
  const run = [{ id: "l", condition_id: "b", measure_role: "linear", computed: { perimeter_lf: 120 } }];
  assert.match(figureCondition(batt, [batt], [], {}).needs[0], /no measured wall run/);
  assert.match(figureCondition(batt, [batt], run, {}).needs[0], /Wall height/);
  const ok = figureCondition(batt, [batt], run, { height_ft: "10", r_value: "13", thickness_in: "3.5", waste_pct: "5" });
  assert.equal(ok.quantities.net_sf, 1200); assert.equal(ok.rows[0].qty, 1260);
  assert.match(invalidInputs({ r_value: "-5" })[0], /R-value/);
  assert.match(figureCondition(batt, [batt], run, { height_ft: "0" }).needs[0], /Wall height/);
});

test("spray foam writes two priced rows; board feet stay a figure, never an unpriced row", () => {
  const q = insulationQuantities({ kind: "spray_foam", area_sf: 1995.86, thickness_in: 3, r_value: 19.8 });
  assert.deepEqual(insulationRows(q).map((r) => r.row), ["material", "install"]);
  assert.ok(q.order_board_feet > 0);
});

test("slope never counts twice: a pitch plus a condition multiplier figures nothing and says so; at 1 it figures", () => {
  const twice = { ...roof, multiplier: 1.0541 };
  const got = figureCondition(twice, [twice], shapes, { pitch: "4/12", thickness_in: "4", r_value: "26", waste_pct: "10" });
  assert.equal(got.rows.length, 0); assert.equal(got.multiplierConflict, 1.0541);
  assert.match(got.needs.join(" "), /×1\.0541 multiplier, so slope would count twice/);
  const fixed = figureCondition({ ...twice, multiplier: 1 }, [twice], shapes, { pitch: "4/12", thickness_in: "4", r_value: "26", waste_pct: "10" });
  assert.equal(fixed.quantities.net_sf, 9625.56); assert.equal(fixed.multiplierConflict, undefined);
  // a flat roof / batts / foam with a multiplier is the estimator's own (no pitch factor to double)
  const spray = { id: "s", finish_tag: "INS-SPRAY", trade: "insulation", measure_kind: "area", multiplier: 2 };
  const sp = figureCondition(spray, [spray], [{ id: "x", condition_id: "s", measure_role: "floor_area", computed: { area_sf: 100 } }], { thickness_in: "3", r_value: "20", waste_pct: "0" });
  assert.equal(sp.quantities.net_sf, 200);
});
