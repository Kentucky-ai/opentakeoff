// Library "Needs you": a priced item whose labor waits for a rate needs a labor rate, not a price (tester 2026-12-15,
// fictional): a price book of 26 doors, each with its price and install hours, read "26 to price" after Accept. The
// hours become each door's labor twin, unpriced until a labor class or rate is chosen (offered, never applied by itself),
// and lib/libraryItems.js rowStatuses called any row with an unpriced twin "needs". It is "labor_rate" now, and the
// title block says "26 need a labor rate".
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { DEFAULT_VIEWS, STATUS_LABEL, filterRows, productRows, rowStatuses } from "../frontend/src/lib/libraryItems.js";

const door = (i) => ({ id: `m${i}`, code: `DR-HM-30${70 + i}`, name: `Fictional hollow metal door ${i}`, unit: "ea", unit_cost: 400 + i, category: "material" });
const twin = (i) => ({ id: `l${i}`, code: `DR-HM-30${70 + i}`, name: `Fictional hollow metal door ${i}`, unit: "ea", unit_cost: null, hours_per_unit: 1.5, category: "labor" });
const items = [];
for (let i = 0; i < 26; i++) items.push(door(i), twin(i));
items.push({ id: "np", name: "Fictional closer", unit: "ea", unit_cost: null, category: "material" });
items.push({ id: "ok", name: "Fictional hinge", unit: "ea", unit_cost: 12, category: "material" });
const rows = productRows(items);
assert.equal(rows.length, 28, "one row per product: a door and its labor twin are one row");
const by = (status) => rows.filter((r) => r.statuses.includes(status)).length;
assert.equal(by("needs"), 1, "only the closer, with no price at all, is to price");
assert.equal(by("labor_rate"), 26, "the 26 doors need a labor rate");
assert.equal(by("priced"), 1, "a door waiting for its rate is not called priced either");
assert.deepEqual(rows.find((r) => r.key === "np").statuses, ["needs"]);
assert.ok(rowStatuses({ primary: door(1), labor: { ...twin(1), hour_rate: 90 }, tags: [] }).includes("priced"));
assert.deepEqual(rowStatuses({ primary: { ...door(1), unit_cost: null }, labor: twin(1), tags: [] }), ["needs"]);
assert.ok(STATUS_LABEL.labor_rate);
assert.deepEqual(DEFAULT_VIEWS.find((v) => v.id === "labor_rate")?.facets, { status: ["labor_rate"] });
assert.equal(filterRows(rows, { facets: { status: ["labor_rate"] } }).length, 26);

const page = readFileSync(new URL("../frontend/src/pages/Library.jsx", import.meta.url), "utf8");
assert.match(page, /const rates = products \? products\.filter\(\(r\) => r\.statuses\.includes\("labor_rate"\)/);
assert.match(page, /needs \? tx\("\{\{n\}\} to price", \{ n: needs \}\) : rates \? rateWords\(rates\)/);
assert.match(page, /tx\("\{\{n\}\} need a labor rate"/);

console.log("library labor rate status: ok");
