// Retest G11: a page asked for from the canvas through the project menu (Proposal, Settings) opens on the Estimate, where
// its drawer lives (owner 2026-12-11), and its close button, Esc, the veil and Back return to the canvas (6fea6204d). One
// close was missed: pressing the open page's own tab on the Estimate's row again slid it away to the Estimate, leaving the
// top bar on Estimate. The row now asks for CLOSE_SHEET, which closes to where the page was opened from. Checked in the
// app with Playwright: canvas -> project menu -> Proposal -> Proposal tab again lands on the canvas.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { CLOSE_SHEET, sheetCloseStage, sheetOrigin } from "../frontend/src/lib/projectNav.js";

const origin = sheetOrigin("", { base: "canvas", sheet: "" }, { base: "estimate", sheet: "proposal" });
assert.equal(sheetCloseStage(origin), "", "asked for from the canvas: closes to the canvas");
assert.equal(sheetCloseStage(sheetOrigin("", { base: "estimate", sheet: "" }, { base: "estimate", sheet: "proposal" })), "estimate");

const row = readFileSync(new URL("../frontend/src/components/EstimateTabsRow.jsx", import.meta.url), "utf8");
assert.match(row, /onClick=\{\(\) => onGo\(openSheet === p\.id \? CLOSE_SHEET : p\.id\)\}/);
assert.doesNotMatch(row, /openSheet === p\.id \? "estimate"/);
const detail = readFileSync(new URL("../frontend/src/pages/ProjectDetail.jsx", import.meta.url), "utf8");
assert.match(detail, /if \(stage === CLOSE_SHEET\) \{ nav\(projectPath\(id, sheetCloseStage\(closeTo\)\)\); return; \}/);
assert.match(detail, /\}, \[id, nav, closeTo\]\);/);
assert.equal(CLOSE_SHEET, "close-sheet");
console.log("a page's own tab closes it to where it was opened from: ok");
