// A condition named by a bare code reads with its plain name, from the words it already carries (retest 2026-12-16: the
// drawing hint read "Lvt · Area" / "Ceramic · Area", and the rail listed LVT, CPT, CT, GWB with nothing saying what they are).
import fs from "node:fs";
import assert from "node:assert/strict";
import { conditionPlainName, codeSubtitle, sentence } from "../frontend/src/lib/conditionName.js";

assert.equal(conditionPlainName({ finish_tag: "LVT", flooring_type: "lvt", trade: null }), "Luxury vinyl tile", "LVT's letters, never \"Lvt\"");
assert.equal(conditionPlainName({ finish_tag: "CPT" }), "Carpet");
assert.equal(conditionPlainName({ finish_tag: "CT", trade: "ceramic" }), "Ceramic tile", "the tag says more than the trade");
assert.equal(conditionPlainName({ finish_tag: "GWB", trade: "drywall" }), "Gypsum board");
assert.equal(conditionPlainName({ finish_tag: "LVP", schedule_row: { text: "Finish legend · LUXURY VINYL PLANK" } }), "Luxury vinyl plank",
  "the legend's words, in sentence case, without the legend's own name");
assert.equal(conditionPlainName({ finish_tag: "PT-1", trade: "paint", buildup: [{ item: "Primer", role: "primer" }, { item: "Eggshell latex paint", role: "finish" }] }),
  "Eggshell latex paint", "the main build-up item, never its primer");
assert.equal(conditionPlainName({ finish_tag: "X-9", trade: "doors_windows" }), "Doors & windows", "else the trade, in words");
assert.equal(conditionPlainName({ finish_tag: "ZZ", flooring_type: "carpet_tile" }), "Carpet tile");
assert.equal(sentence("lvt"), "Lvt");   // the helper only cases; code words are spelled out before it
assert.equal(codeSubtitle({ finish_tag: "LVT", flooring_type: "lvt" }), "Luxury vinyl tile", "a bare code gets its name beside it");
assert.equal(codeSubtitle({ finish_tag: "Flex duct", trade: "hvac" }), "", "a tag already in words gets none");

const src = fs.readFileSync(new URL("../frontend/src/pages/TakeoffCanvas.jsx", import.meta.url), "utf8");
assert(!/kind\[0\]\.toUpperCase\(\)\}\$\{kind\.slice\(1\)\}/.test(src), "the hint no longer capitalises a code word (\"Lvt\")");
assert(/conditionPlainName\(aCond\)/.test(src), "the drawing hint names the active condition in words");
assert(/codeSubtitle\(c\)/.test(src), "the rail row shows a bare code's name beside it");
console.log("condition plain name: ok");
