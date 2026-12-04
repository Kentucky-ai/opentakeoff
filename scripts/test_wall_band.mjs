// node scripts/test_wall_band.mjs — a wall run's band: two faces a thickness apart, mitred at bends, a closed body ring
import assert from "node:assert/strict";
import { wallBand, offsetPolyline } from "../frontend/src/lib/wallBand.js";

const near = (a, b) => assert.ok(Math.abs(a - b) < 1e-6, `${a} != ${b}`);
const b = wallBand([[0, 0], [100, 0]], 8);
assert.equal(b.left.length, 2); near(b.left[0][1], 4); near(b.right[1][1], -4);
assert.equal(b.body.length, 4);
const l = offsetPolyline([[0, 0], [100, 0], [100, 100]], -4);
near(l[1][0], 104); near(l[1][1], -4);
const r = offsetPolyline([[0, 0], [100, 0], [100, 100]], 4);
near(r[1][0], 96); near(r[1][1], 4);
const h = offsetPolyline([[0, 0], [100, 0], [0, 1]], 4);
assert.ok(h.every(([x, y]) => Math.abs(x) < 120 && Math.abs(y) < 20));
assert.equal(wallBand([[0, 0]], 8), null); assert.equal(wallBand([[0, 0], [1, 0]], 0), null);
console.log("wall band: ok");
