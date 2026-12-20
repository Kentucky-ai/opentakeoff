// Live test 2026-12-15 (item 33): the bid total carried the UNASSIGNED FLOOR lines while readiness said they never print.
// One rule now (backend pricing.is_unassigned_tag): floor with no finish is in no total and no proposal, blocks the bid as
// unassigned, and is never also counted "without a price": the Bid total card and the readiness check read it the same way.
import assert from "node:assert/strict";
import { amountGaps, lineAmountGap } from "../frontend/src/lib/estimateGrid.js";
import { bidTotalState } from "../frontend/src/lib/projectWorkspace.js";

const held = { id: "u", finish_tag: "UNASSIGNED FLOOR", role: "finish", qty: 323, unit_price: null, extended: null, matched_by: "unassigned", unassigned: true };
const priced = { id: "t", finish_tag: "TL1", role: "finish", qty: 640, unit_price: 3, extended: 1920, matched_by: "override" };
assert.equal(lineAmountGap(held), null, "held floor is not a line without a price");
assert.deepEqual(amountGaps([held, priced]), { noPrice: 0, noQty: 0, noOwner: 0 });
const state = bidTotalState({ totals: { bid_total: 2500 }, lines: [held, priced] });
assert.equal(state.unpriced, 0);
assert.equal(state.state, "priced", "the total and the readiness check agree: nothing unpriced (the unassigned block stands apart)");
assert.equal(lineAmountGap({ ...held, unassigned: false, matched_by: "unmatched" }), "no_price", "a real unpriced line still is one");
console.log("unassigned total ok");
