// Live test 2026-12-15 (item 35b): the Estimate's chip read "100% priced" while 8 of 10 lines had no labor. The chip now
// says what is priced and the labor still missing (lib/estimateGrid.laborShare / pricedShareWords).
import assert from "node:assert/strict";
import fs from "node:fs";
import { laborShare, pricedShare, pricedShareWords } from "../frontend/src/lib/estimateGrid.js";

const mat = (i) => ({ id: `m${i}`, scope_item_ref: `s${i}`, role: "finish", qty: 10, unit_price: 2, extended: 20, matched_by: "library" });
const lab = (i, extended = 15) => ({ id: `l${i}`, scope_item_ref: `s${i}`, role: "labor", cost_category: "labor", qty: 10, unit_price: extended / 10, extended, matched_by: "library" });
const rows = [...Array.from({ length: 10 }, (_, i) => mat(i)), lab(0), lab(1), lab(2, 0)];
assert.equal(pricedShare(rows).pct, 100, "every line that needs a price has one");
assert.deepEqual(laborShare(rows), { laborMissing: 8, material: 10 }, "a labor line at $0 is no labor cost");
assert.equal(pricedShareWords(pricedShare(rows), laborShare(rows)), "100% priced · labor missing on 8 of 10 material lines");
assert.equal(pricedShareWords(pricedShare([mat(0), lab(0)]), laborShare([mat(0), lab(0)])), "100% priced");
assert.equal(laborShare([{ ...mat(0), installed: true }]).laborMissing, 0, "an installed price carries its labor");
assert.equal(laborShare([mat(0), { ...lab(0, 0), matched_by: "override" }]).laborMissing, 0, "a $0 labor the person typed is their price");
const wb = fs.readFileSync(new URL("../frontend/src/components/EstimateWorkbench.jsx", import.meta.url), "utf8");
assert.match(wb, /pricedShareWords\(share, labor\)/);
console.log("priced share labor ok");
