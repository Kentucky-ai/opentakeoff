// The canvas top bar's "Not in estimate yet" (lib/suggestions.js sendStatus, owed = lib/dirty.js dirtyConditionIds)
// reads each condition's committed stamp. A write elsewhere that puts the condition's lines in the estimate (the
// Estimate page, a Keep in the Assistant, a teammate's send) stamps it on the server only, so the line stayed (live test
// 65). The canvas now re-reads the document on otp:estimate-changed from anywhere but its own save/send, and when it
// comes back from a project page; the auto-send may look again at numbers it already tried.
// Run: node scripts/test_canvas_estimate_refresh.mjs
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirtyConditionIds, stampCommitted } from "../frontend/src/lib/dirty.js";
import { sendStatus } from "../frontend/src/lib/suggestions.js";

// the state the bar reads: unstamped -> owed; the server's stamp adopted -> in the estimate
const cond = { id: "c1", finish_tag: "HW-1", trade: "doors_windows", measure_kind: "count" };
const shapes = [{ id: "s1", condition_id: "c1", sheet_id: "a", measure_role: "count", verts_norm: [[0.1, 0.1]], computed: { count: 1 } }];
assert.equal(sendStatus({ owed: dirtyConditionIds([cond], shapes).size }).short, "Not in estimate yet");
const stamped = stampCommitted([cond], shapes, [{ cond_ids: ["c1"] }], "2026-12-14T00:00:00Z");
assert.equal(dirtyConditionIds(stamped, shapes).size, 0);
assert.notEqual(sendStatus({ owed: 0, sentAt: "2026-12-14T00:00:00Z", kept: 1 }).short, "Not in estimate yet");

const api = readFileSync(new URL("../frontend/src/api.js", import.meta.url), "utf8");
const canvas = readFileSync(new URL("../frontend/src/pages/TakeoffCanvas.jsx", import.meta.url), "utf8");
assert.match(api, /new CustomEvent\("otp:estimate-changed", \{ detail: estimateMovedDetail\(projectId, out\) \}\)/, "the canvas's own writes say so");
assert.equal((await import("../frontend/src/api.js")).estimateMovedDetail("p1", { priced: { lines: [] } }).source, "canvas");
assert.match(canvas, /window\.addEventListener\("otp:estimate-changed", onEstimateChanged\);/);
assert.match(canvas, /if \(e\.detail\?\.source === "canvas"\) return;/, "its own save does not refetch");
assert.match(canvas, /autoSendRef\.current\.lastKey = "";\n\s+forceDue = true;/, "a forced fetch, and the auto-send looks again");
assert.match(canvas, /if \(was && !panelStage\) estimateRefreshRef\.current\?\.\(\);/, "back from the Estimate page");
console.log("estimate refresh: the committed stamps are re-read when the estimate moves elsewhere passed");
