// Node tests for the canvas's zoom buttons at the zoom limits (frontend/src/lib/zoomLimits.js): Zoom in is off at the
// deepest zoom and Zoom out at the farthest, so a press that would do nothing is not offered (P3 polish).
// Run: node scripts/test_zoom_limits.mjs — exits non-zero on any failure.
import assert from "node:assert/strict";
import { zoomLimits } from "../frontend/src/lib/zoomLimits.js";

const MIN = 0.03, MAX = 32;
assert.deepEqual(zoomLimits(1, MIN, MAX), { canIn: true, canOut: true });
assert.deepEqual(zoomLimits(MAX, MIN, MAX), { canIn: false, canOut: true });
assert.deepEqual(zoomLimits(MIN, MIN, MAX), { canIn: true, canOut: false });
// a scale clamped through floating-point steps (×1.25 / ×0.8) still reads as at the limit
assert.deepEqual(zoomLimits(MAX * (1 - 1e-12), MIN, MAX), { canIn: false, canOut: true });
assert.deepEqual(zoomLimits(MIN * (1 + 1e-12), MIN, MAX), { canIn: true, canOut: false });
// one step short of a limit is still a step
assert.equal(zoomLimits(MAX / 1.25, MIN, MAX).canIn, true);
assert.equal(zoomLimits(MIN / 0.8, MIN, MAX).canOut, true);
// no scale yet (no sheet): both stay as they were
assert.deepEqual(zoomLimits(undefined, MIN, MAX), { canIn: true, canOut: true });
console.log("zoom limits: ok");
