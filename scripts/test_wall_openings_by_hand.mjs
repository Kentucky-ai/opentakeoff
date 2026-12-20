// A painted wall run takes its door and window openings out by hand: the selected wall's "openings" field writes
// origin.derived.openings_sf (the same field the AI wall-finish takeoff writes) and the wall's SF drops by it on every
// recompute (trade check 2026-11-21: a 3'×7' door could not be deducted from a 9' wall without an account).
import fs from "node:fs";
import assert from "node:assert/strict";
import { computeShapeMetrics, parseOpenings } from "../frontend/src/lib/shapeMetrics.js";
const dims = { w: 1000, h: 1000 }, upp = 0.1;                          // 1 px = 0.1 ft
const cond = { id: "p1", finish_tag: "PT-1", trade: "paint", height_ft: 9 };
const wall = { measure_role: "surface_area", condition_id: "p1", height_ft: 9, verts_norm: [[0.1, 0.5], [0.5, 0.5]] };   // 40 ft
assert.equal(Math.round(computeShapeMetrics(wall, dims, upp, cond).area_sf * 100) / 100, 360);
const less = computeShapeMetrics({ ...wall, origin: { derived: { openings_sf: 21, openings_by: "hand" } } }, dims, upp, cond);
assert.equal(Math.round(less.area_sf * 100) / 100, 339, "360 SF less one 3'×7' door");
assert.equal(Math.round(less.wall_sf * 100) / 100, 360, "the gross stays beside the net");
const src = fs.readFileSync(new URL("../frontend/src/pages/TakeoffCanvas.jsx", import.meta.url), "utf8");
assert(/aria-label=\{tx\("Openings deducted from the selected wall"\)\}/.test(src), "the selected wall offers the field");
// a wall's openings go on origin.derived.openings_sf; a run's through runOriginWithOpenings (origin.openings, never
// origin.derived on an ordinary run: that marked it derived and dropped its rise / drop — test_run_openings_keep_legs.mjs)
assert(/openings_sf: v, openings_by: "hand", openings_text/.test(src) && /if \(linear\) origin = runOriginWithOpenings\(selShape, parsed\.lf, text\);/.test(src),
  "it writes origin.derived.openings_sf (a wall) or the run's openings (a run)");
assert(/aria-label=\{tx\("Openings deducted from the selected run"\)\}/.test(src), "a selected linear run offers the same field");
// typed the way an estimator says it: W x H, a count, several kinds, or plain SF
assert.equal(parseOpenings("3x7").sf, 21);
assert.equal(parseOpenings("2@3x7").sf, 42);
assert.equal(parseOpenings("3 × 7 × 2").sf, 42);
assert.equal(parseOpenings("4x5 + 2@3x7").sf, 62);
assert.equal(parseOpenings("42").sf, 42);
assert.equal(parseOpenings("").sf, 0);
assert.equal(parseOpenings("door"), null, "nonsense is refused, not read as 0");
// the same model on a linear run — "base minus doors": each term is a width in LF (coordination 2026-11-21)
assert.equal(parseOpenings("3", { linear: true }).lf, 3);
assert.equal(parseOpenings("2@3", { linear: true }).lf, 6);
assert.equal(parseOpenings("2@3x7", { linear: true }).lf, 6, "a door size: its width comes off a base");
assert.equal(parseOpenings("3 + 2.67", { linear: true }).lf, 5.67);
assert.equal(parseOpenings("2@3x7").lf, 6, "a wall's openings report their widths too");
assert.equal(parseOpenings("2@3", { linear: false }), null, "a width alone is not an area on a wall");
assert.equal(parseOpenings("door", { linear: true }), null);
const base = { measure_role: "linear", condition_id: "p1", verts_norm: [[0.1, 0.5], [0.5, 0.5]] };   // 40 LF
assert.equal(Math.round(computeShapeMetrics({ ...base, origin: { derived: { openings_lf: 6, openings_by: "hand" } } }, dims, upp, cond).perimeter_lf * 100) / 100, 34, "40 LF of base less two 3' doors");
assert.equal(Math.round(computeShapeMetrics({ ...base, origin: { openings: { lf: 6, text: "2@3", by: "hand" } } }, dims, upp, cond).perimeter_lf * 100) / 100, 34, "typed on the run itself");
console.log("wall openings by hand: ok");
