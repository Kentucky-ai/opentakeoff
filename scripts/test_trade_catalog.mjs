// The browser half of the one trade catalog (frontend/src/lib/tradeCatalog.js; the list itself is served by
// backend/trade_catalog.py, GET /api/trades). Owner 2026-10-31: any and all trades, nothing preselected.
import assert from "node:assert/strict";
import { findTrade, joinPicks, loadTradeCatalog, splitPicks } from "../frontend/src/lib/tradeCatalog.js";

// a slice of the catalog as the server sends it (fictional order, real shape)
const trades = [
  { id: "flooring", label: "Flooring", measure: "area", suite: "flooring", trade: "flooring", package: "flooring", aliases: ["carpet"] },
  { id: "doors and windows", label: "Doors & windows", measure: "count", suite: "doors_windows", trade: "doors_windows", package: "doors_windows", aliases: ["doors"] },
  { id: "wood base", label: "Finish carpentry", measure: "linear", suite: null, trade: "wood base", package: "wood-base", aliases: ["finish carpentry"] },
  { id: "roofing", label: "Roofing", measure: "area", suite: null, trade: "roofing", package: "roofing", aliases: [] },
  { id: "mechanical", label: "Mechanical / HVAC", measure: "count", suite: null, trade: "mechanical", package: "mechanical", aliases: ["hvac"] },
];

assert.equal(findTrade(trades, "Doors & Windows").id, "doors and windows");
assert.equal(findTrade(trades, "doors_windows").id, "doors and windows");      // a package trade
assert.equal(findTrade(trades, "wood-base").id, "wood base");                  // a package id
assert.equal(findTrade(trades, "HVAC").id, "mechanical");                      // an alias
assert.equal(findTrade(trades, "underwater welding"), null);
assert.equal(findTrade(trades, ""), null);

// saved trades split into chips and the typed "Other trades" box, and join back without duplicates
assert.deepEqual(splitPicks(trades, ["roofing", "doors_windows", "Fence", "hvac", "fence"]),
  { picked: ["roofing", "doors and windows", "mechanical"], other: "fence" });
assert.deepEqual(splitPicks(trades, []), { picked: [], other: "" });            // nothing saved: nothing preselected
assert.deepEqual(joinPicks(["roofing", "mechanical"], " Fence, , signage ,fence"), ["roofing", "mechanical", "fence", "signage"]);
assert.deepEqual(joinPicks([], ""), []);

// the catalog loads once; a failed load is retried on the next call
let calls = 0;
const state = await loadTradeCatalog(async () => { calls++; return { trades, company: { trades: ["roofing"], set: true } }; });
assert.equal(state.loaded, true);
assert.deepEqual(state.company, { trades: ["roofing"], set: true });
await loadTradeCatalog(async () => { calls++; return {}; });
assert.equal(calls, 1);
const again = await loadTradeCatalog(async () => { calls++; return { trades: [], company: { trades: [], set: false } }; }, true);
assert.equal(calls, 2);
assert.equal(again.company.set, false);
console.log("Trade catalog: aliases, package ids, picks and typed trades, single load passed");
