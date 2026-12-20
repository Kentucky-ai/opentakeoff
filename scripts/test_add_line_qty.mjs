// Estimate › Add line: a blank quantity stays blank (R10, fictional): it used to be saved as 1 and priced. The line
// then reads "needs a quantity" (backend pricing.py prices nothing on it); a lump sum is one of it.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { addLineQty, isLumpSum } from "../frontend/src/lib/estimateGrid.js";

assert.equal(addLineQty(""), null, "blank: no quantity");
assert.equal(addLineQty("   "), null);
assert.equal(addLineQty(undefined), null);
assert.equal(addLineQty("12"), 12);
assert.equal(addLineQty("1,250.5"), 1250.5);
assert.equal(addLineQty("0"), 0, "a typed 0 is a quantity");
assert.equal(isLumpSum("ls"), true);
assert.equal(isLumpSum("LS"), true);
assert.equal(isLumpSum("ea"), false);
assert.equal(isLumpSum("sf"), false);

const ed = readFileSync(new URL("../frontend/src/components/EstimateAddLine.jsx", import.meta.url), "utf8");
assert.ok(!/qty: qty \?\? 1/.test(ed), "the add row never saves a blank quantity as 1");
assert.match(ed, /qty: addLineQty\(f\.qty, num\)/, "the add row saves the quantity typed, or none");
console.log("add line qty: ok");
