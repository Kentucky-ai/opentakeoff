// Live test #62: "Fill from the plans" said "Nothing to fill: every field the plans state is already here" while every
// field was empty (the plans had stated nothing). The toast is judged against the fields as they are after the fill.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { fillFromPlansMessage } from "../frontend/src/lib/clientReadiness.js";

const empty = { address: "", architect: "", building_owner: "", plan_date: "" };
let m = fillFromPlansMessage({ filled: [], candidates: {}, current: empty });
assert.doesNotMatch(m.text, /already here/, "empty fields are never 'already here'");
assert.equal(m.text, "The plans don't state the jobsite address, architect, building owner and date of the plans under a label we can read: type them in.");
m = fillFromPlansMessage({ filled: [], candidates: {}, current: { ...empty, address: "12 Sample Way", architect: "Example Architects", plan_date: "2026-10-01" } });
assert.equal(m.text, "The plans don't state the building owner under a label we can read: type it in.");
m = fillFromPlansMessage({ filled: [], candidates: {}, current: { address: "a", architect: "b", building_owner: "c", plan_date: "d" } });
assert.match(m.text, /already here/, "only when every field holds a value");
m = fillFromPlansMessage({ filled: ["architect", "address"], candidates: {}, current: empty });
assert.equal(m.tone, "positive"); assert.equal(m.text, "Filled 2 fields from the plans.");
m = fillFromPlansMessage({ filled: [], candidates: { address: { value: "x" } }, current: empty });
assert.match(m.text, /not under a clear label/);
const bid = readFileSync(new URL("../frontend/src/pages/project/BidTab.jsx", import.meta.url), "utf8");
assert.match(bid, /const said = fillFromPlansMessage\(out\)/);
console.log("fill from plans message: ok");
