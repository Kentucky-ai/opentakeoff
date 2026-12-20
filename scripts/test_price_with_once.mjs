// "Price with" lists each price-list item once (live test 2026-12-14 #36: FL-1 under "Matches FL-1" and again under
// "Your price list") — lib/assemblies.js priceWithGroups.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { priceWithGroups } from "../frontend/src/lib/assemblies.js";

const list = [{ id: "a", code: "FL-1", name: "Carpet tile" }, { id: "b", name: "FL-1 sheet vinyl" }, { id: "c", code: "PT-1", name: "Paint" }, { id: "d", name: "FL-10 base" }];
const g = priceWithGroups(list, "FL-1");
assert.deepEqual(g.matches.map((x) => x.id), ["a", "b"], "named for the condition (FL-10 is not FL-1)");
assert.deepEqual(g.rest.map((x) => x.id), ["c", "d"], "the rest, without the matches");
const all = [...g.matches, ...g.rest].map((x) => x.id);
assert.equal(new Set(all).size, all.length, "no item twice");
assert.equal(all.length, list.length, "nothing dropped");
assert.deepEqual(priceWithGroups(list, "").matches, []);
assert.equal(priceWithGroups(list, "").rest.length, 4);
const src = readFileSync(new URL("../frontend/src/components/ConditionAssemblyPicker.jsx", import.meta.url), "utf8");
assert.match(src, /priceWithGroups\(listItems, condition\.finish_tag \|\| condition\.name\)/);
assert.match(src, /\.\.\.otherItems\.map\(/, "the price-list group lists the rest only");
console.log("price with once: ok");
