// The trade card's inputs are one set per condition (frontend/src/suites/trades/tradeInputs.js): the card shows in the
// Conditions panel and the Takeoffs panel at once, and the two read different bays x rows (220.08 vs 228.78 SF of glass).
import assert from "node:assert/strict";
import { setTradeInput, subscribeTradeInputs, tradeInputs } from "../frontend/src/suites/trades/tradeInputs.js";
import { figureCondition } from "../frontend/src/suites/trades/tradeSuites.js";

let heard = 0;
const off = subscribeTradeInputs(() => { heard += 1; });
setTradeInput("gl", "grid", { f1: { bays: "4", rows: "2" } });
assert.equal(heard, 1, "every card of the condition is told");
assert.deepEqual(tradeInputs("gl").grid, { f1: { bays: "4", rows: "2" } });   // what the other card reads
assert.deepEqual(tradeInputs("other"), {});
off();
// both cards figure the same glass from the shared inputs: a 24 x 10 ft frame, 4 x 2 lites, 2" sightline -> 220.08 SF
const cond = { id: "gl", finish_tag: "GL-1", trade: "glazing", measure_kind: "area" };
const ring = [[0, 0], [24, 0], [24, 10], [0, 10]];
const shape = { id: "f1", condition_id: "gl", measure_role: "floor_area", sheet_id: "s", verts_norm: ring };
const fig = (inputs) => figureCondition(cond, [cond], [shape], inputs, { ringFt: (s) => ring });
const a = fig(tradeInputs("gl")), b = fig(tradeInputs("gl"));
assert.equal(a.quantities.glass_sf, b.quantities.glass_sf);
assert.equal(Math.round(a.quantities.glass_sf * 100) / 100, 220.08);
console.log("trade inputs shared ok");
