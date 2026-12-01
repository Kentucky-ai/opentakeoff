// A trade card's "Add to estimate" rows can be priced from the cost list, the same items the condition's "Price with"
// offers (coordinator decision 2026-11-21, after the doors trade check: the glazing card figured 386.61 LF of window
// sealant but its rows reached the estimate unpriced, so the sealant could not be carried per window type).
import assert from "node:assert/strict";
import fs from "node:fs";
import { LEAVE_OUT, planRowWrites, rowPrice } from "../frontend/src/suites/trades/tradeSuites.js";

const items = [
  { id: "m-seal", code: "GL-SEAL", name: "Perimeter sealant fictional", unit: "LF", category: "material", unit_cost: 2.1 },
  { id: "l-seal", code: "GL-SEAL", name: "Perimeter sealant fictional labor", unit: "LF", category: "labor", unit_cost: 4.05 },
  { id: "m-w1", code: "W1", name: "Fixed window fictional", unit: "SF", category: "material", unit_cost: 104 },
];
const rows = [
  { row: "sealant", item: "Perimeter sealant", role: "material", unit: "lf", qty: 386.61, how: "2 beads x 193.34 LF" },
  { row: "lites", item: "Glass lites", role: "material", unit: "ea", qty: 7, how: "1 x 1 per frame x 7" },
];
const cond = { id: "c", finish_tag: "W1", buildup: [] };

// 1. no picks: rows written unpriced, exactly as before
const bare = planRowWrites(cond, "glazing", "glazing_takeoff", rows);
assert.equal(bare.add.length, 2);
assert.ok(bare.add.every((r) => !r.cost_item_ref));
assert.deepEqual(bare.mismatched, []);

// 2. the sealant row picked: it carries the item, and the item's labor twin comes as its own row at the same quantity
const priced = planRowWrites(cond, "glazing", "glazing_takeoff", rows, { picks: { sealant: "m-seal" }, items });
const seal = priced.add.find((r) => r.source.row === "sealant");
const labor = priced.add.find((r) => r.source.row === "sealant:labor");
assert.equal(seal.cost_item_ref, "m-seal"); assert.equal(seal.cost_category, "material");
assert.ok(labor, "the labor twin is written");
assert.deepEqual([labor.role, labor.cost_item_ref, labor.cost_category, labor.manual_qty, labor.unit], ["labor", "l-seal", "labor", 386.61, "lf"]);
assert.ok(!priced.add.find((r) => r.source.row === "lites").cost_item_ref, "an unpicked row stays unpriced");

// 3. written once, the same picks and quantities are up to date; the labor twin is not "no longer figured"
const keyed = priced.add.map((r, i) => ({ ...r, key: `k${i}` }));
const again = planRowWrites({ ...cond, buildup: keyed }, "glazing", "glazing_takeoff", rows, { picks: { sealant: "m-seal" }, items });
assert.deepEqual([again.add.length, again.update.length, again.stale.length], [0, 0, 0]);
assert.equal(again.same.length, 3);

// 4. a new quantity moves both the row and its labor
const more = planRowWrites({ ...cond, buildup: keyed }, "glazing", "glazing_takeoff", [{ ...rows[0], qty: 400 }, rows[1]], { picks: { sealant: "m-seal" }, items });
assert.deepEqual(more.update.map((u) => [keyed.find((k) => k.key === u.key).source.row, u.patch.manual_qty]), [["sealant", 400], ["sealant:labor", 400]]);

// 5. picking a row already written unpriced prices it (an update, not a second row)
const unpricedKeyed = bare.add.map((r, i) => ({ ...r, key: `u${i}` }));
const later = planRowWrites({ ...cond, buildup: unpricedKeyed }, "glazing", "glazing_takeoff", rows, { picks: { sealant: "m-seal" }, items });
assert.deepEqual(later.update.map((u) => u.patch.cost_item_ref), ["m-seal"]);
assert.equal(later.add.length, 1); assert.equal(later.add[0].source.row, "sealant:labor");

// 6. a pick in the wrong unit is named, never applied
const wrong = planRowWrites(cond, "glazing", "glazing_takeoff", rows, { picks: { sealant: "m-w1" }, items });
assert.match(wrong.mismatched[0].why, /W1 is priced per SF; "Perimeter sealant" is figured in LF: not applied/);
assert.ok(!wrong.add.find((r) => r.source.row === "sealant").cost_item_ref);
assert.equal(rowPrice(rows[0], "nope", items), null);

// 7. a row left out is neither written nor called stale; the others go on as picked
const leave = planRowWrites(cond, "glazing", "glazing_takeoff", rows, { picks: { sealant: "m-seal", lites: LEAVE_OUT }, items });
assert.deepEqual(leave.left, ["lites"]);
assert.deepEqual(leave.add.map((r) => r.source.row).sort(), ["sealant", "sealant:labor"]);
const leftAgain = planRowWrites({ ...cond, buildup: leave.add.map((r, i) => ({ ...r, key: `l${i}` })) }, "glazing", "glazing_takeoff", rows,
  { picks: { sealant: "m-seal", lites: LEAVE_OUT }, items });
assert.deepEqual([leftAgain.add.length, leftAgain.update.length, leftAgain.stale.length], [0, 0, 0]);

// 8. the card offers the picker on each row, with "Leave out of the estimate"
const card = fs.readFileSync(new URL("../frontend/src/suites/trades/TradeQuantities.jsx", import.meta.url), "utf8");
assert.match(card, /name=\{`trade-price-\$\{r\.row\}`\}/);
assert.match(card, /<option value=\{LEAVE_OUT\}>\{tx\("Leave out of the estimate"\)\}<\/option>/);
console.log("trade row pricing: ok");
