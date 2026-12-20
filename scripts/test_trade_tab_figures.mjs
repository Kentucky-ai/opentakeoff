// A trade tab's figures (tester report W8 on 90d2dcfa9): on the Flooring tab the card's foot read the whole bid's
// subtotal and line count, and the Add-ons group's header (grouped by condition) totalled every trade's add-ons. On a
// trade tab both are that trade's: its lines, priced as the grid prints them; All trades keeps the whole bid.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { linesSubtotal, tabRows } from "../frontend/src/lib/estimateGrid.js";

const rows = [
  { id: "a", package_id: "flooring" }, { id: "b", package_id: "flooring" }, { id: "c", package_id: "paint" },
  { id: "d", package_id: "flooring" },
];
const amounts = new Map([["a", { amount: 10.105 }], ["b", { amount: 0.1 }], ["c", { amount: 500 }], ["d", { amount: null }]]);
assert.deepEqual(tabRows(rows, "flooring").map((r) => r.id), ["a", "b", "d"]);
assert.equal(tabRows(rows, ""), rows, "All trades: every line");
assert.equal(linesSubtotal(tabRows(rows, "flooring"), amounts), 10.21, "each line to the cent, then added");
assert.equal(linesSubtotal(rows, amounts), 510.21);
assert.equal(linesSubtotal([], amounts), 0);

const src = readFileSync(new URL("../frontend/src/components/EstimateWorkbench.jsx", import.meta.url), "utf8");
assert.match(src, /const tabbed = useMemo\(\(\) => tabRows\(view\.rows, filters\.packageId\)/, "the tab's own lines");
assert.match(src, /const wholeGroups = useMemo\(\(\) => new Map\(groupRows\(tabbed,/, "a group's header totals the tab's lines");
const foot = src.slice(src.indexOf('<footer className="es2-foot"'), src.indexOf("</footer>"));
assert.ok(foot.includes("plural(tabbed.length") && !foot.includes("view.rows.length"), "the foot counts the tab's lines");
assert.ok(foot.includes("linesSubtotal(tabbed, recon.lines)"), "the foot adds the tab's lines");
console.log("trade tab figures: ok");
