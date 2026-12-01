// A typed unit cost that cannot be right asks first; a line that dwarfs the rest of the bid is flagged.
// (e2e3 #56/#57: a click on a priced cell appended the typed figure — $1.85 → $129,510.85/sf — with no question,
// and the bid became $905M.)
import assert from "node:assert/strict";
import { priceSanity, outlierLines, rateCellText } from "../frontend/src/lib/estimateGrid.js";

// against the library price: more than 10× or under a tenth asks
const big = priceSanity({ value: 129510.85, library: 1.85, previous: 1.85, qty: 3675, total: 42501 });
assert.equal(big.kind, "ratio");
assert.equal(big.refSource, "library");
assert.ok(big.ratio > 70000);
assert.equal(priceSanity({ value: 0.15, library: 1.85 }).kind, "ratio", "under a tenth asks too");
assert.equal(priceSanity({ value: 18.5, library: 1.85 }), null, "exactly 10× is still a price someone means");
assert.equal(priceSanity({ value: 2.4, library: 1.85 }), null, "an ordinary change does not ask");
// no library price: against the price the line had
const prev = priceSanity({ value: 950, previous: 9.5 });
assert.equal(prev.kind, "ratio"); assert.equal(prev.refSource, "previous");
// a placeholder line (no reference): asks when the line alone makes the estimate more than 5× what it was
const jump = priceSanity({ value: 50000, qty: 4, lineAmount: 4, total: 40000 });
assert.equal(jump.kind, "jump");
assert.ok(jump.after > 5 * 40000);
assert.equal(priceSanity({ value: 210, qty: 4, lineAmount: 4, total: 40000 }), null, "a real drain price does not ask");
assert.equal(priceSanity({ value: 0, library: 1.85 }), null, "clearing / zero is handled elsewhere");
assert.equal(priceSanity({ value: 5, qty: 1, total: 0 }), null, "an empty estimate has nothing to compare");

// the outlier flag
const out = outlierLines([["a", 7479.55], ["b", 4043], ["c", 905_000_000]]);
assert.deepEqual([...out.keys()], ["c"]);
assert.ok(out.get("c") > 5);
assert.equal(outlierLines([["a", 100], ["b", 1000000]]).size, 0, "two lines are too few to call one an outlier");
assert.equal(outlierLines([["a", 100], ["b", 120], ["c", 300]]).size, 0, "an ordinary big line is not flagged");

// a four-digit unit cost prints with its separator (the column is sized for it in workspace.css)
assert.equal(rateCellText(1850), "1,850.00");
assert.equal(rateCellText(9999.9999), "9,999.9999");

console.log("estimate sanity: ok");
