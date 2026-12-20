// Setup sheets, Cost data's "Skip for now" (W19): Continue without prices jumped from Cost data straight to Labor, past
// Conditions, while Back from Labor lands on Conditions. Skipping goes on to the next sheet the flow has (Conditions, which
// says what it needs and goes on), as Back comes back to it; and Conditions mentions sample prices only where the
// workspace offers them (a demo setting: a real company never sees "add sample prices").
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { costDataNext, nextSheet, prevSheet } from "../frontend/src/lib/setupModel.js";

assert.equal(costDataNext("import"), "import");
assert.equal(costDataNext("sample"), "conditions");
assert.equal(costDataNext("skip"), "conditions", "skipping prices does not jump past Conditions");
assert.equal(prevSheet("labor"), "conditions", "Back from Labor is Conditions");
assert.equal(nextSheet("conditions"), "labor");

const src = (p) => readFileSync(new URL(`../frontend/src/${p}`, import.meta.url), "utf8");
const cost = src("pages/Setup/CostDataSheet.jsx");
assert.doesNotMatch(cost, /to: "labor"/, "no sheet-skipping jump left");
assert.match(cost, /flow\.done\("cost_data", \{ to: costDataNext\(path\) \}\)/);
const cond = src("pages/Setup/ConditionsSheet.jsx");
assert.match(cond, /v\?\.demo_samples \? tx\("Conditions are made from your priced items\. Import your price list or add sample prices first\."\)\s*: tx\("Conditions are made from your priced items\. Import your price list first\."\)/,
  "sample prices are named only where they exist");
console.log("setup skip prices: ok");
