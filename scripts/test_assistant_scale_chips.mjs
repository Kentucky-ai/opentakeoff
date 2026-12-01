import assert from "node:assert/strict";
import { scaleChipOffers } from "../frontend/src/lib/assistantTurns.js";

// Live 2026-11-07 (Office Building): "Yes, use 1/4" = 1'-0"" and "Set the A261A scale" only sent their words.
const Q = `1/4" = 1'-0"`;
const offers = [{ sheet_id: "set.pdf#14", sheet: "A461A", label: Q }, { sheet_id: "set.pdf#13", sheet: "A261A", label: Q }];
assert.deepEqual(scaleChipOffers(`Yes, use ${Q}`, offers).map((o) => o.sheet), ["A461A", "A261A"]);
assert.deepEqual(scaleChipOffers("Set the A261A scale", offers).map((o) => o.sheet), ["A261A"]);
assert.deepEqual(scaleChipOffers("Scale confirmed on A461A — run it", offers).map((o) => o.sheet), ["A461A"]);
assert.deepEqual(scaleChipOffers(`Use 1/8" = 1'-0"`, offers), []);            // another scale
assert.deepEqual(scaleChipOffers("Open the scale on this sheet", offers), []);  // opens, sets nothing
assert.deepEqual(scaleChipOffers("Is 1/4 right?", offers), []);                 // a question
assert.deepEqual(scaleChipOffers("No, that's the wrong scale", offers), []);
assert.deepEqual(scaleChipOffers("Keep all 9 shapes", offers), []);             // not about the scale
assert.deepEqual(scaleChipOffers(`Yes, use ${Q}`, []), []);                     // no button: the words go to the chat
console.log("assistant scale chips ok");
