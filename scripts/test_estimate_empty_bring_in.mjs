// A project whose canvas holds measured conditions that never reached the estimate (the canvas sends a few seconds
// after the last change; closing it sooner leaves them behind) must not read "No lines yet": the empty Estimate offers
// to bring them in (trade check 2026-11-21: 21 measured shapes behind "No lines yet. Take off on the plans").
import fs from "node:fs";
import assert from "node:assert/strict";
const src = fs.readFileSync(new URL("../frontend/src/pages/project/EstimateTab.jsx", import.meta.url), "utf8");
const empty = src.slice(src.indexOf("function EstimateEmpty("), src.indexOf("function EstimateStage("));
assert(/canvasState, onSendUnsent, sending/.test(empty), "the empty estimate takes the canvas's unsent conditions");
assert(/canvasState\?\.unsent/.test(empty), "it reads what the canvas has not sent");
assert(/onClick=\{onSendUnsent\}/.test(empty) && /Bring them in/.test(empty), "and offers to bring them in");
const detail = fs.readFileSync(new URL("../frontend/src/pages/ProjectDetail.jsx", import.meta.url), "utf8");
assert(/<EstimateTab[\s\S]{0,1500}canvasState=\{canvasState\} onSendUnsent=\{sendUnsent\} sending=\{sending\}/.test(detail), "ProjectDetail hands them to the tab");
console.log("empty estimate brings canvas work in: ok");
