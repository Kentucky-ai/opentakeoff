// node scripts/test_fill_from_scope.mjs — Proposal › Inclusions › "Fill from the scope" works from the field's current
// text (tester 2026-12-15: after the textarea was cleared it said "Every scope item is already on the list", comparing
// with the list as last saved). Fictional scope only.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { fillFromText } from "../frontend/src/lib/proposalScope.js";

let n = 0;
const model = {
  inclusions: ["Sampleco Field Grey 12x24 tile", "Example Mills Quiet Grid carpet"],   // the list as last saved
  scope_items: [
    { id: "t", finish_tag: "TL1", flooring_type: "tile" },
    { id: "c", finish_tag: "CPT1", flooring_type: "carpet" },
    { id: "u", finish_tag: "UNASSIGNED FLOOR" },
  ],
  finish_schedule: [
    { tag: "TL1", manufacturer: "Sampleco", product: "Field Grey", size: "12x24" },
    { tag: "CPT1", manufacturer: "Example Mills", product: "Quiet Grid" },
  ],
};
const scope = ["Sampleco Field Grey 12x24 tile", "Example Mills Quiet Grid carpet"];

// 1. the field was cleared: every scope line is added back, whatever the saved list still says
const cleared = fillFromText("", model);
assert.equal(cleared.unchanged, false, "a cleared field is never 'already on the list'"); n++;
assert.deepEqual(cleared.add, scope); n++;
assert.deepEqual(cleared.list, scope); n++;
assert.deepEqual(cleared.typed, [], "Undo puts the field back as it was: empty"); n++;
assert.equal(fillFromText("  \n \n", model).unchanged, false, "blank lines are an empty field"); n++;

// 2. the field holds everything: nothing to add
const full = fillFromText(scope.join("\n"), model);
assert.equal(full.unchanged, true); n++;
assert.deepEqual(full.add, []); n++;

// 3. an edited field: its own lines stay first, in its order; only what it lacks is added (case-insensitive)
const edited = fillFromText("Our own line\nexample mills quiet grid carpet", model);
assert.deepEqual(edited.add, ["Sampleco Field Grey 12x24 tile"]); n++;
assert.deepEqual(edited.list, ["Our own line", "example mills quiet grid carpet", "Sampleco Field Grey 12x24 tile"]); n++;

// 4. a line for the takeoff's holding tag goes (it never prints), so the fill changes the list even with nothing to add
const held = fillFromText([...scope, "UNASSIGNED FLOOR — 323 SF"].join("\n"), model);
assert.deepEqual(held.list, scope); n++;
assert.equal(held.unchanged, false); n++;
assert.equal(held.unassigned, 1); n++;

// 5. the page reads the field's text, never the saved list, and the fill's save supersedes a typed one still waiting
const bid = readFileSync(new URL("../frontend/src/pages/project/BidTab.jsx", import.meta.url), "utf8");
const fill = bid.slice(bid.indexOf("async function fillFromScope"), bid.indexOf("async function mergeStandards"));
assert.match(fill, /const text = el \? el\.value : \(model\?\.inclusions \|\| \[\]\)\.join\("\\n"\);/); n++;
assert.match(fill, /fillFromText\(text, model, priced\)/, "with the priced lines, whose schedule words name a schedule condition"); n++;
assert.doesNotMatch(fill, /model\?\.inclusions \|\| \[\]\)\.filter/, "never the saved list's lines"); n++;
assert.match(fill, /saves\.current\.cancel\("inclusions"\)/); n++;
assert.match(fill, /saveList\("inclusions", was\.join\("\\n"\)\)/, "Undo restores the field's own text"); n++;
assert.match(bid, /const inclField = \(\) => \(typeof document !== "undefined" \? document\.getElementById\("pp-incl"\) : null\);/); n++;
assert.match(bid, /<DraftTextarea id="pp-incl"[^\n]*legacyKey=\{`incl-\$\{inclFill\}-/, "the field restarts on what the fill saved"); n++;

console.log(`fill from scope: ${n} checks passed`);
