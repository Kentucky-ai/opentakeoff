// Pins and the 1–9 keys (tester W14): with one condition pinned, the rail showed two "1" badges (the pin's palette place
// and the first unpinned condition's list place) and keys 2–9 did nothing (they read only the palette). One numbering:
// the pinned conditions first, in palette order, then every other condition in list order; the keys follow it.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { hotkeyOrder, hotkeyNumber, hotkeyCondition } from "../frontend/src/lib/conditionHotkeys.js";

const conds = ["a", "b", "c", "d"].map((id) => ({ id }));
assert.deepEqual(hotkeyOrder(conds, []), ["a", "b", "c", "d"], "nothing pinned: list order");
assert.deepEqual(hotkeyOrder(conds, ["c"]), ["c", "a", "b", "d"], "the pin first, then the rest");
assert.deepEqual(hotkeyOrder(conds, ["gone", "d", "d", "b"]), ["d", "b", "a", "c"], "a stale or repeated pin is skipped");
const nums = conds.map((c) => hotkeyNumber(conds, ["c"], c.id));
assert.deepEqual(nums, [2, 3, 1, 4]);
assert.equal(new Set(nums).size, nums.length, "no two rows share a number");
assert.equal(hotkeyCondition(conds, ["c"], 1), "c");
assert.equal(hotkeyCondition(conds, ["c"], 2), "a", "key 2 works with one pin");
assert.equal(hotkeyCondition(conds, ["c"], 4), "d");
assert.equal(hotkeyCondition(conds, ["c"], 5), null);
const many = Array.from({ length: 12 }, (_, i) => ({ id: `k${i}` }));
assert.equal(hotkeyNumber(many, [], "k11"), 12, "every row carries its number");
assert.equal(hotkeyCondition(many, [], 10), null, "only 1–9 are keys");

// the canvas rail, the Takeoffs panel and the keys all read it
const canvas = readFileSync(new URL("../frontend/src/pages/TakeoffCanvas.jsx", import.meta.url), "latin1");
assert.ok(canvas.includes("hotkeyCondition(conditions, palette, n)"), "the 1–9 keys follow the one numbering");
assert.ok(canvas.includes("hotkeyNumber(conditions, palette, c.id)"), "the rail's badge is the one numbering");
const panel = readFileSync(new URL("../frontend/src/components/TakeoffsPanel.jsx", import.meta.url), "utf8");
assert.ok(panel.includes("hotkeyNumber(conditions, palette, c.id)"), "the Takeoffs panel's badge is the one numbering");
console.log("condition hotkeys: ok");
