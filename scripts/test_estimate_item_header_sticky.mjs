// The Estimate's ITEM header sticks with the rest of the header row (tester 2026-12-15, item 11b: the group band
// covered ITEM). Every .set-table header cell sticks to the top of the scrolling grid; the estimate card's grid set the
// item column static (so nothing on the left sticks sideways, commit 51534822f) and that took the ITEM header out of the
// sticky header row too: it scrolled away under the group bands and lines while QTY … TOTAL stayed. The header cell
// sticks to the top again, opaque like its neighbours, and stays put sideways; the body's item cells stay static.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const css = readFileSync(new URL("../frontend/src/pages/project/workspace.css", import.meta.url), "utf8").replace(/\/\*[\s\S]*?\*\//g, "");
const set = readFileSync(new URL("../frontend/src/styles/set.css", import.meta.url), "utf8");
const rule = (sel) => {
  const hits = [...css.matchAll(/([^{}]+)\{([^{}]*)\}/g)].filter((m) => m[1].split(",").map((s) => s.trim()).includes(sel));
  return hits.map((m) => m[2]);
};
// the header row sticks to the top (the shared table style)
assert.match(set, /\.set-table th \{\s*position: sticky; top: var\(--set-table-top, 0\);/);
// the card's grid makes its item cells static…
assert.ok(rule(".es2-table th.eg-item-h").some((r) => /position: static/.test(r)));
// …and a later, more specific rule puts the ITEM header back in the sticky header row, opaque, above the lines
const head = rule(".es2-table thead th.eg-item-h");
assert.equal(head.length, 1, "one rule for the ITEM header");
assert.match(head[0], /position: sticky/);
assert.match(head[0], /top: var\(--set-table-top, 0\)/);
assert.match(head[0], /left: auto/, "nothing on the left sticks sideways");
assert.match(head[0], /z-index: 3/);
assert.match(head[0], /background: var\(--set-sheet\)/, "opaque like the other headers (.eg-table th)");
assert.ok(css.indexOf(".es2-table thead th.eg-item-h {") > css.indexOf(".es2-table td.eg-item, .es2-table th.eg-item-h"), "it comes after the static rule");
// the lines' item cells stay static (the item scrolls with the numbers)
assert.ok(!rule(".es2-table td.eg-item").some((r) => /position: sticky/.test(r)));
console.log("estimate ITEM header sticks ok");
