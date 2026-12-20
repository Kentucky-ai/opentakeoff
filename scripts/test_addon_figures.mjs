// Estimate add-on lines (live test 2026-12-16): letters or "1e9" typed in an add-on's quantity or unit cost reached the
// save as NaN (sent as null) and erased the saved figure; "0" typed into an empty unit cost was never saved and the cell
// went blank (it compared equal to Number(null) = 0). Both are refused or committed the way takeoff lines already are.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { cellCommits, addonFigureOk } from "../frontend/src/lib/estimateGrid.js";

// a figure typed into an empty cell is new, 0 included
assert.equal(cellCommits(0, null), true);
assert.equal(cellCommits(0, undefined), true);
assert.equal(cellCommits(0, ""), true);
assert.equal(cellCommits(5, null), true);
// the same figure is no change; another figure is
assert.equal(cellCommits(5, 5), false);
assert.equal(cellCommits(0, 0), false);
assert.equal(cellCommits(4, 5), true);
// blank against a figure clears it; blank against blank is nothing
assert.equal(cellCommits(null, 5), true);
assert.equal(cellCommits(null, null), false);
// letters / overflow go to the handler, which refuses them
assert.equal(cellCommits(NaN, 5), true);
assert.equal(cellCommits(Infinity, 5), true);

assert.equal(addonFigureOk(null), true);
assert.equal(addonFigureOk(0), true);
assert.equal(addonFigureOk(12.5), true);
assert.equal(addonFigureOk(NaN), false);
assert.equal(addonFigureOk(Infinity), false);

// the wiring: the grid cell commits by cellCommits; both add-on handlers refuse a bad figure before anything is sent
const src = readFileSync(new URL("../frontend/src/components/EstimateWorkbench.jsx", import.meta.url), "utf8");
assert.match(src, /if \(cellCommits\(v, value\)\) onCommit\(v, e\.target\);/);
const rate = src.slice(src.indexOf("async function commitAddonRate"), src.indexOf("const isAddonLine"));
assert.ok(rate.indexOf("addonFigureOk(v)") > -1 && rate.indexOf("addonFigureOk(v)") < rate.indexOf("commitAddon("),
  "the unit cost is checked before it is saved");
assert.match(rate, /refuseAddonFigure\(row, "rate", el, rateCellText\(row\.unit_price\), v\)/, "the saved price is put back in the cell");
const qty = src.slice(src.indexOf('refuseAddonFigure(row, "qty"') - 120, src.indexOf('commitAddon(addonId, { qty: addonQty(v) })'));
assert.ok(qty.includes("!addonFigureOk(v)") && qty.includes("return;"), "the quantity is checked before it is saved");
console.log("add-on figures: ok");
