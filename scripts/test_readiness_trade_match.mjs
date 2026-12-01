// node scripts/test_readiness_trade_match.mjs — Send readiness counts EA door lines an agent booked as "doors_windows"
// under a "Doors & windows" package (demo 2026-11-21: "No quantities yet for Doors & windows" with 18 priced counts).
import assert from "node:assert/strict";
import { readinessChecks, tradeKey } from "../frontend/src/lib/projectWorkspace.js";

let n = 0;
for (const t of ["doors", "doors_windows", "Doors & windows", "doors-and-windows"]) { assert.equal(tradeKey(t), "doors", t); n++; }
const project = { work_packages: [{ id: "general", trade: "general" }, { id: "wp-doors", trade: "doors", label: "Doors & windows" }] };
const model = { scope_items: [{ id: "c1", finish_tag: "DR 3-0", trade: "doors_windows", work_package_id: "general", measure: { count: 18 } }] };
const q = (m, pricing = null) => readinessChecks({ project, model: m, pricing }).find((c) => c.id === "quantities");
assert.ok(!/No quantities yet/.test(q(model).detail), q(model).detail); n++;
// a priced count line under the package's trade spelling counts too
const lines = [{ line_key: "x", trade: "Doors & windows", qty: 18, needs_qty: false }];
assert.ok(!/No quantities yet/.test(q({ scope_items: [] }, { lines, totals: {} }).detail)); n++;
// nothing at all for the package: still said
assert.match(q({ scope_items: [{ trade: "paint", measure: { area_sf: 10 } }] }).detail, /No quantities yet for Doors & windows/); n++;
console.log(`test_readiness_trade_match: ${n} assertions passed`);
