// Live test 2026-12-15 (item 35b): the totals bar said "2 lines have no quantity" while the list it opens showed 4 lines
// marked "Needs quantity" (two of them had no price either, and were counted as "without a price"). The count and the
// line status now read the same test (lib/estimateGrid.lineAmountGap checks the quantity first, as lineStatus does).
import assert from "node:assert/strict";
import { amountGaps, lineAmountGap, lineStatus, needWords } from "../frontend/src/lib/estimateGrid.js";

const rows = [
  { id: "a", role: "finish", qty: null, needs_qty: true, unit_price: 3, extended: null, matched_by: "library" },
  { id: "b", role: "finish", qty: 0, unit_price: 3, extended: 0, matched_by: "library" },
  { id: "c", role: "labor", qty: null, needs_qty: true, unit_price: null, extended: null, matched_by: "unmatched" },
  { id: "d", role: "finish", qty: 0, unit_price: null, extended: null, matched_by: "unmatched" },
  { id: "e", role: "finish", qty: 10, unit_price: null, extended: null, matched_by: "unmatched" },
  { id: "f", role: "finish", qty: 10, unit_price: 2, extended: 20, matched_by: "library" },
];
const needsQty = rows.filter((r) => lineStatus(r).label === "Needs quantity").length;
const gaps = amountGaps(rows);
assert.equal(needsQty, 4);
assert.equal(gaps.noQty, needsQty, "the count is the lines the list marks Needs quantity");
assert.equal(gaps.noPrice, rows.filter((r) => lineStatus(r).label === "Needs price").length);
assert.equal(lineAmountGap(rows[2]), "no_qty", "no price and no quantity: it needs its quantity first");
assert.equal(needWords(gaps.noPrice, gaps.noQty), "1 line still needs a price · 4 lines have no quantity");
console.log("no quantity count ok");
