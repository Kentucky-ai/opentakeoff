// Framing wall math (#613): the JS twin of backend suites/trade_math.framing_wall_quantities, pinned to the same cases as
// backend/tests/test_framing_wall_math.py.
import test from "node:test";
import assert from "node:assert/strict";
import { framingWallQuantities } from "../frontend/src/suites/trades/framingMath.js";

const WALL = { length_ft: 40, height_ft: 8, spacing_in: 16, plates: 3, corners: 0, openings: 1, studs_per_opening: 2,
  sheet_width_ft: 4, sheet_height_ft: 8 };

test("A: a 40 ft wall sheathed over its opening is 33 studs, 120 LF of plate and 10 sheets", () => {
  assert.deepEqual(framingWallQuantities({ ...WALL, sheathe_over_openings: true }), {
    length_ft: 40, height_ft: 8, spacing_in: 16,
    studs: { common: 31, corners: 0, studs_per_corner: null, corner_studs: 0,
      openings: 1, studs_per_opening: 2, opening_studs: 2, total: 33 },
    plates: { count: 3, lf: 120 },
    sheathing: { gross_sf: 320, opening_area_sf: null, net_sf: 320, sheathe_over_openings: true,
      sheet_width_ft: 4, sheet_height_ft: 8, sheet_sf: 32, sheets: 10 },
    not_figured: ["waste", "cripples", "headers", "buy list"],
  });
});

test("B: the same wall less a 21 SF rough opening is still 10 sheets", () => {
  const q = framingWallQuantities({ ...WALL, opening_area_sf: 21 });
  assert.equal(q.studs.total, 33);
  assert.equal(q.plates.lf, 120);
  assert.deepEqual([q.sheathing.net_sf, q.sheathing.sheets], [299, 10]);
});

test("C: a missing spacing refuses and names it", () => {
  assert.throws(() => framingWallQuantities({ ...WALL, spacing_in: undefined, sheathe_over_openings: true }),
    { message: "spacing_in is required" });
});

test("D: two openings are 9 sheets subtracted and 10 sheathed over", () => {
  const cut = framingWallQuantities({ ...WALL, openings: 2, opening_area_sf: 42 });
  const over = framingWallQuantities({ ...WALL, openings: 2, opening_area_sf: 42, sheathe_over_openings: true });
  assert.equal(cut.studs.total, 35);
  assert.equal(over.studs.total, 35);
  assert.deepEqual([cut.sheathing.net_sf, cut.sheathing.sheets], [278, 9]);
  assert.deepEqual([over.sheathing.net_sf, over.sheathing.sheets], [320, 10]);
});

test("E: openings without studs_per_opening refuse and name it", () => {
  assert.throws(() => framingWallQuantities({ ...WALL, studs_per_opening: undefined, sheathe_over_openings: true }),
    { message: "studs_per_opening is required" });
});
