// Live test 2026-12-15 (item 10g): the "Free to start" popover (components/FreebiesChip.jsx) said a free AI takeoff run
// finds "doors, windows, walls or floors" and left HVAC out. The line is named from the added-models data now
// (lib/takeoffPrice.freeRunModelsLine over DRAWING_MODELS, the ids hooks/useKentuckyExtensions.js reads).
import assert from "node:assert/strict";
import fs from "node:fs";
import { DRAWING_MODELS, freeRunModelsLine } from "../frontend/src/lib/takeoffPrice.js";

assert.ok(DRAWING_MODELS.includes("hvac"));
assert.ok(DRAWING_MODELS.includes("sprinklers"));
assert.equal(freeRunModelsLine({ loaded: false }), "One sheet each: doors, windows, walls, floors, HVAC ductwork, or fire sprinklers found for you.");
assert.equal(freeRunModelsLine({ loaded: true, doors: true, hvac: true }), "One sheet each: doors or HVAC ductwork found for you.",
  "the models the company added");
assert.equal(freeRunModelsLine({ loaded: true }), freeRunModelsLine(null), "nothing added yet: every model");
const chip = fs.readFileSync(new URL("../frontend/src/components/FreebiesChip.jsx", import.meta.url), "utf8");
assert.match(chip, /freebiesRows\(\{ pages, runs, questions: qs \}, added\)/);
assert.doesNotMatch(chip, /walls or floors found for you/);
const hook = fs.readFileSync(new URL("../frontend/src/hooks/useKentuckyExtensions.js", import.meta.url), "utf8");
assert.match(hook, /for \(const id of DRAWING_MODELS\)/, "one list of models, the hook's and the popover's");
console.log("free models line ok");

// the chip's short words agree with the count (retest 2026-12-16: "Free · 1 AI takeoffs")
import { freebiesRows } from "../frontend/src/lib/takeoffPrice.js";
const short = (c) => freebiesRows(c).map((r) => `${r[0]} ${r[3]}`).join(" · ");
assert.equal(short({ pages: 1, runs: 1, questions: 1 }), "1 page · 1 AI takeoff · 1 question");
assert.equal(short({ pages: 20, runs: 2, questions: 5 }), "20 pages · 2 AI takeoffs · 5 questions");
assert.equal(short({ runs: 0, questions: 3 }), "3 questions", "a used-up part is left out");
assert.match(freebiesRows({ runs: 1 }, { loaded: true, hvac: true })[0][2], /HVAC ductwork/);
console.log("freebies chip words ok");
