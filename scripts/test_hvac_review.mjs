import assert from "node:assert/strict";
import { checkFailed } from "../frontend/src/lib/modelCheck.js";
import { freeModelSheets, modelRunWords } from "../frontend/src/lib/takeoffPrice.js";
import { stampPayloadEpoch, payloadIsStale } from "../frontend/src/lib/payloadEpoch.js";
import { computeShapeMetrics } from "../frontend/src/lib/shapeMetrics.js";

const retry = checkFailed({detail: {message: "Try again later."}}, "fallback");
assert.equal(retry.state, "not_started");
assert.equal(retry.check_failed, true);
assert.ok(retry.message.startsWith("Try again later."));
assert.equal(freeModelSheets({}), null);
const free = freeModelSheets({ first_model_sheets: { granted: 3, left: 2 } });
assert.equal(modelRunWords(4, free), "1 sheet · free");
assert.ok(modelRunWords(null, null).includes("No price"));
const queued = stampPayloadEpoch({base_rev: 1}, 5);
assert.equal(payloadIsStale(queued, 5), false);
assert.equal(payloadIsStale(queued, 6), true);
console.log("HVAC lookup, price and queued save checks passed");
const metrics = (factor) => computeShapeMetrics({
  measure_role: "linear", verts_norm: [[0, 0], [.3, .4]],
  origin: { hvac: { length_factor: factor } },
}, { w: 100, h: 100 }, .1, {}).perimeter_lf;
assert.equal(metrics(1.4), 7);
assert.equal(metrics(1000), 5);
assert.equal(metrics(undefined), 5);
console.log("HVAC flex and fallback metrics passed");
