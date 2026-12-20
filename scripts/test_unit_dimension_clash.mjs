// Pass 2 landscaping: a build-up row priced in a volume or weight unit (ton, CY, gal, lb) off an area, length or count
// basis, with no coverage, used to read the SF as that unit: 18,800 SF of asphalt "per ton" was 18,800 tons. The row now
// flags (no quantity) until it has a coverage (SF per ton) or a volume basis. Twin: backend/tests/test_unit_dimension_clash.py
import assert from "node:assert/strict";
import { buildupRowQty } from "../frontend/src/lib/totals.js";

const ctx = { sf: 18800, cy: 174.074, lf: 600, ea: 34 };
const q = (row) => buildupRowQty(row, ctx);
assert.equal(q({ unit: "ton", basis: "area_sf" }).qty, null, "tons off SF, no coverage");
assert.equal(q({ unit: "Tons", basis: "volume_cy" }).qty, null, "tons off CY, no density");
assert.equal(q({ unit: "cy", basis: "area_sf" }).qty, null, "CY off SF, no depth");
assert.equal(q({ unit: "gal", basis: "perimeter_lf" }).qty, null);
assert.equal(q({ unit: "lb", basis: "count" }).qty, null);
// still priced: a coverage states how it converts; a volume basis is a volume; SY, SQ and CF convert as before
assert.equal(q({ unit: "ton", basis: "area_sf", coverage: 72.7272727 }).qty, 259);
assert.equal(q({ unit: "cy", basis: "volume_cy" }).qty, 174.07);
assert.equal(q({ unit: "cf", basis: "volume_cy" }).qty, 4700);
assert.equal(q({ unit: "sy", basis: "area_sf" }).qty, 2088.89);
assert.equal(q({ unit: "sf", basis: "area_sf" }).qty, 18800);
assert.equal(q({ unit: "lf", basis: "perimeter_lf" }).qty, 600);
console.log("unit dimension clash ok");

assert.equal(q({unit:'lf',basis:'area_sf'}).qty, null);
assert.equal(q({unit:'sf',basis:'perimeter_lf'}).qty, null);
assert.equal(q({unit:'lf',basis:'area_sf',coverage:100}).qty,188);
