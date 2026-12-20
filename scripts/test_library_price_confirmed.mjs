// A $0.00 or sub-cent price is not a price until someone says it is (W9): the Library read "All priced" over items at
// $0.00 and $0.004. As an import asks ("Price is zero: It really is free", backend library_drop zero_price; "enter 0 only
// if intentionally free", costbook), the Library counts such a price only once it carries the "price confirmed" tag, the
// mark the import's own explicit 0 and the Library's "It really is free" / "The price is right" leave on the item.
import assert from "node:assert/strict";
import { CONFIRMED_TAG, needsConfirming, productRows } from "../frontend/src/lib/libraryItems.js";

const items = [
  { id: "a", name: "Fictional caulk", unit: "tube", unit_cost: 0, category: "material" },
  { id: "b", name: "Fictional screw", unit: "ea", unit_cost: 0.004, category: "material" },
  { id: "c", name: "Fictional tile", unit: "sf", unit_cost: 4.5, category: "material" },
  { id: "d", name: "Fictional cent part", unit: "ea", unit_cost: 0.01, category: "material" },
  { id: "e", name: "Fictional base", unit: "lf", unit_cost: 2, category: "material" },
  { id: "e-l", name: "Fictional base labor", unit: "lf", unit_cost: 0, category: "labor" },
];
const status = (tags = {}) => Object.fromEntries(productRows(items, { tags }).map((r) => [r.key, r.statuses]));

let s = status();
assert.ok(s.a.includes("needs"), "$0.00 is not priced without a confirmation");
assert.ok(s.b.includes("needs"), "a sub-cent price is not priced without a confirmation");
assert.ok(s.c.includes("priced"));
assert.ok(s.d.includes("priced"), "a cent is a price");
assert.ok(s.e.includes("labor_rate"), "a $0 labor twin is labor still to price");

s = status({ a: [CONFIRMED_TAG], b: [CONFIRMED_TAG], "e-l": [CONFIRMED_TAG] });
assert.ok(s.a.includes("priced"), "confirmed free is priced");
assert.ok(s.b.includes("priced"), "a confirmed sub-cent price is priced");
assert.ok(s.e.includes("priced"), "a confirmed free labor twin is priced");
// a confirmation on the material is not one on its labor (each item is confirmed on its own)
s = status({ e: [CONFIRMED_TAG] });
assert.ok(s.e.includes("labor_rate"));

// what the Library asks about before it saves a typed price
assert.equal(needsConfirming("0"), "free");
assert.equal(needsConfirming(0), "free");
assert.equal(needsConfirming("0.004"), "subcent");
assert.equal(needsConfirming("0.01"), null);
assert.equal(needsConfirming("12.5"), null);
assert.equal(needsConfirming(""), null, "a blank is no price, never a question");
console.log("library: $0 and sub-cent prices count only once confirmed");
