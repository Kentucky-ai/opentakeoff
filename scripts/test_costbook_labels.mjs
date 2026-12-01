import assert from "node:assert/strict";
import { costItemLabel, singularLabel } from "../frontend/src/lib/costbookLabels.js";
const want = { items: "cost item", labor_classes: "labor class", crews: "crew", productivity: "productivity entry", equipment: "equipment rate", cost_codes: "cost code", taxes: "tax jurisdiction" };
for (const [k, v] of Object.entries(want)) assert.equal(singularLabel(k), v, k);
console.log("ok  costbook add-button labels");
// one price-list row imports a material and a labor item of the same name: the picker tells them apart
assert.equal(costItemLabel({ name: "Fictional shingles", category: "material", unit: "sq" }), "Fictional shingles · material · SQ");
assert.equal(costItemLabel({ name: "Fictional shingles", category: "labor", unit: "sq" }), "Fictional shingles · labor · SQ");
assert.equal(costItemLabel({ name: "Fictional lift", rate: 90, period: "day" }), "Fictional lift · equipment · per day");
assert.equal(costItemLabel({}), "(unnamed)");
console.log("ok  cost item picker labels");
