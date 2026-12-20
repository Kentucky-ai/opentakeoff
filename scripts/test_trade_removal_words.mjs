// Removing a trade (tester report W8 on 90d2dcfa9): the confirm said "Its scope moves to By others", but the server
// refuses a trade that still holds takeoff or estimate lines (backend/project_scope.py update) and nothing ever moved to
// By others. The confirm now says what happens: the tools are hidden, and a trade with lines stays until they go; the
// refusal says the same.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const chips = readFileSync(new URL("../frontend/src/components/TradeChips.jsx", import.meta.url), "utf8");
assert.ok(!chips.includes("moves to By others"), "the confirm never promises a move that does not happen");
assert.match(chips, /tx\("Its takeoff tools are hidden\. A trade that still holds takeoff or estimate lines stays in this bid until they are removed\."\)/);
const detail = readFileSync(new URL("../frontend/src/pages/ProjectDetail.jsx", import.meta.url), "utf8");
assert.match(detail, /cannot be removed or reassigned/, "the server's refusal is recognised");
assert.match(detail, /That trade has saved takeoff or estimate lines, so it stays in this bid\. Remove those first\./);
console.log("trade removal words: ok");
