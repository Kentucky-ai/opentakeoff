// The Estimate spreadsheet's Internal draft asks the server for the internal file (cost beside sell), not the client
// copy renamed (live test 2026-12-14 #36; backend tests/test_estimate_export_cost_and_sell.py has the columns).
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
const api = readFileSync(new URL("../frontend/src/api.js", import.meta.url), "utf8");
assert.match(api, /exportTakeoff: \(id, format = "xlsx", prices = "none", \{ view = "data", internal = false, \.\.\.opts \} = \{\}\)/);
assert.match(api, /\$\{internal \? "&internal=1" : ""\}/);
const ex = readFileSync(new URL("../frontend/src/components/EstimateExports.jsx", import.meta.url), "utf8");
assert.match(ex, /const estimateOpts = \(internal\) => \(\{ view: "estimate", internal: !!internal, \.\.\.draftOpts\(internal\) \}\)/);
assert.equal((ex.match(/api\.exportTakeoff\(projectId, (format|"xlsx"|"csv"), "bid", estimateOpts\(internal\)\)/g) || []).length, 5, "every Estimate download passes it");
assert.ok(!/view: "estimate", \.\.\.draftOpts\(internal\)/.test(ex), "no Estimate download left without it");
console.log("estimate export internal: ok");
